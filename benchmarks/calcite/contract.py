from __future__ import annotations

import datetime
import re

from schemascope.certification import finite_bench as finite


MAX_STATES = 5000
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9$]*")


def valid_value(kind: str, value) -> bool:
    if kind == "INTEGER":
        return type(value) is int and -(2**31) <= value < 2**31
    if kind == "BOOLEAN":
        return type(value) is bool
    if kind == "DATE":
        return isinstance(value, str) and bool(datetime.date.fromisoformat(value))
    if kind == "TIMESTAMP":
        return isinstance(value, str) and bool(datetime.datetime.fromisoformat(value))
    length = re.fullmatch(r"VARCHAR\(([1-9][0-9]*)\)", kind)
    return bool(length) and isinstance(value, str) and len(value) <= int(length[1])


def validate(scope: dict, expected_size: int) -> None:
    if set(scope) != {"tables", "domains", "max_rows"} or scope["tables"].keys() != scope["max_rows"].keys():
        raise ValueError("Each physical table needs an explicit row bound")
    declared = set()
    for table, spec in scope["tables"].items():
        if not IDENTIFIER.fullmatch(table) or set(spec) != {"columns", "primary_key", "foreign_key"}:
            raise ValueError(f"Invalid table declaration for {table}")
        bound = scope["max_rows"][table]
        if type(bound) is not int or not 0 <= bound <= 2:
            raise ValueError(f"Invalid row bound for {table}")
        key = spec["primary_key"]
        if spec["foreign_key"] or len(key) > 1 or set(key) - spec["columns"].keys():
            raise ValueError("Calcite scopes have at most one scalar key and no foreign keys")
        for name, column in spec["columns"].items():
            ref = f"{table}.{name}"
            declared.add(ref)
            if not IDENTIFIER.fullmatch(name) or type(column["nullable"]) is not bool:
                raise ValueError(f"Invalid column declaration for {ref}")
            domain = scope["domains"][ref]
            if not domain or len({(type(v), v) for v in domain}) != len(domain):
                raise ValueError(f"Missing or repeated values for {ref}")
            if not column["nullable"] and None in domain or name in key and column["nullable"]:
                raise ValueError(f"Inconsistent nullability for {ref}")
            if not any(v is not None for v in domain) or any(
                not valid_value(column["type"], v) for v in domain if v is not None
            ):
                raise ValueError(f"Domain outside the Calcite scalar profile for {ref}")
    if declared != scope["domains"].keys():
        raise ValueError("Domains do not match the declared columns")
    size = finite.estimate_scope(scope, MAX_STATES)["raw_candidate_states"]
    if size != expected_size or size > MAX_STATES:
        raise ValueError(f"Invalid state count {size}, expected {expected_size} within {MAX_STATES}")


def ddl(scope: dict) -> list[str]:
    statements = []
    for table, spec in scope["tables"].items():
        fields = []
        for name, column in spec["columns"].items():
            quoted = finite.quote(name, "mysql")
            kind = column["type"]
            nullability = "" if column["nullable"] else " NOT NULL"
            fields.append(f"{quoted} {kind}{nullability}")
            prefix = "BINARY " if kind.startswith("VARCHAR") else ""
            domain = scope["domains"][f"{table}.{name}"]
            options = ",".join(prefix + finite.literal(v, "mysql") for v in domain if v is not None)
            predicate = f"{prefix}{quoted} IN ({options})"
            if None in domain:
                predicate = f"{quoted} IS NULL OR {predicate}"
            fields.append(f"CHECK ({predicate})")
        if spec["primary_key"]:
            key = finite.quote(spec["primary_key"][0], "mysql")
            fields.append(f"PRIMARY KEY ({key})")
        statements.append(f"CREATE TABLE {finite.quote(table, 'mysql')} ({','.join(fields)})")
    return statements
