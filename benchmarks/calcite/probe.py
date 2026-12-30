from __future__ import annotations

import datetime
import json
import os
import select
import subprocess
from collections import Counter
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path


HERE = Path(__file__).resolve().parent


def mysql_value(value):
    if value is None:
        return ("null",)
    if isinstance(value, (int, float, Decimal)):
        return ("numeric", Decimal(int(value) if isinstance(value, bool) else str(value)))
    if isinstance(value, datetime.datetime):
        return ("timestamp", value.isoformat(sep=" "))
    if isinstance(value, datetime.date):
        return ("date", value.isoformat())
    return ("text", str(value))


def jdbc_value(value, jdbc_type):
    if value is None:
        return ("null",)
    if jdbc_type in (-7, 16):
        return ("numeric", Decimal(int(value.lower() == "true")))
    if jdbc_type in (-6, -5, 2, 3, 4, 5, 6, 7, 8):
        return ("numeric", Decimal(value))
    if jdbc_type == 91:
        return ("date", datetime.date.fromisoformat(value).isoformat())
    if jdbc_type == 93:
        return ("timestamp", datetime.datetime.fromisoformat(value).isoformat(sep=" "))
    return ("text", value)


def mysql_bag(rows):
    return Counter(tuple(mysql_value(v) for v in row) for row in rows)


def jdbc_bag(result):
    return Counter(tuple(jdbc_value(v, t) for v, t in zip(row, result["types"], strict=True))
                   for row in result["rows"])


@contextmanager
def open_probe(log: Path):
    java = os.environ.get("SCHEMASCOPE_CALCITE_JAVA", "java")
    classpath = os.pathsep.join(str(HERE / p) for p in ("harness/classes", "dependencies/jars/*"))
    cmd = [java, "-Xmx384m", "-cp", classpath, "CalciteSourceProbe"]
    with log.open("w") as err, subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, text=True, bufsize=1
    ) as proc:
        def request(**message):
            print(json.dumps(message), file=proc.stdin, flush=True)
            if not select.select([proc.stdout], [], [], 30)[0]:
                raise TimeoutError("Calcite JDBC request exceeded 30 seconds")
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError(f"Calcite stopped unexpectedly. See {log}")
            return json.loads(line)

        try:
            yield request
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
