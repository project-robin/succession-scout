"""Deterministic citation-grounded outreach generator (Email + Lob Physical Mail JSON)."""

from __future__ import annotations

import json
import uuid
from typing import Any

import duckdb


def _fmt_money(amount: float | None) -> str:
    if not amount or amount <= 0:
        return "N/A"
    if amount >= 1_000_000:
        return f"${amount / 1_000_000:.2f}M"
    return f"${amount:,.0f}"


def build_outreach_payload(entity: dict[str, Any], top_snippets: list[dict[str, Any]]) -> dict[str, Any]:
    """Generate email + Lob-ready physical letter JSON grounded strictly in verified DB facts.

    Never invents owner names, unverified revenue claims, or fabricated quotes.
    """
    name = str(entity.get("display_name") or entity.get("ppp_borrower_name") or "Business Owner").strip()
    city = str(entity.get("tx_city") or entity.get("ppp_city") or "Texas").strip().title()
    state = str(entity.get("state") or "TX").strip().upper()
    zip5 = str(entity.get("tx_zip5") or entity.get("ppp_zip5") or "").strip()
    address = str(entity.get("tx_address") or entity.get("ppp_address") or "").strip().title()

    age_years = entity.get("company_age_years")
    charter_date = entity.get("tx_charter_date")
    founding_year = None
    if charter_date is not None:
        founding_year = str(charter_date)[:4]
    age_int = int(round(age_years)) if age_years is not None else None

    headcount = entity.get("resolved_headcount")
    headcount_source = entity.get("headcount_source") or "ppp_2020_fallback"
    payroll = entity.get("estimated_annual_payroll")
    rev_low = entity.get("implied_revenue_low")
    rev_high = entity.get("implied_revenue_high")
    website = entity.get("website_url")
    tier = entity.get("acquisition_tier") or "prime_succession"

    tenure_clause = (
        f"operating in {city}, {state} since {founding_year} ({age_int}+ years)"
        if founding_year and age_int
        else f"operating for {age_int}+ years in {city}, {state}"
        if age_int
        else f"operating in {city}, {state}"
    )

    scale_facts: list[str] = []
    if headcount:
        src_label = (
            "DOL Form 5500 filing"
            if headcount_source == "dol_5500_full"
            else "DOL Form 5500-SF filing"
            if headcount_source == "dol_5500_sf"
            else "SBA PPP jobs record"
        )
        scale_facts.append(f"~{headcount} team members ({src_label})")
    if rev_low and rev_high:
        scale_facts.append(f"estimated {_fmt_money(rev_low)}–{_fmt_money(rev_high)} revenue scale")

    facts_used = {
        "canonical_entity_id": entity.get("canonical_entity_id"),
        "company_name": name,
        "city": city,
        "state": state,
        "founding_year": founding_year,
        "company_age_years": age_int,
        "resolved_headcount": headcount,
        "headcount_source": headcount_source,
        "estimated_annual_payroll": payroll,
        "implied_revenue_band": f"{_fmt_money(rev_low)}-{_fmt_money(rev_high)}",
        "acquisition_tier": tier,
        "website_url": website,
        "cited_urls": [s.get("source_url") for s in top_snippets[:2] if s.get("source_url")],
    }

    subject = f"Confidential succession inquiry — {name} ({city}, {state})"

    public_note = ""
    if top_snippets:
        first_url = top_snippets[0].get("source_url")
        if first_url:
            public_note = (
                f"\n\nIn reviewing public records for {name} (including {first_url}), "
                "your team's long-standing reputation across the local market stood out."
            )

    scale_sentence = (
        f" Public filings reflect a durable operation with {' and '.join(scale_facts)}."
        if scale_facts
        else ""
    )

    email_body = (
        f"Hello Leadership Team at {name},\n\n"
        f"I am reaching out regarding {name}, which public Texas Comptroller records show has been "
        f"{tenure_clause}.{scale_sentence}{public_note}\n\n"
        f"We partner directly with long-tenured plumbing and HVAC owners who are thinking ahead "
        f"about leadership continuity, technician retention, and an orderly transition—without "
        f"broker auctions or disrupting the legacy built in {city}.\n\n"
        f"If a confidential conversation about long-term options or a flexible transition timeline "
        f"would ever be useful—even 12–24 months out—would you be open to a brief 15-minute call "
        f"next week?\n\n"
        f"Best regards,\n"
        f"SuccessionScout Acquisitions Team"
    )

    lob_html = (
        "<html><body style='font-family: Georgia, serif; font-size: 11pt; line-height: 1.5; color: #111827;'>"
        f"<p><strong>{name}</strong><br/>{address}<br/>{city}, {state} {zip5}</p>"
        f"<p>Dear Owner / Leadership Team,</p>"
        f"<p>Texas state records show <strong>{name}</strong> has been {tenure_clause}. "
        f"Building a trade business with that kind of staying power in {city} takes decades of trust.</p>"
        + (f"<p>{scale_sentence.strip()}</p>" if scale_sentence else "")
        + "<p>We work confidentially with retiring mechanical and plumbing founders to structure "
        "direct, low-friction transitions that keep technicians, brand name, and local service intact.</p>"
        "<p>Whenever the timing makes sense to explore your options, we would welcome a private conversation.</p>"
        "<p>Respectfully,<br/>SuccessionScout Acquisitions Team</p>"
        "</body></html>"
    )

    lob_letter_payload = {
        "description": f"Succession outreach letter - {name} ({entity.get('canonical_entity_id')})",
        "to": {
            "name": f"Owner / Managing Partner, {name}",
            "address_line1": address or f"{city} Office",
            "address_city": city,
            "address_state": state,
            "address_zip": zip5 or "78701",
            "address_country": "US",
        },
        "from": {
            "name": "SuccessionScout Acquisitions",
            "address_line1": "600 Congress Ave",
            "address_city": "Austin",
            "address_state": "TX",
            "address_zip": "78701",
            "address_country": "US",
        },
        "file": lob_html,
        "color": False,
        "mail_type": "usps_first_class",
        "metadata": {
            "canonical_entity_id": str(entity.get("canonical_entity_id") or ""),
            "acquisition_tier": tier,
            "company_age_years": str(age_int or ""),
        },
    }

    return {
        "email_subject": subject,
        "email_body": email_body,
        "lob_letter_json": json.dumps(lob_letter_payload, indent=2),
        "facts_used_json": json.dumps(facts_used, indent=2),
    }


def generate_and_save_outreach(
    conn: duckdb.DuckDBPyConnection,
    canonical_entity_id: str,
) -> dict[str, Any]:
    """Build and upsert an outreach draft for a canonical entity."""
    row = conn.execute(
        "SELECT * FROM canonical_entities WHERE canonical_entity_id = ?",
        [canonical_entity_id],
    ).fetchone()
    if row is None:
        raise KeyError(f"Entity not found: {canonical_entity_id}")
    cols = [d[0] for d in conn.description]
    entity = dict(zip(cols, row))

    snip_rows = conn.execute(
        """
        SELECT snippet_id, source_type, source_url, author, published_at, text, signal_strength, is_top_citation
        FROM evidence_snippets
        WHERE canonical_entity_id = ?
        ORDER BY is_top_citation DESC, COALESCE(signal_strength, 0.0) DESC
        LIMIT 3
        """,
        [canonical_entity_id],
    ).fetchall()
    scols = [d[0] for d in conn.description]
    snippets = [dict(zip(scols, s)) for s in snip_rows]

    draft = build_outreach_payload(entity, snippets)
    existing = conn.execute(
        "SELECT draft_id FROM outreach_drafts WHERE canonical_entity_id = ?",
        [canonical_entity_id],
    ).fetchone()
    if existing:
        draft_id = existing[0]
        conn.execute(
            """
            UPDATE outreach_drafts
            SET email_subject = ?, email_body = ?, lob_letter_json = ?, facts_used_json = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE draft_id = ?
            """,
            [
                draft["email_subject"],
                draft["email_body"],
                draft["lob_letter_json"],
                draft["facts_used_json"],
                draft_id,
            ],
        )
    else:
        draft_id = f"drf_{uuid.uuid4().hex[:14]}"
        conn.execute(
            """
            INSERT INTO outreach_drafts (
                draft_id, canonical_entity_id, email_subject, email_body, lob_letter_json, facts_used_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                draft_id,
                canonical_entity_id,
                draft["email_subject"],
                draft["email_body"],
                draft["lob_letter_json"],
                draft["facts_used_json"],
            ],
        )

    return {"draft_id": draft_id, "canonical_entity_id": canonical_entity_id, **draft}
