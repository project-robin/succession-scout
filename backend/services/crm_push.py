"""Idempotent CRM / webhook / HubSpot push service (Failure 4 activation loop)."""

from __future__ import annotations

import json
import uuid
from typing import Any

import duckdb
import httpx

from backend.config import Settings, get_settings
from backend.services.outreach import generate_and_save_outreach


async def push_lead_to_crm(
    conn: duckdb.DuckDBPyConnection,
    canonical_entity_id: str,
    *,
    idempotency_key: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Push an entity + its citations + outreach draft to HubSpot, CRM webhook, or dry-run log.

    Deduplicates strictly by `idempotency_key` (defaults to `push:{canonical_entity_id}`).
    """
    cfg = settings or get_settings()
    idem_key = idempotency_key or f"push:{canonical_entity_id}"

    existing = conn.execute(
        """
        SELECT push_id, idempotency_key, canonical_entity_id, destination,
               payload_json, http_status, response_body, CAST(pushed_at AS VARCHAR)
        FROM crm_push_log
        WHERE idempotency_key = ?
        """,
        [idem_key],
    ).fetchone()
    if existing is not None:
        return {
            "push_id": existing[0],
            "idempotency_key": existing[1],
            "canonical_entity_id": existing[2],
            "destination": existing[3],
            "http_status": existing[5],
            "response_body": existing[6],
            "pushed_at": existing[7],
            "deduplicated": True,
        }

    row = conn.execute(
        "SELECT * FROM canonical_entities WHERE canonical_entity_id = ?",
        [canonical_entity_id],
    ).fetchone()
    if row is None:
        raise KeyError(f"Entity not found: {canonical_entity_id}")
    cols = [d[0] for d in conn.description]
    entity = dict(zip(cols, row))

    draft_row = conn.execute(
        "SELECT email_subject, email_body, lob_letter_json FROM outreach_drafts WHERE canonical_entity_id = ?",
        [canonical_entity_id],
    ).fetchone()
    if draft_row is None:
        draft = generate_and_save_outreach(conn, canonical_entity_id)
        email_subject = draft["email_subject"]
        email_body = draft["email_body"]
        lob_letter_json = draft["lob_letter_json"]
    else:
        email_subject, email_body, lob_letter_json = draft_row

    citations = conn.execute(
        """
        SELECT snippet_id, source_type, source_url, author, published_at, text,
               p_mentions_retiring, p_owner_still_works, p_named_successor
        FROM evidence_snippets
        WHERE canonical_entity_id = ?
        ORDER BY is_top_citation DESC, COALESCE(signal_strength, 0.0) DESC
        LIMIT 3
        """,
        [canonical_entity_id],
    ).fetchall()
    ccols = [d[0] for d in conn.description]
    citation_dicts = [dict(zip(ccols, c)) for c in citations]

    payload = {
        "canonical_entity_id": canonical_entity_id,
        "company_name": entity.get("display_name"),
        "state": entity.get("state"),
        "city": entity.get("tx_city") or entity.get("ppp_city"),
        "naics_code": entity.get("naics_code"),
        "company_age_years": entity.get("company_age_years"),
        "estimated_annual_payroll": entity.get("estimated_annual_payroll"),
        "implied_revenue_low": entity.get("implied_revenue_low"),
        "implied_revenue_high": entity.get("implied_revenue_high"),
        "resolved_headcount": entity.get("resolved_headcount"),
        "headcount_source": entity.get("headcount_source"),
        "ppp_distress_flag": bool(entity.get("ppp_distress_flag")),
        "unforgiven_balance": entity.get("unforgiven_balance"),
        "readiness_score": entity.get("readiness_score"),
        "acquisition_tier": entity.get("acquisition_tier"),
        "drex_probabilities": {
            "owner_still_works": entity.get("p_owner_still_works"),
            "named_successor": entity.get("p_named_successor"),
            "mentions_retiring": entity.get("p_mentions_retiring"),
            "operational_strain": entity.get("p_operational_strain"),
        },
        "citations": citation_dicts,
        "outreach": {
            "email_subject": email_subject,
            "email_body": email_body,
            "lob_letter": json.loads(lob_letter_json),
        },
    }
    payload_str = json.dumps(payload, default=str)

    destination = "dry_run"
    http_status = 200
    response_body = json.dumps(
        {
            "status": "validated_dry_run",
            "message": "CRM_WEBHOOK_URL and HUBSPOT_ACCESS_TOKEN unset; logged validated CRM payload locally.",
        }
    )

    if cfg.crm_webhook_url:
        destination = "webhook"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                cfg.crm_webhook_url,
                json=payload,
                headers={"X-Idempotency-Key": idem_key},
            )
            http_status = resp.status_code
            response_body = resp.text[:1000]
            resp.raise_for_status()
    elif cfg.hubspot_access_token:
        destination = "hubspot"
        hs_payload = {
            "properties": {
                "name": entity.get("display_name"),
                "city": entity.get("tx_city") or entity.get("ppp_city"),
                "state": entity.get("state"),
                "zip": entity.get("tx_zip5") or entity.get("ppp_zip5"),
                "industry": "PLUMBING_HVAC",
                "description": (
                    f"SuccessionScout Readiness Score: {entity.get('readiness_score')}/100 | "
                    f"Tier: {entity.get('acquisition_tier')} | "
                    f"Est Payroll: ${entity.get('estimated_annual_payroll') or 0:,.0f}"
                ),
            }
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                "https://api.hubapi.com/crm/v3/objects/companies",
                json=hs_payload,
                headers={"Authorization": f"Bearer {cfg.hubspot_access_token}"},
            )
            http_status = resp.status_code
            response_body = resp.text[:1000]
            resp.raise_for_status()

    push_id = f"psh_{uuid.uuid4().hex[:14]}"
    conn.execute(
        """
        INSERT INTO crm_push_log (
            push_id, idempotency_key, canonical_entity_id, destination,
            payload_json, http_status, response_body
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [push_id, idem_key, canonical_entity_id, destination, payload_str, http_status, response_body],
    )
    conn.execute(
        """
        UPDATE canonical_entities
        SET workflow_status = 'pushed_to_crm', updated_at = CURRENT_TIMESTAMP
        WHERE canonical_entity_id = ?
        """,
        [canonical_entity_id],
    )

    return {
        "push_id": push_id,
        "idempotency_key": idem_key,
        "canonical_entity_id": canonical_entity_id,
        "destination": destination,
        "http_status": http_status,
        "response_body": response_body,
        "deduplicated": False,
    }
