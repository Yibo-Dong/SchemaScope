import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
DBS = ("mysql", "mariadb", "postgres", "duckdb", "sqlite")
WINDOW = "atomic_eq_window_first_limit"
DIVISION = ("atomic_neq_avg_min_max_midpoint", "atomic_neq_avg_sum_over_count_nullable")


def load(db):
    records = {}
    with (ROOT / "benchmarks" / f"{db}.jsonl").open() as f:
        for x in map(json.loads, f):
            key = x["id"].removesuffix("__" + db)
            if key in records or x["label"] not in ("EQ", "NEQ"):
                raise ValueError((db, key))
            records[key] = (x["label"].lower(), json.dumps(x["C"], sort_keys=True),
                            x["sql"][0], x["sql"][1], x.get("witness"))
    return records


def audit():
    suites = [load(db) for db in DBS]
    common = set.intersection(*(set(s) for s in suites))
    differences, identical = [], 0
    for key in sorted(common):
        group = [s[key] for s in suites]
        if len({x[1] for x in group}) != 1:
            raise ValueError(f"Different domains for {key}")
        same = len({x[2:4] for x in group}) == 1
        identical += same
        labels = tuple(x[0] for x in group)
        if len(set(labels)) == 1:
            continue
        family = re.sub(r"_s\d+$", "", key)
        if not same or family not in (*DIVISION, WINDOW):
            raise ValueError(f"Unexpected disagreement for {key}")
        if family == WINDOW:
            expected = ("eq", "eq", "eq", "neq", "eq")
            witness = group[3][4]["tables"]
            if witness != {"T": []}:
                raise ValueError(f"Unexpected window witness for {key}")
        else:
            expected = ("eq", "eq", "neq", "eq", "neq")
            witness = group[4][4]["tables"]
            if group[2][4]["tables"] != witness:
                raise ValueError(f"Different division witnesses for {key}")
        if labels != expected:
            raise ValueError((key, labels))
        differences.append(dict(pair_id=key, family=family, **dict(zip(DBS, labels)),
                                q1=group[0][2], q2=group[0][3], domain=group[0][1],
                                witness=json.dumps(witness, sort_keys=True)))
    return len(common), identical, differences


def replay(rows):
    sys.path.insert(0, str(ROOT))
    from schemascope.certification import engines as b
    from schemascope.models import BoundedColumn, BoundedTable, BoundedDomain
    import duckdb
    import sqlite3
    if duckdb.__version__ != "1.5.4":
        raise RuntimeError("The RQ5 reference version is duckdb==1.5.4")
    connections = {"duckdb": duckdb.connect(":memory:"), "sqlite": sqlite3.connect(":memory:")}
    for row in rows:
        schema = json.loads(row["domain"])
        domain = BoundedDomain(tuple(
            BoundedTable(name, tuple(
                BoundedColumn(key, col["type"], tuple(schema["domains"][f"{name}.{key}"]), col["nullable"])
                for key, col in spec["columns"].items()
            ), tuple(spec.get("primary_key", [])), schema["max_rows"][name])
            for name, spec in schema["tables"].items()))
        db = connections["duckdb"]
        for engine, conn in connections.items():
            b._create_tables(conn, domain, engine)
            b._load_instance(conn, domain, json.loads(row["witness"]), engine)
            pair = [b._run_query(conn, row[q]) for q in ("q1", "q2")]
            row[engine + "_result"] = json.dumps(pair)
            b._drop_tables(conn, domain, engine)
        if row["family"] == WINDOW:
            db.execute("PRAGMA disable_optimizer")
            try:
                b._create_tables(db, domain, "duckdb")
                control = [b._run_query(db, row[q]) for q in ("q1", "q2")]
                row["control"] = "DuckDB optimizer disabled"
                expected = ([[[None]], []], [[], []], [[], []])
                b._drop_tables(db, domain, "duckdb")
            finally:
                db.execute("PRAGMA enable_optimizer")
        else:
            conn = connections["sqlite"]
            b._create_tables(conn, domain, "sqlite")
            b._load_instance(conn, domain, json.loads(row["witness"]), "sqlite")
            control = [b._run_query(conn, q) for q in (row["q1"], row["q2"].replace(" / ", " * 1.0 / "))]
            row["control"] = "SQLite floating-point division"
            expected = ([[[-0.5]], [[-0.5]]], [[[-0.5]], [[0]]], [[[-0.5]], [[-0.5]]])
            b._drop_tables(conn, domain, "sqlite")
        row["control_result"] = json.dumps(control)
        if (json.loads(row["duckdb_result"]), json.loads(row["sqlite_result"]), control) != expected:
            raise ValueError(row)
    for conn in connections.values():
        conn.close()


if __name__ == "__main__":
    total, identical, rows = audit()
    print(total, "matched,", identical, "identical SQL,", total - len(rows), "agree")
    print(Counter(x["family"] for x in rows))
    replay(rows)
    path = ROOT / "output/reports/cross_engine_witnesses.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(len(rows), "witnesses verified in", path)
