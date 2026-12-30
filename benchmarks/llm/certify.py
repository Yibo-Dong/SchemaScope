from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from schemascope import certify
from schemascope.generation.rules import CONSTRAINTS, SCHEMA


HERE = Path(__file__).resolve().parent
ARCHIVE = HERE.parents[1] / "results" / "rq2"
MODELS = ("deepseekv4", "gpt54", "gpt55")
C0_SCHEMA = json.loads(json.dumps(SCHEMA, sort_keys=True))
EVIDENCE = {
    ("EQ", "EQ"): "bounded_consistent_eq_not_unbounded_proof",
    ("EQ", "NEQ"): "proven_false_eq_by_bounded_witness",
    ("NEQ", "EQ"): "bounded_eq_cannot_refute_neq",
    ("NEQ", "NEQ"): "confirmed_neq_by_bounded_witness",
}


def candidate(row: dict) -> dict:
    return {
        "id": row["pair_id"], "dialect": "mysql",
        "schema": C0_SCHEMA, "constraints": CONSTRAINTS,
        "q1": row["q1"], "q2": row["q2"],
    }


def outcome(prediction: str, evidence: dict) -> dict:
    actual = {"eq": "EQ", "neq": "NEQ"}.get(evidence["status"])
    return {
        "pair_id": evidence["pair_id"],
        "llm_label": prediction,
        "oracle_status": evidence["status"],
        "oracle_label": actual,
        "validated": evidence["validated"],
        "instances_checked": evidence.get("instances_checked"),
        "estimated_instances": evidence.get("estimated_instances"),
        "oracle_elapsed_sec": evidence.get("elapsed_sec"),
        "error": evidence.get("error"),
        "witness": evidence.get("counterexample"),
        "q1_result": evidence.get("q1_result"),
        "q2_result": evidence.get("q2_result"),
        "bounded_label_agrees": actual == prediction,
        "proven_wrong": prediction == "EQ" and actual == "NEQ",
        "evidence_class": EVIDENCE.get((prediction, actual), "uncertified"),
    }


def load(path: Path) -> dict[str, dict]:
    pairs = {}
    with path.open() as stream:
        for row in map(json.loads, stream):
            key = row["pair_id"]
            if key in pairs:
                raise ValueError(f"Duplicate pair in {path.name}: {key}")
            pairs[key] = row
    return pairs


def run(model: str, limit: int | None, out: Path) -> dict:
    name = model + ".jsonl"
    inputs = load(HERE / name)
    reference = load(ARCHIVE / name)
    if not inputs or inputs.keys() != reference.keys():
        raise ValueError(f"Different input and reference pair IDs for {model}")
    ids = list(inputs)[:limit]
    counts = Counter()
    changes = agreements = 0
    with (out / name).open("w") as results, (out / f"{model}.differences.jsonl").open("w") as diffs:
        def record(pair, evidence):
            nonlocal changes, agreements
            key = pair["id"]
            row = outcome(inputs[key]["llm_label"], evidence)
            counts[row["oracle_status"]] += 1
            agreements += row["bounded_label_agrees"]
            print(json.dumps(row, default=str), file=results, flush=True)
            fields = ("llm_label", "oracle_status", "oracle_label", "validated",
                      "estimated_instances", "instances_checked", "witness")
            diff = {k: {"expected": reference[key][k], "actual": row[k]}
                    for k in fields if reference[key][k] != row[k]}
            if diff:
                changes += 1
                print(json.dumps({"pair_id": key, "differences": diff}, default=str), file=diffs)

        pairs = (candidate(inputs[key]) for key in ids)
        for _ in certify(pairs, engine="mysql", on_result=record):
            pass
    if sum(counts.values()) != len(ids):
        raise RuntimeError(f"Incomplete certification for {model}")
    return {"rows": len(ids), "status_counts": counts, "llm_agreements": agreements,
            "differences": changes}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Recompute the RQ2 oracle labels on MySQL using the recorded model outputs.')
    parser.add_argument("--models", nargs="+", choices=MODELS, default=MODELS)
    parser.add_argument("--limit", type=int, help="Number of pairs per model, in file order")
    parser.add_argument("--out", type=Path, default=Path("output/llm-cert"))
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit must be positive")
    out = args.out.resolve()
    if out.is_relative_to(HERE.parents[1] / "benchmarks") or out.is_relative_to(ARCHIVE.parent):
        parser.error("Choose a directory outside benchmarks/ and results/")
    out.mkdir(parents=True, exist_ok=True)
    summary = {}
    for model in args.models:
        summary[model] = run(model, args.limit, out)
        print(json.dumps({model: summary[model]}), flush=True)
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return int(any(r["differences"] for r in summary.values()))


if __name__ == "__main__":
    raise SystemExit(main())
