import importlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluation.adapters import exc_info, result


def main():
    job = json.loads(Path(sys.argv[1]).read_text())
    tool = job["tool"]
    adapter = importlib.import_module(f"evaluation.adapters.{tool.lower()}")
    sys.path.insert(0, job["checker_dir"])
    start = time.monotonic()
    try:
        answer = adapter.run(job, start + job["budget_sec"])
    except Exception as exc:
        answer = result("ERROR", "crash", layer="worker", exception=exc_info(exc))
    answer["elapsed_sec"] = round(time.monotonic() - start, 6)
    print("NATIVE_RESULT=" + json.dumps(answer, default=str), flush=True)


if __name__ == "__main__":
    main()
