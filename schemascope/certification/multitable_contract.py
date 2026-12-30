from __future__ import annotations

import collections
import copy
import decimal
import hashlib
import itertools
import json
import re
from typing import Any, Iterator

from .enumeration import enumerate_table_instances, table_from_schema


def fingerprint(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _check_fields(value: dict, allowed: set[str], context: str) -> None:
    unexpected = set(value) - allowed
    if unexpected:
        raise ValueError(f"Unsupported {context} declarations: {sorted(unexpected)}")


def table_order(contract: dict) -> list[str]:
    order, visiting, done = [], set(), set()

    def visit(name: str) -> None:
        if name in visiting:
            raise ValueError("Cyclic FK is outside the selected multi-table contract")
        if name in done:
            return
        visiting.add(name)
        for _, parent, _ in contract["tables"][name].get("foreign_key", []):
            visit(parent)
        visiting.remove(name)
        done.add(name)
        order.append(name)

    for name in contract["tables"]:
        visit(name)
    return order


def validate_contract(contract: dict) -> dict:
    c = copy.deepcopy(contract)
    _check_fields(c, {"tables", "domains", "max_rows", "integrity"}, "contract")
    if not all(isinstance(c.get(key), dict) for key in ("tables", "domains", "max_rows")) or not c["tables"]:
        raise ValueError("This profile requires explicit tables, finite domains and per-table max_rows")
    names = list(c["tables"])
    if len({name.upper() for name in names}) != len(names):
        raise ValueError("Case-colliding physical table names")
    if set(c["max_rows"]) != set(names):
        raise ValueError("Row bounds must name exactly the physical tables")
    domain_refs = set()
    for name, table in c["tables"].items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name):
            raise ValueError(f"Identifier outside selected multi-table profile: {name}")
        _check_fields(table, {"columns", "primary_key", "foreign_key", "unique"}, f"table {name}")
        columns = table.get("columns")
        if not isinstance(columns, dict) or not columns:
            raise ValueError(f"Explicit physical columns required: {name}")
        if len({col.upper() for col in columns}) != len(columns):
            raise ValueError(f"Case-colliding columns: {name}")
        bound = c["max_rows"][name]
        if type(bound) is not int or bound < 0:
            raise ValueError(f"Nonnegative integer row bound required: {name}")
        pk = table.get("primary_key", [])
        if not isinstance(pk, list) or len(pk) > 1 or any(col not in columns for col in pk):
            raise ValueError(f"Selected multi-table profile supports an optional scalar PK: {name}")
        for col, spec in columns.items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", col):
                raise ValueError(f"Unsupported column identifier: {name}.{col}")
            _check_fields(spec, {"type", "nullable"}, f"column {name}.{col}")
            typ = spec.get("type", "").upper()
            text = re.fullmatch(r"VARCHAR\(([1-9][0-9]*)\)", typ)
            if typ not in {"INT", "INTEGER"} and not text:
                raise ValueError(f"Type outside selected multi-table profile: {name}.{col} {typ}")
            if type(spec.get("nullable")) is not bool:
                raise ValueError(f"Explicit Boolean nullable flag required: {name}.{col}")
            ref = f"{name}.{col}"
            domain_refs.add(ref)
            values = c["domains"].get(ref)
            if not isinstance(values, list) or not values:
                raise ValueError(f"Explicit nonempty finite domain required: {ref}")
            if len({(type(v).__name__, json.dumps(v)) for v in values}) != len(values):
                raise ValueError(f"Duplicate domain member: {ref}")
            for value in values:
                if value is None:
                    if not spec["nullable"] or col in pk:
                        raise ValueError(f"NULL in non-null/PK domain: {ref}")
                elif text:
                    if not isinstance(value, str) or len(value) > int(text[1]):
                        raise ValueError(f"Value outside declared VARCHAR type: {ref}")
                elif type(value) is not int or not -(2**31) <= value < 2**31:
                    raise ValueError(f"Value outside MySQL signed INT: {ref}")
            if col in pk and (spec["nullable"] or text):
                raise ValueError(f"Selected multi-table PK must be a non-null integer: {ref}")
        for unique in table.get("unique", []):
            if not isinstance(unique, list) or not unique or len(set(unique)) != len(unique) or any(col not in columns for col in unique):
                raise ValueError(f"Invalid UNIQUE declaration: {name} {unique}")
            if any(columns[col]["type"].upper().startswith("VARCHAR") for col in unique):
                raise ValueError("Text UNIQUE requires a separate collation contract")
    if set(c["domains"]) != domain_refs:
        raise ValueError("Finite domains must name exactly the declared columns")
    for name, table in c["tables"].items():
        for key in table.get("foreign_key", []):
            if not isinstance(key, list) or len(key) != 3 or not all(isinstance(x, str) for x in key):
                raise ValueError(f"Selected multi-table profile supports scalar FKs: {key}")
            col, parent, target = key
            if col not in table["columns"] or parent not in c["tables"] or target not in c["tables"][parent]["columns"]:
                raise ValueError(f"Invalid FK reference: {name} {key}")
            if c["tables"][parent].get("primary_key") != [target]:
                raise ValueError("Selected multi-table FK must reference its parent's scalar PK")
            if table["columns"][col]["type"].upper() not in {"INT", "INTEGER"}:
                raise ValueError("Selected multi-table FK must have integer type")
    table_order(c)
    allowed_annotations = set()
    for name, table in c['tables'].items():
        pk = table.get('primary_key', [])
        if pk:
            allowed_annotations.add(f'{name}.{pk[0]} PRIMARY KEY')
        for col, parent, target in table.get('foreign_key', []):
            if not table['columns'][col]['nullable']:
                allowed_annotations.add(f'{name}.{col} NOT NULL REFERENCES {parent}({target})')
            elif [col] in table.get('unique', []):
                allowed_annotations.add(f'{name}.{col} NULLABLE UNIQUE REFERENCES {parent}({target})')
                allowed_annotations.add(f'multiple {name}.{col} NULL values are legal')
    annotations = c.get('integrity', [])
    if not isinstance(annotations, list) or any(not isinstance(item, str) or item not in allowed_annotations for item in annotations):
        raise ValueError('Unmapped or inconsistent integrity annotation')
    return c


def table_pk_candidates(c: dict, name: str) -> Iterator[list[dict]]:
    table = table_from_schema(c, name)
    for state in enumerate_table_instances(table):
        yield [{col.name: row[col.name] for col in table.columns} for row in state]


def violations(c: dict, instance: dict) -> list[str]:
    errors = []
    if set(instance) != set(c["tables"]):
        return ["physical_tables"]
    for name, table in c["tables"].items():
        rows = instance[name]
        if len(rows) > c["max_rows"][name]:
            errors.append(f"row_bound:{name}")
        malformed = False
        for row in rows:
            if set(row) != set(table["columns"]):
                errors.append(f"columns:{name}")
                malformed = True
                continue
            for col, spec in table["columns"].items():
                ref, value = f"{name}.{col}", row[col]
                if value is None and not spec["nullable"]:
                    errors.append(f"not_null:{ref}")
                if not any(type(value) is type(allowed) and value == allowed for allowed in c["domains"][ref]):
                    errors.append(f"domain:{ref}")
        if malformed:
            continue
        pk = table.get("primary_key", [])
        if pk:
            values = [tuple(row[col] for col in pk) for row in rows]
            if any(None in value for value in values) or len(set(values)) != len(values):
                errors.append(f"primary:{name}")
        for unique in table.get("unique", []):
            values = [tuple(row[col] for col in unique) for row in rows if all(row[col] is not None for col in unique)]
            if len(set(values)) != len(values):
                errors.append(f"unique:{name}.{'/'.join(unique)}")
        for col, parent, target in table.get("foreign_key", []):
            if any(target not in row for row in instance[parent]):
                errors.append(f"parent_columns:{parent}")
                continue
            keys = {row[target] for row in instance[parent] if row[target] is not None}
            if any(row[col] is not None and row[col] not in keys for row in rows):
                errors.append(f"foreign:{name}.{col}")
    return sorted(set(errors))


def enumerate_instances(c: dict) -> Iterator[dict]:
    order = table_order(c)
    candidates = {name: list(table_pk_candidates(c, name)) for name in order}
    for selected in itertools.product(*(candidates[name] for name in order)):
        instance = dict(zip(order, selected))
        if not violations(c, instance):
            yield instance


def create_ddl(c: dict) -> list[str]:
    def quoted(name: str) -> str:
        return "`" + name.replace("`", "``") + "`"

    def literal(value: Any) -> str:
        if type(value) is int:
            return str(value)
        return "'" + value.replace("\\", "\\\\").replace("'", "''") + "'"

    statements = []
    for name in table_order(c):
        table, parts = c["tables"][name], []
        for col, spec in table["columns"].items():
            ref, column = f"{name}.{col}", quoted(col)
            values = c["domains"][ref]
            nullable = spec["nullable"] and None in values and col not in table.get("primary_key", [])
            parts.append(f"{column} {spec['type']}" + ("" if nullable else " NOT NULL"))
            concrete = [value for value in values if value is not None]
            if concrete:
                binary = spec["type"].upper().startswith("VARCHAR")
                prefix = "BINARY " if binary else ""
                test = f"{prefix}{column} IN (" + ", ".join(prefix + literal(value) for value in concrete) + ")"
                if nullable:
                    test = f"{column} IS NULL OR {test}"
            else:
                test = f"{column} IS NULL"
            parts.append(f"CHECK ({test})")
        if table.get("primary_key"):
            parts.append("PRIMARY KEY (" + ", ".join(quoted(col) for col in table["primary_key"]) + ")")
        for unique in table.get("unique", []):
            parts.append("UNIQUE (" + ", ".join(quoted(col) for col in unique) + ")")
        for col, parent, target in table.get("foreign_key", []):
            parts.append(f"FOREIGN KEY ({quoted(col)}) REFERENCES {quoted(parent)} ({quoted(target)})")
        statements.append(f"CREATE TABLE {quoted(name)} (" + ", ".join(parts) + ") ENGINE=InnoDB")
    return statements


def _value_key(value: Any) -> tuple:
    if value is None:
        return ("null",)
    if isinstance(value, (int, decimal.Decimal)) and not isinstance(value, bool):
        return ("number", decimal.Decimal(value).normalize())
    if isinstance(value, bytes):
        return ("bytes", value.hex())
    return (type(value).__name__, value)


def compare_results(left: list, right: list, *, ordered: bool = False) -> bool:
    lrows = [tuple(_value_key(value) for value in row) for row in left]
    rrows = [tuple(_value_key(value) for value in row) for row in right]
    return lrows == rrows if ordered else collections.Counter(lrows) == collections.Counter(rrows)
