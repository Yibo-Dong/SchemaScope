from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from contextlib import closing, nullcontext
from time import perf_counter

from ..models import BenchmarkItem, BoundedDomain, CandidatePair, ConstrainedSchema
from . import engines
from .comparison import compare_query_results
from .enumeration import enumerate_instances, estimate_instances
from .schema import DomainBuildConfig, domain_from_instance


def checker_schema(domain: BoundedDomain, candidate: CandidatePair) -> ConstrainedSchema:
    tables, domains, bounds = {}, {}, {}
    for table in domain.tables:
        tables[table.name] = {
            "columns": {
                col.name: {"nullable": col.nullable, "type": col.type}
                for col in table.columns
            },
            "primary_key": list(table.primary_key),
        }
        bounds[table.name] = table.max_rows
        for col in table.columns:
            domains[f"{table.name}.{col.name}"] = list(col.values)
    refs = [constraint["in"][0] for constraint in candidate.get("constraints", []) if "in" in constraint]
    ordered = {ref: domains[ref] for ref in refs if ref in domains}
    ordered.update(domains)
    return {"tables": tables, "domains": ordered, "max_rows": bounds}


def verify_pair_exhaustive(
    record: CandidatePair,
    domain: BoundedDomain,
    engine: str,
    *,
    database: str | None = None,
    connection=None,
    manage_schema: bool = True,
) -> dict:
    start = perf_counter()
    session = nullcontext(connection) if connection is not None else closing(
        engines._open_connection(engine, database)
    )
    with session as db:
        if manage_schema:
            engines._create_tables(db, domain, engine)
        checked = 0
        try:
            for checked, instance in enumerate(enumerate_instances(domain), start=1):
                try:
                    engines._load_instance(db, domain, instance, engine)
                    left = engines._run_query(db, record["q1"])
                    right = engines._run_query(db, record["q2"])
                except Exception as exc:
                    return {
                        "status": f"unsupported_{engine}", "validated": False,
                        "error": str(exc), "instances_checked": checked,
                    }
                if not compare_query_results(left, right, record["q1"], record["q2"]):
                    return {
                        "status": "neq", "validated": True, "instances_checked": checked,
                        "counterexample": {"tables": instance}, "q1_result": left, "q2_result": right,
                        "elapsed_sec": round(perf_counter() - start, 6),
                    }
        finally:
            if connection is None and engines._is_mysql_family(engine):
                engines._drop_tables(db, domain, engine)
    return {
        "status": "eq", "validated": True, "instances_checked": checked,
        "elapsed_sec": round(perf_counter() - start, 6),
    }


def validate_instance(
    record: CandidatePair,
    config: DomainBuildConfig | None = None,
    engine: str = "sqlite",
    database: str | None = None,
    connection=None,
    manage_schema: bool = True,
) -> tuple[BenchmarkItem | None, dict]:
    cfg = config or DomainBuildConfig()
    evidence = {"pair_id": record["id"], "engine": engine, "validated": False}
    try:
        domain = domain_from_instance(record, cfg)
        estimated = estimate_instances(domain)
    except (KeyError, TypeError, ValueError) as exc:
        return None, {**evidence, "status": "domain_build_error", "error": str(exc)}

    evidence.update(domain=domain.to_json(), estimated_instances=estimated)
    if estimated > cfg.max_instances:
        return None, {**evidence, "status": "too_large", "max_instances": cfg.max_instances}

    scratch = engines.scratch_database(engine) if connection is None and database is None else nullcontext(database)
    with scratch as name:
        evidence.update(verify_pair_exhaustive(
            record, domain, engine, database=name, connection=connection, manage_schema=manage_schema
        ))
    if not evidence["validated"]:
        return None, evidence

    if evidence["status"] == "eq" and evidence["instances_checked"] != estimated:
        raise RuntimeError(f"Enumeration count mismatch for {record['id']}")
    if evidence["status"] == "neq" and "counterexample" not in evidence:
        raise RuntimeError(f"Missing witness for {record['id']}")

    item: BenchmarkItem = {
        "id": record["id"],
        "workload": "main" if engine == "mysql" else f"rq5_{engine}",
        "label": "EQ" if evidence["status"] == "eq" else "NEQ",
        "C": checker_schema(domain, record),
        "sql": [record["q1"], record["q2"]],
        "dialect": record["dialect"],
        "features": record.get("features", []),
        "instances_checked": evidence["instances_checked"],
    }
    for key in ("generation_target_class", "generation_target_classes", "generation_rule_families"):
        if key in record:
            item[key] = record[key]
    if "counterexample" in evidence:
        item["witness"] = {"tables": {name: [dict(sorted(row.items())) for row in rows]
                                     for name, rows in evidence["counterexample"]["tables"].items()}}
    return item, evidence


def certify(
    candidates: Iterable[CandidatePair],
    engine: str = "mysql",
    *,
    config: DomainBuildConfig | None = None,
    on_result: Callable[[CandidatePair, dict], None] | None = None,
) -> Iterator[BenchmarkItem]:
    with engines.scratch_database(engine) as database:
        for candidate in candidates:
            if candidate["dialect"] != engine:
                raise ValueError(f"{candidate['id']} targets {candidate['dialect']}, got {engine}")
            item, evidence = validate_instance(candidate, config, engine, database=database)
            if on_result is not None:
                on_result(candidate, evidence)
            if item is not None:
                yield item
