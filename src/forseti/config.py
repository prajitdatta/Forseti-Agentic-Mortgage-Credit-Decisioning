"""Policy, pricing and model configuration for Forseti.

Every hard limit the bank cares about lives here, in one auditable place, so the
deterministic rules engine and the LLM agents read from a single source of truth.
"""
from __future__ import annotations

from datetime import date

# --- Pricing ---
SBAB_RATE_3M = 3.15            # %, 3-month (rorlig) list rate, sbab.se as of 2026-05-27

# --- Policy thresholds ---
DEBT_RATIO_THRESHOLD = 5.0     # skuldkvot: loan/income strictly below 5 passes the affordability rule
LTV_CAP = 0.90                 # bolanetak: max 90% loan-to-value since 1 April 2026
STRESS_RATE = 0.07             # KALP affordability stress-test interest rate
MIN_AGE = 18                   # minimum age to hold a mortgage

# --- LLM ---
LLM_MODEL = "claude-sonnet-4-6"
LLM_MAX_TOKENS = 600

# --- Misc ---
REFERENCE_DATE = date(2026, 6, 11)


def amortisation_rate(ltv: float, debt_ratio: float) -> float:
    """Finansinspektionen amorteringskrav as a share of the loan per year."""
    rate = 0.0
    if ltv > 0.70:
        rate += 0.02
    elif ltv > 0.50:
        rate += 0.01
    if debt_ratio > 4.5:       # extra 1% when debt exceeds 4.5x gross income
        rate += 0.01
    return rate


def offered_rate(ltv: float | None) -> float:
    """Return the offered SBAB 3-month rate for a given loan-to-value ratio.

    SBAB prices the 3-month rate on belaningsgrad (LTV): the list rate is the
    starting point and a deduction grows as LTV falls, with the lowest rate
    below 50% LTV. SBAB does not publish that deduction grid, so this returns
    the published list rate and is the single hook where a live SBAB calculator
    lookup (the same one the companion UiPath bot performs) plugs in. For the
    sample book every applicant sits in the 70-90% band, so all resolve to the
    list rate.
    """
    return SBAB_RATE_3M
