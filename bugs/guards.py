import json
from pathlib import Path


def load_guards():
    definitions = []
    for source in sorted(Path(__file__).with_name("guards").glob("*.json")):
        for rule in json.loads(source.read_text()):
            definitions.append(dict(rule, guard_file=source.name))
    return sorted(definitions, key=lambda row: (row["family_id"], row["guard_file"]))


def failure_class(original):
    if original["category"] == "Crash":
        return "parser_internal_error" if original["tool"] == "veriEQL" else "crash"
    if original["category"] == "Wrong":
        return {"EQ": "wrong_false_equivalent", "NEQ": "wrong_false_non_equivalent"}[original["status"]]
    return None


def match_guards(rules, case, original, patched):
    failure = failure_class(original)
    if not failure or patched["category"] not in {"Wrong", "Crash"}:
        return []
    matches = []
    for rule in rules:
        if rule["checker"] != original["tool"]:
            continue
        if rule["target_class"] and rule["target_class"] != case["target_class"]:
            continue
        if rule["failure_class"] and rule["failure_class"] != failure:
            continue
        if rule["features"] and set(rule["features"]) != set(case["features"]):
            continue
        if rule["statuses"] and patched["status"] not in rule["statuses"]:
            continue
        matches.append(rule)
    return matches
