PYTHON ?= $(if $(wildcard .venv/bin/python),$(CURDIR)/.venv/bin/python,python3)
VERIEQL_PY ?= $(CURDIR)/.venv-verieql/bin/python
export PYTHON VERIEQL_PY
export PYTHONHASHSEED := 0
export PYTHONDONTWRITEBYTECODE := 1
export OMP_NUM_THREADS := 1
export OPENBLAS_NUM_THREADS := 1
export VECLIB_MAXIMUM_THREADS := 1

DIALECT ?= mysql
SUITE ?= mysql
CHECKER ?= all
WORKERS ?= 2
VARIANT ?= original
ID ?= polygon/002
BENCHMARK ?= benchmarks/$(SUITE).jsonl
folder = $(if $(filter mysql,$(SUITE)),rq3,$(if $(filter calcite multitable scope,$(SUITE)),rq6/$(SUITE),rq5/$(SUITE)))
ifeq ($(BENCHMARK):$(VARIANT),benchmarks/$(SUITE).jsonl:original)
REFERENCE ?= results/$(folder)/scores.jsonl.gz
endif
limit = $(if $(filter all,$(N)),,--limit "$(N)")

.PHONY: help build generate evaluate reproduce bug bugs sqlsolver
help:
	@echo 'make generate DIALECT=mysql N=10      Generate candidates and certify on a DBMS'
	@echo 'make evaluate SUITE=mysql N=100       Score a sample and compare to archived results'
	@echo 'make reproduce [RQ=1..6]              Build the paper figures and tables offline'
	@echo 'make bug ID=polygon/002 [PREFIX=1]    Inspect a failure and its fix or guard'
	@echo 'See README.md for setup, other suites and outputs.'
build:
	bash setup/install.sh
generate: N ?= 10
generate: OUTPUT ?= output/benchmarks/$(DIALECT).jsonl
generate:
	"$(PYTHON)" -m schemascope generate --dialect "$(DIALECT)" $(limit) --output "$(OUTPUT)"
evaluate: N ?= 100
evaluate: OUTPUT ?= output/evaluation/$(if $(filter benchmarks/$(SUITE).jsonl,$(BENCHMARK)),$(SUITE),custom)$(if $(filter fixed,$(VARIANT)),-fixed)
evaluate:
	"$(PYTHON)" -m evaluation --benchmark "$(BENCHMARK)" --checker "$(CHECKER)" \
		--variant "$(VARIANT)" --workers "$(WORKERS)" $(limit) \
		$(if $(REFERENCE),--reference "$(REFERENCE)") --output "$(OUTPUT)"
reproduce:
	"$(PYTHON)" analysis/reproduce.py $(if $(RQ),--rq "$(RQ)")
bug:
	"$(PYTHON)" -m bugs --id "$(ID)" $(if $(filter 1,$(PREFIX)),--prefix)
bugs:
	"$(PYTHON)" -m bugs --list
sqlsolver: N ?= 8
sqlsolver: OUTPUT ?= output/sqlsolver
sqlsolver:
	"$(PYTHON)" -m evaluation.sqlsolver $(limit) --output "$(OUTPUT)"
