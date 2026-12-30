from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from time import monotonic

from schemascope.certification import finite_bench as finite
from schemascope.certification.engines import scratch_database

from . import contract, domains
from .probe import jdbc_bag, mysql_bag, open_probe


HERE = Path(__file__).resolve().parent
ARCHIVE = HERE.parents[1] / "results" / "rq6" / "calcite" / "certification.jsonl"
LABELS = {"EQ_C": "EQ", "NEQ_C": "NEQ"}


def connect(database):
    import mysql.connector

    return mysql.connector.connect(
        host=os.environ.get("SCHEMASCOPE_MYSQL_HOST", "127.0.0.1"),
        port=int(os.environ.get("SCHEMASCOPE_MYSQL_PORT", "3306")),
        user=os.environ.get("SCHEMASCOPE_MYSQL_USER", "root"),
        password=os.environ.get("SCHEMASCOPE_MYSQL_PASSWORD", ""),
        database=database, autocommit=True, use_pure=True,
    )


def select_cases(limit):
    with (HERE / "candidates_rendered.jsonl").open() as stream:
        cases = list(map(json.loads, stream))
    if not cases or len({c["id"] for c in cases}) != len(cases):
        raise ValueError("Missing candidates or duplicate Calcite IDs")
    if limit is not None:
        def cost(case):
            size = case["provenance"]["instances"]
            return size == 1, size, sum(map(len, case["sql"]["mysql"])), case["id"]
        cases.sort(key=cost)
    return cases[:limit]


def execute(case, cursor, request, result):
    scope = case["C"]
    sql = case["sql"]["mysql"]
    cursor.execute("SET SESSION time_zone='+00:00'")
    cursor.execute("SET SESSION max_execution_time=3000")
    cursor.execute("SELECT VERSION(),@@sql_mode,@@collation_database,@@time_zone")
    result["mysql_environment"] = cursor.fetchone()
    for statement in contract.ddl(scope):
        cursor.execute(statement)
    preflight = []
    for query in sql:
        try:
            cursor.execute(query)
            preflight.append({"status": "OK", "rows": cursor.fetchall()})
        except Exception as exc:
            preflight.append({"status": "ERROR", "error": str(exc), "errno": getattr(exc, "errno", None)})
    result["mysql_empty_preflight"] = preflight
    if any(r["status"] != "OK" for r in preflight):
        return "MYSQL_QUERY_ERROR"

    init = request(op="init", tables=scope["tables"], sql=case["sql"]["calcite"])
    result["calcite_init"] = init
    if init["status"] != "READY" or any(r["status"] != "OK" for r in init["queries"]):
        return "CALCITE_PREPARE_ERROR"

    for index, instance in enumerate(finite.enumerate_instances(scope), 1):
        for statement in finite.load_sql(scope, instance, "mysql"):
            cursor.execute(statement)
        native = []
        for query in sql:
            cursor.execute(query)
            native.append(cursor.fetchall())
        source = request(op="execute", instance=instance)
        result["instances_checked"] = index
        if source["status"] != "OK" or any(r["status"] != "OK" for r in source["queries"]):
            result.update(failure_instance=instance, source_result=source)
            return "CALCITE_EXECUTION_ERROR"
        bags = [mysql_bag(rows) for rows in native]
        for slot, original in enumerate(source["queries"]):
            if bags[slot] != jdbc_bag(original):
                result.update(failure_instance=instance, failure_query_slot=slot,
                              mysql_rows=native[slot], source_result=original)
                return "SOURCE_TARGET_MISMATCH"
        if bags[0] != bags[1] and result["first_witness"] is None:
            result["first_witness"] = {"index": index, "instance": instance, "q1": native[0], "q2": native[1]}
    if result["instances_checked"] != case["provenance"]["instances"]:
        raise RuntimeError(f"Incomplete enumeration for {case['id']}")
    result.update(exhausted=True, source_rendering_validated=True)
    return "NEQ_C" if result["first_witness"] is not None else "EQ_C"


def certify(case, request):
    started = monotonic()
    original_sql = case.get("rendering", {}).get("original_converter_mysql_sql", case["sql"]["mysql"])
    scope = domains.build(case["C"]["tables"], original_sql)
    if scope != case["C"]:
        raise ValueError(f"Reconstructed scope differs from the supplied scope for {case['id']}")
    sql = case["sql"]["mysql"]
    result = {
        "id": case["id"], "instances_checked": 0, "first_witness": None,
        "input_binding_sha256": finite.fingerprint({"C": scope, "sql": case["sql"]}),
        "C_sha256": finite.fingerprint(scope), "sql_sha256": finite.fingerprint(sql),
        "exhausted": False, "source_rendering_validated": False,
    }
    contract.validate(scope, case["provenance"]["instances"])
    try:
        finite.validate_queries(sql, "mysql", scope)
    except ValueError as exc:
        result.update(status="ADMISSION_REFUSED", error=str(exc))
    else:
        with scratch_database("mysql") as name, closing(connect(name)) as db, closing(db.cursor()) as cursor:
            result["status"] = execute(case, cursor, request, result)
    result["elapsed_sec"] = monotonic() - started
    return result


def benchmark_item(case, evidence):
    item = {
        "id": case["id"], "workload": "calcite",
        "label": LABELS[evidence["status"]], "C": case["C"],
        "sql": case["sql"]["mysql"], "dialect": "mysql",
        "instances_checked": evidence["instances_checked"],
    }
    witness = evidence["first_witness"]
    if witness:
        item["witness"] = {"tables": witness["instance"]}
    return item


def compare(expected, actual):
    keys = ("input_binding_sha256", "status", "instances_checked", "exhausted", "source_rendering_validated")
    diff = {key: {"expected": expected[key], "actual": actual[key]}
            for key in keys if expected[key] != actual[key]}

    def witness(row):
        entry = row["first_witness"]
        if entry:
            return {"index": entry["index"], "instance": entry["instance"]}

    if witness(expected) != witness(actual):
        diff["first_witness"] = {"expected": witness(expected), "actual": witness(actual)}
    return diff


def worker(cases, log):
    results = []
    with open_probe(log) as request:
        for case in cases:
            result = certify(case, request)
            results.append(result)
            print(result["id"], result["status"], result["instances_checked"], flush=True)
    return results


def write_jsonl(path, rows):
    with path.open("w") as stream:
        for row in rows:
            print(json.dumps(row, default=str), file=stream)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Check both Calcite-to-MySQL renderings on every legal database in each scope.')
    parser.add_argument("--limit", type=int, help="Select the N cheapest nontrivial cases first")
    parser.add_argument("--workers", type=int, default=1, help="One JVM per worker")
    parser.add_argument("--out", type=Path, default=Path("output/calcite-cert"))
    args = parser.parse_args(argv)
    if args.workers <= 0 or args.limit is not None and args.limit <= 0:
        parser.error("--workers and --limit must be positive")
    out = args.out.resolve()
    if out.is_relative_to(HERE.parents[1] / "benchmarks") or out.is_relative_to(ARCHIVE.parents[2]):
        parser.error("Choose a directory outside benchmarks/ and results/")
    out.mkdir(parents=True, exist_ok=True)
    cases = select_cases(args.limit)
    n = min(len(cases), args.workers)
    with ThreadPoolExecutor(max_workers=n) as pool:
        jobs = [pool.submit(worker, cases[i::n], out / f"calcite-{i}.log") for i in range(n)]
        results = {row["id"]: row for job in jobs for row in job.result()}

    with ARCHIVE.open() as stream:
        reference = {row["id"]: row for row in map(json.loads, stream)}
    if args.limit is None and results.keys() != reference.keys():
        raise ValueError("Different input and reference candidate IDs")
    items, differences = [], []
    for case in cases:
        key = case["id"]
        row = results[key]
        if row["status"] in LABELS:
            items.append(benchmark_item(case, row))
        diff = compare(reference[key], row)
        if diff:
            differences.append({"id": key, "differences": diff})

    write_jsonl(out / "certification.jsonl", (results[c["id"]] for c in cases))
    write_jsonl(out / "calcite.jsonl", items)
    write_jsonl(out / "differences.jsonl", differences)
    summary = {
        "candidates": len(results), "admitted": len(items), "differences": len(differences),
        "instances_checked": sum(r["instances_checked"] for r in results.values()),
        "status_counts": Counter(r["status"] for r in results.values()),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary))
    return int(bool(differences))


if __name__ == "__main__":
    raise SystemExit(main())
