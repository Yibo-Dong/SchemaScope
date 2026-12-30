SUPPORTED = {
    "polygon": {"mysql", "mariadb"},
    "veriEQL": {"mysql", "mariadb", "postgresql", "oracle"},
    "qed": {"mysql"},
}


def prepare_sql(case, tool):
    source = case.get("dialect", "mysql")
    if source == "postgres":
        source = "postgresql"
    if source in SUPPORTED[tool]:
        return case["sql"], source, None, None

    import sqlglot

    read = {"postgresql": "postgres", "mariadb": "mysql"}.get(source, source)
    try:
        sql = [sqlglot.transpile(q, read=read, write="mysql")[0] for q in case["sql"]]
        return sql, "mysql", source, None
    except Exception as exc:
        return None, "mysql", source, f"{type(exc).__name__}: {exc}"


def adapter_dialect(dialect):
    return "mysql" if dialect == "mariadb" else dialect
