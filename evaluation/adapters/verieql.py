import itertools
import tempfile
from pathlib import Path

from . import exc_info, result
from ..constraints import bound_of, concrete, foreign_keys, native_value, nullable, schema_of, unique_keys


def add_verieql_nullable_in(env, column_ref, values):
    import utils as verieql_utils
    from constants import IntVal, RealVal, Or, And
    from formulas.expressions import FSymbol, FExpressionTuple

    name = column_ref['value'] if isinstance(column_ref, dict) else column_ref
    table = env.databases[name[:name.find('__')]]
    attribute = None
    for attr in table.attributes:
        if attr == name:
            attribute = attr
    tuples = [FExpressionTuple(attribute.NULL(t.SORT), attribute.VALUE(t.SORT)) for t in table.tuples]

    choices = []
    for value in values:
        if isinstance(value, dict) and 'literal' in value:
            choices.append(env._declare_value(FSymbol(value['literal']), register=True))
        elif isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f'Unsupported nullable_in value: {value!r}')
        elif isinstance(value, int):
            choices.append(IntVal(str(value)))
        else:
            choices.append(RealVal(str(value)))

    out = []
    for attr in tuples:
        allowed = verieql_utils.simplify([attr.VALUE == value for value in choices], operator=Or)
        out.append(Or(attr.NULL, allowed))
    fact = verieql_utils.simplify(out, operator=And)
    if fact is not None:
        env.DBMS_facts.append(fact)
    return fact


def add_verieql_constraints(env, constraints):
    for constraint in constraints or []:
        if isinstance(constraint, dict) and 'nullable_in' in constraint:
            column_ref, values = constraint['nullable_in']
            add_verieql_nullable_in(env, column_ref, values)
        else:
            env.add_constraints([constraint])


def add_verieql_integrity(env, schema):
    from constants import And, Or, Not, Implies

    def table(name):
        return env.databases[str(name).upper()]

    def attribute(tab, name):
        return next(attr for attr in tab.attributes if attr == f'{tab.name}__{name.upper()}')

    facts = []
    for table_name, columns in unique_keys(schema):
        tab = table(table_name)
        attrs = [attribute(tab, col) for col in columns]
        for left, right in itertools.combinations(tab.tuples, 2):
            antecedent = [Not(env.DELETED_FUNCTION(left.SORT)), Not(env.DELETED_FUNCTION(right.SORT))]
            for attr in attrs:
                antecedent.extend([Not(attr.NULL(left.SORT)), Not(attr.NULL(right.SORT))])
            facts.append(Implies(And(*antecedent), Or(*[
                attr.VALUE(left.SORT) != attr.VALUE(right.SORT) for attr in attrs
            ])))
    for table_name, local, target_table, target in foreign_keys(schema):
        lhs, rhs = table(table_name), table(target_table)
        left_attrs = [attribute(lhs, col) for col in local]
        right_attrs = [attribute(rhs, col) for col in target]
        for left in lhs.tuples:
            present_nonnull = [Not(env.DELETED_FUNCTION(left.SORT))]
            present_nonnull.extend(Not(attr.NULL(left.SORT)) for attr in left_attrs)
            matches = []
            for right in rhs.tuples:
                match = [Not(env.DELETED_FUNCTION(right.SORT))]
                match.extend(Not(attr.NULL(right.SORT)) for attr in right_attrs)
                match.extend(a.VALUE(left.SORT) == b.VALUE(right.SORT)
                             for a, b in zip(left_attrs, right_attrs))
                matches.append(And(*match))
            facts.append(Implies(And(*present_nonnull), Or(*matches)))
    env.DBMS_facts.extend(facts)
    return len(facts)


def reference(table, column):
    return {'value': f'{table}__{column}'.upper()}


def verieql_native_integrity_constraints(schema, cardinalities):
    if not isinstance(cardinalities, dict):
        cardinalities = {table: cardinalities for table in schema.get('tables', {})}
    constraints = []
    for table, columns in unique_keys(schema):
        if cardinalities.get(table, 0) == 0:
            continue
        if all(not nullable(schema, table, col) for col in columns):
            constraints.append({'primary': [reference(table, col) for col in columns]})
    for table, local, target_table, target in foreign_keys(schema):
        if cardinalities.get(table, 0) == 0 or len(local) != 1:
            continue
        if any(nullable(schema, table, col) for col in local):
            continue
        if any(nullable(schema, target_table, col) for col in target):
            continue
        if cardinalities.get(target_table, 0) == 0:
            constraints.append({'neq': [reference(table, local[0]), reference(table, local[0])]})
        else:
            constraints.append({'foreign': [reference(table, local[0]), reference(target_table, target[0])]})
    return constraints


def verieql_constraints(c):
    out = []
    for table, spec in c["tables"].items():
        for col in spec["columns"]:
            ref = {"value": f"{table}__{col}".upper()}
            typ = spec["columns"][col].get("type", "INT")
            values = [native_value(v, typ, "veriEQL") for v in concrete(c["domains"][f"{table}.{col}"])]
            values = [{"literal": v.upper()} if isinstance(v, str) else v for v in values]
            if nullable(c, table, col) and None in c["domains"][f"{table}.{col}"]:
                out.append({"nullable_in": [ref, values]})
            else:
                out.append({"in": [ref, values]})
                out.append({"not_null": ref})
        pk = spec.get("primary_key") or []
        if pk:
            out.append({"primary": [{"value": f"{table}__{col}".upper()} for col in pk]})
    return out


def nullable_integrity_schema(c):
    tables = {}
    for table, spec in c["tables"].items():
        copy = {k: v for k, v in spec.items() if k not in {"foreign_key", "unique"}}
        copy["unique"] = [u for u in spec.get("unique", [])
                          if any(nullable(schema_of(c), table, col) for col in ([u] if isinstance(u, str) else u))]
        copy["foreign_key"] = [fk for fk in spec.get("foreign_key", [])
                               if any(nullable(schema_of(c), table, col) for col in ([fk[0]] if isinstance(fk[0], str) else fk[0]))
                               or any(nullable(schema_of(c), fk[1], col) for col in ([fk[2]] if isinstance(fk[2], str) else fk[2]))]
        tables[table] = copy
    return {"tables": tables}


VERIEQL_DIALECT = {"mysql": "MYSQL", "mariadb": "MYSQL", "postgresql": "POSTGRESQL", "oracle": "ORACLE"}


def run(job, deadline):
    from constants import DIALECT
    from environment import Environment
    import errors as verieql_errors

    c = job["C"]
    q1, q2 = job["sql"]
    dialect = getattr(DIALECT, VERIEQL_DIALECT.get(job.get("dialect", "mysql"), "MYSQL"))
    simple = {t: {col: s.get("type", "INT") for col, s in spec["columns"].items()} for t, spec in c["tables"].items()}
    constraints = verieql_constraints(c)
    extra_schema = nullable_integrity_schema(c)
    s = bound_of(c)
    checked = []
    sizes = range(1, s + 1) if c["tables"] else [0]
    for size in sizes:
        try:
            with Environment(timer=True, generate_code=bool(job.get("capture_counterexample")),
                             show_counterexample=bool(job.get("capture_counterexample")), dialect=dialect) as env:
                for name, attrs in simple.items():
                    if job.get("capture_counterexample"):
                        env.create_database(attributes={str(a).upper(): t for a, t in attrs.items()},
                                            bound_size=size, name=name.upper())
                    else:
                        env.create_database(attributes=attrs, bound_size=size, name=name)
                add_verieql_constraints(env, constraints)
                native = verieql_native_integrity_constraints(schema_of(c), {t: size for t in c["tables"]})
                if native:
                    env.add_constraints(native)
                add_verieql_integrity(env, extra_schema)
                env.save_checkpoints()
                env.reload_checkpoints()
                with tempfile.TemporaryDirectory(prefix="ss_verieql_") as tmp:
                    outcome = env.analyze(q1, q2, out_file=str(Path(tmp) / "test.py"))
        except Exception as exc:
            info = exc_info(exc)
            checked.append({"size": size, "exception": info["type"]})
            if isinstance(exc, getattr(verieql_errors, "NotEquivalenceError", ())):
                return result("NEQ", checked_sizes=checked)
            if isinstance(exc, TimeoutError):
                return result("TIMEOUT", "timeout", checked_sizes=checked, exception=info)
            if isinstance(exc, (getattr(verieql_errors, "NotSupportedError", ()), NotImplementedError)):
                return result("ERROR", "unsupported", checked_sizes=checked, exception=info)
            if isinstance(exc, getattr(verieql_errors, "UnknownError", ())):
                return result("UNKNOWN", "unresolved", checked_sizes=checked, exception=info)
            if isinstance(exc, SyntaxError) or info["type"] in {"ParseException", "ParserSyntaxError", "SyntaxError"} \
                    or info["module"].startswith("mo_parsing") or info["module"].startswith("mo_sql_parsing"):
                return result("ERROR", "unresolved", layer="frontend", checked_sizes=checked, exception=info)
            return result("ERROR", "crash", checked_sizes=checked, exception=info)
        checked.append({"size": size, "result": outcome})
        if outcome is False:
            extra = {"counterexample": str(getattr(env, "counterexample", None)),
                     "counterexample_sql": getattr(env, "sql_code", None)} if job.get("capture_counterexample") else {}
            return result("NEQ", checked_sizes=checked, **extra)
        if outcome is not True:
            return result("UNKNOWN", "unresolved", checked_sizes=checked)
    if not checked:
        return result("ERROR", "unsupported", error="VeriEQL -s requires a positive bound", checked_sizes=checked)
    return result("EQ", checked_sizes=checked)
