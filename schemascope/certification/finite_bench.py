from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from math import prod

from .enumeration import enumerate_table_instances, estimate_table_instances, table_from_schema
from .multitable_contract import table_order


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


def table_state_count(scope: dict, table: str, limit: int | None = None) -> int:
    return estimate_table_instances(table_from_schema(scope, table), limit)


def estimate_scope(scope: dict, limit: int | None = None) -> dict:
    counts = {table: table_state_count(scope, table, limit) for table in scope["tables"]}
    return {
        "per_table_states": counts,
        "raw_candidate_states": prod(counts.values()),
        "estimate_is_capped": limit is not None and any(n > limit for n in counts.values()),
    }


def enumerate_instances(scope: dict) -> Iterator[dict]:
    order = table_order(scope)
    states = {
        t: list(enumerate_table_instances(table_from_schema(scope, t)))
        for t in order
    }

    def extend(index, instance):
        if index == len(order):
            yield dict(instance)
            return
        table = order[index]
        keys = scope["tables"][table].get("foreign_key", [])
        for rows in states[table]:
            if all(
                row[col] is None or row[col] in {p[key] for p in instance[parent]}
                for col, parent, key in keys
                for row in rows
            ):
                instance[table] = rows
                yield from extend(index + 1, instance)
        instance.pop(table, None)

    yield from extend(0, {})


def quote(name: str, dialect: str) -> str:
    if dialect == "mysql":
        return "`" + name.replace("`", "``") + "`"
    return '"' + name.lower().replace('"', '""') + '"'


def literal(value, dialect: str, mysql_no_backslash: bool = False) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if dialect == "postgres":
        return "E'" + value.replace("\\", "\\\\").replace("'", "''") + "'"
    if not mysql_no_backslash:
        value = value.replace("\\", "\\\\")
    return "'" + value.replace("'", "''") + "'"


def load_sql(scope: dict, instance: dict, dialect: str, mysql_no_backslash: bool = False) -> list[str]:
    order = table_order(scope)
    statements = ["DELETE FROM " + quote(t, dialect) for t in reversed(order)]
    for table in order:
        if not instance[table]:
            continue
        columns = scope["tables"][table]["columns"]
        records = []
        for row in instance[table]:
            values = (literal(row[col], dialect, mysql_no_backslash) for col in columns)
            records.append("(" + ",".join(values) + ")")
        statements.append("INSERT INTO " + quote(table, dialect) + " VALUES " + ",".join(records))
    return statements


def _mysql_scalar_any_value(node) -> bool:
    from sqlglot import exp

    owner = node.find_ancestor(exp.Select)
    if owner is None or owner.args.get("group") is not None or owner.args.get("having") is not None:
        return False
    if node.find_ancestor(exp.Window) is not None:
        return False
    return not any(
        aggregate.find_ancestor(exp.Select) is owner and not isinstance(aggregate, exp.AnyValue)
        for aggregate in owner.find_all(exp.AggFunc)
    )


def validate_queries(queries, dialect, scope):
    import sqlglot
    from sqlglot import exp

    excluded = {
        "rand", "random", "uuid", "currenttimestamp", "currentdate", "currenttime", "now",
        "rownumber", "ntile", "firstvalue", "lastvalue", "lag", "lead", "anyvalue", "arrayagg",
        "groupconcat", "stringagg", "listagg", "jsonarrayagg", "jsonobjectagg", "minby", "maxby",
    }
    declared = {t.upper() for t in scope["tables"]}
    for query in queries:
        trees = sqlglot.parse(query, read=dialect)
        if len(trees) != 1 or not isinstance(trees[0], exp.Query):
            raise ValueError("Each input must be one query")
        tree = trees[0]
        ctes = {n.alias_or_name.upper() for n in tree.find_all(exp.CTE)}
        for table in tree.find_all(exp.Table):
            if table.db or table.catalog or table.name.upper() not in declared | ctes:
                raise ValueError(f"Table outside the declared schema: {table}")
        if any(str(node.args.get("kind")).upper() == "ROWS" for node in tree.find_all(exp.WindowSpec)):
            raise ValueError("ROWS frames can depend on the order of ties")
        if any(tree.find_all(exp.Limit, exp.Offset, exp.Fetch)):
            raise ValueError("The bag profile excludes LIMIT, FETCH and OFFSET")
        for node in tree.walk():
            name = node.name.lower() if isinstance(node, exp.Anonymous) else node.key.lower()
            if name == "anyvalue" and dialect == "mysql" and _mysql_scalar_any_value(node):
                continue
            if name in excluded:
                raise ValueError(f"Potentially volatile or tie-sensitive operator: {name}")
