from __future__ import annotations

import argparse
from contextlib import closing
import json
from pathlib import Path

from schemascope.certification import engines
from schemascope.certification.comparison import _has_outer_order_by

from . import multitable, scope


ROOT = Path(__file__).resolve().parents[2]
PROFILES = {"multitable": multitable, "scope": scope}


def records(path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def write(stream, row):
    stream.write(json.dumps(row, ensure_ascii=False, default=str, separators=(",", ":")) + "\n")
    stream.flush()


def load(workload):
    profile = PROFILES[workload]
    cases = list(profile.cases(records(ROOT / "benchmarks" / f"{workload}.jsonl")))
    baseline = list(records(ROOT / "results" / "rq6" / workload / "certification.jsonl"))
    inputs = {case["id"]: case for case in cases}
    certificates = {profile.key(r): r for r in baseline}
    if len(cases) != len(inputs) or len(baseline) != len(certificates) or inputs.keys() != certificates.keys():
        raise ValueError(f"{workload} requires a unique matching certificate for every case")
    return inputs, certificates


def differences(profile, case, evidence, reference):
    observed = json.loads(json.dumps(evidence, default=str))
    ordered = reference.get("outer_order_sensitive")
    if ordered is None:
        ordered = any(_has_outer_order_by(sql) for sql in case["sql"])

    def comparable(field, value):
        if not ordered and value is not None:
            if field in {"q1_result", "q2_result"}:
                return sorted(value, key=json.dumps)
            if field == "witness_query_results":
                return [sorted(rows, key=json.dumps) for rows in value]
        return value

    return {
        field: {"expected": reference.get(field), "observed": observed.get(field)}
        for field in profile.COMPARE
        if comparable(field, reference.get(field)) != comparable(field, observed.get(field))
    }


def main():
    parser = argparse.ArgumentParser(description='Certify the supplied RQ6 inputs on MySQL and compare with the recorded evidence.')
    parser.add_argument("workload", choices=PROFILES)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--limit", type=int, help="Start with the two short examples and stop after N cases.")
    selection.add_argument("--id", action="append", help="One benchmark or control ID. Repeat to select more.")
    parser.add_argument("--output", required=True, type=Path, help="Benchmark file under output/ ending in .jsonl.")
    args = parser.parse_args()

    output = args.output.resolve()
    log = output.with_suffix(".certification.jsonl")
    diff = output.with_suffix(".differences.jsonl")
    if output.suffix != ".jsonl" or any(not f.resolve().is_relative_to(ROOT / "output") for f in (output, log, diff)):
        parser.error("Choose a .jsonl destination under the artifact's output/ directory.")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")

    profile = PROFILES[args.workload]
    cases, certificates = load(args.workload)
    if args.id:
        if missing := set(args.id) - cases.keys():
            parser.error(f"Unknown IDs: {sorted(missing)}")
        selected = list(dict.fromkeys(args.id))
    elif args.limit is not None:
        selected = list(dict.fromkeys((*profile.EXAMPLES, *cases)))[:args.limit]
    else:
        selected = list(cases)

    from mysql.connector import Error
    output.parent.mkdir(parents=True, exist_ok=True)
    changed = admitted = 0
    with (engines.scratch_database("mysql") as database,
          closing(engines._open_connection("mysql", database)) as connection,
          output.open("w", encoding="utf-8") as items,
          log.open("w", encoding="utf-8") as audit,
          diff.open("w", encoding="utf-8") as mismatches):
        for index, name in enumerate(selected, start=1):
            case = cases[name]
            try:
                item, evidence = profile.certify(connection, case)
            except Error as exc:
                connection.rollback()
                item = None
                evidence = {"id": name, "status": "mysql_error", "error": str(exc)}
            write(audit, evidence)
            if item is not None:
                write(items, item)
                admitted += 1
            changes = differences(profile, case, evidence, certificates[name])
            if changes:
                write(mismatches, {"id": name, "changes": changes})
                changed += 1
            if index % 25 == 0:
                print(f"Checked {index}/{len(selected)} cases", flush=True)

    print(json.dumps({"checked": len(selected), "items": admitted, "differences": changed,
                      "benchmark": str(output), "certification": str(log), "report": str(diff)}, indent=2))
    return 1 if changed else 0


if __name__ == "__main__":
    raise SystemExit(main())
