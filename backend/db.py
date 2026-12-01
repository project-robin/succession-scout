"""DuckDB connection management, schema initialization, and SQL scoring engine."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import threading
from typing import Iterator

import duckdb

from backend.config import get_settings

_DB_LOCK = threading.RLock()


def get_connection(
    db_path: Path | str | None = None,
    read_only: bool = False,
) -> duckdb.DuckDBPyConnection:
    """Open a DuckDB connection, creating parent directories if needed."""
    path = Path(db_path) if db_path is not None else get_settings().duckdb_path
    if not read_only:
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(path), read_only=read_only)
    conn.execute("PRAGMA memory_limit='1500MB'; PRAGMA threads=2;")
    return conn


@contextmanager
def db_session(
    db_path: Path | str | None = None,
    read_only: bool = False,
) -> Iterator[duckdb.DuckDBPyConnection]:
    """Thread-safe context manager around a DuckDB connection."""
    with _DB_LOCK:
        conn = get_connection(db_path=db_path, read_only=read_only)
        try:
            yield conn
        finally:
            conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS raw_ppp_loans (
    loan_number VARCHAR,
    borrower_name VARCHAR,
    borrower_address VARCHAR,
    borrower_city VARCHAR,
    borrower_state VARCHAR,
    borrower_zip VARCHAR,
    naics_code VARCHAR,
    business_type VARCHAR,
    jobs_reported DOUBLE,
    current_approval_amount DOUBLE,
    forgiveness_amount DOUBLE,
    forgiveness_date VARCHAR,
    date_approved VARCHAR,
    loan_status VARCHAR,
    norm_name VARCHAR,
    norm_dba VARCHAR,
    norm_core_name VARCHAR,
    norm_address VARCHAR,
    street_number VARCHAR,
    zip5 VARCHAR,
    norm_city VARCHAR
);

CREATE TABLE IF NOT EXISTS raw_tx_comptroller (
    taxpayer_number VARCHAR,
    taxpayer_name VARCHAR,
    taxpayer_address VARCHAR,
    taxpayer_city VARCHAR,
    taxpayer_state VARCHAR,
    taxpayer_zip VARCHAR,
    organizational_type VARCHAR,
    sos_file_number VARCHAR,
    sos_charter_date VARCHAR,
    responsibility_beginning_date VARCHAR,
    effective_start_date DATE,
    company_age_years DOUBLE,
    sos_status_code VARCHAR,
    right_to_transact_business_code VARCHAR,
    norm_name VARCHAR,
    norm_dba VARCHAR,
    norm_core_name VARCHAR,
    norm_address VARCHAR,
    street_number VARCHAR,
    zip5 VARCHAR,
    norm_city VARCHAR
);

CREATE TABLE IF NOT EXISTS raw_dol_5500 (
    ack_id VARCHAR,
    ein VARCHAR,
    plan_number VARCHAR,
    plan_year INTEGER,
    source_form VARCHAR,
    sponsor_name VARCHAR,
    sponsor_dba_name VARCHAR,
    plan_name VARCHAR,
    mail_address VARCHAR,
    mail_city VARCHAR,
    mail_state VARCHAR,
    mail_zip VARCHAR,
    loc_address VARCHAR,
    loc_city VARCHAR,
    loc_state VARCHAR,
    loc_zip VARCHAR,
    active_participants INTEGER,
    total_participants INTEGER,
    type_pension_code VARCHAR,
    type_welfare_code VARCHAR,
    is_final_filing BOOLEAN,
    is_welfare_only BOOLEAN,
    norm_name VARCHAR,
    norm_dba VARCHAR,
    norm_core_name VARCHAR,
    norm_address VARCHAR,
    street_number VARCHAR,
    zip5 VARCHAR,
    norm_city VARCHAR
);

CREATE TABLE IF NOT EXISTS canonical_entities (
    canonical_entity_id VARCHAR PRIMARY KEY,
    state VARCHAR NOT NULL,
    naics_code VARCHAR NOT NULL,
    display_name VARCHAR NOT NULL,

    -- SBA PPP aggregated fields
    ppp_loan_number VARCHAR,
    ppp_borrower_name VARCHAR,
    ppp_address VARCHAR,
    ppp_city VARCHAR,
    ppp_zip5 VARCHAR,
    ppp_loan_count INTEGER DEFAULT 1,
    ppp_primary_loan_amount DOUBLE,
    ppp_total_approved DOUBLE,
    ppp_total_forgiven DOUBLE,
    ppp_jobs_reported INTEGER,

    -- Failure 3: Financial underwriting & unforgiven PPP distress
    estimated_annual_payroll DOUBLE,
    implied_revenue_low DOUBLE,
    implied_revenue_high DOUBLE,
    unforgiven_balance DOUBLE,
    unforgiven_ratio DOUBLE,
    ppp_distress_flag BOOLEAN DEFAULT FALSE,

    -- Texas Comptroller / State Registry fields
    tx_taxpayer_number VARCHAR,
    tx_taxpayer_name VARCHAR,
    tx_address VARCHAR,
    tx_city VARCHAR,
    tx_zip5 VARCHAR,
    tx_sos_file_number VARCHAR,
    tx_charter_date DATE,
    company_age_years DOUBLE,

    -- Failure 2: Entity Resolution Audit (PPP <-> Registry)
    match_method VARCHAR,
    match_confidence DOUBLE,
    er_candidate_score DOUBLE,
    er_arbiter_request_id VARCHAR,

    -- Failure 1: DOL Form 5500 + 5500-SF Headcount Resolution
    dol_ein VARCHAR,
    dol_sponsor_name VARCHAR,
    dol_plan_name VARCHAR,
    dol_match_method VARCHAR,
    dol_match_confidence DOUBLE,
    dol_latest_year INTEGER,
    dol_headcount INTEGER,
    dol_prior_year_headcount INTEGER,
    headcount_delta INTEGER,
    resolved_headcount INTEGER,
    headcount_source VARCHAR,

    -- Web & Review Discovery
    website_url VARCHAR,
    bbb_url VARCHAR,
    google_maps_url VARCHAR,
    review_count INTEGER DEFAULT 0,
    snippet_count INTEGER DEFAULT 0,
    last_crawled_at TIMESTAMP,

    -- Nace.AI Drex Calibrated Probabilities
    p_owner_still_works DOUBLE,
    p_named_successor DOUBLE,
    p_mentions_retiring DOUBLE,
    p_operational_strain DOUBLE,
    acquisition_tier VARCHAR,
    acquisition_tier_confidence DOUBLE,
    acquisition_tier_probs_json VARCHAR,
    drex_scored_at TIMESTAMP,

    -- Composite Acquisition Readiness Score (0-100, DuckDB SQL computed)
    score_succession DOUBLE DEFAULT 0.0,
    score_tenure DOUBLE DEFAULT 0.0,
    score_scale DOUBLE DEFAULT 0.0,
    score_distress DOUBLE DEFAULT 0.0,
    readiness_score DOUBLE DEFAULT 0.0,

    -- Failure 4: Human-in-the-loop GTM workflow state
    workflow_status VARCHAR DEFAULT 'new',
    analyst_notes VARCHAR DEFAULT '',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS evidence_snippets (
    snippet_id VARCHAR PRIMARY KEY,
    canonical_entity_id VARCHAR NOT NULL,
    source_type VARCHAR NOT NULL,
    source_url VARCHAR NOT NULL,
    author VARCHAR,
    published_at VARCHAR,
    star_rating DOUBLE,
    text VARCHAR NOT NULL,
    content_hash VARCHAR NOT NULL,
    p_owner_still_works DOUBLE,
    p_named_successor DOUBLE,
    p_mentions_retiring DOUBLE,
    p_operational_strain DOUBLE,
    signal_strength DOUBLE,
    is_top_citation BOOLEAN DEFAULT FALSE,
    drex_scored_at TIMESTAMP,
    crawled_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS drex_audit_log (
    audit_id VARCHAR PRIMARY KEY,
    request_id VARCHAR,
    canonical_entity_id VARCHAR,
    snippet_id VARCHAR,
    call_purpose VARCHAR NOT NULL,
    model VARCHAR NOT NULL,
    http_status INTEGER NOT NULL,
    input_tokens INTEGER DEFAULT 0,
    output_tokens INTEGER DEFAULT 0,
    evaluation_time_ms DOUBLE DEFAULT 0.0,
    latency_ms DOUBLE DEFAULT 0.0,
    error_message VARCHAR,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS outreach_drafts (
    draft_id VARCHAR PRIMARY KEY,
    canonical_entity_id VARCHAR NOT NULL,
    email_subject VARCHAR NOT NULL,
    email_body VARCHAR NOT NULL,
    lob_letter_json VARCHAR NOT NULL,
    facts_used_json VARCHAR NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS crm_push_log (
    push_id VARCHAR PRIMARY KEY,
    idempotency_key VARCHAR UNIQUE NOT NULL,
    canonical_entity_id VARCHAR NOT NULL,
    destination VARCHAR NOT NULL,
    payload_json VARCHAR NOT NULL,
    http_status INTEGER,
    response_body VARCHAR,
    pushed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id VARCHAR PRIMARY KEY,
    state VARCHAR NOT NULL,
    naics_code VARCHAR NOT NULL,
    min_loan DOUBLE NOT NULL,
    min_age_years INTEGER NOT NULL,
    ppp_raw_count INTEGER DEFAULT 0,
    ppp_dedup_count INTEGER DEFAULT 0,
    tx_aged_count INTEGER DEFAULT 0,
    resolved_30yr_count INTEGER DEFAULT 0,
    er_exact_count INTEGER DEFAULT 0,
    er_fuzzy_count INTEGER DEFAULT 0,
    er_drex_arbiter_count INTEGER DEFAULT 0,
    dol_sf_only_matched INTEGER DEFAULT 0,
    dol_combined_matched INTEGER DEFAULT 0,
    ppp_distress_count INTEGER DEFAULT 0,
    crawled_count INTEGER DEFAULT 0,
    drex_scored_count INTEGER DEFAULT 0,
    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP
);
"""


COMPOSITE_SCORE_SQL = """
UPDATE canonical_entities
SET
    score_succession = CASE
        WHEN drex_scored_at IS NULL THEN 0.0
        ELSE ROUND(
            45.0 * (
                0.45 * COALESCE(p_mentions_retiring, 0.0)
                + 0.35 * COALESCE(p_owner_still_works, 0.0)
                + 0.20 * (1.0 - COALESCE(p_named_successor, 0.5))
            ),
            2
        )
    END,
    score_tenure = CASE
        WHEN company_age_years IS NULL OR company_age_years < 30 THEN 0.0
        ELSE ROUND(LEAST(20.0, 10.0 + 10.0 * ((company_age_years - 30.0) / 40.0)), 2)
    END,
    score_scale = ROUND(
        (
            CASE
                WHEN estimated_annual_payroll IS NULL OR estimated_annual_payroll <= 0 THEN 0.0
                WHEN estimated_annual_payroll < 750000.0 THEN 15.0 * (estimated_annual_payroll / 750000.0)
                WHEN estimated_annual_payroll <= 8000000.0 THEN 15.0
                ELSE GREATEST(6.0, 15.0 - 9.0 * ((estimated_annual_payroll - 8000000.0) / 12000000.0))
            END
        ) + (
            CASE
                WHEN headcount_source IN ('dol_5500_full', 'dol_5500_sf') THEN 5.0
                WHEN resolved_headcount IS NOT NULL AND resolved_headcount > 0 THEN 1.0
                ELSE 0.0
            END
        ),
        2
    ),
    score_distress = ROUND(
        LEAST(
            15.0,
            (CASE WHEN COALESCE(ppp_distress_flag, FALSE) THEN 8.0 ELSE 0.0 END)
            + 7.0 * COALESCE(p_operational_strain, 0.0)
        ),
        2
    ),
    updated_at = CURRENT_TIMESTAMP;

UPDATE canonical_entities
SET readiness_score = ROUND(
    COALESCE(score_succession, 0.0)
    + COALESCE(score_tenure, 0.0)
    + COALESCE(score_scale, 0.0)
    + COALESCE(score_distress, 0.0),
    1
);
"""


def init_schema(conn: duckdb.DuckDBPyConnection) -> None:
    """Create all tables if they do not exist."""
    conn.execute(SCHEMA_SQL)


def recompute_composite_scores(conn: duckdb.DuckDBPyConnection) -> None:
    """Recompute the 4-pillar Readiness Score (0-100) transparently in DuckDB SQL."""
    conn.execute(COMPOSITE_SCORE_SQL)
