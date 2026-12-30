import datetime


def tables(schema):
    return schema.get('tables', {}) if isinstance(schema, dict) else {}


def nullable(schema, table_name, column_name):
    table = tables(schema)[table_name]
    if column_name in table.get('primary_key', []):
        return False
    spec = table.get('columns', {}).get(column_name, {})
    return bool(spec.get('nullable', True)) if isinstance(spec, dict) else True


def foreign_keys(schema):
    for table_name, table in tables(schema).items():
        for key in table.get('foreign_key', []):
            if len(key) != 3:
                raise ValueError(f'Unsupported foreign-key declaration: {key}')
            local, target_table, target = key
            local = [local] if isinstance(local, str) else list(local)
            target = [target] if isinstance(target, str) else list(target)
            if not local or len(local) != len(target):
                raise ValueError(f'Invalid foreign-key declaration: {key}')
            yield table_name, local, target_table, target


def unique_keys(schema):
    for table_name, table in tables(schema).items():
        for key in table.get('unique', []):
            columns = [key] if isinstance(key, str) else list(key)
            if not columns:
                raise ValueError('An empty UNIQUE key is not supported')
            yield table_name, columns


def concrete(values):
    return [v for v in values if v is not None]


def schema_of(c):
    return {"tables": c["tables"]}


def bound_of(c):
    return max(c["max_rows"].values()) if c["max_rows"] else 0


def native_value(value, typ, tool):
    typ = (typ or "").upper()
    if value is None:
        return None
    if typ in {"DATE", "TIMESTAMP"}:
        day = datetime.date.fromisoformat(str(value)[:10])
        if typ == "TIMESTAMP" and str(value)[10:] not in {"", " 00:00:00"}:
            raise ValueError(f"non-midnight TIMESTAMP domain value {value!r}")
        epoch = datetime.date(1000, 1, 1) if tool == "polygon" else datetime.date(1970, 1, 1)
        return (day - epoch).days + (0 if tool == "polygon" else 1)
    if typ == "BOOLEAN":
        return int(value)
    return value
