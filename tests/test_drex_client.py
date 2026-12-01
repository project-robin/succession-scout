"""Unit tests for DrexClient parsing, retries on 429/5xx, 422 handling, and audit logging."""

from __future__ import annotations

import duckdb
import httpx
import pytest

from backend.config import Settings
from backend.db import init_schema
from backend.services.drex_client import (
    DrexClient,
    DrexValidationError,
    acquisition_tier_questions,
    succession_questions,
)


@pytest.mark.asyncio
async def test_drex_client_retries_429_and_logs_audit() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, json={"error": "rate_limited"})
        return httpx.Response(
            200,
            json={
                "model": "drex-max-v1.2",
                "answers": {
                    "owner_still_works": {"type": "noul", "noul": 0.91, "confidence": 0.91},
                    "named_successor": {"type": "noul", "noul": 0.08, "confidence": 0.92},
                    "mentions_retiring": {"type": "noul", "noul": 0.77, "confidence": 0.77},
                    "operational_strain": {"type": "noul", "noul": 0.31, "confidence": 0.69},
                },
                "usage": {"input_tokens": 210, "output_tokens": 64},
                "evaluation_time_ms": 182.4,
                "request_id": "req_unit_retry_01",
            },
        )

    conn = duckdb.connect(":memory:")
    init_schema(conn)
    cfg = Settings(nace_api_key="test_key", nace_base_url="https://console.nace.ai")
    client = DrexClient(settings=cfg, transport=httpx.MockTransport(handler))

    resp = await client.evaluate(
        state="Founder Bob still works in the field and plans to retire soon.",
        questions=succession_questions(),
        call_purpose="unit_test",
        canonical_entity_id="ent_123",
        db_conn=conn,
    )
    assert attempts == 2
    assert resp.request_id == "req_unit_retry_01"
    assert resp.get_noul("mentions_retiring") == pytest.approx(0.77)

    audit = conn.execute(
        "SELECT request_id, http_status, input_tokens, evaluation_time_ms FROM drex_audit_log"
    ).fetchone()
    assert audit == ("req_unit_retry_01", 200, 210, 182.4)
    conn.close()


@pytest.mark.asyncio
async def test_drex_client_422_raises_without_retry_and_logs() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(422, json={"detail": "Invalid criteria schema"})

    conn = duckdb.connect(":memory:")
    init_schema(conn)
    cfg = Settings(nace_api_key="test_key", nace_base_url="https://console.nace.ai")
    client = DrexClient(settings=cfg, transport=httpx.MockTransport(handler))

    with pytest.raises(DrexValidationError):
        await client.evaluate(
            state="test",
            questions=acquisition_tier_questions(),
            model="drex-max-finance",
            call_purpose="unit_422",
            db_conn=conn,
        )

    assert attempts == 1  # Never retry 422
    row = conn.execute("SELECT http_status, error_message FROM drex_audit_log").fetchone()
    assert row is not None and row[0] == 422 and "422 Validation Error" in row[1]
    conn.close()
