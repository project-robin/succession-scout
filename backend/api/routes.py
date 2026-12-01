"""REST API endpoints for SuccessionScout."""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from backend.api.schemas import (
    CrmPushOut,
    DrexAuditOut,
    ErBreakdown,
    EvidenceSnippetOut,
    HealthResponse,
    LeadDetailResponse,
    LeadSummary,
    LeadsListResponse,
    MetricsResponse,
    OutreachDraftOut,
    PushRequest,
    RescoreRequest,
    StatusPatchRequest,
    SweepRequest,
)
from backend.config import get_settings
from backend.db import db_session, init_schema
from backend.pipeline.crawler import crawl_entities_batch
from backend.pipeline.run_pipeline import run_full_pipeline
from backend.pipeline.scorer import score_entities_with_drex
from backend.services.crm_push import push_lead_to_crm
from backend.services.outreach import generate_and_save_outreach

router = APIRouter(prefix="/api", tags=["SuccessionScout"])


def _row_to_lead_summary(row: dict[str, Any]) -> LeadSummary:
    return LeadSummary(
        canonical_entity_id=row["canonical_entity_id"],
        state=row["state"],
        naics_code=row["naics_code"],
        display_name=row["display_name"],
        ppp_borrower_name=row.get("ppp_borrower_name"),
        tx_taxpayer_name=row.get("tx_taxpayer_name"),
        city=row.get("tx_city") or row.get("ppp_city"),
        zip5=row.get("tx_zip5") or row.get("ppp_zip5"),
        tx_charter_date=str(row["tx_charter_date"])[:10] if row.get("tx_charter_date") else None,
        company_age_years=row.get("company_age_years"),
        ppp_loan_count=int(row.get("ppp_loan_count") or 1),
        ppp_primary_loan_amount=row.get("ppp_primary_loan_amount"),
        ppp_total_approved=row.get("ppp_total_approved"),
        ppp_total_forgiven=row.get("ppp_total_forgiven"),
        estimated_annual_payroll=row.get("estimated_annual_payroll"),
        implied_revenue_low=row.get("implied_revenue_low"),
        implied_revenue_high=row.get("implied_revenue_high"),
        unforgiven_balance=row.get("unforgiven_balance"),
        unforgiven_ratio=row.get("unforgiven_ratio"),
        ppp_distress_flag=bool(row.get("ppp_distress_flag")),
        resolved_headcount=row.get("resolved_headcount"),
        headcount_source=row.get("headcount_source"),
        headcount_delta=row.get("headcount_delta"),
        match_method=row.get("match_method"),
        match_confidence=row.get("match_confidence"),
        website_url=row.get("website_url"),
        bbb_url=row.get("bbb_url"),
        google_maps_url=row.get("google_maps_url"),
        review_count=int(row.get("review_count") or 0),
        snippet_count=int(row.get("snippet_count") or 0),
        last_crawled_at=str(row["last_crawled_at"]) if row.get("last_crawled_at") else None,
        p_owner_still_works=row.get("p_owner_still_works"),
        p_named_successor=row.get("p_named_successor"),
        p_mentions_retiring=row.get("p_mentions_retiring"),
        p_operational_strain=row.get("p_operational_strain"),
        acquisition_tier=row.get("acquisition_tier"),
        acquisition_tier_confidence=row.get("acquisition_tier_confidence"),
        drex_scored_at=str(row["drex_scored_at"]) if row.get("drex_scored_at") else None,
        score_succession=float(row.get("score_succession") or 0.0),
        score_tenure=float(row.get("score_tenure") or 0.0),
        score_scale=float(row.get("score_scale") or 0.0),
        score_distress=float(row.get("score_distress") or 0.0),
        readiness_score=float(row.get("readiness_score") or 0.0),
        workflow_status=str(row.get("workflow_status") or "new"),
        analyst_notes=str(row.get("analyst_notes") or ""),
    )


def _build_leads_where(
    *,
    min_score: float | None,
    min_age: float | None,
    min_payroll: float | None,
    ppp_distress_only: bool,
    scored_only: bool,
    status: str | None,
    match_method: str | None,
    acquisition_tier: str | None,
    search: str | None,
    stale_days: int | None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = ["1=1"]
    params: list[Any] = []

    if min_score is not None:
        clauses.append("COALESCE(readiness_score, 0.0) >= ?")
        params.append(min_score)
    if min_age is not None:
        clauses.append("COALESCE(company_age_years, 0.0) >= ?")
        params.append(min_age)
    if min_payroll is not None:
        clauses.append("COALESCE(estimated_annual_payroll, 0.0) >= ?")
        params.append(min_payroll)
    if ppp_distress_only:
        clauses.append("COALESCE(ppp_distress_flag, FALSE) = TRUE")
    if scored_only:
        clauses.append("drex_scored_at IS NOT NULL")
    if status:
        clauses.append("workflow_status = ?")
        params.append(status)
    if match_method:
        clauses.append("match_method = ?")
        params.append(match_method)
    if acquisition_tier:
        clauses.append("acquisition_tier = ?")
        params.append(acquisition_tier)
    if search:
        pattern = f"%{search.strip().lower()}%"
        clauses.append(
            "(LOWER(display_name) LIKE ? OR LOWER(COALESCE(tx_city, ppp_city, '')) LIKE ? "
            "OR LOWER(COALESCE(tx_taxpayer_name, '')) LIKE ?)"
        )
        params.extend([pattern, pattern, pattern])
    if stale_days is not None:
        clauses.append(
            f"(last_crawled_at IS NULL OR last_crawled_at < CURRENT_TIMESTAMP - INTERVAL '{int(stale_days)} days')"
        )

    return " AND ".join(clauses), params


@router.get("/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    cfg = get_settings()
    with db_session() as conn:
        init_schema(conn)
        cnt = conn.execute("SELECT COUNT(*) FROM canonical_entities").fetchone()[0]
    return HealthResponse(
        status="ok",
        duckdb_connected=True,
        duckdb_path=str(cfg.duckdb_path),
        canonical_entities_count=int(cnt),
        drex_model_primary=cfg.drex_model_primary,
        drex_model_finance=cfg.drex_model_finance,
        nace_api_configured=bool(cfg.nace_api_key),
    )


@router.get("/metrics", response_model=MetricsResponse)
def get_metrics() -> MetricsResponse:
    with db_session() as conn:
        init_schema(conn)
        run_row = conn.execute(
            """
            SELECT ppp_raw_count, ppp_dedup_count, tx_aged_count, resolved_30yr_count,
                   er_exact_count, er_fuzzy_count, er_drex_arbiter_count,
                   dol_sf_only_matched, dol_combined_matched
            FROM pipeline_runs
            ORDER BY started_at DESC
            LIMIT 1
            """
        ).fetchone()

        total_entities = conn.execute("SELECT COUNT(*) FROM canonical_entities").fetchone()[0]
        exact_cnt = conn.execute(
            "SELECT COUNT(*) FROM canonical_entities WHERE match_method = 'exact_name_state'"
        ).fetchone()[0]
        fuzzy_cnt = conn.execute(
            "SELECT COUNT(*) FROM canonical_entities WHERE match_method = 'fuzzy_zip_address'"
        ).fetchone()[0]
        arbiter_cnt = conn.execute(
            "SELECT COUNT(*) FROM canonical_entities WHERE match_method = 'drex_arbiter'"
        ).fetchone()[0]
        dol_combined_cnt = conn.execute(
            "SELECT COUNT(*) FROM canonical_entities WHERE headcount_source IN ('dol_5500_full', 'dol_5500_sf')"
        ).fetchone()[0]
        distress_cnt, total_unforgiven = conn.execute(
            """
            SELECT COUNT(*) FILTER (WHERE ppp_distress_flag = TRUE),
                   COALESCE(SUM(unforgiven_balance), 0.0)
            FROM canonical_entities
            """
        ).fetchone()
        crawled_cnt = conn.execute(
            "SELECT COUNT(*) FROM canonical_entities WHERE last_crawled_at IS NOT NULL"
        ).fetchone()[0]
        scored_cnt = conn.execute(
            "SELECT COUNT(*) FROM canonical_entities WHERE drex_scored_at IS NOT NULL"
        ).fetchone()[0]

        drex_calls, avg_lat, total_toks = conn.execute(
            """
            SELECT COUNT(*),
                   COALESCE(AVG(evaluation_time_ms), 0.0),
                   COALESCE(SUM(input_tokens), 0)
            FROM drex_audit_log
            WHERE http_status = 200
            """
        ).fetchone()

        wf_rows = conn.execute(
            "SELECT workflow_status, COUNT(*) FROM canonical_entities GROUP BY workflow_status"
        ).fetchall()
        wf_counts = {str(r[0]): int(r[1]) for r in wf_rows}

        ppp_raw_count = int(run_row[0]) if run_row else int(
            conn.execute("SELECT COUNT(*) FROM raw_ppp_loans").fetchone()[0]
        )
        ppp_dedup_count = int(run_row[1]) if run_row else int(total_entities)
        tx_aged_count = int(run_row[2]) if run_row else int(
            conn.execute("SELECT COUNT(*) FROM raw_tx_comptroller").fetchone()[0]
        )
        dol_sf_only = int(run_row[7]) if run_row else 0

        coverage_pct = round((dol_combined_cnt / total_entities) * 100.0, 1) if total_entities > 0 else 0.0

        return MetricsResponse(
            ppp_raw_count=ppp_raw_count,
            ppp_dedup_count=ppp_dedup_count,
            tx_aged_count=tx_aged_count,
            resolved_30yr_count=int(total_entities),
            er_breakdown=ErBreakdown(
                exact_name_state=int(exact_cnt),
                fuzzy_zip_address=int(fuzzy_cnt),
                drex_arbiter=int(arbiter_cnt),
            ),
            dol_sf_only_matched=dol_sf_only,
            dol_combined_matched=int(dol_combined_cnt),
            dol_headcount_coverage_pct=coverage_pct,
            ppp_distress_count=int(distress_cnt or 0),
            ppp_total_unforgiven_balance=round(float(total_unforgiven or 0.0), 2),
            crawled_count=int(crawled_cnt or 0),
            drex_scored_count=int(scored_cnt or 0),
            drex_total_calls=int(drex_calls or 0),
            drex_avg_latency_ms=round(float(avg_lat or 0.0), 1),
            drex_total_input_tokens=int(total_toks or 0),
            workflow_counts=wf_counts,
        )


@router.get("/leads/export.csv")
def export_leads_csv(
    min_score: float | None = None,
    min_age: float | None = None,
    min_payroll: float | None = None,
    ppp_distress_only: bool = False,
    scored_only: bool = False,
    status: str | None = None,
    match_method: str | None = None,
    acquisition_tier: str | None = None,
    search: str | None = None,
) -> StreamingResponse:
    """Export filtered leads as a clean CSV download."""
    where_sql, params = _build_leads_where(
        min_score=min_score,
        min_age=min_age,
        min_payroll=min_payroll,
        ppp_distress_only=ppp_distress_only,
        scored_only=scored_only,
        status=status,
        match_method=match_method,
        acquisition_tier=acquisition_tier,
        search=search,
        stale_days=None,
    )
    with db_session() as conn:
        rows = conn.execute(
            f"""
            SELECT canonical_entity_id, display_name, COALESCE(tx_city, ppp_city) AS city, state,
                   company_age_years, estimated_annual_payroll, implied_revenue_low, implied_revenue_high,
                   resolved_headcount, headcount_source, headcount_delta,
                   unforgiven_balance, ppp_distress_flag,
                   match_method, match_confidence,
                   p_mentions_retiring, p_owner_still_works, p_named_successor, p_operational_strain,
                   acquisition_tier, readiness_score, workflow_status, website_url, bbb_url
            FROM canonical_entities
            WHERE {where_sql}
            ORDER BY readiness_score DESC, COALESCE(estimated_annual_payroll, 0.0) DESC
            """,
            params,
        ).fetchall()
        headers = [d[0] for d in conn.description]

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=successionscout_leads.csv"},
    )


@router.get("/leads", response_model=LeadsListResponse)
def list_leads(
    min_score: float | None = None,
    min_age: float | None = None,
    min_payroll: float | None = None,
    ppp_distress_only: bool = False,
    scored_only: bool = False,
    status: str | None = None,
    match_method: str | None = None,
    acquisition_tier: str | None = None,
    search: str | None = None,
    stale_days: int | None = None,
    sort_by: str = Query(default="readiness_score", pattern="^(readiness_score|estimated_annual_payroll|company_age_years|p_mentions_retiring|resolved_headcount)$"),
    sort_dir: str = Query(default="desc", pattern="^(asc|desc)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> LeadsListResponse:
    where_sql, params = _build_leads_where(
        min_score=min_score,
        min_age=min_age,
        min_payroll=min_payroll,
        ppp_distress_only=ppp_distress_only,
        scored_only=scored_only,
        status=status,
        match_method=match_method,
        acquisition_tier=acquisition_tier,
        search=search,
        stale_days=stale_days,
    )
    order_col = {
        "readiness_score": "readiness_score",
        "estimated_annual_payroll": "COALESCE(estimated_annual_payroll, 0.0)",
        "company_age_years": "COALESCE(company_age_years, 0.0)",
        "p_mentions_retiring": "COALESCE(p_mentions_retiring, -1.0)",
        "resolved_headcount": "COALESCE(resolved_headcount, 0)",
    }[sort_by]
    direction = "ASC" if sort_dir.lower() == "asc" else "DESC"

    with db_session() as conn:
        init_schema(conn)
        total = conn.execute(
            f"SELECT COUNT(*) FROM canonical_entities WHERE {where_sql}",
            params,
        ).fetchone()[0]
        rows = conn.execute(
            f"""
            SELECT * FROM canonical_entities
            WHERE {where_sql}
            ORDER BY (drex_scored_at IS NOT NULL) DESC, {order_col} {direction},
                     COALESCE(estimated_annual_payroll, 0.0) DESC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()
        cols = [d[0] for d in conn.description]
        items = [_row_to_lead_summary(dict(zip(cols, r))) for r in rows]

    return LeadsListResponse(total=int(total), limit=limit, offset=offset, items=items)


@router.get("/leads/{canonical_entity_id}", response_model=LeadDetailResponse)
def get_lead_detail(canonical_entity_id: str) -> LeadDetailResponse:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM canonical_entities WHERE canonical_entity_id = ?",
            [canonical_entity_id],
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Lead not found")
        cols = [d[0] for d in conn.description]
        data = dict(zip(cols, row))

        snip_rows = conn.execute(
            """
            SELECT snippet_id, source_type, source_url, author, published_at, star_rating, text,
                   p_owner_still_works, p_named_successor, p_mentions_retiring, p_operational_strain,
                   signal_strength, is_top_citation, CAST(drex_scored_at AS VARCHAR)
            FROM evidence_snippets
            WHERE canonical_entity_id = ?
            ORDER BY is_top_citation DESC, COALESCE(signal_strength, 0.0) DESC, crawled_at DESC
            """,
            [canonical_entity_id],
        ).fetchall()
        snippets = [
            EvidenceSnippetOut(
                snippet_id=s[0],
                source_type=s[1],
                source_url=s[2],
                author=s[3],
                published_at=s[4],
                star_rating=s[5],
                text=s[6],
                p_owner_still_works=s[7],
                p_named_successor=s[8],
                p_mentions_retiring=s[9],
                p_operational_strain=s[10],
                signal_strength=s[11],
                is_top_citation=bool(s[12]),
                drex_scored_at=s[13],
            )
            for s in snip_rows
        ]

        draft_row = conn.execute(
            """
            SELECT draft_id, canonical_entity_id, email_subject, email_body,
                   lob_letter_json, facts_used_json, CAST(updated_at AS VARCHAR)
            FROM outreach_drafts
            WHERE canonical_entity_id = ?
            """,
            [canonical_entity_id],
        ).fetchone()
        draft_out = (
            OutreachDraftOut(
                draft_id=draft_row[0],
                canonical_entity_id=draft_row[1],
                email_subject=draft_row[2],
                email_body=draft_row[3],
                lob_letter_json=draft_row[4],
                facts_used_json=draft_row[5],
                updated_at=draft_row[6],
            )
            if draft_row
            else None
        )

        push_rows = conn.execute(
            """
            SELECT push_id, idempotency_key, canonical_entity_id, destination,
                   http_status, response_body, CAST(pushed_at AS VARCHAR)
            FROM crm_push_log
            WHERE canonical_entity_id = ?
            ORDER BY pushed_at DESC
            """,
            [canonical_entity_id],
        ).fetchall()
        pushes = [
            CrmPushOut(
                push_id=p[0],
                idempotency_key=p[1],
                canonical_entity_id=p[2],
                destination=p[3],
                http_status=p[4],
                response_body=p[5],
                pushed_at=p[6],
            )
            for p in push_rows
        ]

        audit_rows = conn.execute(
            """
            SELECT audit_id, request_id, call_purpose, model, http_status,
                   input_tokens, output_tokens, evaluation_time_ms, latency_ms,
                   CAST(created_at AS VARCHAR)
            FROM drex_audit_log
            WHERE canonical_entity_id = ?
            ORDER BY created_at DESC
            LIMIT 25
            """,
            [canonical_entity_id],
        ).fetchall()
        audits = [
            DrexAuditOut(
                audit_id=a[0],
                request_id=a[1],
                call_purpose=a[2],
                model=a[3],
                http_status=int(a[4]),
                input_tokens=int(a[5] or 0),
                output_tokens=int(a[6] or 0),
                evaluation_time_ms=float(a[7] or 0.0),
                latency_ms=float(a[8] or 0.0),
                created_at=a[9],
            )
            for a in audit_rows
        ]

    tier_probs: dict[str, float] = {}
    if data.get("acquisition_tier_probs_json"):
        try:
            tier_probs = json.loads(data["acquisition_tier_probs_json"])
        except Exception:
            tier_probs = {}

    return LeadDetailResponse(
        lead=_row_to_lead_summary(data),
        ppp_address=data.get("ppp_address"),
        tx_address=data.get("tx_address"),
        tx_taxpayer_number=data.get("tx_taxpayer_number"),
        tx_sos_file_number=data.get("tx_sos_file_number"),
        er_candidate_score=data.get("er_candidate_score"),
        er_arbiter_request_id=data.get("er_arbiter_request_id"),
        dol_ein=data.get("dol_ein"),
        dol_sponsor_name=data.get("dol_sponsor_name"),
        dol_plan_name=data.get("dol_plan_name"),
        dol_match_method=data.get("dol_match_method"),
        dol_match_confidence=data.get("dol_match_confidence"),
        dol_latest_year=data.get("dol_latest_year"),
        dol_headcount=data.get("dol_headcount"),
        dol_prior_year_headcount=data.get("dol_prior_year_headcount"),
        acquisition_tier_probs=tier_probs,
        snippets=snippets,
        outreach_draft=draft_out,
        crm_pushes=pushes,
        drex_audit_entries=audits,
    )


@router.patch("/leads/{canonical_entity_id}/status", response_model=LeadSummary)
def patch_lead_status(canonical_entity_id: str, body: StatusPatchRequest) -> LeadSummary:
    with db_session() as conn:
        exists = conn.execute(
            "SELECT 1 FROM canonical_entities WHERE canonical_entity_id = ?",
            [canonical_entity_id],
        ).fetchone()
        if exists is None:
            raise HTTPException(status_code=404, detail="Lead not found")

        if body.analyst_notes is not None:
            conn.execute(
                """
                UPDATE canonical_entities
                SET workflow_status = ?, analyst_notes = ?, updated_at = CURRENT_TIMESTAMP
                WHERE canonical_entity_id = ?
                """,
                [body.workflow_status, body.analyst_notes, canonical_entity_id],
            )
        else:
            conn.execute(
                """
                UPDATE canonical_entities
                SET workflow_status = ?, updated_at = CURRENT_TIMESTAMP
                WHERE canonical_entity_id = ?
                """,
                [body.workflow_status, canonical_entity_id],
            )
        row = conn.execute(
            "SELECT * FROM canonical_entities WHERE canonical_entity_id = ?",
            [canonical_entity_id],
        ).fetchone()
        cols = [d[0] for d in conn.description]
    return _row_to_lead_summary(dict(zip(cols, row)))


@router.post("/leads/{canonical_entity_id}/draft-outreach", response_model=OutreachDraftOut)
def draft_lead_outreach(canonical_entity_id: str) -> OutreachDraftOut:
    with db_session() as conn:
        try:
            draft = generate_and_save_outreach(conn, canonical_entity_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Lead not found")
    return OutreachDraftOut(**draft)


@router.post("/leads/{canonical_entity_id}/push", response_model=CrmPushOut)
async def push_lead(canonical_entity_id: str, body: PushRequest | None = None) -> CrmPushOut:
    with db_session() as conn:
        try:
            result = await push_lead_to_crm(
                conn,
                canonical_entity_id,
                idempotency_key=body.idempotency_key if body else None,
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="Lead not found")
    return CrmPushOut(**result)


@router.post("/leads/{canonical_entity_id}/rescore")
async def rescore_lead(canonical_entity_id: str, body: RescoreRequest | None = None) -> dict[str, Any]:
    req = body or RescoreRequest()
    with db_session() as conn:
        exists = conn.execute(
            "SELECT 1 FROM canonical_entities WHERE canonical_entity_id = ?",
            [canonical_entity_id],
        ).fetchone()
        if exists is None:
            raise HTTPException(status_code=404, detail="Lead not found")

        crawl_stats = {"crawled": 0, "new_snippets": 0}
        if req.recrawl:
            crawl_stats = await crawl_entities_batch(conn, [canonical_entity_id])
        score_stats = await score_entities_with_drex(
            conn,
            [canonical_entity_id],
            only_new_snippets=req.only_new_snippets,
        )
    return {
        "canonical_entity_id": canonical_entity_id,
        "crawl_stats": crawl_stats,
        "score_stats": score_stats,
    }


@router.post("/pipeline/sweep")
async def trigger_pipeline_sweep(body: SweepRequest | None = None) -> dict[str, Any]:
    req = body or SweepRequest()
    return await run_full_pipeline(
        state=req.state,
        naics=req.naics,
        min_loan=req.min_loan,
        min_age_years=req.min_age_years,
        crawl_limit=req.crawl_limit,
        skip_download=req.skip_download,
        skip_ingest=req.skip_download,
        only_stale=req.only_stale,
    )
