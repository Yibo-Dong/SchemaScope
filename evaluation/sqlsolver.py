import argparse
import base64
import json
import os
import subprocess
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .evaluate import ROOT
from .records import prepare_output, read_records, sample, write_records

IMAGE = "schemascope-sqlsolver:20260914"
SOLVER = ROOT / "checkers/sqlsolver"
JAVA = Path(__file__).with_name("sqlsolver_java").resolve()
JAR = "build/libs/sqlsolver-v1.1.0.jar"
CASES = ROOT / "benchmarks/sqlsolver.jsonl"
REFERENCE = ROOT / "results/rq6/sqlsolver.jsonl"


def docker(job, *command):
    return [
        "docker", "run", "--rm", "--pull=never", "--network=none",
        "--platform", "linux/amd64", "--user", f"{os.getuid()}:{os.getgid()}",
        "-v", f"{SOLVER}:/solver:ro", "-v", f"{JAVA}:/src:ro", "-v", f"{job}:/job",
        "-w", "/solver", "-e", "LD_LIBRARY_PATH=/solver/lib",
        IMAGE, *command,
    ]


def execute(job, log, *command):
    with log.open("ab") as stream:
        result = subprocess.run(docker(job, *command), stdout=stream, stderr=subprocess.STDOUT)
    if result.returncode and not (result.returncode == 124 and "Solve" in command):
        raise RuntimeError(f"SQLSolver container exited with {result.returncode}. See {log} and README.md")
    return result.returncode


def encode(row):
    if row["label"] != "NEQ" or len(row["sql"]) != 2:
        raise ValueError(f"Expected a witness-backed NEQ pair for {row['id']}")
    fields = [base64.b64encode(x.encode("utf-8")).decode("ascii") for x in (*row["sql"], row["ddl"])]
    return "\t".join([row["id"], *fields]) + "\n"


def read_statuses(path):
    rows = {}
    with path.open() as stream:
        for line in stream:
            key, status = line.rstrip("\n").split("\t")
            if key in rows:
                raise ValueError(f"Duplicate SQLSolver result for {key}")
            rows[key] = status
    return rows


def run_java(job, log, stage, name, rows):
    source = job / f"{name}.input"
    target = job / f"{name}.tsv"
    pending = rows
    while pending:
        source.write_text("".join(encode(row) for row in pending))
        code = execute(job, log, "java", "-Xmx2g", "-cp", f"{JAR}:/job", stage,
                       f"/job/{source.name}", f"/job/{target.name}")
        results = read_statuses(target)
        remaining = [row for row in rows if row["id"] not in results]
        if not remaining and len(rows) == len(results):
            return results
        if code != 124 or len(remaining) >= len(pending):
            raise RuntimeError(f"Incomplete {stage} output. See {log}")
        pending = remaining
    return {}


def evaluate_sqlsolver(rows, output, workers):
    log = output / "sqlsolver.log"
    log.write_text("")
    with tempfile.TemporaryDirectory(prefix="solver-", dir=output) as temp:
        job = Path(temp)
        execute(job, log, "javac", "-proc:none", "--release", "17", "-cp", JAR,
                "-d", "/job", "/src/Probe.java", "/src/Solve.java")
        front = run_java(job, log, "Probe", "frontend", rows)
        accepted = [row for row in rows if front[row["id"]] == "ACCEPTED"]

        def solve(index):
            return run_java(job, log, "Solve", f"solve_{index}", accepted[index::workers])

        answers = {}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for shard in pool.map(solve, range(min(workers, len(accepted)))):
                answers.update(shard)
    return [
        {"pair_id": row["id"], "frontend": front[row["id"]], "verdict": answers.get(row["id"], "NOT_SUBMITTED")}
        for row in rows
    ]


def run(args):
    if args.workers < 1:
        raise ValueError("--workers must be positive")
    if not (SOLVER / JAR).is_file():
        raise ValueError(f"Missing SQLSolver jar in {SOLVER / JAR}")
    cases = list(read_records(CASES))
    archive = list(read_records(REFERENCE))
    expected = {row["pair_id"]: row for row in archive}
    ids = {row["id"] for row in cases}
    if not cases or ids != set(expected) or len(ids) != len(cases) or len(ids) != len(archive):
        raise ValueError("The input and archive must contain exactly one record per pair ID")
    selected = sample(cases, args.limit)
    output = prepare_output(args.output, CASES, REFERENCE)
    print(f"SQLSolver: {len(selected)} pairs, {args.workers} solver workers", flush=True)
    actual = evaluate_sqlsolver(selected, output, args.workers)
    diff = [{"pair_id": r["pair_id"], "reference": expected[r["pair_id"]], "actual": r}
            for r in actual if r != expected[r["pair_id"]]]
    summary = {
        "pairs": len(actual),
        "frontend": dict(Counter(r["frontend"] for r in actual)),
        "verdicts": dict(Counter(r["verdict"] for r in actual if r["frontend"] == "ACCEPTED")),
        "matched": len(actual) - len(diff),
        "differences": len(diff),
    }
    write_records(output / "results.jsonl", actual)
    write_records(output / "differences.jsonl", diff)
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return int(bool(diff))


def main():
    parser = argparse.ArgumentParser(description="Probe SQLSolver's frontend and compare RQ6 verdicts for witness-backed NEQ pairs.")
    parser.add_argument("--output", required=True, type=Path, help="Directory for this run")
    parser.add_argument("--limit", type=int, help="Number of evenly spaced pairs to check")
    parser.add_argument("--workers", type=int, default=1, help="Parallel solver containers (default 1)")
    try:
        return run(parser.parse_args())
    except (KeyError, ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
