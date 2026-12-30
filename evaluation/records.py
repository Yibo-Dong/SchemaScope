import gzip
import json

from .evaluate import ROOT


def read_records(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def write_records(path, rows):
    with path.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, sort_keys=True) + "\n")


def sample(cases, limit):
    if limit is None or limit >= len(cases):
        return cases
    if limit < 1:
        raise ValueError("--limit must be positive")
    return [cases[i * len(cases) // limit] for i in range(limit)]


def prepare_output(directory, *inputs):
    output = directory.resolve()
    if any(output.is_relative_to(ROOT / name) for name in ("benchmarks", "results", "checkers", "bugs")):
        raise ValueError("Use a separate output directory for new runs")
    for source in inputs:
        if source and source.resolve() in {output / f for f in ("summary.json", "results.jsonl", "differences.jsonl")}:
            raise ValueError("The output directory would overwrite an input file")
    output.mkdir(parents=True, exist_ok=True)
    return output
