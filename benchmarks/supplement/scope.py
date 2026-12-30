from __future__ import annotations

from schemascope.certification.certify import DomainBuildConfig, validate_instance


EXAMPLES = ("artifact_eq_left_join_pk_s005__mysql@rows_1", "atomic_neq_avg_count_nullable_s035__mysql@rows_1")

COMPARE = ("status", "validated", "domain", "estimated_instances", "instances_checked",
           "counterexample", "q1_result", "q2_result")


def key(result):
    return f"{result['pair_id']}@{result['configuration']}"


def cases(rows):
    for row in rows:
        case = {name: row[name] for name in ("id", "workload", "dialect", "C", "sql",
                                             "pair_id", "sample", "configuration")}
        yield case
        if case["configuration"] != "rows_2" or case["sample"] != "eq":
            continue
        for axis, ref, values, sizes in (
            ("numeric", "T.val", [-1, 0, 1, 2, 3], (3, 4, 5)),
            ("text", "T.info", ["a", "b", "c", "d"], (2, 3, 4)),
        ):
            for size in sizes:
                name = f"{axis}_{size}"
                domains = {**case["C"]["domains"], "T.id": [0, 1], ref: values[:size] + [None]}
                yield {**case, "id": f"{case['pair_id']}@{name}", "configuration": name,
                       "C": {**case["C"], "domains": domains}}


def candidate(case):
    schema = case["C"]
    record = {
        "id": case["pair_id"], "dialect": "mysql", "q1": case["sql"][0], "q2": case["sql"][1],
        "schema": {"tables": schema["tables"]},
        "constraints": [{"in": [ref, values]} for ref, values in schema["domains"].items()],
    }
    config = DomainBuildConfig(
        max_rows_per_table=schema["max_rows"]["T"],
        max_values_per_column=max(map(len, schema["domains"].values())),
        include_null_for_nullable=False,
        max_instances=100_000,
    )
    return record, config


def certify(connection, case):
    record, config = candidate(case)
    item, evidence = validate_instance(record, config, engine="mysql", connection=connection)
    evidence.update(configuration=case["configuration"], sample=case["sample"],
                    original_status=case["sample"])
    if item is None:
        return None, evidence
    if item["C"] != case["C"]:
        raise ValueError(f"Scope changed during certification of {case['id']}")
    if not case["configuration"].startswith("rows_"):
        return None, evidence
    result = {**case, "label": item["label"], "instances_checked": item["instances_checked"]}
    if "witness" in item:
        result["witness"] = item["witness"]
    return result, evidence
