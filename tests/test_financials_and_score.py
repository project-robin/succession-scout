"""Unit tests for PPP financial math and DuckDB SQL composite scoring."""

from __future__ import annotations

import duckdb

from backend.db import init_schema, recompute_composite_scores
from backend.pipeline.financials import compute_financial_metrics


def test_financial_math_and_distress_threshold() -> None:
    # $250k loan -> $100k/mo -> $1.2M annual payroll -> $3.43M to $4.80M revenue
    clean = compute_financial_metrics(
        primary_loan_amount=250_000.0,
        total_approved=250_000.0,
        total_forgiven=250_000.0,
        naics_code="238220",
    )
    assert clean["estimated_annual_payroll"] == 1_200_000.0
    assert clean["implied_revenue_low"] == 3_428_571.43
    assert clean["implied_revenue_high"] == 4_800_000.0
    assert clean["unforgiven_balance"] == 0.0
    assert clean["ppp_distress_flag"] is False

    # 12% unforgiven triggers distress flag
    distressed = compute_financial_metrics(
        primary_loan_amount=250_000.0,
        total_approved=250_000.0,
        total_forgiven=220_000.0,
        naics_code="238220",
    )
    assert distressed["unforgiven_balance"] == 30_000.0
    assert distressed["unforgiven_ratio"] == 0.12
    assert distressed["ppp_distress_flag"] is True

    # 5% unforgiven stays below 10% threshold
    minor = compute_financial_metrics(
        primary_loan_amount=200_000.0,
        total_approved=200_000.0,
        total_forgiven=190_000.0,
        naics_code="238220",
    )
    assert minor["unforgiven_ratio"] == 0.05
    assert minor["ppp_distress_flag"] is False


def test_duckdb_composite_score_formula() -> None:
    conn = duckdb.connect(":memory:")
    init_schema(conn)
    conn.execute(
        """
        INSERT INTO canonical_entities (
            canonical_entity_id, state, naics_code, display_name,
            estimated_annual_payroll, ppp_distress_flag, company_age_years,
            resolved_headcount, headcount_source,
            p_owner_still_works, p_named_successor, p_mentions_retiring, p_operational_strain,
            drex_scored_at
        ) VALUES (
            'ent_test1', 'TX', '238220', 'TEST PLUMBING CO',
            1500000.0, TRUE, 50.0,
            45, 'dol_5500_sf',
            0.90, 0.10, 0.80, 0.50,
            CURRENT_TIMESTAMP
        )
        """
    )
    recompute_composite_scores(conn)
    row = conn.execute(
        "SELECT score_succession, score_tenure, score_scale, score_distress, readiness_score "
        "FROM canonical_entities WHERE canonical_entity_id = 'ent_test1'"
    ).fetchone()
    assert row is not None
    s_succ, s_ten, s_scale, s_dist, total = row
    # Succession: 45 * (0.45*0.8 + 0.35*0.9 + 0.20*0.9) = 45 * 0.855 = 38.48
    assert abs(s_succ - 38.48) < 0.05
    # Tenure: 10 + 10*(20/40) = 15.0
    assert s_ten == 15.0
    # Scale: 15 (payroll in sweet spot) + 5 (DOL verified) = 20.0
    assert s_scale == 20.0
    # Distress: 8.0 (ppp_distress_flag) + 7.0*0.50 = 11.5
    assert s_dist == 11.5
    assert abs(total - round(s_succ + s_ten + s_scale + s_dist, 1)) < 0.01
    conn.close()
