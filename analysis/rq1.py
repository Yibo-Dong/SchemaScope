from __future__ import annotations

import csv
import json
import math
import os
from collections import Counter
from itertools import combinations
from pathlib import Path
from typing import Any
from common import BENCHMARKS, write_table

ROOT = Path(__file__).resolve().parents[1]
SOURCE_CODE = ROOT / "schemascope"
_cache_root = Path(
    os.environ.get("SCHEMASCOPE_ARTIFACT_CACHE", str(Path(os.environ.get("TMPDIR", "/tmp")) / "SCHEMASCOPE-artifact-cache"))
)
os.environ.setdefault("MPLCONFIGDIR", str(_cache_root / "mplconfig"))
os.environ.setdefault("XDG_CACHE_HOME", str(_cache_root / "xdg"))
Path(os.environ["MPLCONFIGDIR"]).mkdir(parents=True, exist_ok=True)
Path(os.environ["XDG_CACHE_HOME"]).mkdir(parents=True, exist_ok=True)
RQ1 = ROOT / "results" / "rq1"
FIGURES = ROOT / "output" / "figures"
TABLES = ROOT / "output" / "tables" / "rq1"

try:
    import sqlglot
    from sqlglot import exp
except Exception as exc:
    raise SystemExit(
        "rq1.py requires sqlglot. "
        "Run it with the artifact Python environment that has sqlglot installed."
    ) from exc

COLORS = {
    "semantic": "white",
    "syntax": "white",
    "instantiated": "white",
    "parseable": "white",
    "executable": "white",
    "reject": "white",
    "reject_edge": "black",
    "eq": "white",
    "neq": "white",
    "arrow": "black",
    "dark_text": "black",
}

_PLOTTING = None


def plotting():
    global _PLOTTING
    if _PLOTTING is None:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import FancyArrowPatch, Rectangle

        plt.rcParams.update(
            {
                "font.family": "DejaVu Sans",
                "font.size": 8,
                "pdf.fonttype": 42,
                "ps.fonttype": 42,
                "mathtext.fontset": "dejavusans",
                "axes.unicode_minus": False,
            }
        )
        _PLOTTING = (plt, FancyArrowPatch, Rectangle)
    return _PLOTTING


def read_json(path: Path) -> Any:
    with path.open() as f:
        return json.load(f)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open() as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def pct(num: int, den: int) -> str:
    return f"{(100.0 * num / den):.2f}%" if den else "0.00%"


def draw_box(
    ax,
    x,
    y,
    w,
    h,
    heading,
    value,
    note,
    color,
    *,
    text_color="black",
    edge_color="black",
    heading_size=9.3,
    value_size=11.8,
    note_size=7.5,
):
    _, _, Rectangle = plotting()
    ax.add_patch(Rectangle((x - w / 2, y - h / 2), w, h, facecolor=color, edgecolor=edge_color, linewidth=1.4, zorder=2))
    if note:
        ax.text(x, y + h * 0.24, heading, ha="center", va="center", fontsize=heading_size, color=text_color, weight="bold", zorder=3)
        ax.text(x, y, value, ha="center", va="center", fontsize=value_size, color=text_color, weight="bold", zorder=3)
        ax.text(x, y - h * 0.26, note, ha="center", va="center", fontsize=note_size, color=text_color, zorder=3)
    else:
        lines = value.split("\n")
        ax.text(x, y + h * 0.18, heading, ha="center", va="center", fontsize=heading_size + 0.2, color=text_color, weight="bold", zorder=3)
        ax.text(x, y - h * 0.05, lines[0], ha="center", va="center", fontsize=value_size + 0.7, color=text_color, weight="bold", zorder=3)
        if len(lines) > 1:
            ax.text(x, y - h * 0.27, lines[1], ha="center", va="center", fontsize=note_size + 0.7, color=text_color, zorder=3)


def draw_arrow(ax, x1, y1, x2, y2, *, color=COLORS["arrow"], rad=0.0, linestyle="-", zorder=1):
    _, FancyArrowPatch, _ = plotting()
    ax.add_patch(
        FancyArrowPatch(
            (x1, y1),
            (x2, y2),
            arrowstyle="-|>",
            mutation_scale=13,
            linewidth=1.5,
            linestyle=linestyle,
            color=color,
            connectionstyle=f"arc3,rad={rad}",
            zorder=zorder,
        )
    )


def build_funnel_counts(rq1_root: Path) -> dict[str, int]:
    manifest = read_json(SOURCE_CODE / "generation" / "goals" / "mysql.json")
    rule_catalog = read_json(SOURCE_CODE / "generation" / "families" / "mysql.json")
    validation = read_jsonl(rq1_root / "certification.jsonl")
    scored = read_jsonl(BENCHMARKS / "mysql.jsonl")
    instances = len(validation)

    parse_rejected = sum(
        1
        for row in validation
        if row.get("status") == "unsupported_mysql" and str(row.get("error") or "").startswith("1064")
    )
    rejected = sum(1 for row in validation if row.get("status") == "unsupported_mysql")
    parseable = len(validation) - parse_rejected
    executable = len(scored)
    eq_count = sum(1 for row in scored if row.get("label") == "EQ")
    neq_count = sum(1 for row in scored if row.get("label") == "NEQ")

    return {
        "semantic_goals": len(manifest.get("goals") or []),
        "syntactic_families": len(rule_catalog.get("families") or []),
        "instantiated": instances,
        "parseable": parseable,
        "parse_rejected": parse_rejected,
        "exec_rejected": rejected - parse_rejected,
        "executable": executable,
        "eq": eq_count,
        "neq": neq_count,
    }


def draw(counts: dict[str, int], out_svg: Path) -> None:
    plt, _, _ = plotting()
    fig, ax = plt.subplots(figsize=(12.8, 2.55))
    ax.set_xlim(0.015, 0.995)
    ax.set_ylim(0.11, 0.90)
    ax.axis("off")

    draw_box(ax, 0.12, 0.70, 0.18, 0.21, "Semantic design", f"{counts['semantic_goals']:,}\nsemantic goals", "", COLORS["semantic"])
    draw_box(ax, 0.12, 0.34, 0.18, 0.21, "Syntax design", f"{counts['syntactic_families']:,}\nsyntactic families", "", COLORS["syntax"])
    draw_box(ax, 0.33, 0.52, 0.17, 0.24, "Instantiated", f"{counts['instantiated']:,}", "candidate pairs", COLORS["instantiated"])
    draw_box(ax, 0.53, 0.52, 0.17, 0.24, "Parse-able", f"{counts['parseable']:,}", f"{pct(counts['parseable'], counts['instantiated'])} of candidates", COLORS["parseable"])
    draw_box(ax, 0.72, 0.35, 0.17, 0.21, "Executable", f"{counts['executable']:,}", f"{pct(counts['executable'], counts['parseable'])} of parse-able", COLORS["executable"])
    draw_box(ax, 0.53, 0.78, 0.15, 0.17, "Parse rejected", f"{counts['parse_rejected']:,}", f"{pct(counts['parse_rejected'], counts['instantiated'])} of candidates", COLORS["reject"], text_color=COLORS["dark_text"], edge_color=COLORS["reject_edge"], heading_size=8.6, value_size=11.2, note_size=6.9)
    draw_box(ax, 0.72, 0.78, 0.15, 0.17, "Exec rejected", f"{counts['exec_rejected']:,}", f"{pct(counts['exec_rejected'], counts['parseable'])} of parse-able", COLORS["reject"], text_color=COLORS["dark_text"], edge_color=COLORS["reject_edge"], heading_size=8.6, value_size=11.2, note_size=6.9)
    draw_box(ax, 0.91, 0.48, 0.14, 0.20, r"$\mathrm{EQ}_{C}$", f"{counts['eq']:,}", f"{pct(counts['eq'], counts['executable'])} of executable", COLORS["eq"])
    draw_box(ax, 0.91, 0.25, 0.14, 0.20, r"$\mathrm{NEQ}_{C}$", f"{counts['neq']:,}", f"{pct(counts['neq'], counts['executable'])} of executable", COLORS["neq"])

    draw_arrow(ax, 0.12, 0.595, 0.12, 0.445)
    draw_arrow(ax, 0.21, 0.70, 0.245, 0.57, rad=-0.18, zorder=4)
    draw_arrow(ax, 0.21, 0.34, 0.245, 0.47, rad=0.18, zorder=4)
    draw_arrow(ax, 0.415, 0.52, 0.445, 0.52)
    draw_arrow(ax, 0.40, 0.61, 0.455, 0.73, rad=0.18)
    draw_arrow(ax, 0.615, 0.52, 0.635, 0.39, rad=-0.12)
    draw_arrow(ax, 0.61, 0.61, 0.645, 0.73, rad=0.16)
    draw_arrow(ax, 0.805, 0.38, 0.84, 0.47, rad=0.08)
    draw_arrow(ax, 0.805, 0.32, 0.84, 0.26, rad=-0.08)

    out_svg.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout(pad=0)
    fig.savefig(out_svg, bbox_inches="tight", pad_inches=0)
    fig.savefig(out_svg.with_suffix(".pdf"), bbox_inches="tight", pad_inches=0)
    plt.close(fig)


GROUP_SPECS = [
    (
        "Constraints/templates",
        "Constraints",
        "C",
        {
            "constraint",
            "semantic_template",
        },
    ),
    (
        "NULL semantics",
        "NULL",
        "N",
        {
            "null",
            "mysql_null_safe",
            "nullif",
            "null_literal",
            "three_valued_logic",
            "coalesce",
            "empty_input",
            "empty_result",
        },
    ),
    (
        "Aggregation/grouping",
        "Aggregation",
        "A",
        {
            "aggregation",
            "advanced_grouping",
            "having",
            "grouping",
            "filter",
            "count",
            "aggregation_sum",
            "distinct",
        },
    ),
    (
        "Predicates/booleans",
        "Predicates",
        "P",
        {
            "predicate_logic",
            "predicate",
            "comparison",
            "where",
            "like",
            "in_predicate",
            "is_true",
            "is_false",
            "boolean_not",
            "boolean_coercion",
            "truthiness",
        },
    ),
    (
        "Scalar/functions",
        "Scalar",
        "S",
        {
            "scalar_expression",
            "scalar_function",
            "string_function",
            "concat_function",
            "numeric_function",
            "numeric",
            "arithmetic",
            "integer_arithmetic",
            "mod",
            "power",
            "mysql_conditional",
            "temporal_function",
            "json_function",
            "mysql_json",
            "literal",
            "literal_constant",
            "numeric_literal",
            "cast",
            "type_coercion",
        },
    ),
    (
        "Joins/bag/set",
        "Join/Bag/Set",
        "J",
        {
            "bag",
            "self_join",
            "join",
            "left_join",
            "set_operation",
            "union",
            "intersect",
            "except",
            "projection",
        },
    ),
    (
        "Orders",
        "Orders",
        "O",
        {
            "ordering_limit",
            "order_by",
            "limit",
            "window",
            "window_over",
            "window_partition",
            "window_frame",
        },
    ),
    (
        "Subqueries/CTEs",
        "Subquery/CTE",
        "Q",
        {
            "subquery",
            "in_subquery",
            "exists",
            "cte",
        },
    ),
]


def row_groups(features: list[str]) -> list[str]:
    feature_set = {str(feature) for feature in features}
    groups = [name for name, _, _, members in GROUP_SPECS if feature_set & members]
    return groups or (["Other"] if feature_set else [])


def build_matrix(rows: list[dict]) -> tuple[list[str], list[str], list[list[float]]]:
    group_counts: Counter[str] = Counter()
    pair_counts: Counter[tuple[str, str]] = Counter()

    for row in rows:
        groups = row_groups(row.get("features", []) or [])
        group_counts.update(groups)
        for a, b in combinations(sorted(groups), 2):
            pair_counts[(a, b)] += 1

    ordered = [name for name, _, _, _ in GROUP_SPECS if group_counts[name]]
    labels = {name: label for name, label, _, _ in GROUP_SPECS}
    abbreviations = {name: abbreviation for name, _, abbreviation, _ in GROUP_SPECS}
    y_labels = [labels[name] for name in ordered]
    x_labels = [abbreviations[name] for name in ordered]

    matrix = [[0.0 for _ in ordered] for _ in ordered]
    for i, a in enumerate(ordered):
        for j, b in enumerate(ordered):
            matrix[i][j] = group_counts[a] if i == j else pair_counts.get(tuple(sorted((a, b))), 0)
    return y_labels, x_labels, matrix


def save_heatmap(path: Path, y_labels: list[str], x_labels: list[str], matrix: list[list[float]]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap

    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 8,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "axes.unicode_minus": False,
        }
    )

    cmap = LinearSegmentedColormap.from_list(
        "sky_sunset",
        ["#f7fbff", "#d7ecff", "#b9d9f2", "#e8c2df", "#cf8bb8", "#9b5c9a"],
    )

    fig, ax = plt.subplots(figsize=(7.1, 4.5))
    im = ax.imshow(matrix, aspect="auto", cmap=cmap)
    ax.set_xticks(range(len(x_labels)), labels=x_labels, rotation=0, ha="center", fontsize=8)
    ax.set_yticks(range(len(y_labels)), labels=y_labels, fontsize=8)

    max_value = max((value for row in matrix for value in row if math.isfinite(value)), default=0)
    for i, row in enumerate(matrix):
        for j, value in enumerate(row):
            color = "white" if max_value and value / max_value > 0.58 else "#1f2933"
            ax.text(j, i, f"{value:.0f}", ha="center", va="center", fontsize=7, color=color)

    cbar = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.02)
    cbar.set_label("Pairs")
    fig.tight_layout(pad=0.2)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, bbox_inches="tight", pad_inches=0.01)
    fig.savefig(path.with_suffix(".pdf"), bbox_inches="tight", pad_inches=0.01)
    plt.close(fig)

def build_feature_distribution_counts(rows: list[dict]) -> tuple[list[str], list[int], list[int]]:
    counts: dict[str, Counter[str]] = {name: Counter() for name, _, _, _ in GROUP_SPECS}

    for row in rows:
        label = str(row.get("label") or "")
        if label not in {"EQ", "NEQ"}:
            continue
        for group in row_groups(row.get("features", []) or []):
            if group in counts:
                counts[group][label] += 1

    labels_by_group = {name: label for name, label, _, _ in GROUP_SPECS}
    ordered = [name for name, _, _, _ in GROUP_SPECS if counts[name]["EQ"] or counts[name]["NEQ"]]
    y_labels = [labels_by_group[name] for name in ordered]
    eq_counts = [counts[name]["EQ"] for name in ordered]
    neq_counts = [counts[name]["NEQ"] for name in ordered]
    return y_labels, eq_counts, neq_counts


def save_distribution(path: Path, y_labels: list[str], eq_counts: list[int], neq_counts: list[int]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 8,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "mathtext.fontset": "dejavusans",
            "axes.unicode_minus": False,
        }
    )

    y_pos = list(range(len(y_labels)))
    totals = [eq + neq for eq, neq in zip(eq_counts, neq_counts)]
    eq_pct = [100 * eq / total if total else 0 for eq, total in zip(eq_counts, totals)]
    neq_pct = [100 * neq / total if total else 0 for neq, total in zip(neq_counts, totals)]
    fig, ax = plt.subplots(figsize=(4.9, 2.7))

    eq_color = "#4E79A7"
    neq_color = "#D85656"
    ax.barh(y_pos, eq_pct, color=eq_color, label=r"$\mathrm{EQ}_{C}$", height=0.58)
    ax.barh(y_pos, neq_pct, left=eq_pct, color=neq_color, label=r"$\mathrm{NEQ}_{C}$", height=0.58)

    for i, (eq, neq, total, ep, np) in enumerate(zip(eq_counts, neq_counts, totals, eq_pct, neq_pct)):
        if total == 0:
            continue
        ax.text(ep / 2, i, f"{ep:.0f}%", ha="center", va="center", fontsize=7, color="white")
        ax.text(ep + np / 2, i, f"{np:.0f}%", ha="center", va="center", fontsize=7, color="white")
        ax.text(102.2, i, f"n={total:,}", ha="left", va="center", fontsize=7, color="#334155")

    ax.set_yticks(y_pos, labels=y_labels, fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("Share within feature group (%)")
    ax.set_xticks([0, 50, 100])
    ax.grid(axis="x", alpha=0.18, linewidth=0.6)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="lower center", bbox_to_anchor=(0.56, -0.31), frameon=False, fontsize=8, ncol=2)
    ax.set_xlim(0, 113)

    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout(pad=0.25)
    fig.savefig(path, bbox_inches="tight", pad_inches=0.01)
    fig.savefig(path.with_suffix(".pdf"), bbox_inches="tight", pad_inches=0.01)
    plt.close(fig)

def node_name(node: exp.Expression) -> str:
    return type(node).__name__


def child_expressions(node: exp.Expression) -> list[exp.Expression]:
    return [child for child in node.iter_expressions() if isinstance(child, exp.Expression)]


def ast_kgrams(expression: exp.Expression, max_k: int) -> dict[int, set[tuple[str, ...]]]:
    grams: dict[int, set[tuple[str, ...]]] = {k: set() for k in range(1, max_k + 1)}

    def visit(node: exp.Expression, path: tuple[str, ...]) -> None:
        next_path = path + (node_name(node),)
        for k in range(1, max_k + 1):
            if len(next_path) >= k:
                grams[k].add(next_path[-k:])
        for child in child_expressions(node):
            visit(child, next_path)

    visit(expression, ())
    return grams


def production_signature(node: exp.Expression) -> str:
    rhs: list[str] = []
    for arg_name, value in sorted(node.args.items()):
        if isinstance(value, exp.Expression):
            rhs.append(f"{arg_name}:{node_name(value)}")
        elif isinstance(value, list):
            child_kinds = [node_name(item) for item in value if isinstance(item, exp.Expression)]
            if child_kinds:
                rhs.append(f"{arg_name}:[{','.join(child_kinds)}]")
    return f"{node_name(node)} -> {' '.join(rhs) if rhs else '<leaf>'}"


def ast_productions(expression: exp.Expression) -> set[str]:
    return {production_signature(node) for node in expression.walk()}


def select_skeleton_signature(node: exp.Select) -> str:
    rhs: list[str] = []
    for arg_name, value in sorted(node.args.items()):
        if arg_name == "expressions":
            if value:
                rhs.append("expressions:[EXPR]")
        elif isinstance(value, exp.Expression):
            rhs.append(f"{arg_name}:{node_name(value)}")
        elif isinstance(value, list):
            child_kinds = [node_name(item) for item in value if isinstance(item, exp.Expression)]
            if child_kinds:
                rhs.append(f"{arg_name}:[{child_kinds[0]}]")
    return f"Select -> {' '.join(rhs) if rhs else '<leaf>'}"


def select_skeletons(expression: exp.Expression) -> set[str]:
    return {select_skeleton_signature(node) for node in expression.find_all(exp.Select)}


def parse_pair(row: dict[str, Any], dialect: str) -> tuple[list[exp.Expression], str | None]:
    expressions: list[exp.Expression] = []
    try:
        expressions.append(sqlglot.parse_one(str(row["sql"][0]), read=dialect))
        expressions.append(sqlglot.parse_one(str(row["sql"][1]), read=dialect))
    except Exception as exc:
        return [], str(exc)
    return expressions, None


def coverage_row(metric: str, numerator: int, denominator: int, scope: str) -> dict[str, Any]:
    coverage = round(100.0 * numerator / denominator, 2) if denominator else 0.0
    return {
        "metric": metric,
        "covered": numerator,
        "total": denominator,
        "coverage_percent": coverage,
        "scope": scope,
    }


def write_csv(out_dir: Path, name: str, rows: list[dict[str, Any]], fields: list[str]) -> None:
    path = out_dir / f"{name}.csv"
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def compute_metrics(generated: list[dict[str, Any]], admitted: list[dict[str, Any]], dialect: str, max_k: int) -> dict[str, Any]:
    generated_productions: set[str] = set()
    admitted_productions: set[str] = set()
    generated_node_kinds: set[str] = set()
    admitted_node_kinds: set[str] = set()
    generated_select_skeletons: set[str] = set()
    admitted_select_skeletons: set[str] = set()
    admitted_kgrams: dict[int, set[tuple[str, ...]]] = {k: set() for k in range(1, max_k + 1)}
    generated_parse_failures: list[dict[str, str]] = []
    admitted_parse_failures: list[dict[str, str]] = []

    def add_profile(row: dict[str, Any], *, admitted_row: bool) -> None:
        expressions, error = parse_pair(row, dialect)
        if error:
            failures = admitted_parse_failures if admitted_row else generated_parse_failures
            failures.append({"id": str(row.get("id", "")), "error": error})
            return
        productions = set().union(*(ast_productions(expression) for expression in expressions))
        node_kinds = {node_name(node) for expression in expressions for node in expression.walk()}
        skeletons = set().union(*(select_skeletons(expression) for expression in expressions))
        if admitted_row:
            admitted_productions.update(productions)
            admitted_node_kinds.update(node_kinds)
            admitted_select_skeletons.update(skeletons)
            for expression in expressions:
                grams = ast_kgrams(expression, max_k=max_k)
                for k, values in grams.items():
                    admitted_kgrams[k].update(values)
        else:
            generated_productions.update(productions)
            generated_node_kinds.update(node_kinds)
            generated_select_skeletons.update(skeletons)

    retained_ids = {row["id"] for row in admitted}
    for row in admitted:
        add_profile(row, admitted_row=True)
    generated_productions.update(admitted_productions)
    generated_node_kinds.update(admitted_node_kinds)
    generated_select_skeletons.update(admitted_select_skeletons)
    generated_parse_failures.extend(admitted_parse_failures)
    for row in generated:
        if row["id"] not in retained_ids:
            add_profile(row, admitted_row=False)

    production_missing = sorted(generated_productions - admitted_productions)
    node_kind_missing = sorted(generated_node_kinds - admitted_node_kinds)
    select_skeleton_missing = sorted(generated_select_skeletons - admitted_select_skeletons)
    return {
        "dialect": dialect,
        "parser": f"sqlglot {sqlglot.__version__}",
        "generated_candidates": len(generated),
        "admitted_pairs": len(admitted),
        "parseable_generated_candidates": len(generated) - len(generated_parse_failures),
        "parseable_admitted_pairs": len(admitted) - len(admitted_parse_failures),
        "generated_parse_failures": len(generated_parse_failures),
        "admitted_parse_failures": len(admitted_parse_failures),
        "production_coverage": {
            "selected_mysql_select_profile_productions_total": len(generated_productions),
            "admitted_query_productions_covered": len(generated_productions & admitted_productions),
            "coverage_percent": round(100.0 * len(generated_productions & admitted_productions) / len(generated_productions), 2) if generated_productions else 0.0,
            "missing_count": len(production_missing),
            "definition": "Normalized SQLGlot AST expansion productions; literal values are ignored.",
        },
        "ast_node_kind_coverage": {
            "selected_mysql_select_profile_node_kinds_total": len(generated_node_kinds),
            "admitted_query_node_kinds_covered": len(generated_node_kinds & admitted_node_kinds),
            "coverage_percent": round(100.0 * len(generated_node_kinds & admitted_node_kinds) / len(generated_node_kinds), 2) if generated_node_kinds else 0.0,
            "missing_count": len(node_kind_missing),
        },
        "select_skeleton_coverage": {
            "selected_mysql_select_skeletons_total": len(generated_select_skeletons),
            "admitted_query_select_skeletons_covered": len(generated_select_skeletons & admitted_select_skeletons),
            "coverage_percent": round(100.0 * len(generated_select_skeletons & admitted_select_skeletons) / len(generated_select_skeletons), 2) if generated_select_skeletons else 0.0,
            "missing_count": len(select_skeleton_missing),
            "definition": "SELECT productions normalized to clause skeletons; expression operator kinds are collapsed to EXPR.",
        },
        "ast_kgram_diversity": {
            f"distinct_ast_{k}_grams": len(admitted_kgrams[k])
            for k in range(1, max_k + 1)
        },
        "missing": {
            "productions": production_missing,
            "node_kinds": node_kind_missing,
            "select_skeletons": select_skeleton_missing,
        },
    }


def write_outputs(out_dir: Path, metrics: dict[str, Any], include_missing: bool) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    public_metrics = dict(metrics)
    if not include_missing:
        public_metrics.pop("missing", None)
    (out_dir / "rq1_syntax_coverage_summary.json").write_text(json.dumps(public_metrics, indent=2, sort_keys=True) + "\n")

    production = metrics["production_coverage"]
    node = metrics["ast_node_kind_coverage"]
    skeleton = metrics["select_skeleton_coverage"]
    write_csv(
        out_dir,
        "rq1_ast_production_coverage",
        [
            coverage_row(
                "ast_production_coverage",
                production["admitted_query_productions_covered"],
                production["selected_mysql_select_profile_productions_total"],
                "selected MySQL SELECT profile, denominator from generated candidates",
            )
        ],
        ["metric", "covered", "total", "coverage_percent", "scope"],
    )
    write_csv(
        out_dir,
        "rq1_ast_node_kind_coverage",
        [
            coverage_row(
                "ast_node_kind_coverage",
                node["admitted_query_node_kinds_covered"],
                node["selected_mysql_select_profile_node_kinds_total"],
                "selected MySQL SELECT profile, denominator from generated candidates",
            )
        ],
        ["metric", "covered", "total", "coverage_percent", "scope"],
    )
    write_csv(
        out_dir,
        "rq1_select_skeleton_coverage",
        [
            coverage_row(
                "select_skeleton_coverage",
                skeleton["admitted_query_select_skeletons_covered"],
                skeleton["selected_mysql_select_skeletons_total"],
                "SELECT clause skeletons with expression operator kinds collapsed to EXPR",
            )
        ],
        ["metric", "covered", "total", "coverage_percent", "scope"],
    )
    kgram_rows = [
        {"metric": metric, "value": value, "scope": "admitted query pairs"}
        for metric, value in metrics["ast_kgram_diversity"].items()
    ]
    write_csv(out_dir, "rq1_ast_kgram_diversity", kgram_rows, ["metric", "value", "scope"])
    if include_missing:
        for key, values in metrics["missing"].items():
            rows = [{"item": value} for value in values]
            write_csv(out_dir, f"rq1_missing_{key}", rows, ["item"])


def main() -> None:
    FIGURES.mkdir(parents=True, exist_ok=True)
    TABLES.mkdir(parents=True, exist_ok=True)

    draw(build_funnel_counts(RQ1), FIGURES / "rq1_validity_funnel_bw.svg")
    pair_rows = read_jsonl(BENCHMARKS / "mysql.jsonl")
    labels, eq_counts, neq_counts = build_feature_distribution_counts(pair_rows)
    save_distribution(
        FIGURES / "rq1_feature_group_label_distribution.svg",
        labels,
        eq_counts,
        neq_counts,
    )
    y_labels, x_labels, matrix = build_matrix(pair_rows)
    save_heatmap(FIGURES / "rq1_feature_group_cooccurrence_heatmap.svg", y_labels, x_labels, matrix)
    metrics = compute_metrics(
        pair_rows + [{"id": x["id"], "sql": [x["q1"], x["q2"]]} for x in read_jsonl(RQ1 / "rejected.jsonl")],
        pair_rows,
        dialect="mysql",
        max_k=3,
    )
    write_outputs(TABLES, metrics, include_missing=True)
    rows = []
    for title, filename in (("Grammar productions", "production"), ("AST node kinds", "node_kind")):
        with (TABLES / f"rq1_ast_{filename}_coverage.csv").open() as source:
            item = next(csv.DictReader(source))
        rows.append([title, item["covered"], item["total"], item["coverage_percent"] + r"\%"])
    for k in (1, 2, 3):
        rows.append([f"Distinct AST-{k} grams", f"{metrics['ast_kgram_diversity'][f'distinct_ast_{k}_grams']:,}", "--", "--"])
    write_table("table3_syntax", ["Metric", "Covered/Distinct", "Total", "Share"], rows)
    print(
        "RQ1 outputs written to "
        f"{FIGURES.relative_to(ROOT)} and {TABLES.relative_to(ROOT)}"
    )


if __name__ == "__main__":
    main()
