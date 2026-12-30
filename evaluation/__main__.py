import argparse
import json
from collections import Counter
from pathlib import Path

from .evaluate import VARIANTS, checker_names, evaluate, validate_cases
from .records import prepare_output, read_records, sample, write_records
from .scoring import compare_results, summarize


def run(args):
    tools = checker_names(args.checker)
    cases = list(read_records(args.benchmark))
    validate_cases(cases)
    chosen = sample(cases, args.limit)
    keys = {(case["id"], tool) for case in chosen for tool in tools}
    if args.reference:
        reference = [row for row in read_records(args.reference) if (row["id"], row["tool"]) in keys]

    output = prepare_output(args.output, args.benchmark, args.reference)
    print(f"{len(chosen)} cases × {len(tools)} checkers ({args.variant})", flush=True)
    rows = evaluate(chosen, checker=args.checker, variant=args.variant, workers=args.workers,
                    budget=args.budget, capture_counterexample=args.capture_counterexample)
    write_records(output / "results.jsonl", rows)
    summary = {
        "benchmark": str(args.benchmark), "cases": len(chosen), "budget_sec": args.budget,
        "variant": args.variant, "tools": summarize(rows, tools),
    }
    differences = []
    if args.reference:
        differences = compare_results(rows, reference, keys)
        summary["reference"] = str(args.reference)
        summary["issues"] = dict(Counter(d["issue"] for d in differences))
        summary["matched"] = len(keys - {(d["id"], d["tool"]) for d in differences})
        print(f'{summary["matched"]}/{len(keys)} matched. Differences: {summary["issues"]}')
    write_records(output / "differences.jsonl", differences)
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary["tools"], indent=2))
    print(f"Results in {output}")
    return int(bool(differences))


def main():
    parser = argparse.ArgumentParser(description='Run the original or patched checkers on a certified JSONL benchmark.')
    parser.add_argument("--benchmark", required=True, type=Path, help="Certified JSONL or JSONL.GZ file")
    parser.add_argument("--output", required=True, type=Path, help="Directory for this run")
    parser.add_argument("--checker", default="all", help="polygon, verieql, qed or all (default)")
    parser.add_argument("--limit", type=int, help="Number of evenly spaced cases to select")
    parser.add_argument("--reference", type=Path, help="Compare against archived native results")
    parser.add_argument("--variant", choices=VARIANTS, default="original")
    parser.add_argument("--workers", type=int, default=2, help="Maximum concurrent jobs (default 2)")
    parser.add_argument("--budget", type=float, default=10.0, help="Seconds per invocation (default 10)")
    parser.add_argument("--capture-counterexample", action="store_true",
                        help="Request optional checker witnesses from Polygon and VeriEQL")
    args = parser.parse_args()
    try:
        return run(args)
    except (KeyError, OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
