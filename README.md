# Forseti

**Agentic mortgage credit decisioning with a deterministic policy core and a fully auditable trail.**

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Status](https://img.shields.io/badge/status-reference%20implementation-orange)
![Dependencies](https://img.shields.io/badge/runtime%20deps-zero-brightgreen)

In Norse mythology, Forseti is the god of justice and reconciliation. He presides over disputes and delivers verdicts that none contest. This project carries the name because it does the same work for a retail mortgage book: it reconciles conflicting information from multiple sources and issues a credit decision that is fair, explainable, and defensible, escalating to a human officer whenever the judgement carries legal or ethical weight.

Forseti is a reference implementation of a multi-agent system that supports or replaces parts of the mortgage credit assessment process. It reads customer applications, validates and enriches them, assesses affordability and risk against Swedish regulatory rules, and produces a structured credit decision summary for every applicant, along with a machine-readable audit log.

---

## Table of contents

- [The problem](#the-problem)
- [What Forseti does](#what-forseti-does)
- [Design philosophy](#design-philosophy)
- [Architecture](#architecture)
- [The agents](#the-agents)
- [Decision logic](#decision-logic)
- [Installation](#installation)
- [Usage](#usage)
- [Configuration](#configuration)
- [Outputs](#outputs)
- [Results on the sample data](#results-on-the-sample-data)
- [Project structure](#project-structure)
- [Extending Forseti](#extending-forseti)
- [Responsible AI and compliance](#responsible-ai-and-compliance)
- [Roadmap](#roadmap)
- [Design decisions, and why](#design-decisions-and-why)
- [Author](#author)
- [License](#license)
- [Disclaimer](#disclaimer)

---

## The problem

When a customer applies for a mortgage, a human advisor manually gathers information from internal and external systems, validates it, assesses the financial situation, evaluates creditworthiness, validates the property valuation, checks regulatory constraints, identifies anomalies and possible fraud, and resolves inconsistencies between sources. Only then is the application approved, rejected, or escalated, and the reasoning is written into a structured credit decision summary.

That workflow lives almost entirely in one advisor's head. It is slow, hard to scale, and inconsistent between advisors. It is also a textbook candidate for an agentic system, because the work is a sequence of well-defined sub-tasks, most of which are tool calls and rule checks, with a smaller core of genuine judgement that must remain accountable.

The business case is straightforward: shorter turnaround, consistent application of policy, earlier detection of anomalies and fraud, and a complete audit trail, while keeping a human in control of every decision that matters.

## What Forseti does

For each application, Forseti:

- normalises and validates the applicant identity, deduplicates identities across the batch, and checks eligibility;
- fills gaps by inference where it is safe to do so, and flags everything it could not resolve;
- enriches the application from external systems (credit bureau, tax agency, property valuation), with the connectors stubbed in this reference build;
- computes the debt ratio, the loan-to-value ratio, the amortisation requirement, and a stress-tested affordability indicator;
- applies the bank's hard policy limits as deterministic rules;
- routes the case to one of three outcomes, approve, decline, or escalate to a human;
- writes a structured credit decision summary and a full audit log for every case.

## Design philosophy

Three principles govern the design, and they are the reason the system is suitable for a regulated environment rather than a demo.

**Deterministic core, language model at the edge.** Every hard limit, the debt-ratio rule, the loan-to-value cap, the age check, the amortisation thresholds, runs as plain, testable code in `config.py` and the rules engine. The language model is confined to language work: it writes the human-readable rationale that accompanies a decision. The model is never permitted to change a recommendation. This eliminates the single largest risk of putting a generative model near a credit decision.

**Human in the loop on everything that matters.** Any blocking finding forces an escalation. The system does not auto-decide a case that a human must look at. When it escalates, its job is to prepare the case so the officer decides faster, not to decide for them.

**Auditability by construction.** Every step every agent takes is appended to an audit log. Every decision carries its metrics, its findings, and its rationale. Under Annex III of the EU AI Act, creditworthiness assessment of natural persons is a high-risk use case, so logging, explainability, and human oversight are not optional features. They are the licence to deploy.

## Architecture

An orchestrator threads each application through a pipeline of specialist agents. The agents share a single mutable case state and write to a common audit trail.

```mermaid
flowchart TD
    A[Customer application CSV] --> O[Orchestrator]
    O --> I[Intake and validation agent]
    I --> E[Enrichment agent]
    E --> R[Risk assessment agent]
    R --> D[Decision and documentation agent]
    D -->|blocking finding| H[Human review queue]
    D -->|clean| OUT[Decision, summary, audit log]
```

The orchestrator is intentionally simple and sequential. Each agent reads the case state, does its work, records findings and metrics, and logs an audit event. The separation means an individual agent can be improved, replaced, or retrained without disturbing the rest of the pipeline.

## The agents

| Agent | Responsibility |
|-------|----------------|
| Intake and validation | Parses and validates the personnummer, deduplicates identities across the batch, checks age and completeness, infers missing values where safe, and flags inconsistencies. |
| Enrichment | A tool-using agent. In this build the external connectors are stubbed and clearly marked `MOCK`. In production this is where calls to the credit bureau (UC), the tax agency (Skatteverket), and property valuation (Lantmateriet or Booli) plug in, and where stated figures are reconciled against verified ones. It also computes the loan-to-value and prices the SBAB 3-month rate per applicant through `offered_rate(ltv)`. |
| Risk assessment | Computes the debt ratio, loan-to-value, amortisation requirement, and a simplified affordability stress test, and raises rule-based findings against the policy limits. |
| Decision and documentation | Routes the case deterministically, then uses the language model to write the credit decision summary. The recommendation is fixed before the model is called. |

## Decision logic

Findings carry one of three severities. `INFO` is contextual. `WARNING` is noted but not blocking. `BLOCK` means the case cannot be auto-decided.

The routing is deterministic and reads in plain language:

1. If the case has any blocking finding, the recommendation is **ESCALATE**.
2. Otherwise, if the debt ratio is missing, the recommendation is **ESCALATE**.
3. Otherwise, if the debt ratio is strictly below the threshold (5.0), the recommendation is **APPROVED**.
4. Otherwise, the recommendation is **DECLINED**.

Examples of blocking findings include an applicant below the minimum age, an invalid or duplicate identity, a loan above the loan-to-value cap, an internal inconsistency between the down payment, loan, and property value, and a suspicious dummy identity that requires manual verification.

Alongside the agent recommendation, Forseti also records the pure debt-ratio recommendation (the bare rule, approve when the debt ratio is below 5, otherwise decline). This is the recommendation a simple automation would produce, and keeping both side by side makes the value of the agent layer explicit.

## Installation

Forseti's core has no runtime dependencies. Clone the repository and you can run it immediately.

```bash
git clone https://github.com/prajitdatta/forseti.git
cd forseti
python -m forseti.cli examples/mortgageApplications.csv -o outputs
```

To install it as a command-line tool and a Python library:

```bash
pip install -e .
forseti examples/mortgageApplications.csv -o outputs
```

To enable the language model so that Claude authors the rationales, install the optional extra and set an API key:

```bash
pip install -e ".[llm]"
export ANTHROPIC_API_KEY=sk-ant-...
forseti examples/mortgageApplications.csv -o outputs
```

## Usage

As a command-line tool:

```bash
forseti path/to/applications.csv -o outputs
forseti --version
```

As a library:

```python
from forseti.orchestrator import load_applications, run_pipeline, write_outputs

states = run_pipeline(load_applications("examples/mortgageApplications.csv"))
write_outputs(states, "outputs")

for s in states:
    print(s.normalized_id, s.recommendation, [f.message for f in s.blocking])
```

The expected input is a CSV with the columns `personalIdentityNumber`, `income`, `propertyValue`, `downPayment`, and `loanAmount`. A sample file is included under `examples/`.

## Configuration

Every policy value lives in `src/forseti/config.py` so that a reviewer can see, in one place, exactly which limits the system enforces.

| Constant | Default | Meaning |
|----------|---------|---------|
| `SBAB_RATE_3M` | `3.15` | The 3-month list rate offered, in percent. |
| `DEBT_RATIO_THRESHOLD` | `5.0` | The debt ratio (loan divided by income) must be strictly below this to pass the affordability rule. |
| `LTV_CAP` | `0.90` | The maximum loan-to-value ratio permitted, the Swedish bolanetak. |
| `STRESS_RATE` | `0.07` | The interest rate used for the affordability stress test. |
| `MIN_AGE` | `18` | The minimum age to hold a mortgage. |
| `LLM_MODEL` | `claude-sonnet-4-6` | The model used to author rationales when an API key is present. |

The function `amortisation_rate` encodes the Finansinspektionen amortisation requirement: two percent of the loan per year above seventy percent loan-to-value, one percent between fifty and seventy percent, and an additional one percent when the debt exceeds 4.5 times gross income.

The offered rate is returned by `offered_rate(ltv)`, which prices on belaningsgrad. SBAB does not publish its per-LTV deduction grid, so the function returns the published list rate and is the single place to plug in a live SBAB calculator lookup. For the sample book every applicant sits in the same loan-to-value band, so all resolve to the list rate.

## Outputs

Every run writes three artifacts into the output directory.

**`agent_decisions.csv`** is the portfolio view, one row per applicant:

| Column | Description |
|--------|-------------|
| `personalIdentityNumber` | The applicant identity as supplied. |
| `debtRatio` | Loan divided by income. |
| `ltv_%` | Loan-to-value as a percentage. |
| `sbab3mRate` | The offered 3-month rate. |
| `ruleRecommendation` | The bare debt-ratio rule outcome. |
| `agentRecommendation` | The full agent outcome: APPROVED, DECLINED, or ESCALATE. |
| `blockingFindings` | The reasons an escalation was triggered, if any. |

**`summaries/<id>.md`** is a structured credit decision summary per applicant, with the recommendation, the key metrics, the findings, and the rationale. This is the artifact that satisfies the requirement to document the reasoning behind every decision.

**`audit_log.jsonl`** is one JSON object per applicant, containing the recommendation and the ordered list of events every agent recorded, so that any decision can be reconstructed end to end.

## Results on the sample data

The bundled sample of ten applications is deliberately adversarial: it contains an underage applicant, a duplicate identity, an invalid identity, missing fields, internal inconsistencies, a loan above the loan-to-value cap, and a dummy identity.

A bare debt-ratio rule approves six of the ten and declines four. Forseti approves three, declines one, and escalates six, because it catches what the rule cannot.

| Outcome | Bare rule | Forseti |
|---------|-----------|---------|
| Approved | 6 | 3 |
| Declined | 4 | 1 |
| Escalated to a human | 0 | 6 |

The most telling case is the six-year-old applicant. The debt ratio alone is below the limit, so the bare rule approves the application. Forseti escalates it, because the applicant is below the minimum age, the figures are internally inconsistent, and the loan exceeds the loan-to-value cap. Same data, very different safety profile.

## Project structure

```
forseti/
  README.md
  LICENSE
  pyproject.toml
  requirements.txt
  .gitignore
  src/forseti/
    __init__.py
    config.py          policy, pricing, and model configuration
    core.py            domain models, identity parsing, the LLM wrapper
    agents.py          the four specialist agents
    orchestrator.py    pipeline wiring and output writers
    cli.py             command-line entry point
  examples/
    mortgageApplications.csv
    sample_outputs/    a committed sample run
```

## Extending Forseti

The reference build is structured so the obvious next steps are isolated changes:

- Replace the `MOCK_*` connectors in the enrichment agent with real API calls to the credit bureau, tax agency, and valuation services.
- Add a Luhn checksum to identity validation once the input is real rather than synthetic test data.
- Add a dedicated fraud-scoring agent and a sanctions or politically-exposed-person screening step alongside risk assessment.
- Wire the escalation path to a real case queue so a human officer picks up flagged cases.
- Replace `offered_rate(ltv)` with a live SBAB calculator lookup, the same one the companion UiPath bot performs. The rate is already priced per customer on loan-to-value, so this swaps the published list rate for the live value.

## Responsible AI and compliance

Forseti is designed for a high-risk regulatory context and reflects that in its structure.

- **Determinism where it counts.** No hard limit and no recommendation is ever produced by the language model. Those are computed by code that can be read, tested, and version-controlled.
- **Human oversight.** Blocking findings force escalation. The system is built to assist a credit officer, not to remove them.
- **Traceability.** Every step is logged, and every decision is accompanied by its metrics, findings, and rationale.
- **Data protection.** The reference build operates on synthetic data and stubbed connectors. A production deployment must handle personal data under GDPR, including purpose limitation, data minimisation, and the data subject's right to an explanation of an automated decision.

This positioning is consistent with Annex III of the EU AI Act, which classifies the use of AI in evaluating the creditworthiness of natural persons as high-risk and therefore subject to obligations on risk management, logging, transparency, and human oversight.

## Roadmap

- Live external connectors and per-customer rate lookup.
- A configurable policy file so limits can change without touching code.
- A small test suite covering the rules engine and the identity parser.
- A REST interface so the pipeline can be called as a service.
- A reviewer dashboard for the human-in-the-loop queue.

## Design decisions, and why

**Why is the language model not allowed to decide?** Because a credit decision must be reproducible and defensible. A deterministic rule produces the same outcome every time and can be audited line by line. A generative model cannot offer that guarantee, so it is confined to the task it is genuinely good at, writing a clear, factual rationale.

**Why does it run without an API key?** So that anyone can clone the repository and see it work in seconds, and so that the deterministic behaviour is never coupled to an external service. When no key is present, the rationale is produced by a templated fallback built from the same structured facts.

**Why are the connectors mocked?** Because real connectors to a credit bureau, a tax agency, and a valuation service require credentials, contracts, and compliance sign-off. The architecture is real; the data sources are stubbed and clearly labelled, with one obvious place to plug in the real calls.

## Changelog

See [CHANGELOG.md](CHANGELOG.md). The current release prices the SBAB rate per applicant on loan-to-value, aligning the agent with the companion UiPath automation.

## Author

**Prajit Datta** — AI Research Scientist

GitHub: [https://github.com/prajitdatta](https://github.com/prajitdatta)

Forseti was designed and built by Prajit Datta as a reference implementation of responsible, agentic credit decisioning.

## License

Released under the MIT License. See [LICENSE](LICENSE). Copyright (c) 2026 Prajit Datta.

## Disclaimer

Forseti is a reference implementation built on synthetic data with stubbed external connectors. It is not a production credit-decisioning system, it does not constitute financial or legal advice, and it must not be used to make real lending decisions without proper validation, real data integrations, regulatory review, and the involvement of qualified credit professionals.
