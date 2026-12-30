from __future__ import annotations

from itertools import product
from typing import Any, Iterable


SCHEMA: dict[str, Any] = {
    "tables": {
        "T": {
            "columns": {
                "id": {"type": "INT", "nullable": False},
                "val": {"type": "INT", "nullable": True},
                "aux": {"type": "INT", "nullable": True},
                "info": {"type": "VARCHAR(16)", "nullable": True},
            },
            "primary_key": ["id"],
        }
    }
}

CONSTRAINTS: list[dict[str, Any]] = [
    {"in": ["T.id", [0, 1]]},
    {"not_null": "T.id"},
    {"in": ["T.val", [-1, 0, 1]]},
    {"in": ["T.aux", [0, 1]]},
    {"in": ["T.info", ["a", "b"]]},
]

NONNEGATIVE_VAL_CONSTRAINTS: list[dict[str, Any]] = [
    {"in": ["T.id", [0, 1]]},
    {"not_null": "T.id"},
    {"in": ["T.val", [0, 1]]},
    {"in": ["T.aux", [0, 1]]},
    {"in": ["T.info", ["a", "b"]]},
]

WIDE_NONNEGATIVE_VAL_CONSTRAINTS: list[dict[str, Any]] = [
    {"in": ["T.id", [0, 1]]},
    {"not_null": "T.id"},
    {"in": ["T.val", [0, 1, 2, 3]]},
    {"in": ["T.aux", [0, 1]]},
    {"in": ["T.info", ["a", "b"]]},
]

SCOPE_CLAUSES: tuple[str, ...] = (
    "id >= 0",
    "id <= 1",
    "id BETWEEN 0 AND 1",
    "id IN (0, 1)",
    "(id = 0 OR id = 1)",
    "NOT (id < 0)",
    "NOT (id > 1)",
    "id IS NOT NULL",
)


def _scope(index: int, left: str, right: str) -> tuple[str, str]:
    return f"s{index:03d}", f"({left}) AND ({right})"


def _families(scope: str) -> Iterable[tuple[str, tuple[str, ...], str, str]]:
    yield (
        "eq_null_redundant_0",
        ("null", "predicate_logic"),
        f"SELECT id FROM T WHERE {scope} AND val = 0",
        f"SELECT id FROM T WHERE {scope} AND val = 0 AND val IS NOT NULL",
    )
    yield (
        "eq_null_redundant_1",
        ("null", "predicate_logic"),
        f"SELECT id FROM T WHERE {scope} AND val = 1",
        f"SELECT id FROM T WHERE {scope} AND val = 1 AND val IS NOT NULL",
    )
    yield (
        "eq_in_or_id",
        ("predicate_logic",),
        f"SELECT id FROM T WHERE {scope} AND val IN (0, 1)",
        f"SELECT id FROM T WHERE {scope} AND (val = 0 OR val = 1)",
    )
    yield (
        "eq_in_or_val",
        ("predicate_logic",),
        f"SELECT val FROM T WHERE {scope} AND val IN (0, 1)",
        f"SELECT val FROM T WHERE {scope} AND (val = 0 OR val = 1)",
    )
    yield (
        "eq_between_id",
        ("predicate_logic",),
        f"SELECT id FROM T WHERE {scope} AND val BETWEEN 0 AND 1",
        f"SELECT id FROM T WHERE {scope} AND val >= 0 AND val <= 1",
    )
    yield (
        "eq_between_val",
        ("predicate_logic",),
        f"SELECT val FROM T WHERE {scope} AND val BETWEEN 0 AND 1",
        f"SELECT val FROM T WHERE {scope} AND val >= 0 AND val <= 1",
    )
    yield (
        "eq_val_in_between",
        ("predicate_logic", "closure"),
        f"SELECT val FROM T WHERE {scope} AND val IN (0, 1)",
        f"SELECT val FROM T WHERE {scope} AND val BETWEEN 0 AND 1",
    )
    yield (
        "eq_val_range_not_null",
        ("null", "predicate_logic", "closure"),
        f"SELECT val FROM T WHERE {scope} AND val >= 0 AND val <= 1",
        f"SELECT val FROM T WHERE {scope} AND val >= 0 AND val <= 1 AND val IS NOT NULL",
    )
    yield (
        "eq_not_unknown_0",
        ("null", "predicate_logic"),
        f"SELECT id FROM T WHERE {scope} AND val = 0",
        f"SELECT id FROM T WHERE {scope} AND NOT (val <> 0 OR val IS NULL)",
    )
    yield (
        "eq_not_unknown_1",
        ("null", "predicate_logic"),
        f"SELECT id FROM T WHERE {scope} AND val = 1",
        f"SELECT id FROM T WHERE {scope} AND NOT (val <> 1 OR val IS NULL)",
    )
    yield (
        "eq_null_complement_id",
        ("null",),
        f"SELECT id FROM T WHERE {scope} AND val IS NULL",
        f"SELECT id FROM T WHERE {scope} AND NOT (val IS NOT NULL)",
    )
    yield (
        "eq_null_complement_info",
        ("null",),
        f"SELECT info FROM T WHERE {scope} AND val IS NULL",
        f"SELECT info FROM T WHERE {scope} AND NOT (val IS NOT NULL)",
    )
    yield (
        "eq_count_primary_key",
        ("aggregation", "constraint"),
        f"SELECT COUNT(*) FROM T WHERE {scope}",
        f"SELECT COUNT(id) FROM T WHERE {scope}",
    )
    yield (
        "eq_count_pk_not_null_global",
        ("aggregation", "constraint"),
        "SELECT COUNT(*) FROM T",
        "SELECT COUNT(id) FROM T",
    )
    yield (
        "eq_distinct_primary_key",
        ("bag", "constraint"),
        f"SELECT DISTINCT id FROM T WHERE {scope}",
        f"SELECT id FROM T WHERE {scope}",
    )
    yield (
        "eq_id_not_null",
        ("null", "constraint", "closure"),
        f"SELECT id FROM T WHERE {scope}",
        f"SELECT id FROM T WHERE {scope} AND id IS NOT NULL",
    )
    yield (
        "eq_id_domain_guard",
        ("predicate_logic", "constraint", "closure"),
        f"SELECT id FROM T WHERE {scope} AND id IS NOT NULL",
        f"SELECT id FROM T WHERE {scope} AND id IS NOT NULL AND id >= 0",
    )
    yield (
        "eq_id_domain_guard_in_012_global",
        ("predicate_logic", "constraint"),
        "SELECT id, val FROM T WHERE id IN (0, 1, 2)",
        "SELECT id, val FROM T",
    )
    yield (
        "eq_id_domain_guard_not_in_3_global",
        ("predicate_logic", "constraint"),
        "SELECT id, val FROM T WHERE id NOT IN (3)",
        "SELECT id, val FROM T",
    )
    yield (
        "eq_id_domain_guard_between_0_2_global",
        ("predicate_logic", "constraint"),
        "SELECT id, val FROM T WHERE id BETWEEN 0 AND 2",
        "SELECT id, val FROM T",
    )
    yield (
        "eq_id_cte_identity",
        ("cte", "closure"),
        f"SELECT id FROM T WHERE {scope}",
        f"WITH filtered AS (SELECT id FROM T WHERE {scope}) SELECT id FROM filtered",
    )
    yield (
        "eq_count_pk_not_null",
        ("aggregation", "null", "constraint", "closure"),
        f"SELECT COUNT(id) FROM T WHERE {scope}",
        f"SELECT COUNT(id) FROM T WHERE {scope} AND id IS NOT NULL",
    )
    yield (
        "eq_count_pk_domain_guard",
        ("aggregation", "predicate_logic", "constraint", "closure"),
        f"SELECT COUNT(id) FROM T WHERE {scope} AND id IS NOT NULL",
        f"SELECT COUNT(id) FROM T WHERE {scope} AND id IS NOT NULL AND id >= 0",
    )
    yield (
        "eq_count_nullable_filter",
        ("aggregation", "null", "closure"),
        f"SELECT COUNT(val) FROM T WHERE {scope}",
        f"SELECT COUNT(*) FROM T WHERE {scope} AND val IS NOT NULL",
    )
    yield (
        "eq_count_nullable_filter_global",
        ("aggregation", "null"),
        "SELECT COUNT(val) FROM T",
        "SELECT COUNT(*) FROM T WHERE val IS NOT NULL",
    )
    yield (
        "eq_count_nullable_filter_group_aux",
        ("aggregation", "advanced_grouping", "null"),
        f"SELECT aux, COUNT(val) FROM T WHERE {scope} GROUP BY aux",
        f"SELECT aux, COUNT(*) FROM T WHERE {scope} AND val IS NOT NULL GROUP BY aux",
    )
    yield (
        "eq_count_nullable_case",
        ("aggregation", "null", "case_expression", "closure"),
        f"SELECT COUNT(val) FROM T WHERE {scope}",
        f"SELECT COUNT(CASE WHEN val IS NOT NULL THEN 1 END) FROM T WHERE {scope}",
    )
    yield (
        "eq_count_case_val_filter",
        ("aggregation", "null", "case_expression"),
        f"SELECT COUNT(CASE WHEN val = 1 THEN 1 END) FROM T WHERE {scope}",
        f"SELECT COUNT(*) FROM T WHERE {scope} AND val = 1",
    )
    yield (
        "eq_count_case_val_filter_global",
        ("aggregation", "null", "case_expression"),
        "SELECT COUNT(CASE WHEN val = 1 THEN 1 END) FROM T",
        "SELECT COUNT(*) FROM T WHERE val = 1",
    )
    yield (
        "eq_like_info_a",
        ("predicate_logic",),
        f"SELECT id FROM T WHERE {scope} AND info LIKE 'a'",
        f"SELECT id FROM T WHERE {scope} AND info = 'a'",
    )
    yield (
        "eq_nullif_info_a",
        ("case_expression", "null"),
        f"SELECT id FROM T WHERE {scope} AND NULLIF(info, 'b') = 'a'",
        f"SELECT id FROM T WHERE {scope} AND info = 'a'",
    )
    yield (
        "neq_nullif_projection_info_a",
        ("case_expression", "null"),
        f"SELECT NULLIF(info, 'a') FROM T WHERE {scope}",
        f"SELECT info FROM T WHERE {scope}",
    )
    yield (
        "neq_nullif_projection_info_b",
        ("case_expression", "null"),
        f"SELECT NULLIF(info, 'b') FROM T WHERE {scope}",
        f"SELECT info FROM T WHERE {scope}",
    )
    yield (
        "neq_nullif_projection_val_zero",
        ("case_expression", "null"),
        f"SELECT NULLIF(val, 0) FROM T WHERE {scope}",
        f"SELECT val FROM T WHERE {scope}",
    )
    yield (
        "neq_nullif_distinct_info_a",
        ("bag", "case_expression", "null"),
        f"SELECT DISTINCT NULLIF(info, 'a') FROM T WHERE {scope}",
        f"SELECT DISTINCT info FROM T WHERE {scope}",
    )
    yield (
        "eq_arithmetic_val_one",
        ("scalar_expression", "predicate_logic"),
        f"SELECT id FROM T WHERE {scope} AND val + 0 = 1",
        f"SELECT id FROM T WHERE {scope} AND val = 1",
    )
    yield (
        "eq_cast_id_identity",
        ("type_coercion", "predicate_logic", "constraint"),
        f"SELECT id FROM T WHERE {scope} AND CAST(id AS INT) = id",
        f"SELECT id FROM T WHERE {scope}",
    )
    yield (
        "eq_group_count_pk",
        ("aggregation", "advanced_grouping", "constraint"),
        f"SELECT val, COUNT(*) FROM T WHERE {scope} AND val IS NOT NULL GROUP BY val",
        f"SELECT val, COUNT(id) FROM T WHERE {scope} AND val IS NOT NULL GROUP BY val",
    )
    yield (
        "eq_distinct_group_val_aux",
        ("bag", "advanced_grouping"),
        f"SELECT DISTINCT val, aux FROM T WHERE {scope}",
        f"SELECT val, aux FROM T WHERE {scope} GROUP BY val, aux",
    )
    yield (
        "eq_group_having_positive",
        ("aggregation", "advanced_grouping"),
        f"SELECT val FROM T WHERE {scope} AND val IS NOT NULL GROUP BY val HAVING COUNT(*) >= 1",
        f"SELECT DISTINCT val FROM T WHERE {scope} AND val IS NOT NULL",
    )
    yield (
        "neq_group_having_singleton_val",
        ("aggregation", "advanced_grouping", "bag"),
        f"SELECT DISTINCT val FROM T WHERE {scope}",
        f"SELECT val FROM T WHERE {scope} GROUP BY val HAVING COUNT(*) = 1",
    )
    yield (
        "neq_group_having_count_nullable",
        ("aggregation", "advanced_grouping", "having", "null"),
        f"SELECT aux, COUNT(*) AS cnt FROM T WHERE {scope} GROUP BY aux HAVING COUNT(*) > 0",
        f"SELECT aux, COUNT(*) AS cnt FROM T WHERE {scope} AND val IS NOT NULL GROUP BY aux HAVING COUNT(*) > 0",
    )
    yield (
        "neq_having_count_val_zero_not_where_null",
        ("aggregation", "advanced_grouping", "having", "null"),
        f"SELECT aux FROM T WHERE {scope} GROUP BY aux HAVING COUNT(val) = 0",
        f"SELECT aux FROM T WHERE {scope} AND val IS NULL GROUP BY aux",
    )
    yield (
        "neq_having_sum_is_null_not_where_null",
        ("aggregation", "advanced_grouping", "having", "null"),
        f"SELECT aux FROM T WHERE {scope} GROUP BY aux HAVING SUM(val) IS NULL",
        f"SELECT aux FROM T WHERE {scope} AND val IS NULL GROUP BY aux",
    )
    yield (
        "neq_having_sum_case_vs_count_case",
        ("aggregation", "advanced_grouping", "having", "case_expression", "null"),
        f"SELECT aux, SUM(CASE WHEN val = 1 THEN 1 ELSE 0 END) FROM T WHERE {scope} GROUP BY aux",
        f"SELECT aux, COUNT(CASE WHEN val = 1 THEN 1 END) FROM T WHERE {scope} GROUP BY aux",
    )
    yield (
        "neq_having_sum_pushdown",
        ("aggregation", "advanced_grouping", "having", "null"),
        f"SELECT info, SUM(val) AS s FROM T WHERE {scope} GROUP BY info HAVING SUM(val) > 0",
        f"SELECT info, SUM(val) AS s FROM T WHERE {scope} AND val > 0 GROUP BY info",
    )
    yield (
        "neq_having_sum_pushdown_aux",
        ("aggregation", "advanced_grouping", "having", "null"),
        f"SELECT aux, SUM(val) AS s FROM T WHERE {scope} GROUP BY aux HAVING SUM(val) > 0",
        f"SELECT aux, SUM(val) AS s FROM T WHERE {scope} AND val > 0 GROUP BY aux",
    )
    yield (
        "eq_having_sum_pushdown_nonnegative_aux",
        ("aggregation", "advanced_grouping", "having", "null", "predicate_logic"),
        f"SELECT aux, SUM(val) AS s FROM T WHERE {scope} AND (val >= 0 OR val IS NULL) GROUP BY aux HAVING SUM(val) > 0",
        f"SELECT aux, SUM(val) AS s FROM T WHERE {scope} AND val > 0 GROUP BY aux",
    )
    yield (
        "eq_having_sum_pushdown_domain_nonnegative_aux",
        ("aggregation", "advanced_grouping", "having", "null", "constraint"),
        f"SELECT aux, SUM(val) AS s FROM T WHERE {scope} GROUP BY aux HAVING SUM(val) > 0",
        f"SELECT aux, SUM(val) AS s FROM T WHERE {scope} AND val > 0 GROUP BY aux",
    )
    yield (
        "eq_having_sum_pushdown_nonnegative_info",
        ("aggregation", "advanced_grouping", "having", "null", "predicate_logic"),
        f"SELECT info, SUM(val) AS s FROM T WHERE {scope} AND (val >= 0 OR val IS NULL) GROUP BY info HAVING SUM(val) > 0",
        f"SELECT info, SUM(val) AS s FROM T WHERE {scope} AND val > 0 GROUP BY info",
    )
    yield (
        "eq_having_sum_pushdown_domain_nonnegative_info",
        ("aggregation", "advanced_grouping", "having", "null", "constraint"),
        f"SELECT info, SUM(val) AS s FROM T WHERE {scope} GROUP BY info HAVING SUM(val) > 0",
        f"SELECT info, SUM(val) AS s FROM T WHERE {scope} AND val > 0 GROUP BY info",
    )
    yield (
        "eq_having_sum_pushdown_domain_nonnegative_aux_global",
        ("aggregation", "advanced_grouping", "having", "null", "constraint"),
        "SELECT aux, SUM(val) AS s FROM T GROUP BY aux HAVING SUM(val) > 0",
        "SELECT aux, SUM(val) AS s FROM T WHERE val > 0 GROUP BY aux",
    )
    yield (
        "eq_having_positive_count_aux",
        ("aggregation", "advanced_grouping", "having", "null"),
        f"SELECT aux, COUNT(*) AS c FROM T WHERE {scope} AND val > 0 GROUP BY aux HAVING COUNT(*) > 0",
        f"SELECT aux, COUNT(val) AS c FROM T WHERE {scope} AND val > 0 GROUP BY aux HAVING COUNT(val) > 0",
    )
    yield (
        "eq_count_filter_nullable",
        ("aggregation", "advanced_grouping", "null"),
        f"SELECT COUNT(*) FILTER (WHERE val IS NOT NULL) FROM T WHERE {scope}",
        f"SELECT COUNT(val) FROM T WHERE {scope}",
    )
    yield (
        "eq_scalar_subquery_count",
        ("aggregation", "subquery"),
        f"SELECT (SELECT COUNT(*) FROM T WHERE {scope})",
        f"SELECT COUNT(*) FROM T WHERE {scope}",
    )
    yield (
        "eq_exists_self_id",
        ("subquery", "constraint"),
        f"SELECT id FROM T WHERE {scope} AND EXISTS (SELECT 1 FROM T AS T2 WHERE T2.id = T.id)",
        f"SELECT id FROM T WHERE {scope}",
    )
    yield (
        "eq_in_subquery_id",
        ("subquery", "constraint"),
        f"SELECT id FROM T WHERE {scope} AND id IN (SELECT id FROM T)",
        f"SELECT id FROM T WHERE {scope}",
    )
    yield (
        "eq_intersect_identity",
        ("set_operation", "constraint"),
        f"SELECT id FROM T WHERE {scope} INTERSECT SELECT id FROM T WHERE {scope}",
        f"SELECT id FROM T WHERE {scope}",
    )
    yield (
        "eq_except_empty",
        ("set_operation", "constraint"),
        f"SELECT id FROM T WHERE {scope} EXCEPT SELECT id FROM T WHERE {scope} AND id < 0",
        f"SELECT id FROM T WHERE {scope}",
    )
    yield (
        "eq_limit_offset_zero",
        ("ordering_limit", "closure"),
        f"SELECT id FROM T WHERE {scope} ORDER BY id LIMIT 1",
        f"SELECT id FROM T WHERE {scope} ORDER BY id LIMIT 1 OFFSET 0",
    )
    yield (
        "eq_order_full_limit_large_offset_zero",
        ("ordering_limit",),
        f"SELECT id, val, aux, info FROM T WHERE {scope} ORDER BY id",
        f"SELECT id, val, aux, info FROM T WHERE {scope} ORDER BY id LIMIT 100 OFFSET 0",
    )
    yield (
        "eq_limit_zero_empty",
        ("ordering_limit", "predicate_logic"),
        f"SELECT id, val, aux, info FROM T WHERE {scope} ORDER BY id LIMIT 0",
        f"SELECT id, val, aux, info FROM T WHERE {scope} AND 1 = 0 ORDER BY id",
    )
    yield (
        "neq_limit_offset_position_id",
        ("ordering_limit",),
        f"SELECT id, val FROM T WHERE {scope} ORDER BY id LIMIT 1 OFFSET 1",
        f"SELECT id, val FROM T WHERE {scope} ORDER BY id DESC LIMIT 1 OFFSET 0",
    )
    yield (
        "eq_chain_step_2",
        ("null", "closure"),
        f"SELECT id FROM T WHERE {scope} AND val = 0 AND val IS NOT NULL",
        f"SELECT id FROM T WHERE {scope} AND val = 0 AND val IS NOT NULL AND id IS NOT NULL",
    )
    yield (
        "eq_chain_step_3",
        ("null", "closure"),
        f"SELECT id FROM T WHERE {scope} AND val = 0 AND val IS NOT NULL AND id IS NOT NULL",
        f"SELECT id FROM T WHERE {scope} AND val = 0 AND val IS NOT NULL AND id >= 0",
    )
    yield (
        "neq_null_widen_0",
        ("null", "predicate_logic"),
        f"SELECT id FROM T WHERE {scope} AND val = 0",
        f"SELECT id FROM T WHERE {scope} AND (val = 0 OR val IS NULL)",
    )
    yield (
        "neq_null_widen_1",
        ("null", "predicate_logic"),
        f"SELECT id FROM T WHERE {scope} AND val = 1",
        f"SELECT id FROM T WHERE {scope} AND (val = 1 OR val IS NULL)",
    )
    yield (
        "neq_null_literal_eq_val",
        ("null", "predicate_logic"),
        f"SELECT id FROM T WHERE {scope} AND val = NULL",
        f"SELECT id FROM T WHERE {scope} AND val IS NULL",
    )
    yield (
        "neq_null_literal_neq_val",
        ("null", "predicate_logic"),
        f"SELECT id FROM T WHERE {scope} AND val <> NULL",
        f"SELECT id FROM T WHERE {scope} AND val IS NOT NULL",
    )
    yield (
        "neq_null_literal_vs_info_predicate",
        ("null", "predicate_logic"),
        f"SELECT id FROM T WHERE {scope} AND val = NULL",
        f"SELECT id FROM T WHERE {scope} AND info = 'a'",
    )
    yield (
        "neq_not_null_literal_vs_info_predicate",
        ("null", "predicate_logic"),
        f"SELECT id FROM T WHERE {scope} AND NOT (val = NULL)",
        f"SELECT id FROM T WHERE {scope} AND info = 'a'",
    )
    yield (
        "neq_count_nullable_val",
        ("aggregation", "null"),
        f"SELECT COUNT(*) FROM T WHERE {scope}",
        f"SELECT COUNT(val) FROM T WHERE {scope}",
    )
    yield (
        "neq_count_nullable_info",
        ("aggregation", "null"),
        f"SELECT COUNT(*) FROM T WHERE {scope}",
        f"SELECT COUNT(info) FROM T WHERE {scope}",
    )
    yield (
        "neq_sum_count",
        ("aggregation", "null"),
        f"SELECT SUM(val) FROM T WHERE {scope}",
        f"SELECT COUNT(val) FROM T WHERE {scope}",
    )
    yield (
        "neq_sum_coalesce_count",
        ("aggregation", "null", "case_expression"),
        f"SELECT SUM(COALESCE(val, 0)) FROM T WHERE {scope}",
        f"SELECT COUNT(val) FROM T WHERE {scope}",
    )
    yield (
        "neq_sum_one_vs_count_empty",
        ("aggregation", "empty_input"),
        f"SELECT SUM(1) FROM T WHERE {scope}",
        f"SELECT COUNT(*) FROM T WHERE {scope}",
    )
    yield (
        "neq_sum_case_id_vs_count_empty",
        ("aggregation", "case_expression", "empty_input"),
        f"SELECT SUM(CASE WHEN id = 1 THEN 1 ELSE 0 END) FROM T WHERE {scope}",
        f"SELECT COUNT(CASE WHEN id = 1 THEN 1 END) FROM T WHERE {scope}",
    )
    yield (
        "neq_sum_case_null_vs_count_empty",
        ("aggregation", "null", "case_expression", "empty_input"),
        f"SELECT SUM(CASE WHEN val IS NULL THEN 1 ELSE 0 END) FROM T WHERE {scope}",
        f"SELECT COUNT(CASE WHEN val IS NULL THEN 1 END) FROM T WHERE {scope}",
    )
    yield (
        "neq_distinct_bag",
        ("bag",),
        f"SELECT DISTINCT val FROM T WHERE {scope}",
        f"SELECT val FROM T WHERE {scope}",
    )
    yield (
        "neq_union_bag_val",
        ("bag", "set_operation"),
        f"SELECT val FROM T WHERE {scope} UNION SELECT val FROM T WHERE {scope}",
        f"SELECT val FROM T WHERE {scope} UNION ALL SELECT val FROM T WHERE {scope}",
    )
    yield (
        "neq_union_bag_info",
        ("bag", "set_operation"),
        f"SELECT info FROM T WHERE {scope} UNION SELECT info FROM T WHERE {scope}",
        f"SELECT info FROM T WHERE {scope} UNION ALL SELECT info FROM T WHERE {scope}",
    )
    yield (
        "neq_count_distinct",
        ("aggregation", "bag"),
        f"SELECT COUNT(DISTINCT val) FROM T WHERE {scope}",
        f"SELECT COUNT(val) FROM T WHERE {scope}",
    )
    yield (
        "neq_count_distinct_null_bucket",
        ("aggregation", "bag", "null", "subquery"),
        f"SELECT COUNT(DISTINCT val) FROM T WHERE {scope}",
        f"SELECT COUNT(*) FROM (SELECT DISTINCT val FROM T WHERE {scope}) AS sub",
    )
    yield (
        "neq_min_max",
        ("aggregation",),
        f"SELECT MIN(val) FROM T WHERE {scope}",
        f"SELECT MAX(val) FROM T WHERE {scope}",
    )
    yield (
        "neq_avg_count_nullable",
        ("aggregation", "null"),
        f"SELECT AVG(val) FROM T WHERE {scope}",
        f"SELECT COUNT(val) FROM T WHERE {scope}",
    )
    yield (
        "neq_avg_sum_over_count_nullable",
        ("aggregation", "null"),
        f"SELECT AVG(val) FROM T WHERE {scope}",
        f"SELECT SUM(val) / COUNT(val) FROM T WHERE {scope}",
    )
    yield (
        "neq_avg_sum_over_count_star",
        ("aggregation", "null"),
        f"SELECT AVG(val) FROM T WHERE {scope}",
        f"SELECT SUM(val) / COUNT(*) FROM T WHERE {scope}",
    )
    yield (
        "neq_avg_min_max_midpoint",
        ("aggregation", "null"),
        f"SELECT AVG(val) FROM T WHERE {scope}",
        f"SELECT (MIN(val) + MAX(val)) / 2 FROM T WHERE {scope}",
    )
    yield (
        "neq_union_all_null_duplicate",
        ("bag", "set_operation", "null"),
        "SELECT NULL AS col UNION ALL SELECT NULL AS col",
        "SELECT NULL AS col UNION SELECT NULL AS col",
    )
    yield (
        "eq_self_join_count_identity",
        ("self_join", "aggregation", "constraint"),
        f"SELECT COUNT(*) FROM T AS T1 JOIN T AS T2 ON T1.id = T2.id WHERE {scope.replace('id', 'T1.id')}",
        f"SELECT COUNT(*) FROM T WHERE {scope}",
    )
    yield (
        "eq_self_join_count_distinct_val_identity",
        ("self_join", "aggregation", "constraint", "bag"),
        f"SELECT COUNT(DISTINCT T1.val) FROM T AS T1 JOIN T AS T2 ON T1.id = T2.id WHERE {scope.replace('id', 'T1.id')}",
        f"SELECT COUNT(DISTINCT val) FROM T WHERE {scope}",
    )
    yield (
        "eq_self_join_sum_distinct_val_identity",
        ("self_join", "aggregation", "constraint", "bag"),
        f"SELECT SUM(DISTINCT T1.val) FROM T AS T1 JOIN T AS T2 ON T1.id = T2.id WHERE {scope.replace('id', 'T1.id')}",
        f"SELECT SUM(DISTINCT val) FROM T WHERE {scope}",
    )
    yield (
        "neq_self_join_val_multiplicity_sum",
        ("self_join", "aggregation", "bag", "null"),
        f"SELECT SUM(T1.val) FROM T AS T1 JOIN T AS T2 ON T1.val = T2.val WHERE {scope.replace('id', 'T1.id')}",
        f"SELECT SUM(val) FROM T WHERE {scope}",
    )
    yield (
        "neq_self_join_val_multiplicity_count",
        ("self_join", "aggregation", "bag", "null"),
        f"SELECT COUNT(*) FROM T AS T1 JOIN T AS T2 ON T1.val = T2.val WHERE {scope.replace('id', 'T1.id')}",
        f"SELECT COUNT(*) FROM T WHERE {scope} AND val IS NOT NULL",
    )
    for name, projection, window_spec in (
        ("id_asc", "id", "ORDER BY id"),
        ("id_desc", "id", "ORDER BY id DESC"),
        ("val_asc", "val", "ORDER BY val, id"),
        ("info_partition", "info", "PARTITION BY val ORDER BY id"),
    ):
        window_query = (
            f"SELECT id, val, info, ROW_NUMBER() OVER ({window_spec}) AS rn "
            f"FROM T WHERE {scope}"
        )
        yield (
            f"neq_window_position_{name}",
            ("window", "ordering_limit"),
            f"SELECT {projection} FROM ({window_query}) AS W WHERE rn = 1",
            f"SELECT {projection} FROM ({window_query}) AS W WHERE rn = 2",
        )
    yield (
        "neq_window_row_number_order_direction",
        ("window", "ordering_limit"),
        f"SELECT id, val, ROW_NUMBER() OVER (ORDER BY val ASC, id ASC) AS rn FROM T WHERE {scope}",
        f"SELECT id, val, ROW_NUMBER() OVER (ORDER BY val DESC, id DESC) AS rn FROM T WHERE {scope}",
    )
    yield (
        "neq_window_rank_filter_order_direction",
        ("window", "ordering_limit", "predicate_logic"),
        (
            "SELECT id, val FROM ("
            f"SELECT id, val, ROW_NUMBER() OVER (PARTITION BY val ORDER BY id ASC) AS rn FROM T WHERE {scope}"
            ") AS sub WHERE rn = 1"
        ),
        (
            "SELECT id, val FROM ("
            f"SELECT id, val, ROW_NUMBER() OVER (PARTITION BY val ORDER BY id DESC) AS rn FROM T WHERE {scope}"
            ") AS sub WHERE rn = 1"
        ),
    )
    ranked = (
        f"SELECT id, ROW_NUMBER() OVER (ORDER BY id) AS rn "
        f"FROM T WHERE {scope}"
    )
    yield (
        "eq_window_first_limit",
        ("window", "ordering_limit", "closure"),
        f"SELECT id FROM ({ranked}) AS W WHERE rn = 1",
        f"SELECT id FROM T WHERE {scope} ORDER BY id LIMIT 1",
    )
    yield (
        "eq_window_first_cte",
        ("window", "cte", "closure"),
        f"SELECT id FROM ({ranked}) AS W WHERE rn = 1",
        f"WITH ranked AS ({ranked}) SELECT id FROM ranked WHERE rn = 1",
    )
    framed = (
        f"SELECT id, SUM(id) OVER (ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS running "
        f"FROM T WHERE {scope}"
    )
    unframed = (
        f"SELECT id, SUM(id) OVER (ORDER BY id) AS running "
        f"FROM T WHERE {scope}"
    )
    yield (
        "eq_window_frame_default",
        ("window",),
        f"SELECT running FROM ({framed}) AS W",
        f"SELECT running FROM ({unframed}) AS W",
    )


def atomic_rule_instances(dialects: Iterable[str] = ("mysql",)) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    scope_inputs = list(product(SCOPE_CLAUSES, repeat=2))
    for dialect in dialects:
        for scope_index, (left, right) in enumerate(scope_inputs, start=1):
            scope_name, scope_sql = _scope(scope_index, left, right)
            for family, features, q1, q2 in _families(scope_sql):
                rule = f"atomic_{family}_{scope_name}"
                constraints = (
                    WIDE_NONNEGATIVE_VAL_CONSTRAINTS
                    if family.startswith("eq_having_sum_pushdown_domain_nonnegative_aux_global")
                    else
                    NONNEGATIVE_VAL_CONSTRAINTS
                    if family.startswith("eq_having_sum_pushdown_domain_nonnegative")
                    else CONSTRAINTS
                )
                records.append(
                    {
                        "id": f"{rule}__{dialect}",
                        "rule": rule,
                        "dialect": dialect,
                        "schema": SCHEMA,
                        "constraints": constraints,
                        "features": list(features),
                        "q1": q1,
                        "q2": q2,
                    }
                )
    return records
