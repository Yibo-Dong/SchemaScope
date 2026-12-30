import json
import sys
from collections import Counter
from common import ROOT, DATA, records, OUT, TOOLS, DISPLAY, scores, read_csv, write_csv, write_table

sys.path.insert(0, str(ROOT))
from bugs.guards import load_guards, match_guards

FOLDER = DATA / "rq4"
CAUSES = ("SQL semantic-modeling gap", "Implementation logic bug",
          "Scope/contract boundary", "Frontend/parser gap")


def main():
    failures = {(r["tool"], r["id"]): r for r in scores("mysql")
                if r["category"] in ("Wrong", "Crash")}
    patched = {}
    for result in records(FOLDER / "patched_results.jsonl"):
        key = result["tool"], result["pair_id"]
        if key in patched:
            raise ValueError(f"Duplicate patched invocation {key}")
        patched[key] = dict(result, category=result["native_category"])
    rules = load_guards()
    observed, mechanisms, regressions = Counter(), Counter(), []
    for row in read_csv(FOLDER / "diagnosis.csv"):
        key = row["checker"], row["pair_id"]
        category = row["original_category"]
        original = failures.pop(key, {})
        fixed = patched.pop(key)
        if original.get("category") != {"wrong_answer": "Wrong", "crash": "Crash"}[category]:
            raise ValueError(f"Duplicate or inconsistent diagnosis for {key}")
        kind = row["attribution_type"]
        mechanisms[kind] += 1
        if kind == "guard":
            case = {"target_class": row["target_class"], "features": row["feature_signature"].split(";")}
            matches = match_guards(rules, case, original, fixed)
            if (not matches or matches[0]["family_id"] != row["family_id"]
                    or matches[0]["guard_file"] != row["guard_file"]
                    or ";".join(g["family_id"] for g in matches) != row["guard_match_ids"]
                    or len(matches) != int(row["guard_match_count"])):
                raise ValueError(f"Guard mismatch for {key}")
        elif kind == "source_patch" and row["final_category"] in ("correct", "unknown", "unsupported", "error"):
            if fixed["category"] in ("Wrong", "Crash"):
                regressions.append(dict(checker=key[0], pair_id=key[1], family=row["family_id"],
                                        at_credit=row["final_status"], fully_patched=fixed["status"]))
        else:
            raise ValueError(f"Unexpected attribution for {key}")
        observed[category, row["checker"], row["family_id"], row["attribution_type"]] += 1
    if patched:
        raise ValueError(f"Unexpected patched results for {len(patched)} calls")
    if failures:
        raise ValueError(f"Missing {len(failures)} diagnoses")

    table = []
    for row in read_csv(FOLDER / "families.csv"):
        key = (row["original_category"], row["checker"], row["family_id"], row["located_status"])
        table.append(dict(row, cases=observed.pop(key)))
    if observed:
        raise ValueError(f"Unreviewed families: {list(observed)}")
    write_csv(OUT / "tables/rq4/families.csv", table)
    if regressions:
        write_csv(OUT / "tables/rq4/regressions.csv", regressions)
    summary = {"attribution": dict(mechanisms, regressions=len(regressions), unmatched=len(failures))}
    for category in ("wrong_answer", "crash"):
        families = [row for row in table if row["original_category"] == category]
        counts = Counter((r["primary_root_cause"], r["checker"]) for r in families)
        causes = Counter(r["primary_root_cause"] for r in families)
        case_counts = Counter()
        for row in families:
            case_counts[row["primary_root_cause"]] += row["cases"]
        if set(causes) - set(CAUSES):
            raise ValueError(f"Unknown root cause in {category}")
        total = Counter(r["checker"] for r in families)
        rows = [[cause, *(counts[cause, tool] for tool in TOOLS), causes[cause]] for cause in CAUSES]
        rows.append(["Total", *(total[t] for t in TOOLS), len(families)])
        target = "table5_wrong_answers" if category == "wrong_answer" else "crashes"
        write_table(target, ["Primary root cause", *map(DISPLAY.get, TOOLS), "Total"], rows)
        summary[category] = dict(cases=sum(case_counts.values()), checker_local_families=len(families),
                                 by_primary_root=causes, located_primary_root_case_counts=case_counts,
                                 by_checker=total)
    (OUT / "tables/rq4/summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
