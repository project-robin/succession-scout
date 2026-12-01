"""Financial underwriting and unforgiven PPP distress math (Failure 3 fix)."""

from __future__ import annotations

# Industry payroll-to-revenue benchmark share ranges by NAICS.
# For NAICS 238220 (Plumbing, Heating, and Air-Conditioning Contractors),
# field-service labor typically represents 25%-35% of gross revenue.
NAICS_PAYROLL_SHARE_RANGES: dict[str, tuple[float, float]] = {
    "238220": (0.25, 0.35),
    "default": (0.25, 0.35),
}


def compute_financial_metrics(
    *,
    primary_loan_amount: float,
    total_approved: float,
    total_forgiven: float | None,
    naics_code: str = "238220",
) -> dict[str, float | bool]:
    """Compute payroll, implied revenue range, and unforgiven PPP distress metrics.

    - PPP loans were sized at 2.5x average monthly payroll:
      estimated_annual_payroll = (primary_loan_amount / 2.5) * 12
    - Multi-draw loans use the single largest draw (`primary_loan_amount`) for payroll
      to avoid double-counting First + Second Draw loans, while summing total approved
      and total forgiven across draws for unforgiven balance distress.
    """
    primary = max(0.0, float(primary_loan_amount or 0.0))
    approved = max(0.0, float(total_approved or 0.0))
    forgiven = max(0.0, float(total_forgiven or 0.0))

    low_share, high_share = NAICS_PAYROLL_SHARE_RANGES.get(
        str(naics_code).strip(),
        NAICS_PAYROLL_SHARE_RANGES["default"],
    )

    estimated_annual_payroll = round((primary / 2.5) * 12.0, 2)
    implied_revenue_low = round(estimated_annual_payroll / high_share, 2) if high_share > 0 else 0.0
    implied_revenue_high = round(estimated_annual_payroll / low_share, 2) if low_share > 0 else 0.0

    unforgiven_balance = round(max(0.0, approved - forgiven), 2)
    unforgiven_ratio = round(unforgiven_balance / approved, 4) if approved > 0 else 0.0
    ppp_distress_flag = bool(unforgiven_balance > 0.0 and unforgiven_ratio >= 0.10)

    return {
        "estimated_annual_payroll": estimated_annual_payroll,
        "implied_revenue_low": implied_revenue_low,
        "implied_revenue_high": implied_revenue_high,
        "unforgiven_balance": unforgiven_balance,
        "unforgiven_ratio": unforgiven_ratio,
        "ppp_distress_flag": ppp_distress_flag,
    }
