import json
import os
import re
import subprocess
import time
from pathlib import Path

from . import result
from ..constraints import concrete, nullable


def remaining(deadline):
    return max(0.5, deadline - time.monotonic())


def render_sql(sql: str) -> str:
    out = []
    i = 0
    while i < len(sql):
        start = i
        if sql.startswith('--', i) or sql[i] == '#':
            end = sql.find('\n', i)
            i = len(sql) if end < 0 else end + 1
        elif sql.startswith('/*', i):
            end = sql.find('*/', i + 2)
            if end < 0:
                raise ValueError("Unclosed SQL comment")
            i = end + 2
        elif sql[i] in "'\"`":
            quote = sql[i]
            i += 1
            closed = False
            while i < len(sql):
                if sql[i] == '\\' and quote in "'\"":
                    i += 2
                elif sql[i] == quote:
                    i += 1
                    if i < len(sql) and sql[i] == quote:
                        i += 1
                        continue
                    closed = True
                    break
                else:
                    i += 1
            if not closed:
                raise ValueError("Unclosed SQL quoted token")
            if quote == '`':
                name = sql[start+1:i-1].replace('``', '`')
                out.append('"' + name.replace('"', '""') + '"')
                continue
        elif sql.startswith("<=>", i):
            out.append(" IS NOT DISTINCT FROM ")
            i += 3
            continue
        else:
            i += 1
        out.append(sql[start:i])
    return ''.join(out)


def qed_ddl(c):
    def q(x):
        return '"' + x.replace('"', '""') + '"'

    def lit(v, typ):
        if type(v) is bool:
            return "TRUE" if v else "FALSE"
        if isinstance(v, (int, float)):
            return str(v)
        text = "'" + str(v).replace("'", "''") + "'"
        return (typ.upper() + " " + text) if typ.upper() in {"DATE", "TIMESTAMP"} else text

    out = []
    for table, spec in c["tables"].items():
        fields = []
        for col, cs in spec["columns"].items():
            fields.append(q(col) + " " + cs.get("type", "INT") + ("" if nullable(c, table, col) else " NOT NULL"))
            values = c["domains"][f"{table}.{col}"]
            vals = concrete(values)
            pred = (q(col) + " IN (" + ",".join(lit(v, cs.get("type", "INT")) for v in vals) + ")") if vals else (q(col) + " IS NULL")
            if vals and None in values:
                pred = q(col) + " IS NULL OR " + pred
            fields.append("CHECK (" + pred + ")")
        if spec.get("primary_key"):
            fields.append("PRIMARY KEY (" + ",".join(q(x) for x in spec["primary_key"]) + ")")
        for u in spec.get("unique", []):
            cols = [u] if isinstance(u, str) else u
            fields.append("UNIQUE (" + ",".join(q(x) for x in cols) + ")")
        out.append("CREATE TABLE " + q(table) + " (" + ", ".join(fields) + ")")
    return out


JAVA_EXC = re.compile(r"\b((?:[a-z][\w$]*\.)*[A-Z]?[\w$]*(?:Exception|Error))\b")
QED_UNSUPPORTED = ("unsupportedoperationexception", "not implemented", "not supported")


def qed_add_fk_guarantees(ir, c):
    added, omitted = 0, []
    index = {s["name"].lower(): i for i, s in enumerate(ir["schemas"])}
    for table, spec in c["tables"].items():
        for fk in spec.get("foreign_key", []):
            col, parent, target = fk
            if table.lower() not in index or parent.lower() not in index:
                omitted.append({"foreign_key": fk, "reason": "table not in native IR"})
                continue
            child, par = ir["schemas"][index[table.lower()]], ir["schemas"][index[parent.lower()]]
            cf = [f.lower() for f in child["fields"]]
            pf = [f.lower() for f in par["fields"]]
            if col.lower() not in cf or target.lower() not in pf:
                omitted.append({"foreign_key": fk, "reason": "column pruned by the native parser"})
                continue
            ci, pi = cf.index(col.lower()), pf.index(target.lower())
            value = {"column": ci, "type": child["types"][ci]}
            match = {"operator": "=", "operand": [value, {"column": len(child["fields"]) + pi, "type": par["types"][pi]}],
                     "type": "BOOLEAN"}
            exists = {"operator": "EXISTS", "operand": [], "type": "BOOLEAN",
                      "query": {"filter": {"condition": match, "source": {"scan": index[parent.lower()]}}}}
            guarantee = {"operator": "IS TRUE", "operand": [{"operator": "OR", "operand": [
                {"operator": "IS NULL", "operand": [value], "type": "BOOLEAN"}, exists], "type": "BOOLEAN"}],
                "type": "BOOLEAN"}
            child.setdefault("guaranteed", []).append(guarantee)
            added += 1
    return added, omitted


CALCITE_RESERVED = None


def quote_calcite_reserved(sql: str) -> str:
    global CALCITE_RESERVED
    if CALCITE_RESERVED is None:
        CALCITE_RESERVED = {w.strip() for w in (Path(__file__).with_name("calcite_reserved_words.txt")).read_text().split()}
    from sqlglot.tokens import TokenType
    from sqlglot.dialects.mysql import MySQL
    import sqlglot
    from sqlglot import exp
    try:
        ident_names = {node.name.upper() for tree in sqlglot.parse(sql, read="mysql") if tree is not None
                       for node in tree.find_all(exp.Identifier)}
    except Exception:
        ident_names = None
    tokens = MySQL().tokenize(sql)
    edits = []
    for i, tok in enumerate(tokens):
        if tok.token_type != TokenType.VAR or tok.text.upper() not in CALCITE_RESERVED:
            continue
        if ident_names is not None and tok.text.upper() not in ident_names:
            continue
        if i + 1 < len(tokens) and tokens[i + 1].token_type == TokenType.L_PAREN:
            continue
        edits.append((tok.start, tok.end, '"' + tok.text + '"'))
    for start, end, text in reversed(edits):
        sql = sql[:start] + text + sql[end + 1:]
    return sql


def run(job, deadline):
    root = Path(job["checker_dir"])

    c = job["C"]
    if job.get("dialect", "mysql") not in {"mysql"}:
        return result("ERROR", "unsupported", error="QED adapter emits MySQL-family input only")
    folder = Path(job["folder"])
    folder.mkdir(parents=True, exist_ok=True)
    rendered = [quote_calcite_reserved(render_sql(q)) for q in job["sql"]]
    sql_path = folder / "case.sql"
    sql_path.write_text(";\n".join(qed_ddl(c) + rendered) + ";\n")
    jar = sorted((root / "parser" / "target").glob("*jar-with-dependencies.jar"))[0]
    java = job["java"]
    try:
        proc = subprocess.run([java, "--enable-preview", "-jar", str(jar), str(sql_path)], cwd=folder,
                              text=True, capture_output=True, timeout=remaining(deadline))
    except subprocess.TimeoutExpired:
        return result("TIMEOUT", "timeout", layer="parser")
    raw = proc.stdout + proc.stderr
    (folder / "parser.log").write_text(raw)
    payload = folder / "case.json"
    exceptions = sorted(set(JAVA_EXC.findall(raw)) - {"java.lang.Error"})
    lower = raw.lower()
    if proc.returncode or not payload.exists() or exceptions or "not implemented" in lower:
        diag = {"returncode": proc.returncode, "exceptions": exceptions, "tail": raw[-4000:]}
        if any(s in lower for s in QED_UNSUPPORTED):
            return result("ERROR", "unsupported", layer="parser", diagnostic=diag)
        calcite_syntax = "was expecting" in lower and ("encountered \"" in lower or "incorrect syntax near" in lower)
        if calcite_syntax or any("SqlParseException" in e or "ParseException" in e or "ValidationException" in e
                                 or "CalciteContextException" in e for e in exceptions):
            return result("ERROR", "unresolved", layer="parser", diagnostic=diag)
        return result("ERROR", "crash", layer="parser", diagnostic=diag)
    ir = json.loads(payload.read_text())
    if len(ir.get("queries", [])) != 2:
        return result("ERROR", "unresolved", layer="parser", diagnostic={"queries": len(ir.get("queries", [])),
                                                                        "tail": raw[-4000:]})
    fk_added, fk_omitted = qed_add_fk_guarantees(ir, c)
    payload.write_text(json.dumps(ir))
    prover = root / "prover" / "target" / "release" / "qed-prover"
    env = dict(os.environ, QED_SMT_TIMEOUT="10000")
    env["PATH"] = str(root / "bin") + os.pathsep + "/opt/homebrew/bin" + os.pathsep + env.get("PATH", "")
    try:
        proc = subprocess.run([str(prover), str(payload)], cwd=folder, text=True, capture_output=True,
                              timeout=remaining(deadline), env=env)
    except subprocess.TimeoutExpired:
        return result("TIMEOUT", "timeout", layer="prover", fk_guarantees=fk_added, fk_omitted=fk_omitted)
    raw = proc.stdout + proc.stderr
    (folder / "prover.log").write_text(raw)
    lower = raw.lower()
    extra = {"layer": "prover", "fk_guarantees": fk_added, "fk_omitted": fk_omitted}
    if proc.returncode or re.search(r"\bpanicked:\s*true\b", lower) or re.search(r"thread\s+'[^']*'[^\n]*\bpanicked\b", lower):
        return result("ERROR", "crash", diagnostic={"returncode": proc.returncode, "tail": raw[-4000:]}, **extra)
    if "equivalence is provable" in lower or "trivially true" in lower:
        return result("EQ", **extra)
    if re.search(r"\b(?:equiv_class|smt)_timed_out:\s*true\b", lower):
        return result("TIMEOUT", "timeout", **extra)
    return result("UNKNOWN", "unresolved", **extra)
