from __future__ import annotations

import re

import sqlglot
from sqlglot import exp

from schemascope.certification import finite_bench as finite

from .contract import MAX_STATES


def literals(sql: str):
    numbers, strings = [], []
    try:
        trees = sqlglot.parse(sql, read="mysql")
    except sqlglot.errors.SqlglotError:
        return [], []
    for tree in trees:
        for node in tree.find_all(exp.Literal):
            if node.is_string:
                strings.append(node.this)
            elif re.fullmatch(r"[0-9]+", node.this):
                n = int(node.this)
                numbers.append(-n if isinstance(node.parent, exp.Neg) else n)
    return numbers, strings


def representatives(kind, numbers, strings):
    if kind == "INTEGER":
        candidates = [v for n in numbers if -(2**31) < n < 2**31 - 1 for v in (n, n - 1, n + 1)]
        return 0, candidates + [1, -1]
    if kind.startswith("VARCHAR"):
        width = int(kind[8:-1])
        return "A", [s for s in strings if len(s) <= width] + ["B"]
    if kind == "BOOLEAN":
        return False, [True]
    if kind == "DATE":
        return "2000-01-01", ["2000-01-02"]
    if kind == "TIMESTAMP":
        return "2000-01-01 00:00:00", ["2000-01-02 00:00:00"]
    raise ValueError(f"Unsupported Calcite column type {kind}")


def build(tables: dict, converter_sql: list[str]) -> dict:
    sql = ";".join(converter_sql)
    numbers, strings = literals(sql)
    domains, proposals = {}, {}
    bounds = {table: 2 for table in tables}
    scope = {"tables": tables, "domains": domains, "max_rows": bounds}
    for table, spec in tables.items():
        for name, column in spec["columns"].items():
            ref = f"{table}.{name}"
            seed, choices = representatives(column["type"], numbers, strings)
            values = [seed] + ([None] if column["nullable"] else [])
            if name in spec["primary_key"]:
                if column["nullable"] or column["type"] != "INTEGER":
                    raise ValueError(f"Expected a non-null integer key for {ref}")
                values = [0, 1]
            domains[ref] = values
            proposals[ref] = [v for v in dict.fromkeys(choices) if v not in values]

    def too_large():
        return finite.estimate_scope(scope, MAX_STATES)["raw_candidate_states"] > MAX_STATES

    while too_large():
        eligible = [name for name in tables if bounds[name] == 2]
        if not eligible:
            raise ValueError("Minimal null-preserving scope exceeds the declared state cap")
        largest = max(eligible, key=lambda name: finite.table_state_count(scope, name, MAX_STATES))
        bounds[largest] = 1

    def mentions(ref):
        name = re.escape(ref.split(".")[1])
        return len(re.findall(rf"(?i)(?<![A-Za-z_0-9$]){name}(?![A-Za-z_0-9$])", sql))

    order = sorted(proposals, key=mentions, reverse=True)
    for _ in range(2):
        for ref in order:
            if not proposals[ref] or len(domains[ref]) >= 3:
                continue
            domains[ref].append(proposals[ref].pop(0))
            if too_large():
                domains[ref].pop()
    return scope
