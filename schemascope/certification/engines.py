from __future__ import annotations

import os
import sqlite3
from contextlib import closing, contextmanager
from typing import Any
from uuid import uuid4

from ..models import BoundedColumn, BoundedDomain, BoundedTable


def _sqlite_type(column_type: str) -> str:
    normalized = column_type.upper()
    if "INT" in normalized:
        return "INTEGER"
    if any(token in normalized for token in ("REAL", "FLOAT", "DOUBLE", "DECIMAL", "NUMERIC")):
        return "REAL"
    return "TEXT"


def _column_type(column_type: str, engine: str) -> str:
    if _is_mysql_family(engine):
        return column_type
    return _sqlite_type(column_type)


def _is_mysql_family(engine: str) -> bool:
    return engine in {"mysql", "mariadb"}


def _quote_identifier(identifier: str, engine: str = "sqlite") -> str:
    if _is_mysql_family(engine):
        return "`" + identifier.replace("`", "``") + "`"
    if engine in {"postgres", "postgresql"}:
        identifier = identifier.lower()
    return '"' + identifier.replace('"', '""') + '"'


def _sql_literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value).replace("\\", "\\\\").replace("'", "''")
    return f"'{text}'"


def _finite_domain_check(column: BoundedColumn, engine: str) -> str:

    column_ref = _quote_identifier(column.name, engine)
    non_null_values = [value for value in column.values if value is not None]
    admits_null = None in column.values
    if not non_null_values:
        return f"CHECK ({column_ref} IS NULL)"

    normalized_type = column.type.upper()
    is_text = any(token in normalized_type for token in ("CHAR", "TEXT", "STRING"))
    if _is_mysql_family(engine) and is_text:
        left = f"BINARY {column_ref}"
        rendered_values = ", ".join(f"BINARY {_sql_literal(value)}" for value in non_null_values)
    else:
        left = column_ref
        rendered_values = ", ".join(_sql_literal(value) for value in non_null_values)
    membership = f"{left} IN ({rendered_values})"
    if admits_null:
        return f"CHECK ({column_ref} IS NULL OR {membership})"
    return f"CHECK ({membership})"


def _execute(connection, sql: str, parameters: list[Any] | None = None):
    if hasattr(connection, "execute"):
        return connection.execute(sql, parameters or ())
    cursor = connection.cursor()
    cursor.execute(sql, parameters or ())
    return cursor


def _placeholders(count: int, engine: str) -> str:
    marker = "%s" if engine in {"postgres", "postgresql", "mysql", "mariadb"} else "?"
    return ", ".join(marker for _ in range(count))


def _create_tables(connection, domain: BoundedDomain, engine: str = "sqlite") -> None:
    for table in domain.tables:
        column_defs = []
        checks = []
        for column in table.columns:
            not_null = " NOT NULL" if not column.nullable else ""
            column_defs.append(
                f"{_quote_identifier(column.name, engine)} {_column_type(column.type, engine)}{not_null}"
            )
            (column_defs if _is_mysql_family(engine) else checks).append(_finite_domain_check(column, engine))
        column_defs.extend(checks)
        pk = ""
        if table.primary_key:
            pk_cols = ", ".join(_quote_identifier(column, engine) for column in table.primary_key)
            pk = f", PRIMARY KEY ({pk_cols})"
        table_kind = "TABLE" if _is_mysql_family(engine) else "TEMPORARY TABLE"
        if _is_mysql_family(engine):
            _execute(connection, f"DROP TABLE IF EXISTS {_quote_identifier(table.name, engine)}")
        _execute(
            connection,
            f"CREATE {table_kind} {_quote_identifier(table.name, engine)} ({', '.join(column_defs)}{pk})",
        )


def _drop_tables(connection, domain: BoundedDomain, engine: str = "sqlite") -> None:
    for table in domain.tables:
        _execute(connection, f"DROP TABLE IF EXISTS {_quote_identifier(table.name, engine)}")


def _insert_rows(connection, table: BoundedTable, rows: list[dict[str, Any]], engine: str = "sqlite") -> None:
    if not rows:
        return
    columns = [column.name for column in table.columns]
    placeholders = _placeholders(len(columns), engine)
    column_sql = ", ".join(_quote_identifier(column, engine) for column in columns)
    for row in rows:
        _execute(
            connection,
            f"INSERT INTO {_quote_identifier(table.name, engine)} ({column_sql}) VALUES ({placeholders})",
            [row.get(column) for column in columns],
        )


def _clear_tables(connection, domain: BoundedDomain, engine: str = "sqlite") -> None:
    for table in domain.tables:
        _execute(connection, f"DELETE FROM {_quote_identifier(table.name, engine)}")


def _load_instance(
    connection,
    domain: BoundedDomain,
    instance: dict[str, list[dict[str, Any]]],
    engine: str = "sqlite",
) -> None:
    _clear_tables(connection, domain, engine=engine)
    for table in domain.tables:
        _insert_rows(connection, table, instance.get(table.name, []), engine=engine)


def _run_query(connection, sql: str) -> list[list[Any]]:
    cursor = _execute(connection, sql)
    return [list(row) for row in cursor.fetchall()]


def _open_connection(engine: str, database: str | None = None):
    if engine == "sqlite":
        return sqlite3.connect(":memory:")
    if engine == "duckdb":
        import duckdb

        return duckdb.connect(":memory:")
    if engine in {"postgres", "postgresql"}:
        import psycopg

        return psycopg.connect(os.environ.get("SCHEMASCOPE_POSTGRES_DSN", "dbname=SCHEMASCOPE host=localhost"))
    if _is_mysql_family(engine):
        return _mysql_connect(engine, database)
    raise ValueError(f"Unsupported DBMS {engine!r}")


def _mysql_connect(engine: str, database: str | None):
    import mysql.connector

    prefix = "SCHEMASCOPE_MARIADB" if engine == "mariadb" else "SCHEMASCOPE_MYSQL"

    def setting(key, default):
        return os.environ.get(f"{prefix}_{key}", os.environ.get(f"SCHEMASCOPE_MYSQL_{key}", default))

    options = dict(
        host=setting("HOST", "127.0.0.1"),
        port=int(setting("PORT", "3306")),
        user=setting("USER", "root"),
        password=setting("PASSWORD", ""),
        autocommit=False,
    )
    if database is not None:
        options["database"] = database
    return mysql.connector.connect(**options)


@contextmanager
def scratch_database(engine: str):
    if not _is_mysql_family(engine):
        yield None
        return
    name = "schemascope_" + uuid4().hex
    with closing(_mysql_connect(engine, None)) as admin:
        admin.cursor().execute(f"CREATE DATABASE `{name}`")
    try:
        yield name
    finally:
        with closing(_mysql_connect(engine, None)) as admin:
            admin.cursor().execute(f"DROP DATABASE `{name}`")
