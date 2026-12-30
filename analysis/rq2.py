from collections import Counter
from common import DATA, BENCHMARKS, OUT, records, write_csv, write_table

MODELS = {"deepseekv4": "DeepSeek-V4", "gpt54": "GPT-5.4", "gpt55": "GPT-5.5"}


def main():
    table, data = [], []
    for key, name in MODELS.items():
        predictions = {r["pair_id"]: r["llm_label"] for r in records(BENCHMARKS / "llm" / f"{key}.jsonl")}
        counts = Counter()
        for r in records(DATA / "rq2" / f"{key}.jsonl"):
            predicted = predictions.pop(r["pair_id"])
            if predicted != r["llm_label"] or r["oracle_label"] not in ("EQ", "NEQ"):
                raise ValueError(r["pair_id"])
            counts[predicted, r["oracle_label"]] += 1
        if predictions:
            raise ValueError(f"Missing certifications for {key}")
        eq, neq = (sum(n for (p, _), n in counts.items() if p == x) for x in ("EQ", "NEQ"))
        agree = counts["EQ", "EQ"] + counts["NEQ", "NEQ"]
        false_neq, false_eq = counts["NEQ", "EQ"], counts["EQ", "NEQ"]
        data.append(dict(model=name, llm_eq=eq, llm_neq=neq, agree=agree,
                         disagree_certified_eq=false_neq, disagree_certified_neq=false_eq))
        numbers = [f"{n:,} ({100 * n / (eq + neq):.2f}\\%)" for n in (agree, false_neq, false_eq)]
        table.append([name, f"{eq:,}/{neq:,}", *numbers])
    write_csv(OUT / "tables/rq2/labels.csv", data)
    write_table("table4_llm", ["Model", "LLM-EQ/NEQ", "Agree", "Disagree (EQ)", "Disagree (NEQ)"], table)


if __name__ == "__main__":
    main()
