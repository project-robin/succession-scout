"""End-to-end SuccessionScout ETL, Entity Resolution, Crawl4AI & Drex pipeline runner."""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import gc
import logging
import uuid

import duckdb
import polars as pl

from backend.config import get_settings
from backend.db import db_session, init_schema, recompute_composite_scores
from backend.pipeline.crawler import crawl_entities_batch
from backend.pipeline.entity_resolution import (
    deduplicate_ppp,
    prepare_clean_dol_sponsors,
    resolve_entities_to_dol,
    resolve_ppp_to_registry,
)
from backend.pipeline.ingest import ingest_dol_5500, ingest_sba_ppp, ingest_tx_comptroller
from backend.pipeline.scorer import score_entities_with_drex
from backend.services.drex_client import DrexClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("successionscout.pipeline")


def _upsert_canonical_entities(conn: duckdb.DuckDBPyConnection, entities: list[dict]) -> None:
    """Upsert resolved entities into DuckDB preserving existing human workflow & Drex columns."""
    clean_rows = []
    for e in entities:
        clean = {k: v for k, v in e.items() if not k.startswith("_")}
        clean_rows.append(clean)

    if not clean_rows:
        return

    df = pl.DataFrame(clean_rows, infer_schema_length=len(clean_rows))
    conn.register("_tmp_entities", df)
    conn.execute(
        """
        INSERT INTO canonical_entities (
            canonical_entity_id, state, naics_code, display_name,
            ppp_loan_number, ppp_borrower_name, ppp_address, ppp_city, ppp_zip5,
            ppp_loan_count, ppp_primary_loan_amount, ppp_total_approved, ppp_total_forgiven, ppp_jobs_reported,
            estimated_annual_payroll, implied_revenue_low, implied_revenue_high,
            unforgiven_balance, unforgiven_ratio, ppp_distress_flag,
            tx_taxpayer_number, tx_taxpayer_name, tx_address, tx_city, tx_zip5,
            tx_sos_file_number, tx_charter_date, company_age_years,
            match_method, match_confidence, er_candidate_score, er_arbiter_request_id,
            dol_ein, dol_sponsor_name, dol_plan_name, dol_match_method, dol_match_confidence,
            dol_latest_year, dol_headcount, dol_prior_year_headcount, headcount_delta,
            resolved_headcount, headcount_source
        )
        SELECT
            canonical_entity_id, state, naics_code, display_name,
            ppp_loan_number, ppp_borrower_name, ppp_address, ppp_city, ppp_zip5,
            ppp_loan_count, ppp_primary_loan_amount, ppp_total_approved, ppp_total_forgiven, ppp_jobs_reported,
            estimated_annual_payroll, implied_revenue_low, implied_revenue_high,
            unforgiven_balance, unforgiven_ratio, ppp_distress_flag,
            tx_taxpayer_number, tx_taxpayer_name, tx_address, tx_city, tx_zip5,
            tx_sos_file_number, tx_charter_date, company_age_years,
            match_method, match_confidence, er_candidate_score, er_arbiter_request_id,
            dol_ein, dol_sponsor_name, dol_plan_name, dol_match_method, dol_match_confidence,
            dol_latest_year, dol_headcount, dol_prior_year_headcount, headcount_delta,
            resolved_headcount, headcount_source
        FROM _tmp_entities
        ON CONFLICT (canonical_entity_id) DO UPDATE SET
            display_name = EXCLUDED.display_name,
            ppp_loan_count = EXCLUDED.ppp_loan_count,
            ppp_primary_loan_amount = EXCLUDED.ppp_primary_loan_amount,
            ppp_total_approved = EXCLUDED.ppp_total_approved,
            ppp_total_forgiven = EXCLUDED.ppp_total_forgiven,
            ppp_jobs_reported = EXCLUDED.ppp_jobs_reported,
            estimated_annual_payroll = EXCLUDED.estimated_annual_payroll,
            implied_revenue_low = EXCLUDED.implied_revenue_low,
            implied_revenue_high = EXCLUDED.implied_revenue_high,
            unforgiven_balance = EXCLUDED.unforgiven_balance,
            unforgiven_ratio = EXCLUDED.unforgiven_ratio,
            ppp_distress_flag = EXCLUDED.ppp_distress_flag,
            tx_taxpayer_number = EXCLUDED.tx_taxpayer_number,
            tx_taxpayer_name = EXCLUDED.tx_taxpayer_name,
            tx_address = EXCLUDED.tx_address,
            tx_city = EXCLUDED.tx_city,
            tx_zip5 = EXCLUDED.tx_zip5,
            tx_charter_date = EXCLUDED.tx_charter_date,
            company_age_years = EXCLUDED.company_age_years,
            match_method = EXCLUDED.match_method,
            match_confidence = EXCLUDED.match_confidence,
            er_candidate_score = EXCLUDED.er_candidate_score,
            er_arbiter_request_id = COALESCE(EXCLUDED.er_arbiter_request_id, canonical_entities.er_arbiter_request_id),
            dol_ein = EXCLUDED.dol_ein,
            dol_sponsor_name = EXCLUDED.dol_sponsor_name,
            dol_plan_name = EXCLUDED.dol_plan_name,
            dol_match_method = EXCLUDED.dol_match_method,
            dol_match_confidence = EXCLUDED.dol_match_confidence,
            dol_latest_year = EXCLUDED.dol_latest_year,
            dol_headcount = EXCLUDED.dol_headcount,
            dol_prior_year_headcount = EXCLUDED.dol_prior_year_headcount,
            headcount_delta = EXCLUDED.headcount_delta,
            resolved_headcount = EXCLUDED.resolved_headcount,
            headcount_source = EXCLUDED.headcount_source,
            updated_at = now()
        """
    )
    conn.unregister("_tmp_entities")


async def run_full_pipeline(
    *,
    state: str = "TX",
    naics: str = "238220",
    min_loan: float = 150_000.0,
    min_age_years: int = 30,
    crawl_limit: int = 25,
    skip_download: bool = False,
    skip_ingest: bool = False,
    only_stale: bool = False,
    reset_results: bool = False,
) -> dict:
    """Execute ingestion -> Entity Resolution -> Crawl4AI -> Drex scoring -> SQL scoring."""
    cfg = get_settings()
    drex = DrexClient(settings=cfg)
    models = await drex.verify_models()
    logger.info("Verified Nace.AI Drex access. Available models: %s", ", ".join(models[:4]))

    run_id = f"run_{uuid.uuid4().hex[:12]}"
    with db_session() as conn:
        init_schema(conn)
        if reset_results:
            for tbl in (
                "crm_push_log",
                "outreach_drafts",
                "drex_audit_log",
                "evidence_snippets",
                "canonical_entities",
                "pipeline_runs",
            ):
                conn.execute(f"DELETE FROM {tbl}")
            logger.info("Reset result tables in DuckDB (--reset-results)")
        conn.execute(
            """
            INSERT INTO pipeline_runs (run_id, state, naics_code, min_loan, min_age_years)
            VALUES (?, ?, ?, ?, ?)
            """,
            [run_id, state.upper(), naics, min_loan, min_age_years],
        )

        if not skip_ingest:
            ppp_df, ppp_raw_count = ingest_sba_ppp(
                conn, state=state, naics=naics, min_loan=min_loan, skip_download=skip_download
            )
            tx_df, tx_aged_count = ingest_tx_comptroller(
                conn, min_age_years=min_age_years, skip_download=skip_download
            )
            # Release PPP + TX frames from RAM before streaming the 4 DOL files into DuckDB
            del ppp_df, tx_df
            gc.collect()
            dol_raw_count = ingest_dol_5500(conn, state=state, years=(2024, 2025), skip_download=skip_download)
            logger.info("Ingested %d total TX DOL 5500/5500-SF rows into DuckDB", dol_raw_count)
            gc.collect()

        ppp_df = conn.execute("SELECT * FROM raw_ppp_loans").pl()
        ppp_raw_count = ppp_df.height
        tx_df = conn.execute("SELECT * FROM raw_tx_comptroller").pl()
        tx_aged_count = tx_df.height

        ppp_dedup = deduplicate_ppp(ppp_df)
        ppp_dedup_count = ppp_dedup.height
        del ppp_df
        gc.collect()
        logger.info("Deduplicated %d raw PPP loans -> %d unique borrowers", ppp_raw_count, ppp_dedup_count)

        entities, er_counts = await resolve_ppp_to_registry(
            ppp_dedup,
            tx_df,
            drex_client=drex,
            db_conn=conn,
            max_arbiter_calls=30,
        )
        del ppp_dedup, tx_df
        gc.collect()
        logger.info(
            "Resolved %d surviving %d+ yr entities (exact=%d, fuzzy=%d, drex_arbiter=%d)",
            len(entities),
            min_age_years,
            er_counts["exact_name_state"],
            er_counts["fuzzy_zip_address"],
            er_counts["drex_arbiter"],
        )

        # Load only active, non-terminated DOL filings from DuckDB to keep peak RAM tiny
        dol_df = conn.execute(
            """
            SELECT * FROM raw_dol_5500
            WHERE NOT COALESCE(is_final_filing, FALSE)
              AND NOT (COALESCE(is_welfare_only, FALSE) AND COALESCE(active_participants, 0) <= 0)
            """
        ).pl()
        dol_clean = prepare_clean_dol_sponsors(dol_df)
        del dol_df
        gc.collect()
        entities, dol_counts = resolve_entities_to_dol(entities, dol_clean)
        del dol_clean
        gc.collect()

        # Ensure optional fields exist uniformly before Polars DataFrame conversion
        for e in entities:
            for key in (
                "dol_ein",
                "dol_sponsor_name",
                "dol_plan_name",
                "dol_match_method",
                "dol_match_confidence",
                "dol_latest_year",
                "dol_headcount",
                "dol_prior_year_headcount",
                "headcount_delta",
            ):
                e.setdefault(key, None)

        _upsert_canonical_entities(conn, entities)
        recompute_composite_scores(conn)

        # Select top priority targets for live Crawl4AI + Drex scoring
        stale_filter = (
            "AND (last_crawled_at IS NULL OR last_crawled_at < CURRENT_TIMESTAMP - INTERVAL '7 days')"
            if only_stale
            else ""
        )
        target_rows = conn.execute(
            f"""
            SELECT canonical_entity_id
            FROM canonical_entities
            WHERE state = ? AND naics_code = ? {stale_filter}
            ORDER BY (score_tenure + score_scale + score_distress) DESC,
                     COALESCE(estimated_annual_payroll, 0.0) DESC
            LIMIT ?
            """,
            [state.upper(), naics, int(crawl_limit)],
        ).fetchall()
        target_ids = [r[0] for r in target_rows]

        crawl_stats = {"crawled": 0, "new_snippets": 0}
        score_stats = {"entities_scored": 0, "snippets_scored": 0}
        if target_ids:
            crawl_stats = await crawl_entities_batch(conn, target_ids, settings=cfg)
            score_stats = await score_entities_with_drex(
                conn,
                target_ids,
                drex_client=drex,
                only_new_snippets=only_stale,
                settings=cfg,
            )

        distress_count = conn.execute(
            "SELECT COUNT(*) FROM canonical_entities WHERE ppp_distress_flag = TRUE"
        ).fetchone()[0]

        conn.execute(
            """
            UPDATE pipeline_runs
            SET ppp_raw_count = ?,
                ppp_dedup_count = ?,
                tx_aged_count = ?,
                resolved_30yr_count = ?,
                er_exact_count = ?,
                er_fuzzy_count = ?,
                er_drex_arbiter_count = ?,
                dol_sf_only_matched = ?,
                dol_combined_matched = ?,
                ppp_distress_count = ?,
                crawled_count = ?,
                drex_scored_count = ?,
                completed_at = ?
            WHERE run_id = ?
            """,
            [
                ppp_raw_count,
                ppp_dedup_count,
                tx_aged_count,
                len(entities),
                er_counts["exact_name_state"],
                er_counts["fuzzy_zip_address"],
                er_counts["drex_arbiter"],
                dol_counts["dol_sf_only_matched"],
                dol_counts["dol_combined_matched"],
                int(distress_count),
                crawl_stats["crawled"],
                score_stats["entities_scored"],
                datetime.now(timezone.utc).replace(tzinfo=None),
                run_id,
            ],
        )

        summary = {
            "run_id": run_id,
            "ppp_raw_count": ppp_raw_count,
            "ppp_dedup_count": ppp_dedup_count,
            "tx_aged_count": tx_aged_count,
            "resolved_30yr_count": len(entities),
            "er_counts": er_counts,
            "dol_counts": dol_counts,
            "ppp_distress_count": int(distress_count),
            "crawl_stats": crawl_stats,
            "score_stats": score_stats,
        }
        logger.info("Pipeline run complete: %s", summary)
        return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Run SuccessionScout pipeline")
    parser.add_argument("--state", default="TX")
    parser.add_argument("--naics", default="238220")
    parser.add_argument("--min-loan", type=float, default=150_000.0)
    parser.add_argument("--min-age", type=int, default=30)
    parser.add_argument("--crawl-limit", type=int, default=25)
    parser.add_argument("--skip-download", action="store_true")
    parser.add_argument("--skip-ingest", action="store_true")
    parser.add_argument("--only-stale", action="store_true")
    parser.add_argument("--reset-results", action="store_true")
    args = parser.parse_args()

    asyncio.run(
        run_full_pipeline(
            state=args.state,
            naics=args.naics,
            min_loan=args.min_loan,
            min_age_years=args.min_age,
            crawl_limit=args.crawl_limit,
            skip_download=args.skip_download,
            skip_ingest=args.skip_ingest,
            only_stale=args.only_stale,
            reset_results=args.reset_results,
        )
    )


if __name__ == "__main__":
    main()
