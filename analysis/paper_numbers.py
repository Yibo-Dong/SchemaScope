from __future__ import annotations

import csv
import gzip
import json
import re
import statistics
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R = ROOT / "results"
TOOLS = ("polygon", "qed", "veriEQL")


def jsonl(path: Path) -> list[dict]:
    if not path.exists() and Path(str(path) + ".gz").exists():
        path = Path(str(path) + ".gz")
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def pct(a, b, d=1):
    return f"{100 * a / b:.{d}f}"


def comma(n):
    return f"{n:,}"


CLAIMS: list[tuple[str, str, str, object]] = []


def claim(where, what, expected, value):
    CLAIMS.append((where, what, expected, value))


def scores(workload):
    return jsonl(R / workload / "scores.jsonl")


def cats(rows, tool):
    return Counter(r["category"] for r in rows if r["tool"] == tool)


def rq1():
    val = jsonl(R / "rq1/certification.jsonl")
    claim("RQ1", "certified MySQL pairs", "11,990", comma(len(jsonl(ROOT / "benchmarks/mysql.jsonl"))))
    claim("RQ1", "raw instantiations", "12,081", comma(len(val)))
    checks = sum(int(v.get("instances_checked") or 0) for v in val if v["status"] in ("eq", "neq"))
    claim("RQ1 L944", "query-pair instance checks (million)", "8.44", f"{checks / 1e6:.2f}")
    rows = jsonl(R / "rq1/timing.jsonl")
    el = sorted(float(r["elapsed_sec"]) for r in rows if r.get("elapsed_sec") is not None)
    claim("RQ1 L946", "certification elapsed sum (h)", "2.88", f"{sum(el) / 3600:.2f}")
    claim("RQ1 L947", "mean certification time (s)", "0.86", f"{sum(el) / len(el):.2f}")
    claim("RQ1 L947", "median certification time (s)", "1.03", f"{statistics.median(el):.2f}")
    claim("RQ1 L947", "P95 certification time (s, nearest-rank)", "1.94", f"{el[-(-95 * len(el) // 100) - 1]:.2f}")
    claim("RQ1 L948", "maximum certification time (s)", "2.82", f"{max(el):.2f}")
    cert = {v["pair_id"]: v["status"] for v in val}
    claim("RQ1 timing", "labels of the timing run equal the certification", "0 differences",
          f"{sum(1 for r in rows if cert.get(r['pair_id']) != r['status'])} differences")


def rq2():
    disagree = refuted = 0
    for model, agree_s, eq_s, neq_s in [("deepseekv4", "1,451 (72.55%)", "230 (11.50%)", "319 (15.95%)"),
                                        ("gpt54", "1,695 (84.75%)", "65 (3.25%)", "240 (12.00%)"),
                                        ("gpt55", "1,664 (83.20%)", "29 (1.45%)", "307 (15.35%)")]:
        rows = jsonl(R / f"rq2/{model}.jsonl")
        c = Counter((r["llm_label"], r["oracle_label"]) for r in rows)
        agree = c[("EQ", "EQ")] + c[("NEQ", "NEQ")]
        f = lambda n: f"{comma(n)} ({100 * n / len(rows):.2f}%)"
        claim("RQ2 table", f"{model}: agree", agree_s, f(agree))
        claim("RQ2 table", f"{model}: disagree, certified EQ_C", eq_s, f(c[("NEQ", "EQ")]))
        claim("RQ2 table", f"{model}: disagree, certified NEQ_C", neq_s, f(c[("EQ", "NEQ")]))
        disagree += len(rows) - agree
        refuted += c[("EQ", "NEQ")]
    claim("RQ2 L993", "labels incorrect under C0", "1,190", comma(disagree))
    claim("RQ2 L995", "witness-refuted LLM-EQ labels", "866", comma(refuted))
    claim("RQ2 L995", "share of disagreements refuted by witnesses (%)", "72.77", pct(refuted, disagree, 2))
    claim("RQ2 L996", "share of the 3,000 predicted equivalences (%)", "28.87", pct(refuted, 3000, 2))
    claim("RQ2 L998", "remaining disagreements (LLM-NEQ on EQ_C)", "324", comma(disagree - refuted))


def rq3():
    rows = scores("rq3")
    n = len({r["id"] for r in rows})
    c = {t: cats(rows, t) for t in TOOLS}
    st = {t: Counter(r["status"] for r in rows if r["tool"] == t) for t in TOOLS}
    corr = {t: 100 * c[t]["Correct"] / n for t in TOOLS}
    best = max(corr, key=corr.get)
    claim("Abstract/Intro/RQ3", "best checker", "veriEQL", best)
    claim("Abstract/Intro/RQ3", "best checker correct share (%)", "60.8", f"{corr[best]:.1f}")
    for t, exp in zip(("polygon", "qed", "veriEQL"), ("85.79", "100.00", "78.04")):
        wrong = [r for r in rows if r["tool"] == t and r["category"] == "Wrong"]
        claim("Abstract/Intro/RQ3", f"{t}: false-EQ share of incorrect answers (%)", exp,
              pct(sum(1 for r in wrong if r["status"] == "EQ"), len(wrong), 2))
    for t, d, a in [("polygon", "64.4", "58.6"), ("qed", "34.6", "81.9"), ("veriEQL", "67.8", "89.7")]:
        definitive = c[t]["Correct"] + c[t]["Wrong"]
        claim("Intro L186", f"{t}: definitive answers (%)", d, pct(definitive, n))
        claim("Intro L186", f"{t}: answered-case accuracy (%)", a, pct(c[t]["Correct"], definitive))
    notc = sorted(100 * (n - c[t]["Correct"]) / n for t in TOOLS)
    claim("RQ3 L1023", "failed to classify, range (%)", "39.2-71.7", f"{notc[0]:.1f}-{notc[-1]:.1f}")
    wr = sorted(100 * c[t]["Wrong"] / n for t in TOOLS)
    claim("RQ3", "incorrect answers, range (%)", "6.3-26.6", f"{wr[0]:.1f}-{wr[-1]:.1f}")
    claim("RQ3 L1028", "Polygon correct (%)", "37.7", pct(c["polygon"]["Correct"], n))
    claim("RQ3 L1028", "QED correct (%)", "28.3", pct(c["qed"]["Correct"], n))
    claim("RQ3", "QED explicit UNKNOWN (%)", "49.8", pct(st["qed"]["UNKNOWN"], n))
    claim("RQ3", "VeriEQL error/unknown (%)", "1.0", pct(c["veriEQL"]["Unresolved"], n))
    claim("RQ3", "VeriEQL unsupported (%)", "22.3", pct(c["veriEQL"]["Unsupported"], n))
    claim("RQ3", "QED incorrect judgments", "752 (6.3%)", f"{comma(c['qed']['Wrong'])} ({pct(c['qed']['Wrong'], n)}%)")
    claim("RQ3", "maximum timeout share (%)", "0.9", f"{max(100 * c[t]['Timeout'] / n for t in TOOLS):.1f}")
    claim("RQ3", "QED explicit UNKNOWN responses", "5,967", comma(st["qed"]["UNKNOWN"]))
    claim("RQ3", "QED timeouts", "112 (0.9%)", f"{c['qed']['Timeout']} ({pct(c['qed']['Timeout'], n)}%)")
    rep = jsonl(R / "rq3/counterexamples.jsonl")
    nd = sum(r["class"] == "no_distinction" for r in rep)
    allc = len(rep)
    claim("RQ3 L1078", "false-NEQ counterexamples that do not distinguish under MySQL", "638 of 638", f"{nd} of {allc}")


def rq4():
    fam = json.loads((ROOT / "output/tables/rq4/summary.json").read_text())
    w, cr = fam["wrong_answer"], fam["crash"]
    claim("Abstract/Intro/RQ4", "incorrect answers diagnosed", "4,784", comma(w["cases"]))
    claim("Abstract/Intro/RQ4", "incorrect-answer root-cause families", "55", str(w["checker_local_families"]))
    claim("Abstract/Intro/RQ4", "of which SQL semantic-modeling gaps", "43", str(w["by_primary_root"].get("SQL semantic-modeling gap", 0)))
    claim("RQ4", "crashes diagnosed", "1,235", comma(cr["cases"]))
    claim("RQ4", "crash groups", "12", str(cr["checker_local_families"]))
    tex = (ROOT / "output/tex/table5_wrong_answers.tex").read_text()
    rows = {m[0]: m[1:] for m in re.findall(r"^(.+?) & (\d+) & (\d+) & (\d+) & (\d+) \\\\", tex, re.M)}
    for name, exp in [("SQL semantic-modeling gap", "24/9/10/43"), ("Implementation logic bug", "1/0/2/3"),
                      ("Scope/contract boundary", "6/0/0/6"), ("Frontend/parser gap", "2/0/1/3"), ("Total", "33/9/13/55")]:
        claim("RQ4 table", f"{name} (Polygon/QED/VeriEQL/total)", exp, "/".join(rows.get(name, ("?",))))
    claim("RQ4", "crash groups / crashes, SQL semantic-modeling", "6 / 161",
          f"{cr['by_primary_root'].get('SQL semantic-modeling gap', 0)} / {comma(cr['located_primary_root_case_counts'].get('SQL semantic-modeling gap', 0))}")
    claim("RQ4", "crash groups / crashes, implementation logic", "2 / 5",
          f"{cr['by_primary_root'].get('Implementation logic bug', 0)} / {cr['located_primary_root_case_counts'].get('Implementation logic bug', 0)}")
    claim("RQ4", "crash groups / crashes, frontend/parser", "4 / 1,069",
          f"{cr['by_primary_root'].get('Frontend/parser gap', 0)} / {comma(cr['located_primary_root_case_counts'].get('Frontend/parser gap', 0))}")
    fe = cr['located_primary_root_case_counts'].get('Frontend/parser gap', 0)
    claim("RQ4", "frontend/parser share of crash groups / crashes", "33.3% / 86.6%",
          f"{pct(cr['by_primary_root'].get('Frontend/parser gap', 0), cr['checker_local_families'])}% / {pct(fe, cr['cases'])}%")
    claim("RQ4", "crash groups by checker (QED/VeriEQL)", "3/9", f"{cr['by_checker'].get('qed', 0)}/{cr['by_checker'].get('veriEQL', 0)}")
    coverage = fam["attribution"]
    missing = coverage["unmatched"]
    status = "PASS" if coverage["source_patch"] + coverage["guard"] == w["cases"] + cr["cases"] else "FAIL"
    claim("RQ4", "diagnosis coverage / unattributed", "PASS / 0", f"{status} / {missing}")


def rq5():
    sizes = {"mariadb": "10,768", "postgres": "10,440", "duckdb": "10,521", "sqlite": "10,359"}
    for d, exp in sizes.items():
        rows = scores(f"rq5/{d}")
        n = len({r["id"] for r in rows})
        claim("RQ5", f"{d}: certified pairs", exp, comma(n))
        for t in TOOLS:
            c = cats(rows, t)
            ans = c["Correct"] + c["Wrong"]
            claim("RQ5 / Fig. 7", f"{d} {t}: answer rate / accuracy (%)", "", f"{100 * ans / n:.1f} / {100 * c['Correct'] / ans:.1f}")
    from cross_engine import audit, WINDOW
    matched, _, differences = audit()
    agree = matched - len(differences)
    claim("RQ5", "matched / consistent / differing pairs across five DBMSs", "9,908 / 9,716 / 192",
          f"{matched:,} / {agree:,} / {len(differences):,}")
    windows = sum(row["family"] == WINDOW for row in differences)
    claim("RQ5", "label agreement (%) / DuckDB-only window disagreements", "98.06 / 64",
          f"{pct(agree, matched, 2)} / {windows}")


def rq6():
    s = json.loads((ROOT / "output/tables/rq6/scope.json").read_text())
    claim("RQ6 scope", "admissible-space growth, bound 1 -> 3", "464-fold",
          f"{round(s['eq:rows_3']['instances_checked'] / s['eq:rows_1']['instances_checked'])}-fold")
    claim("RQ6 scope", "median certification time, bound 1 -> 2 (s)", "0.18 -> 5.90",
          f"{s['eq:rows_1']['median_elapsed_sec']:.2f} -> {s['eq:rows_2']['median_elapsed_sec']:.2f}")
    claim("RQ6 scope", "EQ_C pairs that remain equivalent at bounds 1-3", "500",
          str(min(s[f"eq:rows_{b}"]["statuses"].get("eq", 0) for b in (1, 2, 3))))
    claim("RQ6 scope", "NEQ_C pairs equivalent at bound one", "28 of 100", f"{s['neq:rows_1']['statuses'].get('eq', 0)} of 100")
    claim("RQ6 scope", "labels preserved with key domain {0,1,2}", "600",
          str(s["eq:rows_2"]["statuses"].get("eq", 0) + s["neq:rows_2"]["statuses"].get("neq", 0)))
    claim("RQ6 scope", "additional non-equivalences with -1 in the numeric domain", "3", str(s["eq:numeric_3"]["statuses"].get("neq", 0)))
    main = {(r["tool"], r["id"]): r for r in scores("rq3")}
    sens = jsonl(R / "rq6/scope/scores.jsonl")
    cases = {c["id"]: c for c in jsonl(ROOT / "benchmarks/scope.jsonl")}
    eq_ids = {c["pair_id"] for c in cases.values() if c["sample"] == "eq"}
    c2 = sum(1 for p in eq_ids if main[("polygon", p)]["category"] == "Wrong")
    c3 = sum(1 for r in sens if r["tool"] == "polygon" and cases[r["id"]]["sample"] == "eq"
             and cases[r["id"]]["configuration"] == "rows_3" and r["category"] == "Wrong")
    claim("RQ6 scope", "incorrect Polygon judgments on the 500 EQ_C pairs, C2 -> C3", "48 -> 50 (two additional)", f"{c2} -> {c3}")
    for t, exp in [("polygon", "32/52/52"), ("qed", "5/11/11"), ("veriEQL", "10/10/10")]:
        v = [sum(1 for r in sens if r["tool"] == t and cases[r["id"]]["sample"] == "neq" and cases[r["id"]]["configuration"] == f"rows_{b}"
                 and r["category"] == "Wrong" and r["status"] == "EQ") for b in (1, 2, 3)]
        claim("Discussion L1375", f"{t}: witness-refuted EQ on 100 NEQ_C at bounds 1/2/3", exp, "/".join(map(str, v)))
    mt = scores("rq6/multitable")
    claim("RQ6 multi-table", "certified pairs", "250", str(len({r["id"] for r in mt})))
    for t, exp in [("polygon", "76/173/0/1/0/0"), ("veriEQL", "67/12/0/0/0/171"), ("qed", "124/57/2/1/35/31")]:
        c = cats(mt, t)
        claim("RQ6 Table 6", f"{t}: correct/unresolved/timeout/wrong/crash/unsupported", exp,
              "/".join(str(c[k]) for k in ("Correct", "Unresolved", "Timeout", "Wrong", "Crash", "Unsupported")))
    claim("RQ6 multi-table", "QED proof-stage invocations with FK predicates", "180",
          str(sum(1 for r in mt if r["tool"] == "qed" and r.get("fk_guarantees", 0) > 0 and r.get("layer") == "prover")))
    conf = {t: json.loads((R / f"rq6/multitable/conformance/{t}.json").read_text()) for t in ("polygon", "veriEQL")}
    claim("RQ6 multi-table", "database instances validated, Polygon and VeriEQL", "6,300 and 1,576",
          f"{comma(conf['polygon']['checked'])} and {comma(conf['veriEQL']['checked'])}")
    claim("RQ6 multi-table", "constraint-encoding mismatches", "0", str(conf["polygon"]["mismatch_count"] + conf["veriEQL"]["mismatch_count"]))
    costs = json.loads((R / "rq6/multitable/table_count_costs.json").read_text())["costs"]
    costs.sort(key=lambda x: x["tables"])
    claim("RQ6 multi-table", "admissible databases, 1/2/3 tables", "9 / 137 / 2,441", " / ".join(comma(x["legal_databases"]) for x in costs))
    claim("RQ6 multi-table", "certification time, 1/2/3 tables (s)", "0.012 / 0.082 / 1.721", " / ".join(f"{x['total_sec']:.3f}" for x in costs))
    requests = jsonl(R / "rq6/calcite/certification.jsonl")
    counts = Counter(r["status"] for r in requests)
    certified = counts["EQ_C"] + counts["NEQ_C"]
    claim("RQ6 Calcite", "candidates / certified / EQ_C / NEQ_C", "467 / 331 / 327 / 4",
          f"{len(requests)} / {certified} / {counts['EQ_C']} / {counts['NEQ_C']}")
    cal_cases = jsonl(ROOT / "benchmarks/calcite.jsonl")
    claim("RQ6 Calcite", "certified pairs accessing multiple tables", "97", str(sum(1 for c in cal_cases if len(c["C"]["tables"]) > 1)))
    cal = scores("rq6/calcite")
    for t, exp in [("polygon", "167/136/1/17/0/10"), ("veriEQL", "204/46/0/4/12/65"), ("qed", "153/107/0/0/57/14")]:
        c = cats(cal, t)
        claim("RQ6 Table 7", f"{t}: correct/unresolved/timeout/wrong/crash/unsupported", exp,
              "/".join(str(c[k]) for k in ("Correct", "Unresolved", "Timeout", "Wrong", "Crash", "Unsupported")))
    sq = jsonl(R / "rq6/sqlsolver.jsonl")
    verdicts = Counter(row["verdict"] for row in sq)
    claim("RQ6 additional checkers", "witness-backed NEQ_C pairs", "5,924", comma(len(sq)))
    claim("RQ6 additional checkers", "SQLSolver NEQ / EQ judgments", "4,925 / 168", f"{comma(verdicts['NEQ'])} / {verdicts['EQ']}")
    cos = Counter(r["verdict"] for r in jsonl(R / "rq6/cosette.jsonl"))
    claim("RQ6 additional checkers", "Cosette NEQ / EQ judgments", "783 / 0", f"{cos['NEQ']} / {cos.get('EQ', 0)}")


def main():
    CLAIMS.clear()
    for part in (rq1, rq2, rq3, rq4, rq5, rq6):
        part()
    out, bad = [], 0
    for where, what, exp, val in CLAIMS:
        norm = lambda x: str(x).replace(",", "").strip()
        match = exp == "" or norm(val) == norm(exp) or norm(exp).startswith(norm(val) + " (")
        status = "INFO" if exp == "" else ("MATCH" if match else "MISMATCH")
        bad += status == "MISMATCH"
        out.append({"where": where, "claim": what, "paper": exp, "recomputed": str(val), "status": status})
        print(f"{status:8} {where:22} {what:70} paper={exp!s:28} recomputed={val}")
    (ROOT / "output").mkdir(exist_ok=True)
    with (ROOT / "output/paper_numbers.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    (ROOT / "output/paper_numbers.json").write_text(json.dumps(out, indent=1) + "\n")
    print(f"\n{sum(o['status'] == 'MATCH' for o in out)} match, {bad} mismatch, {sum(o['status'] == 'INFO' for o in out)} info")
    return int(bool(bad))


if __name__ == "__main__":
    raise SystemExit(main())
