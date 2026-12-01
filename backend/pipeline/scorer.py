"""Nace.AI Drex snippet-level + company-dossier scoring & DuckDB composite score update."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from typing import Any

import duckdb

from backend.config import Settings, get_settings
from backend.db import recompute_composite_scores
from backend.services.drex_client import (
    DrexClient,
    acquisition_tier_questions,
    succession_questions,
)

logger = logging.getLogger(__name__)

_SNIPPET_SIGNAL_HINTS = (
    "retire",
    "retiring",
    "retirement",
    "founder",
    "founded",
    "owner",
    "family",
    "son",
    "daughter",
    "years",
    "since 19",
    "selling",
    "slow",
    "callback",
    "call back",
    "schedule",
    "unanswered",
    "no response",
    "busy",
    "overwhelmed",
)


def _snippet_priority(snip: dict[str, Any]) -> tuple[int, int, int]:
    txt = str(snip.get("text") or "").lower()
    stype = str(snip.get("source_type") or "")
    type_prio = 2 if stype in ("google_review", "bbb_review", "owner_reply") else 1
    hint_hits = sum(1 for kw in _SNIPPET_SIGNAL_HINTS if kw in txt)
    return (hint_hits, type_prio, len(txt))


async def score_entities_with_drex(
    conn: duckdb.DuckDBPyConnection,
    entity_ids: list[str],
    *,
    drex_client: DrexClient | None = None,
    only_new_snippets: bool = False,
    max_snippets_per_entity: int = 5,
    settings: Settings | None = None,
) -> dict[str, int]:
    """Run snippet-level and company-level Drex scoring and update composite SQL scores."""
    cfg = settings or get_settings()
    client = drex_client or DrexClient(settings=cfg)
    if not entity_ids:
        return {"entities_scored": 0, "snippets_scored": 0}

    succ_q = succession_questions()
    tier_q = acquisition_tier_questions()

    entities_scored = 0
    snippets_scored = 0

    for idx, eid in enumerate(entity_ids):
        ent_row = conn.execute(
            "SELECT * FROM canonical_entities WHERE canonical_entity_id = ?",
            [eid],
        ).fetchone()
        if ent_row is None:
            continue
        ecols = [d[0] for d in conn.description]
        ent = dict(zip(ecols, ent_row))

        unscored_rows = conn.execute(
            """
            SELECT snippet_id, source_type, source_url, author, published_at, star_rating, text
            FROM evidence_snippets
            WHERE canonical_entity_id = ? AND drex_scored_at IS NULL
            """,
            [eid],
        ).fetchall()
        scols = [d[0] for d in conn.description]
        unscored = [dict(zip(scols, r)) for r in unscored_rows]
        unscored.sort(key=_snippet_priority, reverse=True)

        newly_scored_here = 0
        for snip in unscored[:max_snippets_per_entity]:
            snip_state = (
                f"Company: {ent['display_name']} ({ent.get('tx_city') or ent.get('ppp_city')}, {ent['state']})\n"
                f"Source Type: {snip['source_type']}\n"
                f"Author: {snip.get('author') or 'Unknown'} | Date: {snip.get('published_at') or 'Unknown'} | "
                f"Rating: {snip.get('star_rating') or 'N/A'}\n"
                f"Text: {snip['text']}"
            )
            resp = await client.evaluate(
                state=snip_state,
                questions=succ_q,
                model=cfg.drex_model_primary,
                call_purpose="snippet_score",
                canonical_entity_id=eid,
                snippet_id=snip["snippet_id"],
                db_conn=conn,
            )
            p_owner = resp.get_noul("owner_still_works")
            p_succ = resp.get_noul("named_successor")
            p_retire = resp.get_noul("mentions_retiring")
            p_strain = resp.get_noul("operational_strain")
            sig_strength = round(
                max(p_retire, 0.8 * p_owner * (1.0 - p_succ), 0.75 * p_strain),
                4,
            )
            conn.execute(
                """
                UPDATE evidence_snippets
                SET p_owner_still_works = ?,
                    p_named_successor = ?,
                    p_mentions_retiring = ?,
                    p_operational_strain = ?,
                    signal_strength = ?,
                    drex_scored_at = ?
                WHERE snippet_id = ?
                """,
                [
                    p_owner,
                    p_succ,
                    p_retire,
                    p_strain,
                    sig_strength,
                    datetime.now(timezone.utc).replace(tzinfo=None),
                    snip["snippet_id"],
                ],
            )
            newly_scored_here += 1
            snippets_scored += 1

        # Skip full company re-scoring during incremental refresh if nothing changed
        if only_new_snippets and newly_scored_here == 0 and ent.get("drex_scored_at") is not None:
            continue

        # Pin top 3 highest-signal snippets as verbatim citations
        conn.execute(
            "UPDATE evidence_snippets SET is_top_citation = FALSE WHERE canonical_entity_id = ?",
            [eid],
        )
        top_snips = conn.execute(
            """
            SELECT snippet_id, source_type, source_url, author, published_at, star_rating, text, signal_strength
            FROM evidence_snippets
            WHERE canonical_entity_id = ?
            ORDER BY COALESCE(signal_strength, 0.0) DESC, crawled_at DESC
            LIMIT 8
            """,
            [eid],
        ).fetchall()
        for t_row in top_snips[:3]:
            conn.execute(
                "UPDATE evidence_snippets SET is_top_citation = TRUE WHERE snippet_id = ?",
                [t_row[0]],
            )

        evidence_lines = []
        for s in top_snips:
            evidence_lines.append(
                f"- [{s[1]} | {s[3] or 'n/a'} | {s[4] or 'n/a'}] {s[6]}"
            )
        evidence_block = "\n".join(evidence_lines) if evidence_lines else "No public web or review snippets discovered."

        dossier_state = (
            f"Company: {ent['display_name']}\n"
            f"Location: {ent.get('tx_city') or ent.get('ppp_city')}, {ent['state']} {ent.get('tx_zip5') or ent.get('ppp_zip5')}\n"
            f"Charter Date: {ent.get('tx_charter_date')} ({ent.get('company_age_years')} years operating)\n"
            f"NAICS: {ent['naics_code']} (Plumbing, Heating & Air-Conditioning Contractors)\n"
            f"Estimated Annual Payroll: ${ent.get('estimated_annual_payroll') or 0:,.0f}\n"
            f"Implied Revenue Range: ${ent.get('implied_revenue_low') or 0:,.0f} - ${ent.get('implied_revenue_high') or 0:,.0f}\n"
            f"Resolved Headcount: {ent.get('resolved_headcount') or 'Unknown'} (source: {ent.get('headcount_source')}, delta: {ent.get('headcount_delta')})\n"
            f"PPP Loans Approved: ${ent.get('ppp_total_approved') or 0:,.0f} | Forgiven: ${ent.get('ppp_total_forgiven') or 0:,.0f} | "
            f"Unforgiven Balance: ${ent.get('unforgiven_balance') or 0:,.0f} ({(ent.get('unforgiven_ratio') or 0) * 100:.1f}%)\n"
            f"PPP Distress Flag: {bool(ent.get('ppp_distress_flag'))}\n"
            f"Website: {ent.get('website_url') or 'None found'}\n"
            f"Public Evidence & Review Snippets:\n{evidence_block}"
        )

        # Call 1: Succession & Operational Signal Vector (drex-max-v1.2)
        succ_resp = await client.evaluate(
            state=dossier_state,
            questions=succ_q,
            model=cfg.drex_model_primary,
            call_purpose="company_succession",
            canonical_entity_id=eid,
            db_conn=conn,
        )

        # Call 2: Financial & Acquisition Posture Tier (drex-max-finance)
        tier_resp = await client.evaluate(
            state=dossier_state,
            questions=tier_q,
            model=cfg.drex_model_finance,
            call_purpose="company_finance_tier",
            canonical_entity_id=eid,
            db_conn=conn,
        )
        tier_choice = tier_resp.get_choice("acquisition_tier")

        conn.execute(
            """
            UPDATE canonical_entities
            SET p_owner_still_works = ?,
                p_named_successor = ?,
                p_mentions_retiring = ?,
                p_operational_strain = ?,
                acquisition_tier = ?,
                acquisition_tier_confidence = ?,
                acquisition_tier_probs_json = ?,
                drex_scored_at = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE canonical_entity_id = ?
            """,
            [
                round(succ_resp.get_noul("owner_still_works"), 4),
                round(succ_resp.get_noul("named_successor"), 4),
                round(succ_resp.get_noul("mentions_retiring"), 4),
                round(succ_resp.get_noul("operational_strain"), 4),
                tier_choice.choice if tier_choice else "insufficient_signal",
                round(float(tier_choice.confidence or 0.0), 4) if tier_choice else 0.0,
                json.dumps(tier_choice.probabilities if tier_choice else {}),
                datetime.now(timezone.utc).replace(tzinfo=None),
                eid,
            ],
        )
        entities_scored += 1
        logger.info(
            "[%d/%d] Drex scored %s | tier=%s | retiring=%.2f owner=%.2f succ=%.2f strain=%.2f",
            idx + 1,
            len(entity_ids),
            ent["display_name"],
            tier_choice.choice if tier_choice else "n/a",
            succ_resp.get_noul("mentions_retiring"),
            succ_resp.get_noul("owner_still_works"),
            succ_resp.get_noul("named_successor"),
            succ_resp.get_noul("operational_strain"),
        )

    recompute_composite_scores(conn)
    return {"entities_scored": entities_scored, "snippets_scored": snippets_scored}
