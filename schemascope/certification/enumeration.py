from __future__ import annotations

from itertools import combinations, combinations_with_replacement, product
from math import comb, prod
from typing import Iterator

from ..models import BoundedColumn, BoundedDomain, BoundedTable


def table_from_schema(schema: dict, name: str) -> BoundedTable:
    spec = schema["tables"][name]
    columns = tuple(
        BoundedColumn(col, metadata["type"], tuple(schema["domains"][f"{name}.{col}"]), metadata["nullable"])
        for col, metadata in spec["columns"].items()
    )
    return BoundedTable(name, columns, tuple(spec.get("primary_key", ())), schema["max_rows"][name])


def cardinalities(table: BoundedTable) -> Iterator[int]:
    if len(table.primary_key) > 1:
        raise ValueError("Enumeration requires a scalar primary key or a keyless table")
    if table.primary_key:
        key = table.primary_key[0]
        nkeys = len(table.column(key).values)
        payloads = prod(len(c.values) for c in table.columns if c.name != key)
        for size in range(min(nkeys, table.max_rows) + 1):
            yield comb(nkeys, size) * payloads**size
    else:
        choices = prod(len(c.values) for c in table.columns)
        for size in range(table.max_rows + 1):
            yield comb(choices + size - 1, size)


def estimate_table_instances(table: BoundedTable, limit: int | None = None) -> int:
    total = 0
    for count in cardinalities(table):
        total += count
        if limit is not None and total > limit:
            return limit + 1
    return total


def estimate_instances(domain: BoundedDomain) -> int:
    return prod(estimate_table_instances(table) for table in domain.tables)


def enumerate_table_instances(table: BoundedTable) -> Iterator[list[dict]]:
    if len(table.primary_key) > 1:
        raise ValueError("Enumeration requires a scalar primary key or a keyless table")
    yield []
    if not table.max_rows:
        return
    if table.primary_key:
        key = table.primary_key[0]
        keys = table.column(key).values
        payload = [c for c in table.columns if c.name != key]
        names = [c.name for c in payload]
        choices = list(product(*(c.values for c in payload)))
        for size in range(1, min(table.max_rows, len(keys)) + 1):
            for selected in combinations(keys, size):
                for values in product(choices, repeat=size):
                    yield [{key: k, **dict(zip(names, v))} for k, v in zip(selected, values)]
    else:
        names = [c.name for c in table.columns]
        rows = list(product(*(c.values for c in table.columns)))
        for size in range(1, table.max_rows + 1):
            for selected in combinations_with_replacement(rows, size):
                yield [dict(zip(names, row)) for row in selected]


def enumerate_instances(domain: BoundedDomain) -> Iterator[dict[str, list[dict]]]:
    if len(domain.tables) == 1:
        table = domain.tables[0]
        for state in enumerate_table_instances(table):
            yield {table.name: state}
        return
    names = [t.name for t in domain.tables]
    for states in product(*(enumerate_table_instances(t) for t in domain.tables)):
        yield dict(zip(names, states))
