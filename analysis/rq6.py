import json
from collections import Counter, defaultdict
from statistics import median
from common import BENCHMARKS, DATA, OUT, DISPLAY, scores, records, write_csv, write_table

CATEGORIES = ["Correct", "Unresolved", "Timeout", "Wrong", "Crash", "Unsupported"]


def witness_pool():
    pairs = {}
    for suite in ("mysql", "multitable"):
        for item in records(BENCHMARKS / f"{suite}.jsonl"):
            if item["label"] == "NEQ":
                if item["id"] in pairs or "tables" not in item["witness"]:
                    raise ValueError(f"Duplicate or missing witness for {item['id']}")
                pairs[item["id"]] = item["sql"]
    todo = pairs.copy()
    for item in records(BENCHMARKS / "sqlsolver.jsonl"):
        if item["sql"] != todo.pop(item["id"], None) or item["label"] != "NEQ":
            raise ValueError(f"Inconsistent SQLSolver input for {item['id']}")
    if todo:
        raise ValueError(f"Missing {len(todo)} SQLSolver inputs")
    return set(pairs)


def main():
    folder = OUT / "tables/rq6"
    for table, suite in [(6, "multitable"), (7, "calcite")]:
        counts = Counter((r["tool"], r["category"]) for r in scores(suite))
        rows = [[DISPLAY[t], *(counts[t, c] for c in CATEGORIES)] for t in ("polygon", "veriEQL", "qed")]
        header = ["Checker", *CATEGORIES]
        write_table(f"table{table}_{suite}", header, rows)
        write_csv(folder / f"{suite}.csv", [dict(zip(header, row)) for row in rows])

    groups = defaultdict(list)
    for row in records(DATA / "rq6/scope/certification.jsonl"):
        groups[row["sample"] + ":" + row["configuration"]].append(row)
    scope = {key: dict(n=len(rows), statuses=Counter(r["status"] for r in rows),
                       median_elapsed_sec=median(r["elapsed_sec"] for r in rows),
                       instances_checked=sum(r["instances_checked"] for r in rows))
             for key, rows in sorted(groups.items())}
    (folder / "scope.json").write_text(json.dumps(scope, indent=2) + "\n")
    expected = witness_pool()
    checkers = []
    for name in ("sqlsolver", "cosette"):
        calls = list(records(DATA / f"rq6/{name}.jsonl"))
        if len(calls) != len(expected) or {row["pair_id"] for row in calls} != expected:
            raise ValueError(f"Missing, duplicate or unexpected witness IDs for {name}")
        verdicts = Counter(r["verdict"] for r in calls)
        checkers.append(dict(checker=name, pairs=len(calls), eq=verdicts["EQ"], neq=verdicts["NEQ"],
                             other=len(calls)-verdicts["EQ"]-verdicts["NEQ"]))
    write_csv(folder / "additional_checkers.csv", checkers)


if __name__ == "__main__":
    main()
