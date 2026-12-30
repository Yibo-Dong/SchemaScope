import csv
import gzip
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results"
BENCHMARKS = ROOT / "benchmarks"
OUT = ROOT / "output"
TOOLS = ("polygon", "qed", "veriEQL")
DISPLAY = {"polygon": "Polygon", "qed": "QED", "veriEQL": "VeriEQL"}


def records(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def write_table(name, header, rows, align=None):
    path = OUT / "tex" / (name + ".tex")
    path.parent.mkdir(parents=True, exist_ok=True)
    align = align or "l" + "r" * (len(header) - 1)
    def line(cells):
        return " & ".join(map(str, cells)) + r" \\"
    content = [r"\begin{tabular}{" + align + "}", r"\toprule", line(header), r"\midrule",
               *(line(row) for row in rows), r"\bottomrule", r"\end{tabular}"]
    path.write_text("\n".join(content) + "\n")


def scores(name):
    folder = "rq3" if name == "mysql" else (
        f"rq6/{name}" if name in {"calcite", "scope", "multitable"} else f"rq5/{name}")
    labels = {}
    for case in records(BENCHMARKS / f"{name}.jsonl"):
        if case["id"] in labels or case["label"] not in ("EQ", "NEQ"):
            raise ValueError(f"Invalid or duplicate case {case['id']}")
        labels[case["id"]] = case["label"]
    seen = set()
    for row in records(DATA / folder / "scores.jsonl.gz"):
        key = row["id"], row["tool"]
        if key in seen or key[1] not in TOOLS or labels.get(key[0]) != row["label"]:
            raise ValueError(f"Invalid or duplicate score {key}")
        if row["status"] in ("EQ", "NEQ"):
            expected = "Correct" if row["status"] == row["label"] else "Wrong"
            if row["category"] != expected:
                raise ValueError(f"Inconsistent score {key}")
        seen.add(key)
        yield row
    if len(seen) != len(labels) * len(TOOLS):
        raise ValueError(f"Incomplete results for {name}")
