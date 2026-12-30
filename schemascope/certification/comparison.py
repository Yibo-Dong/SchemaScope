from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any

import sqlglot


def _normalize_rows(rows: list[list[Any]]) -> list[list[Any]]:
    return sorted(rows, key=lambda row: json.dumps(row, sort_keys=True, default=str))


@lru_cache(maxsize=32)
def _has_outer_order_by(sql: str) -> bool:
    try:
        parsed = sqlglot.parse_one(sql)
    except Exception:
        return re.search(r"(?i)\border\s+by\b", sql) is not None
    return parsed.args.get("order") is not None


def compare_query_results(q1_result: list[list[Any]], q2_result: list[list[Any]], q1: str, q2: str) -> bool:
    if _has_outer_order_by(q1) or _has_outer_order_by(q2):
        return q1_result == q2_result
    return _normalize_rows(q1_result) == _normalize_rows(q2_result)
