"""Domain models, the LLM wrapper, identity parsing and shared helpers."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date
from enum import Enum

from . import config


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    BLOCK = "block"          # any BLOCK finding forces escalation to a human


@dataclass
class Finding:
    code: str
    severity: Severity
    message: str


@dataclass
class Application:
    pnr_raw: str
    income: float | None
    property_value: float | None
    down_payment: float | None
    loan_amount: float | None
    raw: dict


@dataclass
class CaseState:
    """Mutable case the orchestrator threads through every agent."""
    application: Application
    birthdate: date | None = None
    normalized_id: str = ""
    findings: list[Finding] = field(default_factory=list)
    enrichment: dict = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)
    recommendation: str = ""
    rationale: str = ""
    audit: list[dict] = field(default_factory=list)

    def add(self, f: Finding) -> None:
        self.findings.append(f)

    def log(self, agent: str, action: str, detail: str = "") -> None:
        self.audit.append({"agent": agent, "action": action, "detail": detail})

    @property
    def blocking(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == Severity.BLOCK]


def safe_num(x) -> float | None:
    if isinstance(x, str):
        x = x.strip()
    if x in (None, ""):
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_pnr(raw: str):
    """Validate and normalise a Swedish personnummer. Returns (birthdate, normalized, findings)."""
    issues: list[Finding] = []
    digits = re.sub(r"[-+]", "", (raw or "").strip())
    if not digits.isdigit():
        issues.append(Finding("ID_INVALID", Severity.BLOCK, "Identity number is not numeric"))
        return None, raw, issues
    if len(digits) == 10:
        issues.append(Finding("ID_FORMAT", Severity.WARNING, "Non-standard 10-digit identity format"))
        yy, mm, dd = int(digits[0:2]), int(digits[2:4]), int(digits[4:6])
        year = 1900 + yy if 1900 + yy <= config.REFERENCE_DATE.year else 2000 + yy
        norm = f"{year:04d}{digits[2:6]}-{digits[6:]}"
    elif len(digits) == 12:
        year, mm, dd = int(digits[0:4]), int(digits[4:6]), int(digits[6:8])
        norm = f"{digits[0:8]}-{digits[8:]}"
    else:
        issues.append(Finding("ID_INVALID", Severity.BLOCK, "Identity number has an invalid length"))
        return None, raw, issues
    if digits[-4:] == "0000":
        issues.append(Finding("ID_DUMMY", Severity.BLOCK, "Suspicious dummy suffix 0000; manual identity check required"))
    try:
        bd = date(year, mm, dd)
    except ValueError:
        issues.append(Finding("ID_INVALID", Severity.BLOCK, "Identity number encodes an invalid date"))
        return None, norm, issues
    return bd, norm, issues


def age_on(bd: date, ref: date) -> int:
    return ref.year - bd.year - ((ref.month, ref.day) < (bd.month, bd.day))


def loan_to_value(app: "Application", metrics: dict) -> float | None:
    """Loan-to-value (belaningsgrad), using an inferred property value when missing."""
    pv = app.property_value or metrics.get("property_value_inferred")
    if pv and app.loan_amount:
        return app.loan_amount / pv
    return None


def llm_complete(system: str, user: str, fallback_fn):
    """Call Claude if an API key is present, otherwise return a deterministic fallback.

    Returns (text, source). This keeps the whole pipeline runnable with zero setup.
    """
    key = os.environ.get("ANTHROPIC_API_KEY")
    try:
        from anthropic import Anthropic
    except ImportError:
        Anthropic = None
    if not key or Anthropic is None:
        return fallback_fn(), "fallback"
    try:
        client = Anthropic(api_key=key)
        msg = client.messages.create(
            model=config.LLM_MODEL,
            max_tokens=config.LLM_MAX_TOKENS,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        return text.strip(), config.LLM_MODEL
    except Exception as e:  # network, auth, rate limit: never crash the pipeline
        return fallback_fn(), f"fallback ({type(e).__name__})"
