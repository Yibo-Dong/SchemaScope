from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .dialects import SUPPORTED, adapter_dialect, prepare_sql
from .scoring import category

ROOT = Path(__file__).resolve().parents[1]
WORKER = Path(__file__).with_name("worker.py").resolve()
VARIANTS = ("original", "fixed")


def checker_names(checker):
    if checker.lower() == "all":
        return list(SUPPORTED)
    for tool in SUPPORTED:
        if tool.lower() == checker.lower():
            return [tool]
    raise ValueError(f"Unknown checker {checker!r}. Choose polygon, verieql, qed or all.")


def executable(command):
    path = shutil.which(str(command))
    if not path:
        raise ValueError(f"Executable not found: {command}. See README.md for setup.")
    return str(Path(path).absolute())


def runtime(tool, variant):
    suffix = "-fixed" if variant == "fixed" else ""
    bundled = ROOT / "checkers" / (tool.lower() + suffix)
    root = Path(os.environ.get("SCHEMASCOPE_CHECKER_DIR") or bundled).resolve()
    entrypoint = {
        "polygon": "polygon/environment.py",
        "veriEQL": "environment.py",
        "qed": "prover/target/release/qed-prover",
    }[tool]
    if not (root / entrypoint).is_file():
        raise ValueError(f"Missing checker file: {root / entrypoint}")
    python = os.environ.get("PYTHON") or sys.executable
    settings = {"checker_dir": str(root)}
    if tool == "veriEQL":
        python = os.environ.get("VERIEQL_PY") or ROOT / ".venv-verieql/bin/python"
    elif tool == "qed":
        executable(root / entrypoint)
        if not any((root / "parser/target").glob("*jar-with-dependencies.jar")):
            raise ValueError(f"Missing QED parser jar in {root / 'parser/target'}")
        default = "/opt/homebrew/opt/openjdk@25/bin/java"
        settings["java"] = executable(os.environ.get("QED_JAVA") or shutil.which(default) or "java")
    return executable(python), settings


def validate_cases(cases):
    seen = set()
    for case in cases:
        key = case["id"]
        if not isinstance(key, str) or not key or key in seen:
            raise ValueError(f"Invalid or duplicate benchmark ID: {key!r}")
        seen.add(key)
        if case["label"] not in ("EQ", "NEQ"):
            raise ValueError(f"{key} has no certified EQ/NEQ label")
        if not isinstance(case["sql"], list) or len(case["sql"]) != 2 or not all(
            isinstance(q, str) and q.strip() for q in case["sql"]
        ):
            raise ValueError(f"{key} must include two SQL strings")
        c = case["C"]
        if not all(isinstance(c.get(field), dict) for field in ("tables", "domains", "max_rows")):
            raise ValueError(f"{key} requires C.tables, C.domains and C.max_rows")
    if not seen:
        raise ValueError("The benchmark contains no certified cases")


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def stop_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run_worker(job, python):
    with tempfile.TemporaryDirectory(prefix="schemascope-") as folder:
        path = Path(folder) / "job.json"
        path.write_text(json.dumps({**job, "folder": folder}))
        env = dict(os.environ, PYTHONHASHSEED="0", PYTHONDONTWRITEBYTECODE="1")
        start = time.monotonic()
        process = subprocess.Popen(
            [python, str(WORKER), str(path)], cwd=folder, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True, env=env,
        )
        timed_out = False
        try:
            stdout, stderr = process.communicate(timeout=job["budget_sec"])
        except subprocess.TimeoutExpired:
            timed_out = True
            stop_group(process)
            stdout, stderr = process.communicate()
        finally:
            stop_group(process)
        elapsed = time.monotonic() - start
        answers = [line.split("=", 1)[1] for line in stdout.splitlines() if line.startswith("NATIVE_RESULT=")]
        if timed_out:
            answer = {"status": "TIMEOUT", "kind": "timeout", "layer": "outer_watchdog"}
        elif len(answers) == 1:
            answer = json.loads(answers[0])
        else:
            answer = {
                "status": "ERROR", "kind": "crash", "layer": "worker_process",
                "returncode": process.returncode, "stderr_tail": stderr[-4000:],
            }
        return {**answer, "outer_timed_out": timed_out, "wall_sec": round(elapsed, 6), "job_sha256": digest(job)}


def invoke(case, tool, variant, budget, capture_counterexample, interpreter):
    sql, dialect, source, note = prepare_sql(case, tool)
    row = {
        "id": case["id"], "workload": case.get("workload"), "tool": tool, "label": case["label"],
        "dialect": case.get("dialect", "mysql"), "checker_dialect": dialect, "transpiled_from": source,
        "tool_variant": variant, "budget_sec": budget, "C_sha256": digest(case["C"]),
    }
    if sql is None:
        row.update(status="ERROR", kind="unsupported", layer="dialect_translation", error=note)
    else:
        python, settings = interpreter
        job = {
            "id": case["id"], "tool": tool, "C": case["C"], "sql": sql,
            "dialect": adapter_dialect(dialect), "budget_sec": budget,
            "capture_counterexample": capture_counterexample, **settings,
        }
        row.update(run_worker(job, python))
    row["category"] = category(row, case["label"])
    return row


def evaluate(cases, *, checker="all", variant="original", workers=2, budget=10.0, capture_counterexample=False):
    cases = list(cases)
    validate_cases(cases)
    if variant not in VARIANTS or workers < 1 or not math.isfinite(budget) or budget <= 0:
        raise ValueError("Choose original or fixed, positive workers, and a positive finite time budget")
    tools = checker_names(checker)
    if os.environ.get("SCHEMASCOPE_CHECKER_DIR") and len(tools) != 1:
        raise ValueError("SCHEMASCOPE_CHECKER_DIR requires a single checker")
    runtimes = {tool: runtime(tool, variant) for tool in tools}

    def run(task):
        case, tool = task
        return invoke(case, tool, variant, budget, capture_counterexample, runtimes[tool])

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(run, ((case, tool) for case in cases for tool in tools)))
