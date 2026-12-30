#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-all}" in
  main|all) ;;
  *) echo "Usage: setup/install.sh [main|all]" >&2; exit 2 ;;
esac
if [[ ! -x .venv/bin/python ]]; then "${PY3:-python3.14}" -m venv .venv; fi
.venv/bin/python -m pip install -r setup/requirements.txt
if [[ "${1:-all}" == main ]]; then exit 0; fi
if [[ ! -x .venv-verieql/bin/python ]]; then "${PY311:-python3.11}" -m venv .venv-verieql; fi
.venv-verieql/bin/python -m pip install -r setup/requirements-verieql.txt
site=$(.venv-verieql/bin/python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
cp checkers/verieql/z3py_libs/*.py "$site/z3/"
.venv-verieql/bin/python -c 'import z3, mo_sql_parsing; print("VeriEQL Z3", z3.get_version_string())'
