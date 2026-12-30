from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..models import CandidatePair
from .rules import atomic_rule_instances
from .templates import (
    clean_feature_tags,
    dialect_specific_records,
    expand_sql_family,
    portable_records,
)

HERE = Path(__file__).resolve().parent
DIALECTS = ("mysql", "mariadb", "postgres", "duckdb", "sqlite")


def merge_duplicate_pairs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for row in rows:
        contract = json.dumps(
            {"schema": row.get("schema"), "constraints": row.get("constraints")},
            sort_keys=True,
            separators=(",", ":"),
        )
        key = (str(row.get("dialect")), str(row.get("q1")).strip(), str(row.get("q2")).strip(), contract)
        if key not in merged:
            merged[key] = dict(row)
            merged[key]["generation_target_classes"] = list(row.get("generation_target_classes", []))
            merged[key]["generation_rule_families"] = list(row.get("generation_rule_families", [row.get("generation_rule_family")]))
            continue
        current = merged[key]
        current["generation_target_classes"] = list(dict.fromkeys([
            *current.get("generation_target_classes", []),
            *row.get("generation_target_classes", []),
        ]))
        current["generation_rule_families"] = list(dict.fromkeys([
            *current.get("generation_rule_families", []),
            *row.get("generation_rule_families", [row.get("generation_rule_family")]),
        ]))
    selected = {}
    for (dialect, left, right, contract), row in merged.items():
        key = dialect, " ".join(left.split()), " ".join(right.split()), contract
        selected.setdefault(key, row)
    return list(selected.values())


def generate(dialect: str = "mysql", *, limit: int | None = None) -> list[CandidatePair]:
    if dialect not in DIALECTS:
        raise ValueError(f"Unknown dialect {dialect!r}. Choose one of {DIALECTS}")
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive")
    manifest = json.loads((HERE / "goals" / f"{dialect}.json").read_text())
    catalog = json.loads((HERE / "families" / f"{dialect}.json").read_text())
    if manifest["dialect"] != dialect or catalog["dialect"] != dialect:
        raise ValueError("Dialect mismatch between goals and family catalog")
    goals = {str(goal["goal_id"]): goal for goal in manifest.get("goals", [])}
    if set(family["goal_id"] for family in catalog.get("families", [])) - set(goals):
        raise ValueError("catalog references goals absent from manifest")
    pool = clean_feature_tags([
        *atomic_rule_instances([dialect]),
        *portable_records([dialect]),
        *dialect_specific_records([dialect]),
    ])
    rows = []
    for family in catalog.get("families", []):
        goal_id = str(family["goal_id"])
        goal = goals[goal_id]
        kind = family.get("kind")
        if kind == "systematic_suite":
            selectors = [re.compile(str(value)) for value in family.get("selectors", [])]
            for candidate in pool:
                if not any(pattern.search(str(candidate.get("rule", ""))) for pattern in selectors):
                    continue
                row = dict(candidate)
                row["generation_target_class"] = goal_id
                row["generation_target_classes"] = [goal_id]
                row["generation_rule_family"] = family["family_id"]
                row["generation_rule_families"] = [family["family_id"]]
                rows.append(row)
        elif kind == "parameterized_sql":
            supported = set(family.get("dialects") or [dialect])
            if dialect not in supported:
                continue
            rows.extend(expand_sql_family(family, dialect, list(goal.get("required_features", []))))
        else:
            raise ValueError(f"unknown family kind: {kind}")
    rows = merge_duplicate_pairs(rows)
    covered = {goal_id for row in rows for goal_id in row.get("generation_target_classes", [])}
    missing = sorted(set(goals) - covered)
    if missing:
        raise ValueError(f"goals without instantiated rules: {missing}")

    selected = rows[:limit]
    return [json.loads(json.dumps(r, sort_keys=True)) for r in selected]
