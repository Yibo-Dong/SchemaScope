from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from . import certify, generate
from .generation.generator import DIALECTS


def write_record(stream, row):
    stream.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"), default=str) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m schemascope", description='Command-line interface for generating labelled benchmark items.')
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("generate", help="Expand the catalog and certify each candidate.")
    build.add_argument("--dialect", choices=DIALECTS, required=True)
    build.add_argument("--limit", type=int, help="Take the first N candidates before certification.")
    build.add_argument("--output", type=Path, required=True, help="Destination JSONL file.")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")

    output = args.output.resolve()
    artifact = Path(__file__).resolve().parents[1]
    if output.suffix != ".jsonl":
        parser.error("Choose a .jsonl output file.")
    if any(output.is_relative_to(artifact / d) for d in ("benchmarks", "results", "bugs", "checkers")):
        parser.error("Choose a destination outside the supplied data and checkers.")
    evidence = output.with_suffix(".certification.jsonl")
    rejected = output.with_suffix(".rejected.jsonl")
    output.parent.mkdir(parents=True, exist_ok=True)
    candidates = generate(args.dialect, limit=args.limit)
    counts = Counter()
    with (output.open("w", encoding="utf-8") as admitted,
          evidence.open("w", encoding="utf-8") as audit,
          rejected.open("w", encoding="utf-8") as skipped):
        def observe(candidate, result):
            counts[result["status"]] += 1
            fields = ("pair_id", "status", "instances_checked", "elapsed_sec",
                      "estimated_instances", "max_instances", "q1_result", "q2_result", "error")
            write_record(audit, {k: result[k] for k in fields if k in result})
            if not result["validated"]:
                write_record(skipped, candidate)
            if sum(counts.values()) % 100 == 0:
                print(f"Checked {sum(counts.values())}/{len(candidates)} candidates", flush=True)

        for item in certify(candidates, engine=args.dialect, on_result=observe):
            write_record(admitted, item)

    print(json.dumps({
        "candidates": len(candidates), "outcomes": counts, "benchmark": str(output),
        "certification": str(evidence), "rejected": str(rejected),
    }, indent=2))
    return 0 if counts["eq"] + counts["neq"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
