"""Multi-stage Entity Resolution pipeline (Failures 1 & 2) using Polars, RapidFuzz, and Nace.AI Drex."""

from __future__ import annotations

import html
import json
import logging
from collections import defaultdict
from typing import Any

import duckdb
import polars as pl
from rapidfuzz import fuzz
from rapidfuzz.distance import JaroWinkler

from backend.pipeline.financials import compute_financial_metrics
from backend.pipeline.normalize import (
    compute_entity_id,
    normalize_address,
    normalize_city,
    normalize_core_name,
    normalize_dba_name,
    normalize_legal_name,
    normalize_zip5,
)
from backend.services.drex_client import DrexClient, er_arbiter_questions

logger = logging.getLogger(__name__)


def deduplicate_ppp(ppp_df: pl.DataFrame) -> pl.DataFrame:
    """Collapse multi-draw PPP loans into one borrower record per (state, norm_name, zip5).

    Uses MAX(current_approval_amount) for 2.5-month payroll sizing and SUM across draws
    for total approved / total forgiven / unforgiven balance.
    """
    if ppp_df.is_empty():
        return ppp_df

    df = ppp_df.filter(pl.col("norm_name").is_not_null() & (pl.col("norm_name") != ""))
    df = df.with_columns(
        pl.coalesce([pl.col("zip5"), pl.lit("00000")]).alias("_zip_grp"),
        pl.coalesce([pl.col("forgiveness_amount"), pl.lit(0.0)]).alias("_forgiven_clean"),
        pl.coalesce([pl.col("jobs_reported"), pl.lit(0.0)]).cast(pl.Int64).alias("_jobs_clean"),
    )

    dedup = (
        df.sort("current_approval_amount", descending=True)
        .group_by(["borrower_state", "norm_name", "_zip_grp"], maintain_order=True)
        .agg(
            pl.col("loan_number").first().alias("ppp_loan_number"),
            pl.col("borrower_name").first().alias("ppp_borrower_name"),
            pl.col("borrower_address").drop_nulls().first().alias("ppp_address"),
            pl.col("borrower_city").drop_nulls().first().alias("ppp_city"),
            pl.col("zip5").drop_nulls().first().alias("ppp_zip5"),
            pl.col("naics_code").first().alias("naics_code"),
            pl.len().cast(pl.Int64).alias("ppp_loan_count"),
            pl.col("current_approval_amount").max().alias("ppp_primary_loan_amount"),
            pl.col("current_approval_amount").sum().alias("ppp_total_approved"),
            pl.col("_forgiven_clean").sum().alias("ppp_total_forgiven"),
            pl.col("_jobs_clean").max().alias("ppp_jobs_reported"),
            pl.col("norm_dba").drop_nulls().first().alias("norm_dba"),
            pl.col("norm_core_name").first().alias("norm_core_name"),
            pl.col("norm_address").drop_nulls().first().alias("norm_address"),
            pl.col("street_number").drop_nulls().first().alias("street_number"),
            pl.col("norm_city").drop_nulls().first().alias("norm_city"),
        )
        .drop("_zip_grp")
    )
    return dedup


def _name_similarity(a: str | None, b: str | None) -> float:
    """Compute blended Jaro-Winkler + Token-Set similarity in [0, 1]."""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    jw = JaroWinkler.normalized_similarity(a, b)
    tsr = fuzz.token_set_ratio(a, b) / 100.0
    return max(jw, 0.55 * jw + 0.45 * tsr)


def _best_record_similarity(
    left_names: list[str | None],
    right_names: list[str | None],
) -> float:
    best = 0.0
    for ln in left_names:
        if not ln:
            continue
        for rn in right_names:
            if not rn:
                continue
            s = _name_similarity(ln, rn)
            if s > best:
                best = s
    return best


def _index_candidates(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Build exact-name, ZIP5, and city-token/street blocking indexes."""
    by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_zip: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_city_street: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    by_city_token: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    for row in rows:
        nn = row.get("norm_name") or ""
        nd = row.get("norm_dba") or ""
        if nn:
            by_name[nn].append(row)
        if nd and nd != nn:
            by_name[nd].append(row)
        z = row.get("zip5")
        if z:
            by_zip[z].append(row)
        city = row.get("norm_city") or ""
        sn = row.get("street_number") or ""
        if city and sn:
            by_city_street[(city, sn)].append(row)
        if city:
            seen_toks: set[str] = set()
            for nm in (nn, nd):
                for tok in nm.split():
                    if len(tok) >= 3 and tok not in seen_toks:
                        seen_toks.add(tok)
                        by_city_token[(city, tok)].append(row)

    return {
        "by_name": by_name,
        "by_zip": by_zip,
        "by_city_street": by_city_street,
        "by_city_token": by_city_token,
    }


def _collect_blocked_candidates(
    left_names: list[str | None],
    zip5: str | None,
    norm_city: str | None,
    street_number: str | None,
    index: dict[str, Any],
) -> list[dict[str, Any]]:
    """Collect deduplicated candidate records using ZIP5 and city+street/token blocks."""
    candidates: list[dict[str, Any]] = []
    seen_ids: set[int] = set()

    def _add(items: list[dict[str, Any]]) -> None:
        for item in items:
            oid = id(item)
            if oid not in seen_ids:
                seen_ids.add(oid)
                candidates.append(item)

    if zip5:
        _add(index["by_zip"].get(zip5, []))
    if norm_city and street_number:
        _add(index["by_city_street"].get((norm_city, street_number), []))
    if norm_city:
        for nm in left_names:
            if not nm:
                continue
            for tok in nm.split():
                if len(tok) >= 3:
                    hits = index["by_city_token"].get((norm_city, tok), [])
                    if len(hits) <= 400:
                        _add(hits)
    return candidates


def _pick_exact_tx_candidate(
    ppp_row: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    p_zip = ppp_row.get("ppp_zip5")
    p_sn = ppp_row.get("street_number")
    p_city = ppp_row.get("norm_city")

    def _rank(tx: dict[str, Any]) -> tuple[int, int, int, int, float]:
        return (
            1 if (p_zip and tx.get("zip5") == p_zip) else 0,
            1 if (p_sn and tx.get("street_number") == p_sn) else 0,
            1 if (p_city and tx.get("norm_city") == p_city) else 0,
            1 if tx.get("right_to_transact_business_code") == "A" else 0,
            float(tx.get("company_age_years") or 0.0),
        )

    return max(candidates, key=_rank)


async def resolve_ppp_to_registry(
    ppp_dedup_df: pl.DataFrame,
    tx_df: pl.DataFrame,
    *,
    drex_client: DrexClient | None = None,
    db_conn: duckdb.DuckDBPyConnection | None = None,
    max_arbiter_calls: int = 35,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Resolve deduplicated PPP borrowers against aged TX Comptroller entities (Stages A-D)."""
    tx_rows = tx_df.to_dicts()
    tx_index = _index_candidates(tx_rows)
    ppp_rows = ppp_dedup_df.to_dicts()

    resolved: list[dict[str, Any]] = []
    borderline_queue: list[tuple[dict[str, Any], dict[str, Any], float, bool]] = []
    counts = {"exact_name_state": 0, "fuzzy_zip_address": 0, "drex_arbiter": 0}

    for ppp in ppp_rows:
        p_names = [ppp.get("norm_name"), ppp.get("norm_dba")]

        # Stage B: Exact normalized name or DBA within state
        exact_hits: list[dict[str, Any]] = []
        for nm in p_names:
            if nm:
                exact_hits.extend(tx_index["by_name"].get(nm, []))
        if exact_hits:
            best_tx = _pick_exact_tx_candidate(ppp, exact_hits)
            counts["exact_name_state"] += 1
            resolved.append(
                _build_resolved_entity(
                    ppp,
                    best_tx,
                    match_method="exact_name_state",
                    match_confidence=1.0,
                    er_candidate_score=1.0,
                )
            )
            continue

        # Stage C: Blocking on ZIP5 / city+street/token + Jaro-Winkler / TokenSet + street number
        candidates = _collect_blocked_candidates(
            p_names,
            ppp.get("ppp_zip5"),
            ppp.get("norm_city"),
            ppp.get("street_number"),
            tx_index,
        )
        if not candidates:
            continue

        best_tx: dict[str, Any] | None = None
        best_sim = 0.0
        best_addr_match = False
        best_zip_match = False

        for tx in candidates:
            t_names = [tx.get("norm_name"), tx.get("norm_dba")]
            sim = _best_record_similarity(p_names, t_names)
            addr_match = bool(
                ppp.get("street_number")
                and tx.get("street_number")
                and ppp.get("street_number") == tx.get("street_number")
            )
            zip_match = bool(ppp.get("ppp_zip5") and tx.get("zip5") and ppp.get("ppp_zip5") == tx.get("zip5"))

            # Prefer address-verified matches when similarities are close
            rank_score = sim + (0.04 if addr_match else 0.0) + (0.02 if zip_match else 0.0)
            best_rank_score = best_sim + (0.04 if best_addr_match else 0.0) + (0.02 if best_zip_match else 0.0)
            if rank_score > best_rank_score:
                best_tx = tx
                best_sim = sim
                best_addr_match = addr_match
                best_zip_match = zip_match

        if best_tx is None:
            continue

        if best_sim >= 0.88 or (best_sim >= 0.85 and best_addr_match):
            counts["fuzzy_zip_address"] += 1
            conf = min(0.99, round(best_sim + (0.04 if best_addr_match else 0.0), 4))
            resolved.append(
                _build_resolved_entity(
                    ppp,
                    best_tx,
                    match_method="fuzzy_zip_address",
                    match_confidence=conf,
                    er_candidate_score=round(best_sim, 4),
                )
            )
        elif (0.78 <= best_sim < 0.88) or (best_zip_match and best_addr_match and best_sim >= 0.60):
            borderline_queue.append((ppp, best_tx, best_sim, best_zip_match and best_addr_match))

    # Stage D: Borderline Arbiter using Nace.AI Drex (prioritize exact ZIP+street matches first)
    if drex_client is not None and borderline_queue:
        borderline_queue.sort(key=lambda item: (item[3], item[2]), reverse=True)
        questions = er_arbiter_questions()
        for ppp, tx, sim, _ in borderline_queue[:max_arbiter_calls]:
            state_payload = {
                "record_a_sba_ppp": {
                    "borrower_name": ppp.get("ppp_borrower_name"),
                    "address": ppp.get("ppp_address"),
                    "city": ppp.get("ppp_city"),
                    "state": ppp.get("borrower_state"),
                    "zip5": ppp.get("ppp_zip5"),
                },
                "record_b_tx_comptroller": {
                    "taxpayer_name": tx.get("taxpayer_name"),
                    "address": tx.get("taxpayer_address"),
                    "city": tx.get("taxpayer_city"),
                    "state": tx.get("taxpayer_state"),
                    "zip5": tx.get("zip5"),
                    "charter_date": str(tx.get("effective_start_date") or ""),
                },
                "fuzzy_similarity": round(sim, 4),
            }
            entity_id = compute_entity_id(
                str(ppp.get("borrower_state") or "TX"),
                str(ppp.get("norm_name") or ""),
                ppp.get("ppp_zip5"),
            )
            try:
                resp = await drex_client.evaluate(
                    state=json.dumps(state_payload),
                    questions=questions,
                    call_purpose="er_arbiter",
                    canonical_entity_id=entity_id,
                    db_conn=db_conn,
                )
                p_same = resp.get_noul("same_entity", 0.0)
                if p_same >= 0.80:
                    counts["drex_arbiter"] += 1
                    resolved.append(
                        _build_resolved_entity(
                            ppp,
                            tx,
                            match_method="drex_arbiter",
                            match_confidence=round(p_same, 4),
                            er_candidate_score=round(sim, 4),
                            er_arbiter_request_id=resp.request_id,
                        )
                    )
            except Exception as exc:
                logger.warning("Stage D Drex arbiter error for %s: %s", ppp.get("ppp_borrower_name"), exc)

    # Merge duplicate PPP branch rows resolving to the exact same Texas Comptroller taxpayer
    deduped_by_taxpayer: dict[str, dict[str, Any]] = {}
    no_tp: list[dict[str, Any]] = []
    for ent in resolved:
        tp = str(ent.get("tx_taxpayer_number") or "").strip()
        if not tp:
            no_tp.append(ent)
            continue
        prev = deduped_by_taxpayer.get(tp)
        if prev is None:
            deduped_by_taxpayer[tp] = ent
        else:
            prev["ppp_loan_count"] = int(prev.get("ppp_loan_count") or 1) + int(ent.get("ppp_loan_count") or 1)
            prev["ppp_primary_loan_amount"] = max(
                float(prev.get("ppp_primary_loan_amount") or 0.0),
                float(ent.get("ppp_primary_loan_amount") or 0.0),
            )
            prev["ppp_total_approved"] = float(prev.get("ppp_total_approved") or 0.0) + float(
                ent.get("ppp_total_approved") or 0.0
            )
            prev["ppp_total_forgiven"] = float(prev.get("ppp_total_forgiven") or 0.0) + float(
                ent.get("ppp_total_forgiven") or 0.0
            )
            jobs = max(int(prev.get("ppp_jobs_reported") or 0), int(ent.get("ppp_jobs_reported") or 0))
            prev["ppp_jobs_reported"] = jobs
            prev["resolved_headcount"] = jobs if jobs > 0 else None
            fin = compute_financial_metrics(
                primary_loan_amount=prev["ppp_primary_loan_amount"],
                total_approved=prev["ppp_total_approved"],
                total_forgiven=prev["ppp_total_forgiven"],
                naics_code=str(prev.get("naics_code") or "238220"),
            )
            prev.update(fin)

    merged_resolved = list(deduped_by_taxpayer.values()) + no_tp
    return merged_resolved, counts


def _build_resolved_entity(
    ppp: dict[str, Any],
    tx: dict[str, Any],
    *,
    match_method: str,
    match_confidence: float,
    er_candidate_score: float,
    er_arbiter_request_id: str | None = None,
) -> dict[str, Any]:
    state = str(ppp.get("borrower_state") or tx.get("taxpayer_state") or "TX").strip()
    naics_code = str(ppp.get("naics_code") or "238220").strip()
    norm_name = str(ppp.get("norm_name") or "")
    zip5 = ppp.get("ppp_zip5") or tx.get("zip5")
    entity_id = compute_entity_id(state, norm_name, zip5)

    fin = compute_financial_metrics(
        primary_loan_amount=float(ppp.get("ppp_primary_loan_amount") or 0.0),
        total_approved=float(ppp.get("ppp_total_approved") or 0.0),
        total_forgiven=float(ppp.get("ppp_total_forgiven") or 0.0),
        naics_code=naics_code,
    )
    jobs_fallback = int(ppp.get("ppp_jobs_reported") or 0)

    raw_display = ppp.get("ppp_borrower_name") or tx.get("taxpayer_name")
    clean_display = html.unescape(str(raw_display or "")).strip()
    clean_ppp_name = html.unescape(str(ppp.get("ppp_borrower_name") or "")).strip() or None

    return {
        "canonical_entity_id": entity_id,
        "state": state,
        "naics_code": naics_code,
        "display_name": clean_display,
        "ppp_loan_number": ppp.get("ppp_loan_number"),
        "ppp_borrower_name": clean_ppp_name,
        "ppp_address": ppp.get("ppp_address"),
        "ppp_city": ppp.get("ppp_city"),
        "ppp_zip5": ppp.get("ppp_zip5"),
        "ppp_loan_count": int(ppp.get("ppp_loan_count") or 1),
        "ppp_primary_loan_amount": float(ppp.get("ppp_primary_loan_amount") or 0.0),
        "ppp_total_approved": float(ppp.get("ppp_total_approved") or 0.0),
        "ppp_total_forgiven": float(ppp.get("ppp_total_forgiven") or 0.0),
        "ppp_jobs_reported": jobs_fallback,
        **fin,
        "tx_taxpayer_number": tx.get("taxpayer_number"),
        "tx_taxpayer_name": tx.get("taxpayer_name"),
        "tx_address": tx.get("taxpayer_address"),
        "tx_city": tx.get("taxpayer_city"),
        "tx_zip5": tx.get("zip5"),
        "tx_sos_file_number": tx.get("sos_file_number"),
        "tx_charter_date": tx.get("effective_start_date"),
        "company_age_years": round(float(tx.get("company_age_years") or 0.0), 1),
        "match_method": match_method,
        "match_confidence": match_confidence,
        "er_candidate_score": er_candidate_score,
        "er_arbiter_request_id": er_arbiter_request_id,
        "resolved_headcount": jobs_fallback if jobs_fallback > 0 else None,
        "headcount_source": "ppp_2020_fallback",
        # Internal matching fields (stripped before DB insert)
        "_norm_ppp_name": norm_name,
        "_norm_ppp_dba": ppp.get("norm_dba"),
        "_norm_tx_name": tx.get("norm_name"),
        "_norm_tx_dba": tx.get("norm_dba"),
        "_street_number": ppp.get("street_number") or tx.get("street_number"),
        "_norm_city": ppp.get("norm_city") or tx.get("norm_city"),
    }


def prepare_clean_dol_sponsors(dol_df: pl.DataFrame) -> pl.DataFrame:
    """Clean DOL 5500 + 5500-SF plans (Failure 1 fix):

    - Exclude final/terminated filings (`is_final_filing == True`)
    - Exclude 0-participant welfare-only plans (`is_welfare_only AND active_participants <= 0`)
    - Collapse multiple plans per (ein, plan_year), preferring active participants, 5500 full, pension
    - Compute multi-year latest vs prior year participant delta per EIN
    """
    if dol_df.is_empty():
        return dol_df

    cleaned = dol_df.filter(
        (~pl.coalesce([pl.col("is_final_filing"), pl.lit(False)]))
        & ~(
            pl.coalesce([pl.col("is_welfare_only"), pl.lit(False)])
            & (pl.coalesce([pl.col("active_participants"), pl.lit(0)]) <= 0)
        )
    )

    cleaned = cleaned.with_columns(
        pl.when(pl.coalesce([pl.col("active_participants"), pl.lit(0)]) > 0)
        .then(pl.col("active_participants"))
        .when(
            (~pl.coalesce([pl.col("is_welfare_only"), pl.lit(False)]))
            & (pl.coalesce([pl.col("total_participants"), pl.lit(0)]) > 0)
        )
        .then(pl.col("total_participants"))
        .otherwise(0)
        .cast(pl.Int64)
        .alias("resolved_participants"),
        pl.when(pl.col("source_form") == "dol_5500_full").then(1).otherwise(0).alias("_is_full"),
        pl.when(~pl.coalesce([pl.col("is_welfare_only"), pl.lit(False)])).then(1).otherwise(0).alias("_is_pension"),
    ).filter(pl.col("resolved_participants") > 0)

    if cleaned.is_empty():
        return cleaned

    per_ein_year = (
        cleaned.sort(
            ["ein", "plan_year", "resolved_participants", "_is_full", "_is_pension"],
            descending=[False, True, True, True, True],
        )
        .unique(subset=["ein", "plan_year"], keep="first")
    )

    # Track whether EIN has a 5500-SF filing (for Failure 1 benchmark comparison)
    sf_eins = set(
        cleaned.filter(pl.col("source_form") == "dol_5500_sf")
        .select("ein")
        .unique()
        .to_series()
        .to_list()
    )

    latest_per_ein = (
        per_ein_year.sort(["ein", "plan_year"], descending=[False, True])
        .unique(subset=["ein"], keep="first")
    )
    prior_per_ein = (
        per_ein_year.sort(["ein", "plan_year"], descending=[False, True])
        .group_by("ein", maintain_order=True)
        .agg(
            pl.col("resolved_participants").get(1).alias("dol_prior_year_headcount")
            if False
            else pl.col("resolved_participants").alias("_all_counts")
        )
    )

    # Map prior year count cleanly via Python dict over grouped rows
    prior_map: dict[str, int | None] = {}
    for row in prior_per_ein.to_dicts():
        counts = row.get("_all_counts") or []
        prior_map[str(row["ein"])] = int(counts[1]) if len(counts) >= 2 else None

    rows = latest_per_ein.to_dicts()
    for r in rows:
        ein = str(r.get("ein") or "")
        prior_cnt = prior_map.get(ein)
        curr_cnt = int(r["resolved_participants"])
        r["dol_prior_year_headcount"] = prior_cnt
        r["headcount_delta"] = (curr_cnt - prior_cnt) if prior_cnt is not None else None
        r["has_sf_filing"] = ein in sf_eins

    return pl.DataFrame(rows)


def resolve_entities_to_dol(
    entities: list[dict[str, Any]],
    dol_sponsors_df: pl.DataFrame,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Match resolved entities against combined DOL 5500 + 5500-SF sponsors (Failure 1 fix)."""
    if not entities or dol_sponsors_df.is_empty():
        return entities, {"dol_combined_matched": 0, "dol_sf_only_matched": 0}

    dol_rows = dol_sponsors_df.to_dicts()
    dol_index = _index_candidates(dol_rows)

    combined_matched = 0
    sf_only_matched = 0

    for ent in entities:
        e_names = [
            ent.get("_norm_ppp_name"),
            ent.get("_norm_tx_name"),
            ent.get("_norm_ppp_dba"),
            ent.get("_norm_tx_dba"),
        ]
        zip5 = ent.get("ppp_zip5") or ent.get("tx_zip5")
        norm_city = ent.get("_norm_city")
        street_num = ent.get("_street_number")

        matched_dol: dict[str, Any] | None = None
        dol_method = ""
        dol_conf = 0.0

        # Stage B: Exact normalized name/DBA match
        exact_hits: list[dict[str, Any]] = []
        for nm in e_names:
            if nm:
                exact_hits.extend(dol_index["by_name"].get(nm, []))
        if exact_hits:
            def _dol_exact_rank(d: dict[str, Any]) -> tuple[int, int, int, int]:
                return (
                    1 if (zip5 and d.get("zip5") == zip5) else 0,
                    1 if (street_num and d.get("street_number") == street_num) else 0,
                    1 if (norm_city and d.get("norm_city") == norm_city) else 0,
                    int(d.get("resolved_participants") or 0),
                )

            matched_dol = max(exact_hits, key=_dol_exact_rank)
            dol_method = "exact_name_state"
            dol_conf = 1.0
        else:
            # Stage C: Blocked fuzzy match by ZIP5 or city+street/token
            candidates = _collect_blocked_candidates(e_names, zip5, norm_city, street_num, dol_index)
            best_cand: dict[str, Any] | None = None
            best_sim = 0.0
            best_addr = False
            for d in candidates:
                d_names = [d.get("norm_name"), d.get("norm_dba")]
                sim = _best_record_similarity(e_names, d_names)
                addr_match = bool(street_num and d.get("street_number") and street_num == d.get("street_number"))
                zip_match = bool(zip5 and d.get("zip5") and zip5 == d.get("zip5"))
                rank = sim + (0.04 if addr_match else 0.0) + (0.02 if zip_match else 0.0)
                best_rank = best_sim + (0.04 if best_addr else 0.0)
                if rank > best_rank:
                    best_cand = d
                    best_sim = sim
                    best_addr = addr_match
            if best_cand is not None and (best_sim >= 0.88 or (best_sim >= 0.84 and best_addr)):
                matched_dol = best_cand
                dol_method = "fuzzy_zip_address"
                dol_conf = min(0.99, round(best_sim + (0.04 if best_addr else 0.0), 4))

        if matched_dol is not None:
            combined_matched += 1
            if matched_dol.get("has_sf_filing"):
                sf_only_matched += 1
            hc = int(matched_dol["resolved_participants"])
            ent["dol_ein"] = matched_dol.get("ein")
            ent["dol_sponsor_name"] = matched_dol.get("sponsor_name")
            ent["dol_plan_name"] = matched_dol.get("plan_name")
            ent["dol_match_method"] = dol_method
            ent["dol_match_confidence"] = dol_conf
            ent["dol_latest_year"] = int(matched_dol["plan_year"])
            ent["dol_headcount"] = hc
            ent["dol_prior_year_headcount"] = matched_dol.get("dol_prior_year_headcount")
            ent["headcount_delta"] = matched_dol.get("headcount_delta")
            ent["resolved_headcount"] = hc
            ent["headcount_source"] = matched_dol.get("source_form")

    return entities, {
        "dol_combined_matched": combined_matched,
        "dol_sf_only_matched": sf_only_matched,
    }


def enrich_dataframe_normalization(
    df: pl.DataFrame,
    *,
    name_col: str,
    addr_col: str,
    city_col: str,
    zip_col: str,
    dba_col: str | None = None,
) -> pl.DataFrame:
    """Apply Python normalization helpers cleanly onto a Polars DataFrame without full dict materialization."""
    names = df[name_col].to_list()
    addrs = df[addr_col].to_list()
    cities = df[city_col].to_list()
    zips = df[zip_col].to_list()
    dbas = df[dba_col].to_list() if (dba_col and dba_col in df.columns) else [None] * df.height

    norm_names: list[str] = []
    norm_dbas: list[str | None] = []
    norm_cores: list[str] = []
    norm_addrs: list[str] = []
    street_nums: list[str | None] = []
    zip5s: list[str | None] = []
    norm_cities: list[str] = []

    for raw_name, raw_addr, raw_city, raw_zip, raw_dba in zip(names, addrs, cities, zips, dbas):
        nn = normalize_legal_name(raw_name)
        nd = normalize_dba_name(raw_name)
        if not nd and raw_dba:
            nd = normalize_legal_name(raw_dba) or None
        nc = normalize_core_name(nn)
        na, sn = normalize_address(raw_addr)
        z5 = normalize_zip5(raw_zip)
        city = normalize_city(raw_city)

        norm_names.append(nn)
        norm_dbas.append(nd)
        norm_cores.append(nc)
        norm_addrs.append(na)
        street_nums.append(sn)
        zip5s.append(z5)
        norm_cities.append(city)

    return df.with_columns(
        pl.Series("norm_name", norm_names, dtype=pl.Utf8),
        pl.Series("norm_dba", norm_dbas, dtype=pl.Utf8),
        pl.Series("norm_core_name", norm_cores, dtype=pl.Utf8),
        pl.Series("norm_address", norm_addrs, dtype=pl.Utf8),
        pl.Series("street_number", street_nums, dtype=pl.Utf8),
        pl.Series("zip5", zip5s, dtype=pl.Utf8),
        pl.Series("norm_city", norm_cities, dtype=pl.Utf8),
    )
