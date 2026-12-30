from common import OUT, scores
import csv
import json
import os
from collections import Counter
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/schemascope-mpl")
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

DIALECTS = ["mysql", "mariadb", "postgres", "duckdb", "sqlite"]
CHECKERS = ["polygon", "qed", "veriEQL"]
LABELS = {"mysql": "MySQL", "mariadb": "MariaDB", "postgres": "PostgreSQL", "duckdb": "DuckDB", "sqlite": "SQLite"}
COLORS = {"polygon": "#1f77b4", "qed": "#ff7f0e", "veriEQL": "#2ca02c"}
NORMAL = {"postgres": "postgresql"}


ALIAS_ONLY = {"mariadb"}


def route(row: dict, dialect: str) -> str:
    if row.get("transpiled_from") or dialect in ALIAS_ONLY:
        return "non_native"
    return "native" if (row.get("checker_dialect") or dialect) == NORMAL.get(dialect, dialect) else "non_native"


def style(route_name, color):
    return dict(facecolor=color if route_name == "native" else "white", edgecolor=color, hatch="", linewidth=0.9)


def main():
    figs = OUT / "figures"
    tables = OUT / "tables/rq5"
    tables.mkdir(parents=True, exist_ok=True)
    rows, routes = [], {}
    for dialect in DIALECTS:
        results = list(scores(dialect))
        for tool in CHECKERS:
            sub = [r for r in results if r["tool"] == tool]
            cats = Counter((r["status"] if r["category"] == "Unresolved" else r["category"]).lower()
                           for r in sub)
            answered = cats["correct"] + cats["wrong"]
            seen = {route(r, dialect) for r in sub}
            if len(seen) != 1:
                raise SystemExit(f"{dialect}/{tool}: mixed invocation routes {seen}")
            routes[dialect, tool] = seen.pop()
            rows.append({"dialect": dialect, "checker": tool, "total": len(sub), "answered": answered,
                         "correct": cats["correct"], "wrong": cats["wrong"], "unsupported": cats["unsupported"],
                         "unknown": cats["unknown"], "error": cats["error"], "crash": cats["crash"], "timeout": cats["timeout"],
                         "answer_rate_pct": f"{100 * answered / len(sub):.2f}" if sub else "0.00",
                         "accuracy_among_answered_pct": f"{100 * cats['correct'] / answered:.2f}" if answered else "0.00",
                         "route": routes[dialect, tool],
                         "fill_style": "filled" if routes[dialect, tool] == "native" else "hollow"})
    figs.mkdir(parents=True, exist_ok=True)
    with (tables / "rq5_answer_correctness_by_dialect.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    fig, axes = plt.subplots(1, 2, figsize=(8.0, 2.9), sharex=True)
    x = np.arange(len(DIALECTS))
    width = 0.24
    for index, metric in enumerate(("answer_rate_pct", "accuracy_among_answered_pct")):
        ax = axes[index]
        for offset, tool in zip((-width, 0, width), CHECKERS):
            for j, dialect in enumerate(DIALECTS):
                row = next(r for r in rows if r["dialect"] == dialect and r["checker"] == tool)
                ax.bar(x[j] + offset, float(row[metric]), width, **style(routes[dialect, tool], COLORS[tool]))
        ax.set_title("Answer rate" if index == 0 else "Accuracy among answered", fontsize=9)
        ax.set_ylim(0, 100)
        ax.set_xticks(x, [LABELS[d] for d in DIALECTS], rotation=25, ha="right", fontsize=7)
        ax.set_ylabel("%", fontsize=8)
        ax.grid(axis="y", alpha=0.25)
        ax.set_axisbelow(True)
    axes[0].legend(handles=[Patch(facecolor=COLORS[t], edgecolor="white", label=t) for t in CHECKERS],
                   frameon=False, fontsize=7, loc="upper left")
    neutral = "#666666"
    fig.legend(handles=[Patch(facecolor=neutral, edgecolor=neutral, label="Native"),
                        Patch(facecolor="white", edgecolor=neutral, label="Non-native")],
               loc="lower center", bbox_to_anchor=(0.5, 1.005), ncol=2, frameon=False,
               fontsize=8, handlelength=1.6, columnspacing=1.7)
    fig.tight_layout(pad=0.45)
    out = figs / "rq4_cross_dialect_behavior.pdf"
    fig.savefig(out, bbox_inches="tight", pad_inches=0.08)
    fig.savefig(out.with_suffix(".svg"), bbox_inches="tight", pad_inches=0.08)
    plt.close(fig)
    print(json.dumps({"out": str(out), "rows": len(rows), "routes": {f"{d}/{t}": r for (d, t), r in routes.items()}}))


if __name__ == "__main__":
    main()
