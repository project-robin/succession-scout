export interface LeadListItem {
  canonical_entity_id: string;
  display_name: string;
  workflow_status: string;
  readiness_score: number;
  last_crawled_at: string | null;
}

export interface LeadListResponse {
  total: number;
  items: LeadListItem[];
}

export interface CrmPushResponse {
  push_id: string;
  idempotency_key: string;
  canonical_entity_id: string;
  destination: string;
  http_status: number | null;
  deduplicated: boolean;
}

const API_BASE = (process.env.SUCCESSIONSCOUT_API_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");

export async function apiRequest<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const url = `${API_BASE}${path}`;
  const resp = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init.headers || {}),
    },
  });
  if (!resp.ok) {
    const body = await resp.text();
    throw new Error(`SuccessionScout API ${resp.status} on ${path}: ${body}`);
  }
  return (await resp.json()) as T;
}
