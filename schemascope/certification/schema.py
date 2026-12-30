from __future__ import annotations

from dataclasses import dataclass

from ..models import BoundedColumn, BoundedDomain, BoundedTable


@dataclass(frozen=True)
class DomainBuildConfig:
    max_rows_per_table: int = 2
    max_values_per_column: int = 4
    include_null_for_nullable: bool = True
    max_instances: int = 10_000
    max_tables: int = 1

    def __post_init__(self):
        if self.max_rows_per_table < 0:
            raise ValueError("Row bounds must be nonnegative")
        if min(self.max_instances, self.max_tables, self.max_values_per_column) < 1:
            raise ValueError("Instance, table and value limits must be positive")


def _constraints(declarations, config):
    domains, required = {}, set()
    if not isinstance(declarations, list):
        raise ValueError("constraints must be a list")
    for entry in declarations:
        if not isinstance(entry, dict) or len(entry) != 1:
            raise ValueError(f"Expected one constraint per declaration: {entry}")
        if "not_null" in entry and isinstance(entry["not_null"], str):
            required.add(entry["not_null"])
            continue
        if "in" not in entry:
            raise ValueError(f"Unsupported constraint: {entry}")
        ref, values = entry["in"]
        if ref in domains:
            raise ValueError(f"Repeated finite domain for {ref}")
        if not isinstance(values, list) or not values or len(set(values)) != len(values):
            raise ValueError(f"Expected distinct values in a nonempty domain for {ref}")
        if sum(v is not None for v in values) > config.max_values_per_column:
            raise ValueError(f"Domain for {ref} exceeds {config.max_values_per_column} concrete values")
        domains[ref] = tuple(values)
    return domains, required


def domain_from_instance(record: dict, config: DomainBuildConfig | None = None) -> BoundedDomain:
    config = config or DomainBuildConfig()
    schema = record.get("schema")
    if not isinstance(schema, dict) or set(schema) != {"tables"}:
        raise ValueError("Expected a schema containing its declared tables")
    tables = schema["tables"]
    if not isinstance(tables, dict) or not 1 <= len(tables) <= config.max_tables:
        raise ValueError(f"Expected between 1 and {config.max_tables} tables")
    domains, required = _constraints(record.get("constraints"), config)
    bounded = []
    for name, table in tables.items():
        if not isinstance(table, dict) or set(table) - {"columns", "primary_key"}:
            raise ValueError(f"Expected columns and an optional primary key for {name}")
        spec = table.get("columns")
        if not isinstance(spec, dict) or not spec:
            raise ValueError(f"Missing columns for {name}")
        key = tuple(table.get("primary_key", []))
        if len(key) > 1 or set(key) - spec.keys():
            raise ValueError(f"Expected an optional single-column primary key for {name}")
        columns = []
        for column, metadata in spec.items():
            ref = f"{name}.{column}"
            if not isinstance(metadata, dict) or set(metadata) != {"type", "nullable"}:
                raise ValueError(f"Declare type and nullability for {ref}")
            if not isinstance(metadata["nullable"], bool) or not isinstance(metadata["type"], str):
                raise ValueError(f"Invalid column declaration for {ref}")
            if ref not in domains:
                raise ValueError(f"Missing finite domain for {ref}")
            values = domains.pop(ref)
            nullable = metadata["nullable"] and column not in key and ref not in required
            required.discard(ref)
            if not nullable and None in values:
                raise ValueError(f"NULL in a required column domain for {ref}")
            if nullable and config.include_null_for_nullable and None not in values:
                values += (None,)
            columns.append(BoundedColumn(column, metadata["type"], values, nullable))
        bounded.append(BoundedTable(name, tuple(columns), key, config.max_rows_per_table))

    if domains or required:
        raise ValueError(f"Constraints on undeclared columns: {sorted(set(domains) | required)}")
    return BoundedDomain(tuple(bounded), record["dialect"], f"bounded_domain_{record.get('id', 'unknown')}")
