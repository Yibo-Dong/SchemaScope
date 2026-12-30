from __future__ import annotations

from contextlib import closing
from time import perf_counter

import sqlglot

from schemascope.certification import multitable_contract as contract


EXAMPLES = ("mt_sens_2t_not_exists_anti_join", "mt_pc_neq_inner_left")
COMPARE = ("label", "control_group", "tables", "C_sha256", "sql_sha256", "legal_databases", "instances_checked",
           "individual_query_calls", "exhausted", "witness", "witness_legal",
           "witness_query_results", "outer_order_sensitive")


def key(result):
    return result["id"]


def cases(rows):
    schemas = {}
    for row in rows:
        schemas.setdefault(frozenset(row["C"]["tables"]), row["C"])
        yield {name: row[name] for name in ("id", "workload", "dialect", "C", "sql")}
    names = set()
    source = "Parent p"
    for count, (table, alias, join) in enumerate((
        ("Parent", "p", ""),
        ("Child", "c", " JOIN Child c ON c.parent_id=p.id"),
        ("Grandchild", "g", " JOIN Grandchild g ON g.child_id=c.id"),
    ), start=1):
        source += join
        names.add(table)
        yield {
            "id": f"table_count_{count}_count_nonnull_key", "workload": "table_count_cost",
            "C": schemas[frozenset(names)], "tables": count, "dialect": "mysql",
            "sql": [f"SELECT COUNT(*) FROM {source}", f"SELECT COUNT({alias}.id) FROM {source}"],
        }


def _insert(cursor, schema, order, instance):
    for table in order:
        columns = schema["tables"][table]["columns"]
        names = ", ".join(f"`{col}`" for col in columns)
        markers = ", ".join(["%s"] * len(columns))
        statement = f"INSERT INTO `{table}` ({names}) VALUES ({markers})"
        for row in instance[table]:
            cursor.execute(statement, [row[col] for col in columns])


def certify(connection, case):
    schema = contract.validate_contract(case["C"])
    order = contract.table_order(schema)
    ordered = any(sqlglot.parse_one(sql, read="mysql").args.get("order") for sql in case["sql"])
    start = perf_counter()
    legal = list(contract.enumerate_instances(schema))
    enumerated = perf_counter()
    if not legal:
        raise ValueError(f"Empty search space for {case['id']}")

    witness = outputs = None
    load_time = query_time = 0.0
    with closing(connection.cursor()) as cursor:
        try:
            for ddl in contract.create_ddl(schema):
                cursor.execute(ddl)
            ready = perf_counter()
            connection.start_transaction()
            for checked, instance in enumerate(legal, start=1):
                t0 = perf_counter()
                cursor.execute("SAVEPOINT current_instance")
                _insert(cursor, schema, order, instance)
                load_time += perf_counter() - t0
                t0 = perf_counter()
                results = []
                for sql in case["sql"]:
                    cursor.execute(sql)
                    results.append([list(row) for row in cursor.fetchall()])
                query_time += perf_counter() - t0
                t0 = perf_counter()
                cursor.execute("ROLLBACK TO SAVEPOINT current_instance")
                load_time += perf_counter() - t0
                if not contract.compare_results(*results, ordered=ordered):
                    witness, outputs = instance, results
                    break
        finally:
            connection.rollback()
            for name in reversed(order):
                cursor.execute(f"DROP TABLE IF EXISTS `{name}`")

    label = "NEQ" if witness is not None else "EQ"
    evidence = {
        "id": case["id"], "control_group": "table_count_cost" if "tables" in case else "benchmark",
        "tables": case.get("tables"),
        "C_sha256": contract.fingerprint(schema), "sql_sha256": contract.fingerprint(case["sql"]),
        "label": f"{label}_C", "legal_databases": len(legal), "instances_checked": checked,
        "individual_query_calls": 2 * checked, "exhausted": witness is None and checked == len(legal),
        "witness": witness, "witness_legal": None if witness is None else not contract.violations(schema, witness),
        "witness_query_results": outputs, "outer_order_sensitive": ordered,
        "enumeration_sec": enumerated - start, "DDL_setup_sec": ready - enumerated,
        "database_load_and_rollback_sec": load_time, "query_execution_and_fetch_sec": query_time,
        "total_sec": perf_counter() - start,
    }
    if case["workload"] == "table_count_cost":
        return None, evidence
    item = {**case, "label": label, "instances_checked": checked}
    if witness is not None:
        item["witness"] = {"tables": witness}
    return item, evidence
