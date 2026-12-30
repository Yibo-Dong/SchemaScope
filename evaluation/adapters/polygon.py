import itertools
import logging

from . import exc_info, result
from ..constraints import bound_of, concrete, foreign_keys, native_value, nullable, schema_of, unique_keys


def polygon_extra_constraints(schema):
    out = []
    for table, local, target_table, target in foreign_keys(schema):
        if len(local) != 1:
            raise ValueError('Polygon native FK input supports single-column keys only')
        out.append({'eq': [f'{table}.{local[0]}', f'{target_table}.{target[0]}']})
    for table, columns in unique_keys(schema):
        if all(not nullable(schema, table, col) for col in columns):
            out.append({'distinct': [f'{table}.{col}' for col in columns]})
    return out


def add_polygon_nullable_unique(env, schema):
    from polygon.smt.ast import And, Or, Not, Implies, Neq, Deleted

    facts = []
    for table_name, columns in unique_keys(schema):
        if all(not nullable(schema, table_name, col) for col in columns):
            continue
        table = env.db.find_table_by_name(table_name, env)
        column_ids = [next(c.column_id for c in table if c.column_name.lower() == col.lower())
                      for col in columns]
        for left, right in itertools.combinations(range(table.bound), 2):
            present_and_nonnull = [Not(Deleted(table.table_id, left)), Not(Deleted(table.table_id, right))]
            for col in column_ids:
                present_and_nonnull.extend([Not(env.null(table.table_id, left, col)),
                                           Not(env.null(table.table_id, right, col))])
            facts.append(Implies(And(present_and_nonnull), Or([
                Neq(env.cell(table.table_id, left, col), env.cell(table.table_id, right, col))
                for col in column_ids
            ])))
    if facts:
        env.formulas.append(And(facts), label='ic')
    return len(facts)


def polygon_schema(c):
    schema = []
    for name, table in c["tables"].items():
        row = {"TableName": name, "PKeys": [], "FKeys": [], "Others": []}
        for column, spec in table["columns"].items():
            key = "PKeys" if column in table.get("primary_key", []) else "Others"
            row[key].append({"Name": column, "Type": spec.get("type", "INT")})
        schema.append(row)
    return schema


def polygon_constraints(c):
    facts = []
    for table, spec in c["tables"].items():
        for col, field in spec["columns"].items():
            ref = f"{table}.{col}"
            domain = c["domains"][ref]
            typ = field.get("type", "INT")
            facts.append({"enum": [ref, [native_value(v, typ, "polygon") for v in concrete(domain)]]})
            if not nullable(c, table, col) or None not in domain:
                facts.append({"not_null": ref})
    for table, spec in c["tables"].items():
        if spec.get("primary_key"):
            facts.append({"primary": [f"{table}.{col}" for col in spec["primary_key"]]})
    facts.extend(polygon_extra_constraints(c))
    return facts


def run(job, deadline):
    from polygon.environment import Environment as PolygonEnvironment
    from polygon.logger import logger as polygon_logger

    polygon_logger.setLevel(logging.WARNING)
    c = job["C"]
    q1, q2 = job["sql"]
    if job.get("dialect", "mysql") not in {"mysql", "mariadb"}:
        return result("ERROR", "unsupported", error="Polygon supports the MySQL family only")
    schema = schema_of(c)
    try:
        env = PolygonEnvironment(polygon_schema(c),
                                 polygon_constraints(c),
                                 bound=bound_of(c), time_budget=60)
        add_polygon_nullable_unique(env, schema)
        eq, cex, _, total, ret = env.check(q1, q2, use_precise_encoding=False)
    except NotImplementedError as exc:
        return result("ERROR", "unsupported", exception=exc_info(exc))
    except Exception as exc:
        info = exc_info(exc)
        frontend = info["type"] in {"ParserSyntaxError", "ParseException", "SyntaxError"} or "mo_parsing" in info["module"] \
            or "sql_parser.py" in info["traceback"]
        return result("ERROR", "unresolved" if frontend else "crash", layer="frontend" if frontend else None, exception=info)
    status = ret.get("status")
    if status == "ERR" and eq is None:
        return result("ERROR", "unresolved", layer="encoding", native_status="ERR")
    if status == "TMO":
        return result("TIMEOUT", "timeout", native_status="TMO")
    if eq is True:
        return result("EQ", native_status=status, time_cost=total)
    if eq is False:
        extra = {"counterexample": repr(cex)} if job.get("capture_counterexample") else {}
        return result("NEQ", native_status=status, time_cost=total, **extra)
    return result("UNKNOWN", "unresolved", native_status=status)
