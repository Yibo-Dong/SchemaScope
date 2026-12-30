# SchemaScope

SchemaScope generates SQL query pairs and checks whether the two queries agree on every legal database in a finite schema. The [MySQL benchmark](benchmarks/mysql.jsonl) contains 11,990 certified pairs. Each task below can start independently from the artifact root.

| Task | Command | Output under `output/` |
|---|---|---|
| Generate and certify ten candidates | `make generate DIALECT=mysql N=10` | `benchmarks/mysql.jsonl` |
| Compare three checkers with the archive | `make evaluate SUITE=mysql N=100` | `evaluation/mysql/summary.json` |
| Reproduce paper figures, tables and numbers | `make reproduce` | `index.html` |
| Reproduce a single failure | `make bug ID=polygon/002` | `bugs/polygon/002/result.json` |

## Quick start

Use GNU Make, Bash and Python 3.14. The installer uses pip. After installation, the paper report runs offline without a DBMS, Java, Docker or checker execution.

```sh
bash setup/install.sh main
make reproduce
```

Open `output/index.html` locally. Expect **95 match, 0 mismatch, 12 info**. The 12 additional measurements describe Figure 7. Inspect `output/paper_numbers.csv` for every comparison.

## Environment

The main installation creates `.venv`. To include VeriEQL, install Python 3.11 as well and run the following command to prepare both environments.

```sh
PY3=python3.14 PY311=python3.11 make build
```

Make selects the local environments automatically. To reuse existing installations, set `PYTHON` and `VERIEQL_PY` to absolute interpreter paths. Make sets `PYTHONHASHSEED=0`.

| Checker | Revision | Runtime used in the paper |
|---|---|---|
| Polygon | `5e18237` | Python 3.14.5, mo-sql-parsing 11.697.25301, [main dependencies](setup/requirements.txt) |
| VeriEQL | `3b99928` | Python 3.11.14, mo-sql-parsing 8.205.22260, Z3 4.12.1.0, [separate dependencies](setup/requirements-verieql.txt) |
| QED | Parser `684daf2`, prover `31f4b6c` | JDK 25, Z3 4.15.4 and cvc5 |

The installer copies VeriEQL's Z3 Python bindings into `.venv-verieql`. The supplied QED binaries target macOS ARM64 and link to `/opt/homebrew/opt/z3/lib/libz3.4.15.dylib`. Set `QED_JAVA` to the Java 25 executable if needed.

<details>
<summary>Rebuild QED for another platform</summary>

Set `JAVA_HOME` to JDK 25 and `Z3_PREFIX` to the directory containing the Z3 headers and library. Install Git, patch, Maven, Rust, Cargo, libclang and cvc5. These commands download the pinned sources and replace the bundled parser, prover and cvc5 binaries.

```sh
bash setup/build_qed.sh "$PWD/output/build" original
bash setup/build_qed.sh "$PWD/output/build" fixed
cp "$(command -v cvc5)" checkers/qed/bin/cvc5
cp "$(command -v cvc5)" checkers/qed-fixed/bin/cvc5
```

</details>

## Generate and certify a benchmark

The main experiment used MySQL 8.0.43. Use a local test account that can create and drop a scratch database. Set `SCHEMASCOPE_MYSQL_HOST`, `SCHEMASCOPE_MYSQL_PORT`, `SCHEMASCOPE_MYSQL_USER` and `SCHEMASCOPE_MYSQL_PASSWORD` as needed. Defaults are `127.0.0.1`, `3306`, `root` and an empty password.

```sh
make generate DIALECT=mysql N=10
make evaluate BENCHMARK=output/benchmarks/mysql.jsonl CHECKER=polygon N=all
```

The [generator](schemascope/generation/generator.py) expands the recorded rule families and merges duplicates. Generation takes the first `N` distinct candidates. The [certifier](schemascope/certification/certify.py) checks the result sequence when either query has an outer `ORDER BY` and compares multisets otherwise.

Each admitted JSONL item contains `id`, `dialect`, two queries in `sql`, the constrained schema `C` and a certified `label`. Preserve column order for `SELECT *`. EQ requires complete enumeration. NEQ includes the first distinguishing database in `witness.tables`. The files ending in `.certification.jsonl` and `.rejected.jsonl` record all decisions and rejected inputs, respectively.

Other `DIALECT` choices are `mariadb` (use the corresponding `SCHEMASCOPE_MARIADB_*` settings), `postgres` (set `SCHEMASCOPE_POSTGRES_DSN`), and the in-memory engines `sqlite` and `duckdb`.

## Evaluate checkers

The [evaluation driver](evaluation/evaluate.py) sends only SQL and constraints to each checker. Evaluation of supplied pairs needs no database server. Select `CHECKER=polygon`, `verieql`, `qed` or `all` (default).

```sh
make evaluate CHECKER=polygon N=10
make evaluate SUITE=mysql CHECKER=all N=100 WORKERS=2
make evaluate SUITE=calcite N=10
```

| `SUITE` | Supplied pairs |
|---|---|
| Main | `mysql` 11,990 |
| RQ5 | `mariadb` 10,768 · `postgres` 10,440 · `duckdb` 10,521 · `sqlite` 10,359 |
| RQ6 | `multitable` 250 · `scope` 1,800 · `calcite` 331 |

The default sample uses 100 evenly spaced pairs, two workers and a 10-second budget per call including startup. Set `N=all` for a complete suite or generation run. Use `OUTPUT=...` to retain separate runs. Reusing a destination replaces its generated files.

Check `results.jsonl`, `summary.json` and `differences.jsonl` under `output/evaluation/<suite>/`. For original checkers on supplied suites, the [comparison](evaluation/scoring.py) checks each pair and checker against the archive by label, status, category, schema hash and available dialect fields. Timing and author diagnoses are excluded. Missing rows, duplicate rows and changed results cause a nonzero exit. Timeout changes are listed separately.

Use `BENCHMARK=...` for custom inputs or `VARIANT=fixed` for the patched trees. Both modes score against the certified labels. To also compare with a prior run, pass `REFERENCE=path/to/results.jsonl`. An empty differences file indicates agreement only when a reference was used.

## Reproduce the paper

`make reproduce` uses the [archived results](results/) and timing measurements. New checker runs stay separate. Use `make reproduce RQ=4` to build one section. Only the full run builds the index and checks all paper numbers.

| Section | Paper | Files under `output/` |
|---|---|---|
| [Hand-authored examples](analysis/static/) | Figure 1 and Tables 1–2 | `tex/figure1_*.tex`, `tex/table[12]_*.tex` |
| [RQ1](analysis/rq1.py) | Figures 2–4 and Table 3 | `figures/rq1_*`, `tex/table3_syntax.tex` |
| [RQ2](analysis/rq2.py) | Table 4 | `tex/table4_llm.tex` |
| [RQ3](analysis/rq3.py) | Figures 5 and 6a–b | `figures/rq2_*` |
| [RQ4](analysis/rq4.py) | Table 5 | `tex/table5_wrong_answers.tex` |
| [RQ5](analysis/rq5.py) | Figure 7 | `figures/rq4_cross_dialect_behavior.*` |
| [RQ6](analysis/rq6.py) | Tables 6–7 | `tex/table6_multitable.tex`, `tex/table7_calcite.tex` |

The PDF and SVG plots retain the manuscript's filenames. The report copies the hand-authored TeX sources and generates the remaining table fragments from data.

## Reproduce a failure

```sh
make bugs
make bug ID=polygon/002 PREFIX=1
make bug ID=qed/QG-0011
```

`make bugs` lists 70 standalone examples covering 66 distinct families. Each [case](bugs/polygon/002/case.json) includes SQL, constraints, the certified answer and observed outcomes. The runner compares the [original and fully patched trees](checkers/) without a DBMS. For a [source patch](bugs/patches/), `PREFIX=1` also checks the steps immediately before and after the credited change. Python patches require the system `patch` command. A [guard](bugs/guards/) tests a rejection condition on a remaining failure and returns UNKNOWN when it matches.

RQ4 credits the first patch that changes a failure to a correct answer, UNKNOWN, Unsupported or a non-crashing error. A timeout cannot establish credit. Of 139 source patches, 31 received credit and 108 remain in the cumulative series. Guards account for 35 more families.

The [diagnoses](results/rq4/diagnosis.csv) record the credited outcome for each failure. To recover its Table 5 classification, join the [reviewed families](results/rq4/families.csv) on `checker`, `original_category` and `family_id`, then read `primary_root_cause`. Table 5 counts only families with `original_category=wrong_answer`. VeriEQL 042 appears in both the wrong-answer and crash groups. In the [fully patched results](results/rq4/patched_results.jsonl), 80 crashes credited to VeriEQL 043 became incorrect answers. See `output/tables/rq4/regressions.csv`.

## Optional MySQL certification checks

These commands compare fresh certificates with the archive. The first checks two saved predictions per model without calling a model API. Use `--models gpt54 gpt55 deepseekv4` or any subset to select the [LLM inputs](benchmarks/llm/). The reference MySQL server used `lower_case_table_names=2`. Calcite source validation requires Java 17 on the path or in `SCHEMASCOPE_CALCITE_JAVA`.

```sh
.venv/bin/python -m benchmarks.llm.certify --limit 2 --out output/llm-cert
.venv/bin/python -m benchmarks.supplement multitable --limit 2 --output output/multitable.jsonl
.venv/bin/python -m benchmarks.supplement scope --limit 2 --output output/scope.jsonl
.venv/bin/python -m benchmarks.calcite.certify --limit 2 --workers 1 --out output/calcite-cert
```

## Additional checkers in RQ6

SQLSolver and Cosette use 5,924 witness-backed NEQ pairs, comprising 5,872 from MySQL and 52 from the multi-table suite. Match the pair ID to `witness.tables` in the corresponding benchmark. The [Cosette archive](results/rq6/cosette.jsonl) includes screening decisions and backend verdicts. The live driver supports SQLSolver.

Use Docker with Linux x86-64 support. Build the local Java 17 image once, then run the sample. The evaluation disables networking and image pulls and compares frontend decisions and solver verdicts against the [SQLSolver archive](results/rq6/sqlsolver.jsonl).

```sh
docker build --platform linux/amd64 -f setup/sqlsolver.Dockerfile -t schemascope-sqlsolver:20260914 setup/
make sqlsolver N=8
```

## License

[MIT](LICENSE) covers SchemaScope and its patches and guards. Third-party software retains its upstream terms. VeriEQL, SQLSolver and Cosette include license notices. Consult the upstream projects for Polygon and QED terms.
