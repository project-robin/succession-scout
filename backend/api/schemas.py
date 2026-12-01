"""Pydantic v2 request and response schemas for the SuccessionScout FastAPI backend."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

WorkflowStatus = Literal["new", "reviewed", "approved", "pushed_to_crm", "disqualified"]


class HealthResponse(BaseModel):
    status: str
    duckdb_connected: bool
    duckdb_path: str
    canonical_entities_count: int
    drex_model_primary: str
    drex_model_finance: str
    nace_api_configured: bool


class ErBreakdown(BaseModel):
    exact_name_state: int = 0
    fuzzy_zip_address: int = 0
    drex_arbiter: int = 0


class MetricsResponse(BaseModel):
    ppp_raw_count: int
    ppp_dedup_count: int
    tx_aged_count: int
    resolved_30yr_count: int
    er_breakdown: ErBreakdown
    dol_sf_only_matched: int
    dol_combined_matched: int
    dol_headcount_coverage_pct: float
    baseline_headcount_coverage_pct: float = 31.4
    ppp_distress_count: int
    ppp_total_unforgiven_balance: float
    crawled_count: int
    drex_scored_count: int
    drex_total_calls: int
    drex_avg_latency_ms: float
    drex_total_input_tokens: int
    workflow_counts: dict[str, int] = Field(default_factory=dict)


class LeadSummary(BaseModel):
    canonical_entity_id: str
    state: str
    naics_code: str
    display_name: str
    ppp_borrower_name: str | None = None
    tx_taxpayer_name: str | None = None
    city: str | None = None
    zip5: str | None = None
    tx_charter_date: str | None = None
    company_age_years: float | None = None
    ppp_loan_count: int = 1
    ppp_primary_loan_amount: float | None = None
    ppp_total_approved: float | None = None
    ppp_total_forgiven: float | None = None
    estimated_annual_payroll: float | None = None
    implied_revenue_low: float | None = None
    implied_revenue_high: float | None = None
    unforgiven_balance: float | None = None
    unforgiven_ratio: float | None = None
    ppp_distress_flag: bool = False
    resolved_headcount: int | None = None
    headcount_source: str | None = None
    headcount_delta: int | None = None
    match_method: str | None = None
    match_confidence: float | None = None
    website_url: str | None = None
    bbb_url: str | None = None
    google_maps_url: str | None = None
    review_count: int = 0
    snippet_count: int = 0
    last_crawled_at: str | None = None
    p_owner_still_works: float | None = None
    p_named_successor: float | None = None
    p_mentions_retiring: float | None = None
    p_operational_strain: float | None = None
    acquisition_tier: str | None = None
    acquisition_tier_confidence: float | None = None
    drex_scored_at: str | None = None
    score_succession: float = 0.0
    score_tenure: float = 0.0
    score_scale: float = 0.0
    score_distress: float = 0.0
    readiness_score: float = 0.0
    workflow_status: str = "new"
    analyst_notes: str = ""


class LeadsListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[LeadSummary]


class EvidenceSnippetOut(BaseModel):
    snippet_id: str
    source_type: str
    source_url: str
    author: str | None = None
    published_at: str | None = None
    star_rating: float | None = None
    text: str
    p_owner_still_works: float | None = None
    p_named_successor: float | None = None
    p_mentions_retiring: float | None = None
    p_operational_strain: float | None = None
    signal_strength: float | None = None
    is_top_citation: bool = False
    drex_scored_at: str | None = None


class OutreachDraftOut(BaseModel):
    draft_id: str
    canonical_entity_id: str
    email_subject: str
    email_body: str
    lob_letter_json: str
    facts_used_json: str
    updated_at: str | None = None


class CrmPushOut(BaseModel):
    push_id: str
    idempotency_key: str
    canonical_entity_id: str
    destination: str
    http_status: int | None = None
    response_body: str | None = None
    pushed_at: str | None = None
    deduplicated: bool = False


class DrexAuditOut(BaseModel):
    audit_id: str
    request_id: str | None = None
    call_purpose: str
    model: str
    http_status: int
    input_tokens: int
    output_tokens: int
    evaluation_time_ms: float
    latency_ms: float
    created_at: str | None = None


class LeadDetailResponse(BaseModel):
    lead: LeadSummary
    ppp_address: str | None = None
    tx_address: str | None = None
    tx_taxpayer_number: str | None = None
    tx_sos_file_number: str | None = None
    er_candidate_score: float | None = None
    er_arbiter_request_id: str | None = None
    dol_ein: str | None = None
    dol_sponsor_name: str | None = None
    dol_plan_name: str | None = None
    dol_match_method: str | None = None
    dol_match_confidence: float | None = None
    dol_latest_year: int | None = None
    dol_headcount: int | None = None
    dol_prior_year_headcount: int | None = None
    acquisition_tier_probs: dict[str, float] = Field(default_factory=dict)
    snippets: list[EvidenceSnippetOut] = Field(default_factory=list)
    outreach_draft: OutreachDraftOut | None = None
    crm_pushes: list[CrmPushOut] = Field(default_factory=list)
    drex_audit_entries: list[DrexAuditOut] = Field(default_factory=list)


class StatusPatchRequest(BaseModel):
    workflow_status: WorkflowStatus
    analyst_notes: str | None = None


class PushRequest(BaseModel):
    idempotency_key: str | None = None


class RescoreRequest(BaseModel):
    only_new_snippets: bool = True
    recrawl: bool = True


class SweepRequest(BaseModel):
    state: str = "TX"
    naics: str = "238220"
    min_loan: float = 150_000.0
    min_age_years: int = 30
    crawl_limit: int = 10
    skip_download: bool = True
    only_stale: bool = True
