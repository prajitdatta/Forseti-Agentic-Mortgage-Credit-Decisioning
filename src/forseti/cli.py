"""Forseti command-line interface.

    forseti [input.csv] [-o outputs]

Runs in LLM mode when ANTHROPIC_API_KEY is set, otherwise in deterministic fallback mode.
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter

from . import __version__
from .orchestrator import load_applications, run_pipeline, write_outputs


def main() -> None:
    ap = argparse.ArgumentParser(prog="forseti", description="Forseti: agentic mortgage credit decisioning")
    ap.add_argument("input", nargs="?", default="examples/mortgageApplications.csv", help="input CSV path")
    ap.add_argument("-o", "--outdir", default="outputs", help="output directory")
    ap.add_argument("-v", "--version", action="version", version=f"Forseti {__version__}")
    args = ap.parse_args()

    if not os.path.exists(args.input):
        sys.exit(f"Input not found: {args.input}")

    states = run_pipeline(load_applications(args.input))
    write_outputs(states, args.outdir)

    counts = Counter(s.recommendation for s in states)
    mode = "LLM (claude-sonnet-4-6)" if os.environ.get("ANTHROPIC_API_KEY") else "deterministic fallback (no API key set)"
    print(f"Forseti {__version__} processed {len(states)} applications in {mode} mode.")
    for k in ("APPROVED", "DECLINED", "ESCALATE"):
        print(f"  {k:9} {counts.get(k, 0)}")
    print(f"Outputs in {args.outdir}/ : agent_decisions.csv, summaries/, audit_log.jsonl")


if __name__ == "__main__":
    main()
