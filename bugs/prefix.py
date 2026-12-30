import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run_prefix(example, original, patched):
    from evaluation import evaluate

    checker = example["checker"].lower()
    patches = sorted((ROOT / "bugs/patches").glob(f"*_{checker}_*.patch"))
    target = ROOT / "bugs" / example["patch"]
    if target not in patches:
        raise ValueError(f"Unknown patch {target.name}")
    if checker == "qed":
        if len(patches) != 1:
            raise ValueError("QED requires a build for each additional patch")
        return original, patched
    if not shutil.which("patch"):
        raise ValueError("The patch command is required for --prefix")
    if "SCHEMASCOPE_CHECKER_DIR" in os.environ:
        raise ValueError("Unset SCHEMASCOPE_CHECKER_DIR before running --prefix")

    def invoke():
        return evaluate([example["case"]], checker=checker, workers=1)[0]

    with tempfile.TemporaryDirectory(prefix="schemascope-patch-") as tmp:
        tree = Path(tmp) / checker
        shutil.copytree(ROOT / "checkers" / checker, tree,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        os.environ["SCHEMASCOPE_CHECKER_DIR"] = str(tree)
        try:
            for patch in patches:
                if patch == target:
                    before = invoke()
                subprocess.run(["patch", "-s", "-f", "-F", "0", "-p1", "-i", str(patch)],
                               cwd=tree, check=True)
                if patch == target:
                    return before, invoke()
        finally:
            del os.environ["SCHEMASCOPE_CHECKER_DIR"]
