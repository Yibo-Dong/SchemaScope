from __future__ import annotations

import csv
import os
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
_cache_root = Path(
    os.environ.get("SCHEMASCOPE_ARTIFACT_CACHE", str(Path(os.environ.get("TMPDIR", "/tmp")) / "SCHEMASCOPE-artifact-cache"))
)
os.environ.setdefault("MPLCONFIGDIR", str(_cache_root / "mplconfig"))
os.environ.setdefault("XDG_CACHE_HOME", str(_cache_root / "xdg"))
Path(os.environ["MPLCONFIGDIR"]).mkdir(parents=True, exist_ok=True)
Path(os.environ["XDG_CACHE_HOME"]).mkdir(parents=True, exist_ok=True)
TABLES = ROOT / "output" / "tables" / "rq3"
FIGURES = ROOT / "output" / "figures"
from common import BENCHMARKS, records, scores, write_csv

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

plt.rcParams.update({"font.family": "DejaVu Sans", "pdf.fonttype": 42, "ps.fonttype": 42, "axes.unicode_minus": False})


TOOLS = ["polygon", "qed", "veriEQL"]

GROUP_SPECS = [
    ("Constraints", {"constraint", "semantic_template"}),
    (
        "NULL",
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
    ("Aggregation", {"aggregation", "advanced_grouping", "having", "grouping", "filter", "count", "aggregation_sum", "distinct"}),
    (
        "Predicates",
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
        "Scalar",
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
    ("Bag/Set/Join", {"bag", "self_join", "join", "left_join", "set_operation", "union", "intersect", "except", "projection"}),
    ("Orders", {"ordering_limit", "order_by", "limit", "window", "window_over", "window_partition", "window_frame"}),
    ("Subquery/CTE", {"subquery", "in_subquery", "exists", "cte"}),
]

def pct(num: int, den: int) -> float:
    return round(100.0 * num / den, 2) if den else 0.0


def row_groups(row: dict[str, Any]) -> list[str]:
    features = {str(feature) for feature in row.get("features", []) or []}
    groups = [name for name, members in GROUP_SPECS if features & members]
    return groups or ["Other"]


def raw_bucket(row: dict[str, Any]) -> str:
    category = str(row.get("category") or row.get("outcome") or "").lower()
    status = str(row.get("status") or "").upper()
    if category == "unsupported":
        return "unsupported"
    if category == "crash":
        return "crash"
    if status == "EQ":
        return "returned_eq"
    if status == "NEQ":
        return "returned_neq"
    if category == "error":
        return "error"
    if category == "timeout":
        return "timeout"
    if category == "unknown":
        return "unknown"
    return "unresolved"


def summary_bucket(row: dict[str, Any]) -> str:
    bucket = raw_bucket(row)
    category = str(row.get("category") or row.get("outcome") or "").lower()
    if bucket == "unsupported":
        return "unsupported"
    if bucket == "crash":
        return "crash"
    if bucket == "timeout":
        return "timeout"
    if category == "correct":
        return "correct"
    if category == "wrong_answer":
        return "wrong"
    return "unresolved"


def label_direction(row: dict[str, Any]) -> str:
    expected = str(row.get("expected_relation") or "").lower()
    edge = str(row.get("edge_type") or "").upper()
    if expected == "equivalent" or edge == "EQ":
        return "EQ_C"
    if expected == "non_equivalent" or edge == "NEQ":
        return "NEQ_C"
    return ""


def checker_direction(row: dict[str, Any]) -> str:
    status = str(row.get("status") or "").upper()
    return status if status in {"EQ", "NEQ"} else ""


def build_overall(rows: list[dict[str, Any]], admitted_total: int) -> list[dict[str, Any]]:
    rows_by_tool: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        rows_by_tool[str(row.get("tool") or "")].append(row)

    out_rows: list[dict[str, Any]] = []
    for checker in TOOLS:
        tool_rows = rows_by_tool.get(checker, [])
        counts = Counter(raw_bucket(row) for row in tool_rows)
        summary = Counter(summary_bucket(row) for row in tool_rows)
        returned_eq = counts["returned_eq"]
        returned_neq = counts["returned_neq"]
        out_rows.append(
            {
                "checker": checker,
                "total_admitted_items": admitted_total or len(tool_rows),
                "correct": summary["correct"],
                "wrong": summary["wrong"],
                "unsupported": summary["unsupported"],
                "unresolved": summary["unresolved"],
                "timeout": summary["timeout"],
                "crash": summary["crash"],
                "correct_pct": pct(summary["correct"], admitted_total or len(tool_rows)),
                "wrong_pct": pct(summary["wrong"], admitted_total or len(tool_rows)),
                "unsupported_pct": pct(summary["unsupported"], admitted_total or len(tool_rows)),
                "unresolved_pct": pct(summary["unresolved"], admitted_total or len(tool_rows)),
                "timeout_pct": pct(summary["timeout"], admitted_total or len(tool_rows)),
                "crash_pct": pct(summary["crash"], admitted_total or len(tool_rows)),
                "raw_unsupported": counts["unsupported"],
                "raw_error": counts["error"],
                "raw_crash": counts["crash"],
                "raw_timeout": counts["timeout"],
                "raw_unknown": counts["unknown"],
                "returned_eq": returned_eq,
                "returned_neq": returned_neq,
                "returned_total": returned_eq + returned_neq,
            }
        )
    return out_rows


def build_wrong_breakdown(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counters: dict[str, Counter[str]] = {tool: Counter() for tool in TOOLS}
    for row in rows:
        checker = str(row.get("tool") or "")
        if checker not in counters or summary_bucket(row) != "wrong":
            continue
        direction = checker_direction(row)
        bounded = label_direction(row)
        if direction == "EQ" and bounded == "NEQ_C":
            counters[checker]["false_eq"] += 1
        elif direction == "NEQ" and bounded == "EQ_C":
            counters[checker]["false_neq"] += 1
        else:
            counters[checker]["other_wrong"] += 1

    return [
        {
            "checker": checker,
            "wrong_total": counters[checker]["false_eq"] + counters[checker]["false_neq"] + counters[checker]["other_wrong"],
            "false_eq": counters[checker]["false_eq"],
            "false_neq": counters[checker]["false_neq"],
            "other_wrong": counters[checker]["other_wrong"],
            "false_eq_pct_of_wrong": pct(counters[checker]["false_eq"], counters[checker]["false_eq"] + counters[checker]["false_neq"] + counters[checker]["other_wrong"]),
        }
        for checker in TOOLS
    ]


def build_wrong_by_behavior_group(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counters: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    group_totals: Counter[tuple[str, str]] = Counter()
    for row in rows:
        checker = str(row.get("tool") or "")
        if checker not in TOOLS:
            continue
        groups = row_groups(row)
        for group in groups:
            group_totals[(checker, group)] += 1
        if summary_bucket(row) != "wrong":
            continue
        direction = checker_direction(row)
        bounded = label_direction(row)
        for group in groups:
            if direction == "EQ" and bounded == "NEQ_C":
                counters[(checker, group)]["false_eq"] += 1
            elif direction == "NEQ" and bounded == "EQ_C":
                counters[(checker, group)]["false_neq"] += 1
            else:
                counters[(checker, group)]["other_wrong"] += 1

    out_rows: list[dict[str, Any]] = []
    for checker in TOOLS:
        for group, _members in GROUP_SPECS:
            counts = counters[(checker, group)]
            wrong_total = counts["false_eq"] + counts["false_neq"] + counts["other_wrong"]
            total = group_totals[(checker, group)]
            out_rows.append(
                {
                    "checker": checker,
                    "group": group,
                    "total": total,
                    "wrong_total": wrong_total,
                    "false_eq": counts["false_eq"],
                    "false_neq": counts["false_neq"],
                    "other_wrong": counts["other_wrong"],
                    "wrong_pct": pct(wrong_total, total),
                    "false_eq_pct_of_wrong": pct(counts["false_eq"], wrong_total),
                    "false_neq_pct_of_wrong": pct(counts["false_neq"], wrong_total),
                }
            )
    return out_rows


CHECKER_ORDER = ["polygon", "qed", "veriEQL"]
CHECKER_LABELS = {"polygon": "Polygon", "qed": "QED", "veriEQL": "VeriEQL"}

OUTCOME_ORDER = ["correct", "unresolved", "timeout", "wrong", "crash", "unsupported"]
OUTCOME_LABELS = {
    "correct": "Correct",
    "wrong": "Wrong",
    "unsupported": "Unsupported",
    "unresolved": "Unresolved",
    "timeout": "Timeout",
    "crash": "Crash",
}
OUTCOME_COLORS = {
    "correct": "#76B07D",
    "wrong": "#D95F5F",
    "unsupported": "#B8B8B8",
    "unresolved": "#8DBBD2",
    "timeout": "#3F7FA6",
    "crash": "#4B3F72",
}

GROUP_ORDER = [
    "Constraints",
    "NULL",
    "Aggregation",
    "Predicates",
    "Scalar",
    "Bag/Set/Join",
    "Orders",
    "Subquery/CTE",
]
GROUP_ABBREVIATIONS = {
    "Constraints": "C",
    "NULL": "N",
    "Aggregation": "A",
    "Predicates": "P",
    "Scalar": "S",
    "Bag/Set/Join": "J",
    "Orders": "O",
    "Subquery/CTE": "Q",
}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open() as f:
        return list(csv.DictReader(f))


def save_all(fig: plt.Figure, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, bbox_inches="tight", pad_inches=0.02)
    if path.suffix.lower() == ".pdf":
        fig.savefig(path.with_suffix(".svg"), bbox_inches="tight", pad_inches=0.02)
    elif path.suffix.lower() == ".svg":
        fig.savefig(path.with_suffix(".pdf"), bbox_inches="tight", pad_inches=0.02)


def build_capability_funnel(overall_csv: Path, output_pdf: Path) -> None:
    rows = {row["checker"]: row for row in read_csv(overall_csv)}
    labels = [CHECKER_LABELS[checker] for checker in CHECKER_ORDER]

    fig, ax = plt.subplots(figsize=(7.2, 2.65))
    y_positions = list(range(len(CHECKER_ORDER)))
    left = [0.0] * len(CHECKER_ORDER)

    tiny_label_offsets = {"crash": -0.5, "wrong": -0.5, "correct": -0.5}

    for outcome in OUTCOME_ORDER:
        counts = [int(rows[checker][outcome]) for checker in CHECKER_ORDER]
        widths = [100 * n / int(rows[name]["total_admitted_items"])
                  for n, name in zip(counts, CHECKER_ORDER)]
        bars = ax.barh(
            y_positions,
            widths,
            left=left,
            height=0.58,
            label=OUTCOME_LABELS[outcome],
            color=OUTCOME_COLORS[outcome],
            edgecolor="white",
            linewidth=0.8,
        )
        for idx, (bar, width, count) in enumerate(zip(bars, widths, counts)):
            if count == 0:
                continue
            y_center = bar.get_y() + bar.get_height() / 2
            x_center = left[idx] + width / 2
            label_text = f"{width:.1f}%"
            if width >= 4.0:
                text_color = "white" if outcome in {"wrong", "timeout", "crash"} else "#1f2933"
                ax.text(
                    x_center,
                    y_center,
                    label_text,
                    ha="center",
                    va="center",
                    fontsize=8,
                    color=text_color,
                )
            else:
                y_offset = tiny_label_offsets.get(outcome, 0.5)
                x_offset = -3.8 if outcome == "crash" and CHECKER_ORDER[idx] == "qed" else 0
                ax.annotate(
                    label_text,
                    xy=(x_center, y_center),
                    xytext=(x_center + x_offset, y_center + y_offset),
                    ha="center",
                    va="center",
                    fontsize=7.5,
                    color="#1f2933",
                    bbox={
                        "boxstyle": "round,pad=0.12",
                        "facecolor": "white",
                        "edgecolor": "none",
                        "alpha": 0.9,
                    },
                    arrowprops={
                        "arrowstyle": "-",
                        "connectionstyle": "angle,angleA=0,angleB=90" if x_offset else "arc3",
                        "color": "#4b5563",
                        "linewidth": 0.45,
                        "shrinkA": 0,
                        "shrinkB": 0,
                    },
                    clip_on=False,
                )
        left = [left[i] + widths[i] for i in range(len(widths))]

    ax.set_xlim(0, 100)
    ax.set_xlabel("% of admitted MySQL benchmark items")
    ax.set_yticks(y_positions, labels=labels)
    ax.set_ylim(len(labels) - 1 + 0.66, -0.41)
    ax.grid(axis="x", alpha=0.25, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_visible(False)
    ax.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, 1.24),
        ncol=6,
        frameon=False,
        fontsize=8,
        handlelength=1.2,
        columnspacing=1.1,
    )
    fig.tight_layout(pad=0.35)
    save_all(fig, output_pdf)
    plt.close(fig)


def build_wrong_direction_heatmap(
    wrong_by_group_csv: Path,
    wrong_breakdown_csv: Path,
    direction: str,
    label: str,
    colors: list[str],
    vmax: float,
    output_pdf: Path,
) -> None:
    csv_rows = read_csv(wrong_by_group_csv)
    wrong_totals = {row["checker"]: int(row["wrong_total"]) for row in read_csv(wrong_breakdown_csv)}
    values: dict[tuple[str, str], float] = {}
    for row in csv_rows:
        checker = row["checker"]
        denominator = wrong_totals[checker]
        values[(checker, row["group"])] = 100.0 * int(row[direction]) / denominator if denominator else 0.0
    matrix = [[values[(checker, group)] for group in GROUP_ORDER] for checker in CHECKER_ORDER]

    cmap = LinearSegmentedColormap.from_list(f"rq3_{direction}", colors)

    def fmt_pct(value: float) -> str:
        if value == 0:
            return "0"
        if value < 10:
            return f"{value:.1f}"
        return f"{value:.0f}"

    fig, ax = plt.subplots(figsize=(7.35, 2.65))
    image = ax.imshow(matrix, aspect="auto", cmap=cmap, vmin=0, vmax=vmax)
    ax.set_xticks(
        range(len(GROUP_ORDER)),
        labels=[GROUP_ABBREVIATIONS[group] for group in GROUP_ORDER],
        rotation=0,
        ha="center",
        fontsize=8.5,
    )
    ax.set_yticks(range(len(CHECKER_ORDER)), labels=[CHECKER_LABELS[c] for c in CHECKER_ORDER], fontsize=8)

    for i, row in enumerate(matrix):
        for j, value in enumerate(row):
            color = "white" if value >= 0.6 * vmax else "#1f2933"
            ax.text(j, i, fmt_pct(value), ha="center", va="center", fontsize=8, color=color)

    ax.tick_params(length=0)
    for spine in ax.spines.values():
        spine.set_visible(False)
    cbar = fig.colorbar(image, ax=ax, fraction=0.035, pad=0.02)
    cbar.set_label(f"{label} (% of wrong answers)", fontsize=8)
    cbar.set_ticks([i * vmax / 5 for i in range(6)])
    cbar.ax.tick_params(labelsize=8)
    fig.tight_layout(pad=0.35)
    save_all(fig, output_pdf)
    plt.close(fig)


def main():
    cases = {r["id"]: r for r in records(BENCHMARKS / "mysql.jsonl")}
    rows = []
    for r in scores("mysql"):
        category = {"Correct": "correct", "Wrong": "wrong_answer"}.get(r["category"], r["category"].lower())
        if category == "unresolved":
            category = "unknown" if r["status"] == "UNKNOWN" else "error"
        rows.append(dict(tool=r["tool"], status=r["status"], category=category, edge_type=r["label"],
                         features=cases[r["id"]]["features"]))
    write_csv(TABLES / "rq3_overall_capability_funnel.csv", build_overall(rows, len(cases)))
    write_csv(TABLES / "rq3_wrong_answer_breakdown.csv", build_wrong_breakdown(rows))
    write_csv(TABLES / "rq3_wrong_answers_by_behavior_group.csv", build_wrong_by_behavior_group(rows))
    FIGURES.mkdir(exist_ok=True, parents=True)
    build_capability_funnel(TABLES / "rq3_overall_capability_funnel.csv", FIGURES / "rq2_capability_funnel.pdf")
    build_wrong_direction_heatmap(
        TABLES / "rq3_wrong_answers_by_behavior_group.csv",
        TABLES / "rq3_wrong_answer_breakdown.csv",
        "false_eq",
        "False EQ",
        ["#fff7fb", "#fde0ef", "#f7b6d2", "#df7fb0", "#b84d8a", "#7a1f5c"],
        100,
        FIGURES / "rq2_false_eq_behavior_heatmap.pdf",
    )
    build_wrong_direction_heatmap(
        TABLES / "rq3_wrong_answers_by_behavior_group.csv",
        TABLES / "rq3_wrong_answer_breakdown.csv",
        "false_neq",
        "False NEQ",
        ["#f7fbff", "#c6dbef", "#6baed6", "#3182bd", "#08519c", "#08306b"],
        25,
        FIGURES / "rq2_false_neq_behavior_heatmap.pdf",
    )


if __name__ == "__main__":
    main()
