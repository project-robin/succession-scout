"""Async Nace.AI Drex System One client with retries, validation logging, and audit trail."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any

import duckdb
import httpx
from pydantic import BaseModel, Field

from backend.config import Settings, get_settings

logger = logging.getLogger(__name__)


class DrexError(Exception):
    """Base error for Nace.AI Drex failures."""


class DrexAuthError(DrexError):
    """Raised when NACE_API_KEY is missing or rejected."""


class DrexValidationError(DrexError):
    """Raised on HTTP 422 payload validation errors (never retried)."""


class DrexNoulAnswer(BaseModel):
    type: str = "noul"
    noul: float
    confidence: float | None = None


class DrexChoiceAnswer(BaseModel):
    type: str = "choice"
    choice: str
    confidence: float | None = None
    probabilities: dict[str, float] = Field(default_factory=dict)


class DrexUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0


class DrexResponse(BaseModel):
    model: str
    answers: dict[str, DrexNoulAnswer | DrexChoiceAnswer]
    usage: DrexUsage = Field(default_factory=DrexUsage)
    evaluation_time_ms: float = 0.0
    request_id: str = ""

    def get_noul(self, key: str, default: float = 0.0) -> float:
        ans = self.answers.get(key)
        if isinstance(ans, DrexNoulAnswer):
            return float(ans.noul)
        return default

    def get_choice(self, key: str) -> DrexChoiceAnswer | None:
        ans = self.answers.get(key)
        if isinstance(ans, DrexChoiceAnswer):
            return ans
        return None


def er_arbiter_questions() -> dict[str, Any]:
    """Borderline Entity Resolution arbiter question for Stage D."""
    return {
        "same_entity": {
            "type": "noul",
            "instructions": (
                "Do these two registry records refer to the exact same operating business entity "
                "(accounting for DBAs, abbreviations, trade names, and minor address/suite differences)?"
            ),
            "criteria": {
                "true": "Same underlying business entity at the same or matching location",
                "false": "Different businesses that only happen to share a word, city, or zip code",
            },
        }
    }


def succession_questions() -> dict[str, Any]:
    """Four core calibrated noul signals for owner-operator succession risk & strain."""
    return {
        "owner_still_works": {
            "type": "noul",
            "instructions": (
                "Does the evidence indicate that the original founder or current owner still "
                "personally performs field work or runs day-to-day operations?"
            ),
            "criteria": {
                "true": "Evidence shows the founder or owner personally visits jobs, answers calls, or runs daily operations",
                "false": "No evidence of founder hands-on work, or business appears absentee/corporate-managed",
            },
        },
        "named_successor": {
            "type": "noul",
            "instructions": (
                "Does the evidence indicate that a named successor, next-generation family member, "
                "or new owner has already taken over or is clearly positioned to take over the business?"
            ),
            "criteria": {
                "true": "Mentions a son/daughter, named next-generation leader, GM, or new owner running the company",
                "false": "No named successor or ownership transition mentioned",
            },
        },
        "mentions_retiring": {
            "type": "noul",
            "instructions": (
                "Does the evidence mention the owner retiring, planning to retire, slowing down, "
                "or looking to exit/sell the business?"
            ),
            "criteria": {
                "true": "Mentions retirement, stepping back, closing down, selling, or long-time owner winding down",
                "false": "No mention of retirement, exit, or winding down",
            },
        },
        "operational_strain": {
            "type": "noul",
            "instructions": (
                "Do recent reviews or signals indicate missed calls, slow scheduling, burnout, "
                "or declining operational capacity?"
            ),
            "criteria": {
                "true": "Evidence describes unreturned calls, delayed scheduling, backlog, staffing strain, or owner overwhelmed",
                "false": "No operational strain, scheduling failure, or capacity decline indicated",
            },
        },
    }


def acquisition_tier_questions() -> dict[str, Any]:
    """Finance-model categorical classification of overall off-market acquisition posture."""
    return {
        "acquisition_tier": {
            "type": "choice",
            "instructions": (
                "Classify the overall off-market acquisition posture from the combined financial, "
                "registry, and review state."
            ),
            "criteria": {
                "prime_succession": (
                    "Established 30+ year profitable operator with owner-operator or retirement signals "
                    "and no clear named successor"
                ),
                "distressed_turnaround": (
                    "Material financial distress (such as unforgiven PPP balance) or acute operational "
                    "strain creating a turnaround acquisition opening"
                ),
                "already_transitioned": (
                    "Evidence indicates the company already transitioned to a next-generation family "
                    "successor, management buyout, or outside corporate/PE acquirer"
                ),
                "insufficient_signal": (
                    "Public registry and web/review evidence is too sparse or neutral to support a "
                    "specific succession or distress thesis"
                ),
            },
        }
    }


def parse_drex_response(payload: dict[str, Any]) -> DrexResponse:
    """Validate and parse raw JSON response from POST /v1/systemone."""
    raw_answers = payload.get("answers") or {}
    parsed_answers: dict[str, DrexNoulAnswer | DrexChoiceAnswer] = {}
    for qid, ans in raw_answers.items():
        if not isinstance(ans, dict):
            continue
        qtype = ans.get("type")
        if qtype == "choice" or "choice" in ans:
            parsed_answers[qid] = DrexChoiceAnswer.model_validate(ans)
        else:
            parsed_answers[qid] = DrexNoulAnswer.model_validate(ans)

    usage = DrexUsage.model_validate(payload.get("usage") or {})
    return DrexResponse(
        model=str(payload.get("model") or ""),
        answers=parsed_answers,
        usage=usage,
        evaluation_time_ms=float(payload.get("evaluation_time_ms") or 0.0),
        request_id=str(payload.get("request_id") or ""),
    )


class DrexClient:
    """Async client for Nace.AI Drex System One API with DuckDB audit logging."""

    def __init__(
        self,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        if not self.settings.nace_api_key:
            raise DrexAuthError("NACE_API_KEY is missing. Set it in .env or environment variables.")
        self._transport = transport

    def _log_audit(
        self,
        db_conn: duckdb.DuckDBPyConnection | None,
        *,
        request_id: str,
        canonical_entity_id: str | None,
        snippet_id: str | None,
        call_purpose: str,
        model: str,
        http_status: int,
        input_tokens: int,
        output_tokens: int,
        evaluation_time_ms: float,
        latency_ms: float,
        error_message: str | None = None,
    ) -> None:
        if db_conn is None:
            return
        db_conn.execute(
            """
            INSERT INTO drex_audit_log (
                audit_id, request_id, canonical_entity_id, snippet_id,
                call_purpose, model, http_status, input_tokens, output_tokens,
                evaluation_time_ms, latency_ms, error_message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                f"aud_{uuid.uuid4().hex[:16]}",
                request_id,
                canonical_entity_id,
                snippet_id,
                call_purpose,
                model,
                http_status,
                input_tokens,
                output_tokens,
                evaluation_time_ms,
                latency_ms,
                error_message,
            ],
        )

    async def verify_models(self) -> list[str]:
        """Call GET /v1/models to validate credentials and return available model IDs."""
        async with httpx.AsyncClient(
            timeout=self.settings.drex_timeout_seconds,
            transport=self._transport,
        ) as client:
            resp = await client.get(
                self.settings.drex_models_url,
                headers={"Authorization": f"Bearer {self.settings.nace_api_key}"},
            )
            if resp.status_code in (401, 403):
                raise DrexAuthError(f"Nace.AI auth failed ({resp.status_code}): {resp.text}")
            resp.raise_for_status()
            data = resp.json()
            return [m["name"] for m in data.get("models", []) if "name" in m]

    async def evaluate(
        self,
        *,
        state: Any,
        questions: dict[str, Any],
        model: str | None = None,
        call_purpose: str = "general",
        canonical_entity_id: str | None = None,
        snippet_id: str | None = None,
        db_conn: duckdb.DuckDBPyConnection | None = None,
        max_retries: int = 4,
    ) -> DrexResponse:
        """Execute a System One decision call with retries on 429/5xx and audit logging."""
        chosen_model = model or self.settings.drex_model_primary
        body = {
            "model": chosen_model,
            "state": state,
            "questions": questions,
        }
        headers = {
            "Authorization": f"Bearer {self.settings.nace_api_key}",
            "Content-Type": "application/json",
        }

        last_exc: Exception | None = None
        async with httpx.AsyncClient(
            timeout=self.settings.drex_timeout_seconds,
            transport=self._transport,
        ) as client:
            for attempt in range(max_retries):
                t0 = time.perf_counter()
                try:
                    resp = await client.post(
                        self.settings.drex_systemone_url,
                        headers=headers,
                        json=body,
                    )
                    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

                    if resp.status_code == 200:
                        parsed = parse_drex_response(resp.json())
                        self._log_audit(
                            db_conn,
                            request_id=parsed.request_id,
                            canonical_entity_id=canonical_entity_id,
                            snippet_id=snippet_id,
                            call_purpose=call_purpose,
                            model=parsed.model or chosen_model,
                            http_status=200,
                            input_tokens=parsed.usage.input_tokens,
                            output_tokens=parsed.usage.output_tokens,
                            evaluation_time_ms=parsed.evaluation_time_ms,
                            latency_ms=latency_ms,
                        )
                        return parsed

                    if resp.status_code in (401, 403):
                        err_msg = f"Auth error ({resp.status_code}): {resp.text[:400]}"
                        self._log_audit(
                            db_conn,
                            request_id="",
                            canonical_entity_id=canonical_entity_id,
                            snippet_id=snippet_id,
                            call_purpose=call_purpose,
                            model=chosen_model,
                            http_status=resp.status_code,
                            input_tokens=0,
                            output_tokens=0,
                            evaluation_time_ms=0.0,
                            latency_ms=latency_ms,
                            error_message=err_msg,
                        )
                        raise DrexAuthError(err_msg)

                    if resp.status_code == 422:
                        err_msg = (
                            f"422 Validation Error on model={chosen_model}, purpose={call_purpose}: "
                            f"{resp.text[:600]}"
                        )
                        logger.error(
                            "Drex 422 error: %s | state_preview=%s",
                            err_msg,
                            json.dumps(state, default=str)[:200],
                        )
                        self._log_audit(
                            db_conn,
                            request_id="",
                            canonical_entity_id=canonical_entity_id,
                            snippet_id=snippet_id,
                            call_purpose=call_purpose,
                            model=chosen_model,
                            http_status=422,
                            input_tokens=0,
                            output_tokens=0,
                            evaluation_time_ms=0.0,
                            latency_ms=latency_ms,
                            error_message=err_msg,
                        )
                        raise DrexValidationError(err_msg)

                    if resp.status_code == 429 or resp.status_code >= 500:
                        err_msg = f"Transient HTTP {resp.status_code}: {resp.text[:300]}"
                        logger.warning(
                            "Drex transient failure (attempt %d/%d): %s",
                            attempt + 1,
                            max_retries,
                            err_msg,
                        )
                        last_exc = DrexError(err_msg)
                        if attempt < max_retries - 1:
                            await asyncio.sleep(min(8.0, 0.6 * (2**attempt)))
                            continue
                        self._log_audit(
                            db_conn,
                            request_id="",
                            canonical_entity_id=canonical_entity_id,
                            snippet_id=snippet_id,
                            call_purpose=call_purpose,
                            model=chosen_model,
                            http_status=resp.status_code,
                            input_tokens=0,
                            output_tokens=0,
                            evaluation_time_ms=0.0,
                            latency_ms=latency_ms,
                            error_message=err_msg,
                        )
                        raise last_exc

                    err_msg = f"Unexpected HTTP {resp.status_code}: {resp.text[:300]}"
                    self._log_audit(
                        db_conn,
                        request_id="",
                        canonical_entity_id=canonical_entity_id,
                        snippet_id=snippet_id,
                        call_purpose=call_purpose,
                        model=chosen_model,
                        http_status=resp.status_code,
                        input_tokens=0,
                        output_tokens=0,
                        evaluation_time_ms=0.0,
                        latency_ms=latency_ms,
                        error_message=err_msg,
                    )
                    raise DrexError(err_msg)

                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    last_exc = exc
                    logger.warning(
                        "Drex transport/timeout error (attempt %d/%d): %s",
                        attempt + 1,
                        max_retries,
                        exc,
                    )
                    if attempt < max_retries - 1:
                        await asyncio.sleep(min(8.0, 0.6 * (2**attempt)))
                        continue
                    self._log_audit(
                        db_conn,
                        request_id="",
                        canonical_entity_id=canonical_entity_id,
                        snippet_id=snippet_id,
                        call_purpose=call_purpose,
                        model=chosen_model,
                        http_status=0,
                        input_tokens=0,
                        output_tokens=0,
                        evaluation_time_ms=0.0,
                        latency_ms=latency_ms,
                        error_message=str(exc),
                    )
                    raise DrexError(f"Drex transport failed after {max_retries} attempts: {exc}") from exc

        raise DrexError(f"Drex call failed: {last_exc}")
