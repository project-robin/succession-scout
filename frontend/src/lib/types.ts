export type WorkflowStatus =
  | "new"
  | "reviewed"
  | "approved"
  | "pushed_to_crm"
  | "disqualified";

export interface ErBreakdown {
  exact_name_state: number;
  fuzzy_zip_address: number;
  drex_arbiter: number;
}

export interface MetricsResponse {
  ppp_raw_count: number;
  ppp_dedup_count: number;
  tx_aged_count: number;
  resolved_30yr_count: number;
  er_breakdown: ErBreakdown;
  dol_sf_only_matched: number;
  dol_combined_matched: number;
  dol_headcount_coverage_pct: number;
  baseline_headcount_coverage_pct: number;
  ppp_distress_count: number;
  ppp_total_unforgiven_balance: number;
  crawled_count: number;
  drex_scored_count: number;
  drex_total_calls: number;
  drex_avg_latency_ms: number;
  drex_total_input_tokens: number;
  workflow_counts: Record<string, number>;
}

export interface LeadSummary {
  canonical_entity_id: string;
  state: string;
  naics_code: string;
  display_name: string;
  ppp_borrower_name: string | null;
  tx_taxpayer_name: string | null;
  city: string | null;
  zip5: string | null;
  tx_charter_date: string | null;
  company_age_years: number | null;
  ppp_loan_count: number;
  ppp_primary_loan_amount: number | null;
  ppp_total_approved: number | null;
  ppp_total_forgiven: number | null;
  estimated_annual_payroll: number | null;
  implied_revenue_low: number | null;
  implied_revenue_high: number | null;
  unforgiven_balance: number | null;
  unforgiven_ratio: number | null;
  ppp_distress_flag: boolean;
  resolved_headcount: number | null;
  headcount_source: string | null;
  headcount_delta: number | null;
  match_method: string | null;
  match_confidence: number | null;
  website_url: string | null;
  bbb_url: string | null;
  google_maps_url: string | null;
  review_count: number;
  snippet_count: number;
  last_crawled_at: string | null;
  p_owner_still_works: number | null;
  p_named_successor: number | null;
  p_mentions_retiring: number | null;
  p_operational_strain: number | null;
  acquisition_tier: string | null;
  acquisition_tier_confidence: number | null;
  drex_scored_at: string | null;
  score_succession: number;
  score_tenure: number;
  score_scale: number;
  score_distress: number;
  readiness_score: number;
  workflow_status: WorkflowStatus;
  analyst_notes: string;
}

export interface LeadsListResponse {
  total: number;
  limit: number;
  offset: number;
  items: LeadSummary[];
}

export interface EvidenceSnippetOut {
  snippet_id: string;
  source_type: string;
  source_url: string;
  author: string | null;
  published_at: string | null;
  star_rating: number | null;
  text: string;
  p_owner_still_works: number | null;
  p_named_successor: number | null;
  p_mentions_retiring: number | null;
  p_operational_strain: number | null;
  signal_strength: number | null;
  is_top_citation: boolean;
  drex_scored_at: string | null;
}

export interface OutreachDraftOut {
  draft_id: string;
  canonical_entity_id: string;
  email_subject: string;
  email_body: string;
  lob_letter_json: string;
  facts_used_json: string;
  updated_at: string | null;
}

export interface CrmPushOut {
  push_id: string;
  idempotency_key: string;
  canonical_entity_id: string;
  destination: string;
  http_status: number | null;
  response_body: string | null;
  pushed_at: string | null;
  deduplicated: boolean;
}

export interface DrexAuditOut {
  audit_id: string;
  request_id: string | null;
  call_purpose: string;
  model: string;
  http_status: number;
  input_tokens: number;
  output_tokens: number;
  evaluation_time_ms: number;
  latency_ms: number;
  created_at: string | null;
}

export interface LeadDetailResponse {
  lead: LeadSummary;
  ppp_address: string | null;
  tx_address: string | null;
  tx_taxpayer_number: string | null;
  tx_sos_file_number: string | null;
  er_candidate_score: number | null;
  er_arbiter_request_id: string | null;
  dol_ein: string | null;
  dol_sponsor_name: string | null;
  dol_plan_name: string | null;
  dol_match_method: string | null;
  dol_match_confidence: number | null;
  dol_latest_year: number | null;
  dol_headcount: number | null;
  dol_prior_year_headcount: number | null;
  acquisition_tier_probs: Record<string, number>;
  snippets: EvidenceSnippetOut[];
  outreach_draft: OutreachDraftOut | null;
  crm_pushes: CrmPushOut[];
  drex_audit_entries: DrexAuditOut[];
}

export interface LeadFilters {
  scored_only: boolean;
  ppp_distress_only: boolean;
  status: string;
  acquisition_tier: string;
  match_method: string;
  min_age: string;
  min_payroll: string;
  search: string;
  sort_by: string;
  sort_dir: "asc" | "desc";
}
