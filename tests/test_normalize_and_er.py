"""Unit tests for name/address normalization and multi-stage Entity Resolution."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from backend.pipeline.entity_resolution import (
    deduplicate_ppp,
    enrich_dataframe_normalization,
    prepare_clean_dol_sponsors,
    resolve_entities_to_dol,
    resolve_ppp_to_registry,
)
from backend.pipeline.normalize import (
    normalize_address,
    normalize_core_name,
    normalize_dba_name,
    normalize_legal_name,
    normalize_zip5,
)


def test_legal_name_and_dba_normalization() -> None:
    assert normalize_legal_name("Smith Plumbing & Heating, Inc.") == "SMITH PLUMBING AND HEATING"
    assert normalize_legal_name("Lone Star Mechanical LLC") == "LONE STAR MECHANICAL"
    assert normalize_legal_name("Bob's HVAC Corp. of Texas") == "BOBS HVAC"
    assert normalize_legal_name("ACME AIR CONDITIONING, L.L.C. DBA ACME COOLING") == "ACME AIR CONDITIONING"
    assert normalize_dba_name("ACME AIR CONDITIONING, L.L.C. DBA ACME COOLING") == "ACME COOLING"
    assert normalize_core_name("SMITH PLUMBING AND HEATING") == "SMITH"


def test_address_and_zip_normalization() -> None:
    norm_addr, num = normalize_address("1420 North Lamar Boulevard, Suite 200")
    assert norm_addr == "1420 N LAMAR BLVD STE 200"
    assert num == "1420"

    po_addr, po_num = normalize_address("P.O. Box 4812")
    assert po_addr == "PO BOX 4812"
    assert po_num == "POBOX:4812"

    assert normalize_zip5("78701-1234") == "78701"
    assert normalize_zip5("787") is None


@pytest.mark.asyncio
async def test_multi_stage_er_and_dol_resolution() -> None:
    ppp_raw = pl.DataFrame(
        [
            # Multi-draw exact match
            {
                "loan_number": "L1",
                "borrower_name": "ALAMO CITY PLUMBING INC",
                "borrower_address": "100 Main Street",
                "borrower_city": "San Antonio",
                "borrower_state": "TX",
                "borrower_zip": "78205-1111",
                "naics_code": "238220",
                "jobs_reported": 22.0,
                "current_approval_amount": 300000.0,
                "forgiveness_amount": 300000.0,
            },
            {
                "loan_number": "L2",
                "borrower_name": "ALAMO CITY PLUMBING, INC.",
                "borrower_address": "100 Main St",
                "borrower_city": "San Antonio",
                "borrower_state": "TX",
                "borrower_zip": "78205",
                "naics_code": "238220",
                "jobs_reported": 24.0,
                "current_approval_amount": 250000.0,
                "forgiveness_amount": 100000.0,
            },
            # Fuzzy ZIP + street-number match (DBA / slight variation)
            {
                "loan_number": "L3",
                "borrower_name": "BRAZOS VALLEY AIR CONDITIONING & HEATING LLC",
                "borrower_address": "412 West Ave B",
                "borrower_city": "Bryan",
                "borrower_state": "TX",
                "borrower_zip": "77801",
                "naics_code": "238220",
                "jobs_reported": 18.0,
                "current_approval_amount": 200000.0,
                "forgiveness_amount": 0.0,
            },
        ]
    )
    ppp_norm = enrich_dataframe_normalization(
        ppp_raw,
        name_col="borrower_name",
        addr_col="borrower_address",
        city_col="borrower_city",
        zip_col="borrower_zip",
    )
    ppp_dedup = deduplicate_ppp(ppp_norm)
    assert ppp_dedup.height == 2

    tx_raw = pl.DataFrame(
        [
            {
                "taxpayer_number": "T1",
                "taxpayer_name": "ALAMO CITY PLUMBING, INC.",
                "taxpayer_address": "100 MAIN ST",
                "taxpayer_city": "SAN ANTONIO",
                "taxpayer_state": "TX",
                "taxpayer_zip": "78205",
                "sos_file_number": "001",
                "effective_start_date": date(1988, 5, 1),
                "company_age_years": 38.5,
                "right_to_transact_business_code": "A",
            },
            {
                "taxpayer_number": "T2",
                "taxpayer_name": "BRAZOS VALLEY A/C & HTG CO.",
                "taxpayer_address": "412 W AVE B",
                "taxpayer_city": "BRYAN",
                "taxpayer_state": "TX",
                "taxpayer_zip": "77801",
                "sos_file_number": "002",
                "effective_start_date": date(1992, 1, 10),
                "company_age_years": 34.9,
                "right_to_transact_business_code": "A",
            },
        ]
    )
    tx_norm = enrich_dataframe_normalization(
        tx_raw,
        name_col="taxpayer_name",
        addr_col="taxpayer_address",
        city_col="taxpayer_city",
        zip_col="taxpayer_zip",
    )

    entities, counts = await resolve_ppp_to_registry(ppp_dedup, tx_norm)
    assert len(entities) == 2
    assert counts["exact_name_state"] == 1
    assert counts["fuzzy_zip_address"] == 1

    # Verify multi-draw financial math: primary=300k, total_approved=550k, total_forgiven=400k
    alamo = next(e for e in entities if "ALAMO" in e["display_name"])
    assert alamo["ppp_loan_count"] == 2
    assert alamo["ppp_primary_loan_amount"] == 300000.0
    assert alamo["unforgiven_balance"] == 150000.0
    assert alamo["ppp_distress_flag"] is True

    # Verify DOL 5500 + 5500-SF combination & exclusion of terminated/0-participant welfare plans
    dol_raw = pl.DataFrame(
        [
            {
                "ack_id": "A1",
                "ein": "111111111",
                "plan_number": "001",
                "plan_year": 2025,
                "source_form": "dol_5500_full",
                "sponsor_name": "ALAMO CITY PLUMBING INC",
                "sponsor_dba_name": None,
                "plan_name": "401K PLAN",
                "loc_address": "100 MAIN ST",
                "loc_city": "SAN ANTONIO",
                "loc_state": "TX",
                "loc_zip": "78205",
                "active_participants": 135,
                "total_participants": 142,
                "is_final_filing": False,
                "is_welfare_only": False,
            },
            {
                "ack_id": "A2",
                "ein": "111111111",
                "plan_number": "001",
                "plan_year": 2024,
                "source_form": "dol_5500_full",
                "sponsor_name": "ALAMO CITY PLUMBING INC",
                "sponsor_dba_name": None,
                "plan_name": "401K PLAN",
                "loc_address": "100 MAIN ST",
                "loc_city": "SAN ANTONIO",
                "loc_state": "TX",
                "loc_zip": "78205",
                "active_participants": 120,
                "total_participants": 125,
                "is_final_filing": False,
                "is_welfare_only": False,
            },
            # Should be excluded (0-participant welfare plan)
            {
                "ack_id": "A3",
                "ein": "222222222",
                "plan_number": "501",
                "plan_year": 2025,
                "source_form": "dol_5500_sf",
                "sponsor_name": "BRAZOS VALLEY AIR CONDITIONING LLC",
                "sponsor_dba_name": None,
                "plan_name": "WELFARE PLAN",
                "loc_address": "412 W AVE B",
                "loc_city": "BRYAN",
                "loc_state": "TX",
                "loc_zip": "77801",
                "active_participants": 0,
                "total_participants": 0,
                "is_final_filing": False,
                "is_welfare_only": True,
            },
        ]
    )
    dol_norm = enrich_dataframe_normalization(
        dol_raw,
        name_col="sponsor_name",
        addr_col="loc_address",
        city_col="loc_city",
        zip_col="loc_zip",
        dba_col="sponsor_dba_name",
    )
    dol_clean = prepare_clean_dol_sponsors(dol_norm)
    assert dol_clean.height == 1  # Brazos 0-participant welfare plan excluded

    entities_out, dol_counts = resolve_entities_to_dol(entities, dol_clean)
    assert dol_counts["dol_combined_matched"] == 1
    assert dol_counts["dol_sf_only_matched"] == 0
    alamo_after = next(e for e in entities_out if "ALAMO" in e["display_name"])
    assert alamo_after["headcount_source"] == "dol_5500_full"
    assert alamo_after["resolved_headcount"] == 135
    assert alamo_after["headcount_delta"] == 15
