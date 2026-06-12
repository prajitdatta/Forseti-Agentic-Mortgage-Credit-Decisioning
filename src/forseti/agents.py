"""The four specialist agents. Each takes the case state, mutates it, and logs to the audit trail.

Design rule: deterministic logic owns every hard limit and the final recommendation.
The LLM is used only for language work (the credit decision rationale) and can never
flip a recommendation.
"""
from __future__ import annotations

import json

from . import config
from .core import (Application, CaseState, Finding, Severity,
                   age_on, llm_complete, loan_to_value, parse_pnr)


class IntakeValidationAgent:
    name = "intake_validation"

    def run(self, state: CaseState, ctx: dict) -> CaseState:
        app = state.application
        bd, norm, issues = parse_pnr(app.pnr_raw)
        state.birthdate, state.normalized_id = bd, norm
        for f in issues:
            state.add(f)

        if norm and ctx["id_counts"].get(norm, 0) > 1 and not any(f.code == "ID_INVALID" for f in issues):
            state.add(Finding("ID_DUPLICATE", Severity.BLOCK,
                              "Identity appears in more than one application"))

        if bd is not None:
            a = age_on(bd, config.REFERENCE_DATE)
            state.metrics["age"] = a
            if a < config.MIN_AGE:
                state.add(Finding("UNDERAGE", Severity.BLOCK,
                                  f"Applicant is {a}, below the minimum age of {config.MIN_AGE}"))

        pv, dp, loan = app.property_value, app.down_payment, app.loan_amount
        if pv is None and dp is not None and loan is not None:
            state.metrics["property_value_inferred"] = dp + loan
            state.add(Finding("PV_MISSING", Severity.WARNING,
                              f"propertyValue missing; inferred {dp + loan:,.0f} from down payment + loan"))
        if dp is None and pv is not None and loan is not None:
            state.metrics["down_payment_inferred"] = pv - loan
            state.add(Finding("DP_MISSING", Severity.WARNING,
                              f"downPayment missing; inferred {pv - loan:,.0f}"))

        if pv is not None and dp is not None and loan is not None and abs((dp + loan) - pv) > 1:
            state.add(Finding("INCONSISTENT", Severity.BLOCK,
                              f"downPayment + loan ({dp + loan:,.0f}) does not equal propertyValue "
                              f"({pv:,.0f}); requires source verification"))

        if loan is None or app.income is None:
            state.add(Finding("DATA_MISSING", Severity.BLOCK,
                              "Critical field missing (income or loan amount)"))

        state.log(self.name, "validated", f"{len(state.findings)} findings raised")
        return state


class EnrichmentAgent:
    """Tool-using agent. External connectors are stubbed here; in production these become
    real calls to UC (credit bureau), Skatteverket (income) and Lantmateriet/Booli (valuation).
    """
    name = "enrichment"

    def run(self, state: CaseState, ctx: dict) -> CaseState:
        app = state.application
        state.enrichment = {
            "credit_bureau": {"source": "MOCK_UC", "score": None, "payment_remarks": None},
            "tax_agency": {"source": "MOCK_SKV", "verified_income": app.income},
            "valuation": {"source": "MOCK_LANTMATERIET",
                          "verified_value": state.metrics.get("property_value_inferred", app.property_value)},
        }
        # belaningsgrad and the SBAB 3-month rate, priced per customer on LTV.
        # This mirrors the companion UiPath bot's live calculator lookup;
        # config.offered_rate is the single swap point for a live rate source.
        ltv = loan_to_value(app, state.metrics)
        if ltv is not None:
            state.metrics["ltv"] = round(ltv, 4)
        rate = config.offered_rate(ltv)
        state.metrics["sbab_3m_rate"] = rate
        state.enrichment["sbab_rate"] = {
            "source": "SBAB list rate, LTV-priced (stub for live calculator)",
            "ltv": state.metrics.get("ltv"),
            "rate": rate,
        }

        vi = state.enrichment["tax_agency"]["verified_income"]
        if vi is not None and app.income is not None and abs(vi - app.income) > 1:
            state.add(Finding("INCOME_MISMATCH", Severity.WARNING,
                              "Stated income differs from tax-agency record"))
        state.log(self.name, "enriched",
                  f"rate {rate} priced on LTV {state.metrics.get('ltv')}; external sources stubbed")
        return state


class RiskAssessmentAgent:
    name = "risk_assessment"

    def run(self, state: CaseState, ctx: dict) -> CaseState:
        app = state.application
        income, loan = app.income, app.loan_amount

        dr = (loan / income) if income and loan else None
        state.metrics["debt_ratio"] = round(dr, 2) if dr is not None else None

        # LTV and the offered rate are set in the enrichment agent; recompute LTV
        # defensively in case enrichment could not resolve a property value.
        ltv = state.metrics.get("ltv")
        if ltv is None:
            lv = loan_to_value(app, state.metrics)
            if lv is not None:
                ltv = round(lv, 4)
                state.metrics["ltv"] = ltv

        if ltv is not None and dr is not None:
            state.metrics["amortisation_rate"] = config.amortisation_rate(ltv, dr)

        if dr is not None and dr >= config.DEBT_RATIO_THRESHOLD:
            state.add(Finding("DEBT_RATIO", Severity.WARNING,
                              f"Debt ratio {dr:.2f} is at or above the {config.DEBT_RATIO_THRESHOLD:.0f}x limit"))
        if ltv is not None and ltv > config.LTV_CAP + 1e-9:
            state.add(Finding("LTV_CAP", Severity.BLOCK,
                              f"LTV {ltv * 100:.1f}% exceeds the {config.LTV_CAP * 100:.0f}% regulatory cap"))

        if income and loan:
            state.metrics["stress_interest_to_income"] = round((loan * config.STRESS_RATE) / income, 2)

        state.log(self.name, "assessed",
                  json.dumps({k: state.metrics.get(k) for k in ("debt_ratio", "ltv")}))
        return state


class DecisionAgent:
    name = "decision"

    def run(self, state: CaseState, ctx: dict) -> CaseState:
        dr = state.metrics.get("debt_ratio")

        if state.blocking:
            rec = "ESCALATE"
        elif dr is None:
            rec = "ESCALATE"
        elif dr < config.DEBT_RATIO_THRESHOLD:
            rec = "APPROVED"
        else:
            rec = "DECLINED"
        state.recommendation = rec

        state.metrics["rule_recommendation"] = (
            "Approved" if (dr is not None and dr < config.DEBT_RATIO_THRESHOLD) else "Not approved")

        system = (
            "You document mortgage credit decisions for a Nordic bank under Finansinspektionen "
            "rules (bolanetak 90%, skuldkvot/debt ratio, amorteringskrav). Write a concise, "
            "factual rationale of 3 to 4 sentences. You must NOT change the recommendation "
            "you are given; explain it using only the facts provided. If the recommendation is "
            "ESCALATE, state what a human officer must verify."
        )
        user = f"Recommendation (fixed): {rec}\nFacts:\n{self._facts(state)}\nWrite the rationale."
        rationale, source = llm_complete(system, user, lambda: self._fallback_rationale(state, rec))
        state.rationale = rationale
        state.log(self.name, "decided", f"{rec} via {source}")
        return state

    def _facts(self, state: CaseState) -> str:
        m = state.metrics
        lines = [
            f"- Identity: {state.normalized_id or state.application.pnr_raw}",
            f"- Age: {m.get('age', 'unknown')}",
            f"- Debt ratio (loan/income): {m.get('debt_ratio')}",
            f"- LTV: {m.get('ltv')}",
            f"- Offered SBAB 3-month rate: {m.get('sbab_3m_rate')}%",
        ]
        if state.findings:
            lines.append("- Findings:")
            lines += [f"    [{f.severity.value}] {f.message}" for f in state.findings]
        return "\n".join(lines)

    def _fallback_rationale(self, state: CaseState, rec: str) -> str:
        m = state.metrics
        ltv_pct = (m.get("ltv") or 0) * 100
        if rec == "APPROVED":
            return (f"Debt ratio {m.get('debt_ratio')} is below the {config.DEBT_RATIO_THRESHOLD:.0f}x limit and "
                    f"LTV {ltv_pct:.1f}% is within the {config.LTV_CAP * 100:.0f}% cap, with no blocking findings. "
                    f"Recommend approval at the SBAB 3-month rate of {m.get('sbab_3m_rate')}%.")
        if rec == "DECLINED":
            return (f"Debt ratio {m.get('debt_ratio')} is at or above the {config.DEBT_RATIO_THRESHOLD:.0f}x affordability "
                    f"limit, so the application does not pass the rule. Recommend decline; a larger down payment "
                    f"would lower the debt ratio and could change the outcome.")
        blocks = "; ".join(f.message for f in state.blocking) or "incomplete data"
        return (f"This application cannot be auto-decided because of blocking findings: {blocks}. "
                f"A human officer must verify these before any credit decision is taken. "
                f"Recorded metrics: debt ratio {m.get('debt_ratio')}, LTV {ltv_pct:.1f}%.")
