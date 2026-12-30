from collections import Counter

KINDS = {
    "unsupported": "Unsupported",
    "unresolved": "Unresolved",
    "crash": "Crash",
    "timeout": "Timeout",
}


def category(answer, label):
    status = answer["status"]
    if status in {"EQ", "NEQ"}:
        return "Correct" if status == label else "Wrong"
    default = "Unresolved" if status == "UNKNOWN" else "Crash"
    return KINDS.get(answer.get("kind"), default)


def summarize(rows, tools):
    summary = {}
    for tool in tools:
        scores = [row for row in rows if row["tool"] == tool]
        summary[tool] = {
            "n": len(scores),
            "categories": dict(Counter(row["category"] for row in scores)),
            "statuses": dict(Counter(row["status"] for row in scores)),
        }
    return summary


def compare_results(rows, reference, selected):
    differences = []

    def index(records, source):
        lookup = {}
        for row in records:
            key = row["id"], row["tool"]
            if key not in selected:
                if source == "actual":
                    differences.append({"id": key[0], "tool": key[1], "issue": "unexpected_actual"})
                continue
            if key in lookup:
                differences.append({"id": key[0], "tool": key[1], "issue": f"duplicate_{source}"})
            lookup[key] = row
        return lookup

    expected = index(reference, "reference")
    actual = index(rows, "actual")
    for key in sorted(selected):
        detail = {"id": key[0], "tool": key[1]}
        old, new = expected.get(key), actual.get(key)
        if old is None or new is None:
            issue = "missing_reference" if old is None else "missing_actual"
            differences.append({**detail, "issue": issue})
            continue

        fields = ["label", "status", "category"]
        fields.extend(field for field in ("C_sha256", "dialect", "checker_dialect") if field in old)
        changes = {
            field: {"reference": old.get(field), "actual": new.get(field)}
            for field in fields if field not in old or old[field] != new.get(field)
        }
        if changes:
            timeout = "Timeout" in (old.get("category"), new.get("category"))
            only_answer = set(changes).issubset({"status", "category"})
            issue = "timeout_change" if timeout and only_answer else "mismatch"
            differences.append({**detail, "issue": issue, "changes": changes})
    return differences
