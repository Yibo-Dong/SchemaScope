from __future__ import annotations

import re
from itertools import product
from typing import Any, Iterable

from .rules import CONSTRAINTS, SCHEMA, SCOPE_CLAUSES, _scope


def clean_feature_tags(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned = []
    for item in records:
        item = dict(item)
        dialect = str(item.get("dialect") or "")
        if dialect in {"mysql", "mariadb"} and " FILTER (WHERE " in f" {item.get('q1', '')} {item.get('q2', '')}":
            continue
        if dialect in {"mysql", "mariadb"}:
            item["q1"] = str(item.get("q1") or "").replace(" AS SIGNED INT)", " AS SIGNED)")
            item["q2"] = str(item.get("q2") or "").replace(" AS SIGNED INT)", " AS SIGNED)")
            item["q1"] = item["q1"].replace(" AS INT)", " AS SIGNED)")
            item["q2"] = item["q2"].replace(" AS INT)", " AS SIGNED)")
        item["features"] = [feature for feature in item.get("features", []) if feature != "closure"]
        cleaned.append(item)
    return cleaned


def alias_scope(scope: str, alias: str) -> str:
    replacements = {"id": f"{alias}.id", "val": f"{alias}.val", "aux": f"{alias}.aux", "info": f"{alias}.info"}
    rendered = scope
    for name, replacement in replacements.items():
        rendered = re.sub(rf"\b{name}\b", replacement, rendered)
    return rendered


def record(
    dialect: str,
    rule: str,
    features: Iterable[str],
    q1: str,
    q2: str,
    *,
    target_class: str | None = None,
) -> dict[str, Any]:
    row = {
        "id": f"{rule}__{dialect}",
        "rule": rule,
        "dialect": dialect,
        "schema": SCHEMA,
        "constraints": CONSTRAINTS,
        "features": list(features),
        "q1": q1,
        "q2": q2,
    }
    if target_class:
        row["features"] = list(dict.fromkeys([*row["features"], "semantic_template"]))
        row["generation_target_class"] = target_class
        row["generation_target_classes"] = [target_class]
    return row


def portable_records(dialects: list[str]) -> list[dict[str, Any]]:
    records = []
    scope_inputs = list(product(SCOPE_CLAUSES, repeat=2))
    for dialect in dialects:
        for scope_index, (left, right) in enumerate(scope_inputs, start=1):
            scope_name, scope_sql = _scope(scope_index, left, right)
            t_scope = alias_scope(scope_sql, "T")
            records.extend(
                [
                    record(
                        dialect,
                        f"artifact_eq_lower_info_a_{scope_name}",
                        ("scalar_expression", "string_function", "predicate_logic"),
                        f"SELECT id FROM T WHERE {scope_sql} AND LOWER(info) = 'a'",
                        f"SELECT id FROM T WHERE {scope_sql} AND info = 'a'",
                    ),
                    record(
                        dialect,
                        f"artifact_eq_length_info_one_{scope_name}",
                        ("scalar_expression", "string_function", "predicate_logic"),
                        f"SELECT id FROM T WHERE {scope_sql} AND LENGTH(info) = 1",
                        f"SELECT id FROM T WHERE {scope_sql} AND info IS NOT NULL",
                    ),
                    record(
                        dialect,
                        f"artifact_eq_self_join_pk_{scope_name}",
                        ("self_join", "constraint"),
                        f"SELECT T.id FROM T JOIN T AS T2 ON T.id = T2.id WHERE {t_scope}",
                        f"SELECT id FROM T WHERE {scope_sql}",
                    ),
                    record(
                        dialect,
                        f"artifact_eq_left_join_pk_{scope_name}",
                        ("self_join", "left_join", "constraint"),
                        f"SELECT T.id FROM T LEFT JOIN T AS T2 ON T.id = T2.id WHERE {t_scope}",
                        f"SELECT id FROM T WHERE {scope_sql}",
                    ),
                    record(
                        dialect,
                        f"artifact_eq_like_info_a_{scope_name}",
                        ("like", "string_function", "predicate_logic"),
                        f"SELECT id FROM T WHERE {scope_sql} AND info LIKE 'a'",
                        f"SELECT id FROM T WHERE {scope_sql} AND info = 'a'",
                    ),
                    record(
                        dialect,
                        f"artifact_eq_arithmetic_id_plus_zero_{scope_name}",
                        ("arithmetic", "scalar_expression"),
                        f"SELECT id + 0 FROM T WHERE {scope_sql}",
                        f"SELECT id FROM T WHERE {scope_sql}",
                    ),
                    record(
                        dialect,
                        f"artifact_eq_coalesce_val_one_{scope_name}",
                        ("coalesce", "null", "scalar_expression"),
                        f"SELECT id FROM T WHERE {scope_sql} AND COALESCE(val, 0) = 1",
                        f"SELECT id FROM T WHERE {scope_sql} AND val = 1",
                    ),
                    record(
                        dialect,
                        f"artifact_eq_exists_self_pk_{scope_name}",
                        ("exists", "subquery", "constraint"),
                        f"SELECT id FROM T WHERE {scope_sql} AND EXISTS (SELECT 1 FROM T AS T2 WHERE T2.id = T.id)",
                        f"SELECT id FROM T WHERE {scope_sql}",
                    ),
                    record(
                        dialect,
                        f"artifact_eq_in_self_pk_{scope_name}",
                        ("in_subquery", "subquery", "constraint"),
                        f"SELECT id FROM T WHERE {scope_sql} AND id IN (SELECT id FROM T)",
                        f"SELECT id FROM T WHERE {scope_sql}",
                    ),
                    record(
                        dialect,
                        f"artifact_neq_not_in_nullable_val_{scope_name}",
                        ("in_subquery", "subquery", "null"),
                        f"SELECT id FROM T WHERE {scope_sql} AND id NOT IN (SELECT val FROM T)",
                        f"SELECT id FROM T WHERE {scope_sql} AND NOT EXISTS (SELECT 1 FROM T AS T2 WHERE T2.val = T.id)",
                    ),
                    record(
                        dialect,
                        f"artifact_eq_cte_inline_{scope_name}",
                        ("cte", "subquery"),
                        f"WITH X AS (SELECT id FROM T WHERE {scope_sql}) SELECT id FROM X",
                        f"SELECT id FROM T WHERE {scope_sql}",
                    ),
                    record(
                        dialect,
                        f"artifact_eq_union_distinct_self_{scope_name}",
                        ("union", "set_operation", "bag", "constraint"),
                        f"SELECT id FROM T WHERE {scope_sql} UNION SELECT id FROM T WHERE {scope_sql}",
                        f"SELECT id FROM T WHERE {scope_sql}",
                    ),
                    record(
                        dialect,
                        f"artifact_eq_intersect_self_{scope_name}",
                        ("intersect", "set_operation"),
                        f"SELECT id FROM T WHERE {scope_sql} INTERSECT SELECT id FROM T WHERE {scope_sql}",
                        f"SELECT id FROM T WHERE {scope_sql}",
                    ),
                    record(
                        dialect,
                        f"artifact_eq_except_empty_{scope_name}",
                        ("except", "set_operation"),
                        f"SELECT id FROM T WHERE {scope_sql} EXCEPT SELECT id FROM T WHERE {scope_sql} AND 0 = 1",
                        f"SELECT id FROM T WHERE {scope_sql}",
                    ),
                    record(
                        dialect,
                        f"artifact_eq_window_row_number_pk_{scope_name}",
                        ("window", "window_over", "window_partition", "constraint"),
                        f"SELECT id FROM (SELECT id, ROW_NUMBER() OVER (PARTITION BY id ORDER BY id) AS rn FROM T WHERE {scope_sql}) AS X WHERE rn = 1",
                        f"SELECT id FROM T WHERE {scope_sql}",
                    ),
                    record(
                        dialect,
                        f"artifact_eq_window_sum_frame_id_{scope_name}",
                        ("window", "window_frame", "aggregation_sum", "constraint"),
                        f"SELECT id FROM (SELECT id, SUM(id) OVER (PARTITION BY id ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS s FROM T WHERE {scope_sql}) AS X WHERE s = id",
                        f"SELECT id FROM T WHERE {scope_sql}",
                    ),
                ]
            )
    return records


def dialect_specific_records(dialects: list[str]) -> list[dict[str, Any]]:
    records = []
    if "sqlite" in dialects:
        records.extend(
            [
                record("sqlite", "artifact_sqlite_iif_val", ("sqlite_scalar",), "SELECT id FROM T WHERE IIF(val IS NULL, 0, val) = 1", "SELECT id FROM T WHERE val = 1"),
                record("sqlite", "artifact_sqlite_glob_info", ("sqlite_scalar",), "SELECT id FROM T WHERE info GLOB 'a'", "SELECT id FROM T WHERE info = 'a'"),
                record("sqlite", "artifact_sqlite_json_constant", ("sqlite_json",), "SELECT id FROM T WHERE JSON_EXTRACT('{\"a\":1}', '$.a') = 1", "SELECT id FROM T"),
            ]
        )
    if "postgres" in dialects:
        records.extend(
            [
                record("postgres", "artifact_postgres_distinct_on_pk", ("postgres_distinct_on", "constraint"), "SELECT DISTINCT ON (id) id FROM T ORDER BY id", "SELECT id FROM T ORDER BY id"),
                record("postgres", "artifact_postgres_ilike_info", ("postgres_predicates",), "SELECT id FROM T WHERE info ILIKE 'a'", "SELECT id FROM T WHERE info = 'a'"),
                record("postgres", "artifact_postgres_is_distinct_val", ("postgres_predicates", "null"), "SELECT id FROM T WHERE NOT (val IS DISTINCT FROM 1)", "SELECT id FROM T WHERE val = 1"),
                record("postgres", "artifact_postgres_array_any", ("postgres_array",), "SELECT id FROM T WHERE id = ANY(ARRAY[0, 1])", "SELECT id FROM T"),
            ]
        )
    for mysql_like in [dialect for dialect in ("mysql", "mariadb") if dialect in dialects]:
        records.extend(
            [
                record(mysql_like, f"artifact_{mysql_like}_null_safe_val", ("mysql_null_safe", "null"), "SELECT id FROM T WHERE val <=> 1", "SELECT id FROM T WHERE val = 1"),
                record(mysql_like, f"artifact_{mysql_like}_if_val", ("mysql_conditional",), "SELECT id FROM T WHERE IF(val IS NULL, 0, val) = 1", "SELECT id FROM T WHERE val = 1"),
                record(mysql_like, f"artifact_{mysql_like}_ifnull_val", ("mysql_conditional",), "SELECT id FROM T WHERE IFNULL(val, 0) = 1", "SELECT id FROM T WHERE val = 1"),
                record(mysql_like, f"artifact_{mysql_like}_json_constant", ("mysql_json",), "SELECT id FROM T WHERE JSON_EXTRACT('{\"a\":1}', '$.a') = 1", "SELECT id FROM T"),
            ]
        )
    if "duckdb" in dialects:
        records.extend(
            [
                record("duckdb", "artifact_duckdb_qualify_pk", ("duckdb_qualify", "window", "constraint"), "SELECT id FROM T QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY id) = 1", "SELECT id FROM T"),
                record("duckdb", "artifact_duckdb_list_constant", ("duckdb_nested_types",), "SELECT id FROM T WHERE LIST_VALUE(0, 1)[1] = 0", "SELECT id FROM T"),
                record("duckdb", "artifact_duckdb_struct_constant", ("duckdb_nested_types",), "SELECT id FROM T WHERE STRUCT_EXTRACT(STRUCT_PACK(a := 1), 'a') = 1", "SELECT id FROM T"),
            ]
        )
    return records


def expand_sql_family(family: dict[str, Any], dialect: str, features: list[str]) -> list[dict[str, Any]]:
    axes = family.get("parameter_axes") or {}
    names = list(axes)
    values = [list(axes[name]) for name in names]
    assignments = [dict(zip(names, selected)) for selected in product(*values)] if names else [{}]
    rows = []
    for index, assignment in enumerate(assignments, start=1):
        suffix = f"_{index:03d}" if len(assignments) > 1 else ""
        q1 = str(family["q1_template"]).format_map(assignment)
        q2 = str(family["q2_template"]).format_map(assignment)
        rows.append(record(dialect, f"catalog_{family['family_id']}{suffix}", features, q1, q2, target_class=str(family["goal_id"])))
        rows[-1]["generation_rule_family"] = family["family_id"]
        rows[-1]["generation_rule_families"] = [family["family_id"]]
        rows[-1]["generation_parameters"] = assignment
    return rows
