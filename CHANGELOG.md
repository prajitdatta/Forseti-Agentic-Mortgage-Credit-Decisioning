# Changelog

All notable changes to Forseti are documented here. This project adheres to semantic versioning.

## 0.1.1

- The SBAB 3-month rate is now priced per applicant on loan-to-value through `offered_rate(ltv)`, looked up inside the enrichment agent. This mirrors the companion UiPath automation, which reads the rate per customer from SBAB's calculator. The function returns the published list rate and is the single hook for a live lookup.
- The enrichment agent now records the rate source and the loan-to-value it priced on, so the rate decision is visible in the audit log.
- Loan-to-value is computed once in enrichment (with property-value inference when missing) and reused downstream.

## 0.1.0

- Initial reference implementation: an orchestrator with four specialist agents (intake and validation, enrichment, risk assessment, decision and documentation), a deterministic policy core, structured per-applicant credit decision summaries, and a full audit log. Runs with zero setup and an optional Claude-authored rationale.
