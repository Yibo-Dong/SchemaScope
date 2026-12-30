import argparse
import json
import os
from pathlib import Path
import subprocess

from .guards import load_guards, match_guards
from .prefix import run_prefix

HERE = Path(__file__).resolve().parent
OUTPUT = HERE.parent / "output" / "bugs"


def outcome(row):
    return f"{row['status']} ({row['category']})"


def compare(version, expected, actual):
    observed = dict(actual, exception_type=(actual.get("exception") or {}).get("type"))
    return [f"{version} {field} expected {value}, got {observed.get(field)}"
            for field, value in expected.items() if observed.get(field) != value]


def summarize(example, original, patched, rules, prefix=None):
    errors = compare("original", example["original"], original)
    errors.extend(compare("patched", example["patched"], patched))
    report = {"example_id": example["example_id"], "family_id": example["family_id"],
              "original": original, "patched": patched, "errors": errors}
    if example["kind"] == "guard":
        matched = match_guards(rules, example["case"], original, patched)
        report["matching_rules"] = [m["family_id"] for m in matched]
        if matched:
            guard = matched[0]
            report["guard"] = {"family_id": guard["family_id"], "file": guard["guard_file"],
                               "status": "UNKNOWN"}
        if not matched or (matched[0]["family_id"], matched[0]["guard_file"]) != (
                example["family_id"], Path(example["guard"]).name):
            errors.append(f"Expected {example['family_id']}, matched {report['matching_rules']}")
    if prefix is not None:
        before, after = prefix
        report["before_patch"], report["after_patch"] = before, after
        if before["category"] not in {"Crash", "Wrong"}:
            errors.append("The failure did not persist through the preceding patches")
        if (after["category"] not in {"Correct", "Unresolved", "Unsupported"} or
                after["status"] != example["attribution"]["status"]):
            errors.append(f"Unexpected result immediately after patch: {outcome(after)}")
    return report


def run(example, rules, *, prefix=False):
    from evaluation import evaluate

    case = example["case"]
    print(f"\n{example['example_id']}  {case['id']}")
    print("Q1", case["sql"][0])
    print("Q2", case["sql"][1])
    print("Schema", json.dumps(case["C"]))
    print("Certified", case["label"], json.dumps(example["certification"]), flush=True)
    original, patched = (evaluate([case], checker=example["checker"], variant=variant, workers=1)[0]
                         for variant in ("original", "fixed"))
    print("Original", outcome(original))
    print("All patches", outcome(patched))
    adjacent = run_prefix(example, original, patched) if prefix else None
    report = summarize(example, original, patched, rules, adjacent)
    if adjacent:
        print("Immediately before and after", example["family_id"],
              outcome(adjacent[0]), "->", outcome(adjacent[1]))
    if "guard" in report:
        print("Guard", report["guard"]["family_id"], "->", report["guard"]["status"])
    print("Diagnosis", example["rationale"])
    dest = OUTPUT / example["example_id"] / "result.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(report, indent=2) + "\n")
    for error in report["errors"]:
        print("FAIL", error)
    print("PASS" if not report["errors"] else "FAIL", dest)
    return not report["errors"]


def main():
    parser = argparse.ArgumentParser(description='Reproduce a checker failure on the original and fully patched trees.')
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--id", help="A single case ID, e.g. polygon/002 or qed/QG-0011")
    selection.add_argument("--list", action="store_true", help="List cases without running a checker")
    selection.add_argument("--all", action="store_true", help="Run every example sequentially")
    parser.add_argument("--prefix", action="store_true",
                        help="Also check the immediately preceding and credited source versions")
    args = parser.parse_args()
    paths = {p.parent.relative_to(HERE).as_posix(): p for p in sorted(HERE.glob("*/*/case.json"))}
    if not paths:
        parser.error("No saved cases found")
    if args.id:
        if args.id not in paths:
            parser.error(f"Unknown example {args.id!r}. Run python -m bugs --list")
        paths = {args.id: paths[args.id]}
    examples = []
    for ident, path in paths.items():
        item = json.loads(path.read_text())
        if item["example_id"] != ident:
            parser.error(f"Inconsistent example ID in {path}")
        examples.append(item)
    if args.prefix and (not args.id or examples[0]["kind"] != "source_patch"):
        parser.error("--prefix requires one source patch ID")
    if args.list:
        for item in examples:
            print(f"{item['example_id']:22} {item['original']['category']:5} "
                  f"{item['kind']:12} {item['family_id']}")
        return 0
    if os.environ.get("SCHEMASCOPE_CHECKER_DIR"):
        parser.error("Unset SCHEMASCOPE_CHECKER_DIR to select the two bundled versions")
    rules = load_guards() if any(e["kind"] == "guard" for e in examples) else []
    try:
        passed = sum(run(e, rules, prefix=args.prefix) for e in examples)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(f"{passed}/{len(examples)} examples matched the recorded outcomes")
    return int(passed != len(examples))


if __name__ == "__main__":
    raise SystemExit(main())
