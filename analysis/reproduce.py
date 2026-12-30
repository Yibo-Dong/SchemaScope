import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from common import OUT, ROOT
from viewer import build_index
from paper_numbers import main as check_measurements

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description='Build the paper artifacts from recorded experiments, without executing SQL.')
    parser.add_argument("--rq", type=int, choices=range(1, 7), help="Build one research question only.")
    args = parser.parse_args()
    for number in ([args.rq] if args.rq else range(1, 7)):
        print(f"Building RQ{number}", flush=True)
        subprocess.run([sys.executable, str(HERE / f"rq{number}.py")], cwd=ROOT, check=True)
    if args.rq:
        return
    for source in (HERE / "static").glob("*.tex"):
        shutil.copyfile(source, OUT / "tex" / source.name)
    status = check_measurements()
    build_index()
    print("Open output/index.html for the figures, tables and failure examples.")
    raise SystemExit(status)


if __name__ == "__main__":
    main()
