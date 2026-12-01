"""FastAPI integration tests against a DuckDB test database (copied or seeded)."""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from backend.api.main import app
from backend.config import get_settings
from backend.db import db_session, init_schema, recompute_composite_scores


@pytest.fixture()
def isolated_api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    prod_db = Path("data/succession_scout.duckdb")
    test_db = tmp_path / "test_succession_scout.duckdb"
    if prod_db.exists():
        shutil.copy2(prod_db, test_db)
    with db_session(db_path=test_db) as conn:
        init_schema(conn)
        cnt = conn.execute("SELECT COUNT(*) FROM canonical_entities").fetchone()[0]
        if cnt == 0:
            conn.execute(
                """
                INSERT INTO canonical_entities (
                    canonical_entity_id, state, naics_code, display_name,
                    ppp_borrower_name, ppp_city, ppp_zip5, ppp_primary_loan_amount,
                    ppp_total_approved, ppp_total_forgiven, estimated_annual_payroll,
                    implied_revenue_low, implied_revenue_high, unforgiven_balance,
                    unforgiven_ratio, ppp_distress_flag, tx_taxpayer_name, tx_city, tx_zip5,
                    tx_charter_date, company_age_years, match_method, match_confidence,
                    resolved_headcount, headcount_source,
                    p_owner_still_works, p_named_successor, p_mentions_retiring, p_operational_strain,
                    acquisition_tier, acquisition_tier_confidence, drex_scored_at
                ) VALUES (
                    'ent_fixture001', 'TX', '238220', 'FIXTURE PLUMBING CO',
                    'FIXTURE PLUMBING CO', 'AUSTIN', '78701', 250000.0,
                    250000.0, 200000.0, 1200000.0,
                    3428571.43, 4800000.0, 50000.0,
                    0.20, TRUE, 'FIXTURE PLUMBING INC', 'AUSTIN', '78701',
                    DATE '1986-03-15', 40.7, 'exact_name_state', 1.0,
                    38, 'dol_5500_sf',
                    0.92, 0.08, 0.81, 0.35,
                    'prime_succession', 0.94, CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                INSERT INTO evidence_snippets (
                    snippet_id, canonical_entity_id, source_type, source_url,
                    author, published_at, text, content_hash,
                    p_mentions_retiring, signal_strength, is_top_citation, drex_scored_at
                ) VALUES (
                    'snp_fixture001', 'ent_fixture001', 'bbb_review',
                    'https://www.bbb.org/example', 'Jane D', '2026-06-01',
                    'Owner came out himself after 40 years in Austin and mentioned retiring soon.',
                    'hash_fixture_001', 0.81, 0.81, TRUE, CURRENT_TIMESTAMP
                )
                """
            )
            recompute_composite_scores(conn)

    monkeypatch.setenv("DUCKDB_PATH", str(test_db))
    monkeypatch.setenv("CRM_WEBHOOK_URL", "")
    monkeypatch.setenv("HUBSPOT_ACCESS_TOKEN", "")
    get_settings.cache_clear()
    try:
        with TestClient(app) as client:
            yield client
    finally:
        get_settings.cache_clear()


def test_health_and_metrics_endpoints(isolated_api_client: TestClient) -> None:
    health = isolated_api_client.get("/api/health")
    assert health.status_code == 200
    hjson = health.json()
    assert hjson["status"] == "ok"
    assert hjson["duckdb_connected"] is True
    assert hjson["canonical_entities_count"] >= 1

    metrics = isolated_api_client.get("/api/metrics")
    assert metrics.status_code == 200
    mjson = metrics.json()
    assert mjson["resolved_30yr_count"] >= 1
    assert mjson["baseline_headcount_coverage_pct"] == 31.4


def test_leads_workflow_outreach_push_and_export(isolated_api_client: TestClient) -> None:
    leads_resp = isolated_api_client.get("/api/leads?limit=5")
    assert leads_resp.status_code == 200
    leads_data = leads_resp.json()
    assert leads_data["total"] >= 1
    lead_id = leads_data["items"][0]["canonical_entity_id"]

    detail_resp = isolated_api_client.get(f"/api/leads/{lead_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["lead"]["canonical_entity_id"] == lead_id

    status_resp = isolated_api_client.patch(
        f"/api/leads/{lead_id}/status",
        json={"workflow_status": "approved", "analyst_notes": "Verified target for outreach"},
    )
    assert status_resp.status_code == 200
    assert status_resp.json()["workflow_status"] == "approved"

    draft_resp = isolated_api_client.post(f"/api/leads/{lead_id}/draft-outreach")
    assert draft_resp.status_code == 200
    djson = draft_resp.json()
    assert "Confidential succession inquiry" in djson["email_subject"]
    assert "address_line1" in djson["lob_letter_json"]

    push1 = isolated_api_client.post(f"/api/leads/{lead_id}/push")
    assert push1.status_code == 200
    assert push1.json()["deduplicated"] is False
    assert push1.json()["destination"] == "dry_run"

    # Second push with same default idempotency key must deduplicate
    push2 = isolated_api_client.post(f"/api/leads/{lead_id}/push")
    assert push2.status_code == 200
    assert push2.json()["deduplicated"] is True

    csv_resp = isolated_api_client.get("/api/leads/export.csv")
    assert csv_resp.status_code == 200
    assert "canonical_entity_id,display_name" in csv_resp.text
