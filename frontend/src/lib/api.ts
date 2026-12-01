import type {
  CrmPushOut,
  LeadDetailResponse,
  LeadFilters,
  LeadsListResponse,
  LeadSummary,
  MetricsResponse,
  OutreachDraftOut,
  WorkflowStatus,
} from "./types";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(`API ${resp.status}: ${text}`);
  }
  return (await resp.json()) as T;
}

export function buildLeadsQuery(filters: LeadFilters, limit = 100, offset = 0): string {
  const params = new URLSearchParams();
  params.set("limit", String(limit));
  params.set("offset", String(offset));
  params.set("sort_by", filters.sort_by);
  params.set("sort_dir", filters.sort_dir);
  if (filters.scored_only) params.set("scored_only", "true");
  if (filters.ppp_distress_only) params.set("ppp_distress_only", "true");
  if (filters.status) params.set("status", filters.status);
  if (filters.acquisition_tier) params.set("acquisition_tier", filters.acquisition_tier);
  if (filters.match_method) params.set("match_method", filters.match_method);
  if (filters.min_age) params.set("min_age", filters.min_age);
  if (filters.min_payroll) params.set("min_payroll", filters.min_payroll);
  if (filters.search.trim()) params.set("search", filters.search.trim());
  return params.toString();
}

export async function fetchMetrics(): Promise<MetricsResponse> {
  return requestJson<MetricsResponse>("/api/metrics");
}

export async function fetchLeads(filters: LeadFilters): Promise<LeadsListResponse> {
  const qs = buildLeadsQuery(filters);
  return requestJson<LeadsListResponse>(`/api/leads?${qs}`);
}

export async function fetchLeadDetail(entityId: string): Promise<LeadDetailResponse> {
  return requestJson<LeadDetailResponse>(`/api/leads/${encodeURIComponent(entityId)}`);
}

export async function patchLeadStatus(
  entityId: string,
  workflow_status: WorkflowStatus,
  analyst_notes?: string,
): Promise<LeadSummary> {
  return requestJson<LeadSummary>(`/api/leads/${encodeURIComponent(entityId)}/status`, {
    method: "PATCH",
    body: JSON.stringify({ workflow_status, analyst_notes }),
  });
}

export async function draftOutreach(entityId: string): Promise<OutreachDraftOut> {
  return requestJson<OutreachDraftOut>(
    `/api/leads/${encodeURIComponent(entityId)}/draft-outreach`,
    { method: "POST" },
  );
}

export async function pushLeadToCrm(entityId: string): Promise<CrmPushOut> {
  return requestJson<CrmPushOut>(`/api/leads/${encodeURIComponent(entityId)}/push`, {
    method: "POST",
  });
}

export async function rescoreLead(entityId: string): Promise<void> {
  await requestJson(`/api/leads/${encodeURIComponent(entityId)}/rescore`, {
    method: "POST",
    body: JSON.stringify({ recrawl: true, only_new_snippets: false }),
  });
}
