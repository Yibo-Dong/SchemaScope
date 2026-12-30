from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, NotRequired, TypedDict


class CandidatePair(TypedDict):
    id: str
    dialect: str
    q1: str
    q2: str
    schema: dict
    constraints: list[dict]
    features: NotRequired[list[str]]
    generation_target_classes: NotRequired[list[str]]
    generation_rule_families: NotRequired[list[str]]
    generation_target_class: NotRequired[str]
    generation_rule_family: NotRequired[str]
    generation_parameters: NotRequired[dict]
    rule: NotRequired[str]


class ConstrainedSchema(TypedDict):
    tables: dict
    domains: dict[str, list]
    max_rows: dict[str, int]


class BenchmarkItem(TypedDict):
    id: str
    workload: str
    label: Literal["EQ", "NEQ"]
    C: ConstrainedSchema
    sql: list[str]
    dialect: str
    features: list[str]
    instances_checked: int
    generation_target_class: NotRequired[str]
    generation_target_classes: NotRequired[list[str]]
    generation_rule_families: NotRequired[list[str]]
    witness: NotRequired[dict]


@dataclass(frozen=True)
class BoundedColumn:
    name: str
    type: str
    values: tuple[Any, ...]
    nullable: bool = True


@dataclass(frozen=True)
class BoundedTable:
    name: str
    columns: tuple[BoundedColumn, ...]
    primary_key: tuple[str, ...] = ()
    max_rows: int = 2

    def column(self, name: str) -> BoundedColumn:
        for column in self.columns:
            if column.name.lower() == name.lower():
                return column
        raise KeyError(name)


@dataclass(frozen=True)
class BoundedDomain:
    tables: tuple[BoundedTable, ...]
    dialect: str = "sqlite"
    name: str = "SCHEMASCOPE_default_domain"

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "dialect": self.dialect,
            "tables": [
                {
                    "name": table.name,
                    "primary_key": list(table.primary_key),
                    "max_rows": table.max_rows,
                    "columns": [
                        {
                            "name": column.name,
                            "type": column.type,
                            "nullable": column.nullable,
                            "values": list(column.values),
                        }
                        for column in table.columns
                    ],
                }
                for table in self.tables
            ],
        }
