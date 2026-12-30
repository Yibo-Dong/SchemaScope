import base64
import datetime
import functools
import hashlib
import json
import math
import time
import zlib
from decimal import Decimal, ROUND_HALF_UP

from polygon.ast.expressions.attribute import Attribute
from polygon.ast.expressions.expression import Expression
from polygon.ast.expressions.literal import Literal
from polygon.ast.query import Query
from polygon.smt.ast import *

from polygon.ast.expressions.operator import Operator
from polygon.variables import Variable

IS_TRUE = "__SQL_IS_TRUE__"
IS_FALSE = "__SQL_IS_FALSE__"


def _mysql_soundex(value):
    if value == '':
        return ''
    codes = {
        **dict.fromkeys('BFPV', '1'),
        **dict.fromkeys('CGJKQSXZ', '2'),
        **dict.fromkeys('DT', '3'),
        'L': '4',
        **dict.fromkeys('MN', '5'),
        'R': '6',
    }
    first = value[0].upper()
    result = [first]
    previous = codes.get(first, '')
    for ch in value[1:].upper():
        code = codes.get(ch, '')
        if code and code != previous:
            result.append(code)
        if ch not in 'HW':
            previous = code
    return ''.join(result)[:4].ljust(4, '0')


def _literal_mysql_div(node):
    if len(node.args) != 2 or not all(isinstance(arg, Literal) for arg in node.args):
        raise NotImplementedError("MySQL / may produce DECIMAL values; Polygon only has an Int division encoding")
    lhs, rhs = node.args[0].value, node.args[1].value
    if lhs is None or rhs is None:
        return Int(0), Bool(True)
    if not isinstance(lhs, int | float) or not isinstance(rhs, int | float):
        raise NotImplementedError("MySQL / over non-numeric literals")
    if rhs == 0:
        return Int(0), Bool(True)
    quotient = lhs / rhs
    if isinstance(quotient, float) and not quotient.is_integer():
        raise NotImplementedError("MySQL / produced a non-integer DECIMAL result")
    return Int(int(quotient)), Bool(False)


def _literal_string_compare(node):
    if len(node.args) != 2 or not all(isinstance(arg, Literal) and isinstance(arg.value, str) for arg in node.args):
        return None
    lhs, rhs = node.args[0].value, node.args[1].value
    if node.operator == 'lt':
        return Bool(lhs < rhs), Bool(False)
    if node.operator == 'lte':
        return Bool(lhs <= rhs), Bool(False)
    if node.operator == 'gt':
        return Bool(lhs > rhs), Bool(False)
    if node.operator == 'gte':
        return Bool(lhs >= rhs), Bool(False)
    if node.operator == 'eq':
        return Bool(lhs == rhs), Bool(False)
    if node.operator == 'neq':
        return Bool(lhs != rhs), Bool(False)
    return None


def _encode_greatest_least(node, visitor):
    if len(node.args) == 0:
        raise NotImplementedError(repr(node))
    args = [arg.accept(visitor) for arg in node.args]
    vals = [EnsureInt(val) for val, _ in args]
    null = Or([arg_null for _, arg_null in args])
    val = vals[0]
    for next_val in vals[1:]:
        if node.operator == 'greatest':
            val = If(val >= next_val, val, next_val)
        elif node.operator == 'least':
            val = If(val <= next_val, val, next_val)
        else:
            raise NotImplementedError(repr(node))
    return val, null


NULL_AWARE_FUNCTIONS = {'coalesce', 'ifnull', 'nullif', 'if', 'concat_ws', 'isnull', 'field', 'elt',
                        'make_set', 'interval', 'json_array', 'json_object', 'count'}


def _literal_string_function(node, visitor):
    if node.operator not in NULL_AWARE_FUNCTIONS and \
            any(isinstance(arg, Literal) and arg.value is None for arg in node.args):
        return Int(0), Bool(True)
    if node.operator in ['length', 'char_length', 'character_length']:
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            value = node.args[0].value
            if node.operator == 'length':
                return Int(len(value.encode())), Bool(False)
            return Int(len(value)), Bool(False)
    if node.operator in ['lower', 'upper', 'lcase', 'ucase']:
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            value = node.args[0].value.lower() if node.operator in ['lower', 'lcase'] else node.args[0].value.upper()
            return Int(visitor.env.string_hash(value)), Bool(False)
    if node.operator in ['substring', 'substr', 'mid']:
        if (
                len(node.args) in {2, 3} and
                isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str) and
                all(isinstance(arg, Literal) and isinstance(arg.value, int) for arg in node.args[1:])
        ):
            value = node.args[0].value
            start = max(node.args[1].value - 1, 0)
            if len(node.args) == 3:
                value = value[start:start + node.args[2].value]
            else:
                value = value[start:]
            return Int(visitor.env.string_hash(value)), Bool(False)
    if node.operator == 'left':
        if (
                len(node.args) == 2 and
                isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str) and
                isinstance(node.args[1], Literal) and isinstance(node.args[1].value, int)
        ):
            return Int(visitor.env.string_hash(node.args[0].value[:node.args[1].value])), Bool(False)
    if node.operator == 'right':
        if (
                len(node.args) == 2 and
                isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str) and
                isinstance(node.args[1], Literal) and isinstance(node.args[1].value, int)
        ):
            return Int(visitor.env.string_hash(node.args[0].value[-node.args[1].value:])), Bool(False)
    if node.operator == 'repeat':
        if (
                len(node.args) == 2 and
                isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str) and
                isinstance(node.args[1], Literal) and isinstance(node.args[1].value, int)
        ):
            return Int(visitor.env.string_hash(node.args[0].value * node.args[1].value)), Bool(False)
    if node.operator == 'reverse':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            return Int(visitor.env.string_hash(node.args[0].value[::-1])), Bool(False)
    if node.operator in ['trim', 'ltrim', 'rtrim']:
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            value = node.args[0].value
            if node.operator == 'trim':
                value = value.strip()
            elif node.operator == 'ltrim':
                value = value.lstrip()
            else:
                value = value.rstrip()
            return Int(visitor.env.string_hash(value)), Bool(False)
    if node.operator in ['ascii', 'ord']:
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            value = node.args[0].value
            return Int(ord(value[0]) if value else 0), Bool(False)
    if node.operator == 'hex':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, int):
            return Int(visitor.env.string_hash(format(node.args[0].value, 'X'))), Bool(False)
    if node.operator == 'unhex':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            try:
                value = bytes.fromhex(node.args[0].value).decode('latin1')
            except ValueError:
                return Int(0), Bool(True)
            return Int(visitor.env.string_hash(value)), Bool(False)
    if node.operator == 'space':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, int):
            return Int(visitor.env.string_hash(' ' * node.args[0].value)), Bool(False)
    if node.operator in ['lpad', 'rpad']:
        if (
                len(node.args) == 3 and
                isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str) and
                isinstance(node.args[1], Literal) and isinstance(node.args[1].value, int) and
                isinstance(node.args[2], Literal) and isinstance(node.args[2].value, str)
        ):
            value, length, pad = node.args[0].value, node.args[1].value, node.args[2].value
            if pad == '':
                return Int(0), Bool(True)
            if len(value) >= length:
                result = value[:length]
            else:
                fill = (pad * ((length - len(value) + len(pad) - 1) // len(pad)))[:length - len(value)]
                result = fill + value if node.operator == 'lpad' else value + fill
            return Int(visitor.env.string_hash(result)), Bool(False)
    if node.operator == 'replace':
        if (
                len(node.args) == 3 and
                all(isinstance(arg, Literal) and isinstance(arg.value, str) for arg in node.args)
        ):
            return Int(visitor.env.string_hash(node.args[0].value.replace(node.args[1].value, node.args[2].value))), Bool(False)
    if node.operator == 'locate':
        if (
                len(node.args) in {2, 3} and
                all(isinstance(arg, Literal) for arg in node.args) and
                isinstance(node.args[0].value, str) and isinstance(node.args[1].value, str)
        ):
            start = node.args[2].value - 1 if len(node.args) == 3 and isinstance(node.args[2].value, int) else 0
            pos = node.args[1].value.find(node.args[0].value, start)
            return Int(0 if pos < 0 else pos + 1), Bool(False)
    if node.operator == 'instr':
        if len(node.args) == 2 and all(isinstance(arg, Literal) and isinstance(arg.value, str) for arg in node.args):
            pos = node.args[0].value.find(node.args[1].value)
            return Int(0 if pos < 0 else pos + 1), Bool(False)
    if node.operator == 'field':
        if len(node.args) >= 2 and all(isinstance(arg, Literal) for arg in node.args):
            target = node.args[0].value
            for idx, arg in enumerate(node.args[1:], start=1):
                if target == arg.value:
                    return Int(idx), Bool(False)
            return Int(0), Bool(False)
    if node.operator == 'elt':
        if len(node.args) >= 2 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, int):
            idx = node.args[0].value
            if idx < 1 or idx >= len(node.args):
                return Int(0), Bool(True)
            arg = node.args[idx]
            if isinstance(arg, Literal) and isinstance(arg.value, str):
                return Int(visitor.env.string_hash(arg.value)), Bool(False)
    if node.operator == 'find_in_set':
        if len(node.args) == 2 and all(isinstance(arg, Literal) and isinstance(arg.value, str) for arg in node.args):
            parts = node.args[1].value.split(',')
            try:
                return Int(parts.index(node.args[0].value) + 1), Bool(False)
            except ValueError:
                return Int(0), Bool(False)
    if node.operator == 'bin':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, int):
            return Int(visitor.env.string_hash(format(node.args[0].value, 'b'))), Bool(False)
    if node.operator == 'oct':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, int):
            return Int(visitor.env.string_hash(format(node.args[0].value, 'o'))), Bool(False)
    if node.operator == 'quote':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            value = node.args[0].value.replace("\\", "\\\\").replace("'", "\\'")
            return Int(visitor.env.string_hash(f"'{value}'")), Bool(False)
    if node.operator == 'strcmp':
        if len(node.args) == 2 and all(isinstance(arg, Literal) and isinstance(arg.value, str) for arg in node.args):
            lhs, rhs = node.args[0].value, node.args[1].value
            return Int(0 if lhs == rhs else (-1 if lhs < rhs else 1)), Bool(False)
    if node.operator == 'bit_length':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            return Int(len(node.args[0].value.encode()) * 8), Bool(False)
    if node.operator == 'octet_length':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            return Int(len(node.args[0].value.encode())), Bool(False)
    if node.operator == 'char':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, int):
            return Int(visitor.env.string_hash(chr(node.args[0].value))), Bool(False)
    if node.operator == 'md5':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            value = hashlib.md5(node.args[0].value.encode()).hexdigest()
            return Int(visitor.env.string_hash(value)), Bool(False)
    if node.operator == 'sha1':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            value = hashlib.sha1(node.args[0].value.encode()).hexdigest()
            return Int(visitor.env.string_hash(value)), Bool(False)
    if node.operator == 'sha2':
        if (
                len(node.args) == 2 and
                isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str) and
                isinstance(node.args[1], Literal) and isinstance(node.args[1].value, int)
        ):
            algorithms = {
                224: hashlib.sha224,
                256: hashlib.sha256,
                384: hashlib.sha384,
                512: hashlib.sha512,
                0: hashlib.sha256,
            }
            if node.args[1].value not in algorithms:
                return Int(0), Bool(True)
            value = algorithms[node.args[1].value](node.args[0].value.encode()).hexdigest()
            return Int(visitor.env.string_hash(value)), Bool(False)
    if node.operator == 'crc32':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            return Int(zlib.crc32(node.args[0].value.encode()) & 0xffffffff), Bool(False)
    if node.operator == 'json_quote':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            return Int(visitor.env.string_hash(json.dumps(node.args[0].value))), Bool(False)
    if node.operator == 'soundex':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            return Int(visitor.env.string_hash(_mysql_soundex(node.args[0].value))), Bool(False)
    if node.operator == 'substring_index':
        if (
                len(node.args) == 3 and
                isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str) and
                isinstance(node.args[1], Literal) and isinstance(node.args[1].value, str) and
                isinstance(node.args[2], Literal) and isinstance(node.args[2].value, int)
        ):
            value, delimiter, count = [arg.value for arg in node.args]
            if delimiter == '' or count == 0:
                result = ''
            elif count > 0:
                parts = value.split(delimiter)
                result = delimiter.join(parts[:count])
            else:
                parts = value.split(delimiter)
                result = delimiter.join(parts[count:])
            return Int(visitor.env.string_hash(result)), Bool(False)
    if node.operator == 'format':
        if (
                len(node.args) >= 2 and
                isinstance(node.args[0], Literal) and isinstance(node.args[0].value, int | float) and
                isinstance(node.args[1], Literal) and isinstance(node.args[1].value, int)
        ):
            decimals = max(node.args[1].value, 0)
            quant = Decimal('1').scaleb(-decimals)
            rounded = Decimal(str(node.args[0].value)).quantize(quant, rounding=ROUND_HALF_UP)
            result = f"{rounded:,.{decimals}f}"
            return Int(visitor.env.string_hash(result)), Bool(False)
    if node.operator == 'to_base64':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            value = base64.b64encode(node.args[0].value.encode()).decode()
            return Int(visitor.env.string_hash(value)), Bool(False)
    if node.operator == 'from_base64':
        if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str):
            try:
                value = base64.b64decode(node.args[0].value, validate=True).decode()
            except (ValueError, UnicodeDecodeError):
                return Int(0), Bool(True)
            return Int(visitor.env.string_hash(value)), Bool(False)
    if node.operator == 'insert':
        if (
                len(node.args) == 4 and
                isinstance(node.args[0], Literal) and isinstance(node.args[0].value, str) and
                isinstance(node.args[1], Literal) and isinstance(node.args[1].value, int) and
                isinstance(node.args[2], Literal) and isinstance(node.args[2].value, int) and
                isinstance(node.args[3], Literal) and isinstance(node.args[3].value, str)
        ):
            value, pos, length, replacement = [arg.value for arg in node.args]
            if pos <= 0 or pos > len(value):
                return Int(visitor.env.string_hash(value)), Bool(False)
            start = pos - 1
            result = value[:start] + replacement + value[start + length:]
            return Int(visitor.env.string_hash(result)), Bool(False)
    if node.operator == 'make_set':
        if len(node.args) >= 2 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, int):
            bits = node.args[0].value
            selected = []
            for idx, arg in enumerate(node.args[1:]):
                if not isinstance(arg, Literal) or not isinstance(arg.value, str):
                    return None
                if bits & (1 << idx):
                    selected.append(arg.value)
            return Int(visitor.env.string_hash(','.join(selected))), Bool(False)
    if node.operator == 'export_set':
        if (
                3 <= len(node.args) <= 5 and
                isinstance(node.args[0], Literal) and isinstance(node.args[0].value, int) and
                isinstance(node.args[1], Literal) and isinstance(node.args[1].value, str) and
                isinstance(node.args[2], Literal) and isinstance(node.args[2].value, str)
        ):
            bits, on, off = node.args[0].value, node.args[1].value, node.args[2].value
            separator = ','
            count = 64
            if len(node.args) >= 4:
                if not isinstance(node.args[3], Literal) or not isinstance(node.args[3].value, str):
                    return None
                separator = node.args[3].value
            if len(node.args) == 5:
                if not isinstance(node.args[4], Literal) or not isinstance(node.args[4].value, int):
                    return None
                count = node.args[4].value
            result = separator.join(on if bits & (1 << idx) else off for idx in range(count))
            return Int(visitor.env.string_hash(result)), Bool(False)
    if node.operator == 'conv':
        if (
                len(node.args) == 3 and
                all(isinstance(arg, Literal) for arg in node.args) and
                isinstance(node.args[1].value, int) and isinstance(node.args[2].value, int)
        ):
            value, from_base, to_base = node.args[0].value, node.args[1].value, node.args[2].value
            if not 2 <= from_base <= 36 or not 2 <= to_base <= 36:
                return Int(0), Bool(True)
            try:
                number = int(str(value), from_base)
            except ValueError:
                return Int(0), Bool(True)
            alphabet = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
            if number == 0:
                converted = '0'
            else:
                digits = []
                while number:
                    number, digit = divmod(number, to_base)
                    digits.append(alphabet[digit])
                converted = ''.join(reversed(digits))
            return Int(visitor.env.string_hash(converted)), Bool(False)
    return None


def _literal_numeric_function(node):
    if node.operator in ['pow', 'power']:
        if len(node.args) == 2 and all(isinstance(arg, Literal) and isinstance(arg.value, int | float) for arg in node.args):
            result = node.args[0].value ** node.args[1].value
            if isinstance(result, float) and not result.is_integer():
                return None
            return Int(int(result)), Bool(False)
    if node.operator in ['period_add', 'period_diff']:
        if len(node.args) == 2 and all(isinstance(arg, Literal) and isinstance(arg.value, int) for arg in node.args):
            def period_to_months(period):
                year, month = divmod(period, 100)
                return year * 12 + month - 1

            def months_to_period(months):
                year, month = divmod(months, 12)
                return year * 100 + month + 1

            lhs, rhs = node.args[0].value, node.args[1].value
            if node.operator == 'period_add':
                return Int(months_to_period(period_to_months(lhs) + rhs)), Bool(False)
            return Int(period_to_months(lhs) - period_to_months(rhs)), Bool(False)
    if len(node.args) != 1 or not isinstance(node.args[0], Literal):
        return None
    value = node.args[0].value
    if value is None:
        return Int(0), Bool(True)
    if not isinstance(value, int | float):
        return None
    if node.operator in ['degrees', 'radians'] and value == 0:
        return Int(0), Bool(False)
    if node.operator == 'exp' and value == 0:
        return Int(1), Bool(False)
    if node.operator in ['log', 'ln'] and value == 1:
        return Int(0), Bool(False)
    if node.operator == 'log2' and value > 0:
        result = math.log2(value)
        if result.is_integer():
            return Int(int(result)), Bool(False)
    if node.operator == 'log10' and value > 0:
        result = math.log10(value)
        if result.is_integer():
            return Int(int(result)), Bool(False)
    if node.operator in ['sin', 'tan', 'asin', 'atan'] and value == 0:
        return Int(0), Bool(False)
    if node.operator == 'cos' and value == 0:
        return Int(1), Bool(False)
    if node.operator == 'acos' and value == 1:
        return Int(0), Bool(False)
    if node.operator == 'sqrt' and value >= 0:
        root = int(value ** 0.5)
        if root * root == value:
            return Int(root), Bool(False)
    return None


def _literal_json_function(node, visitor):
    if len(node.args) != 1 or not isinstance(node.args[0], Literal):
        return None
    value = node.args[0].value
    if value is None:
        return Int(0), Bool(True)
    if not isinstance(value, str):
        return None
    try:
        parsed = json.loads(value)
        valid = True
    except json.JSONDecodeError:
        parsed = None
        valid = False
    if node.operator == 'json_valid':
        return Int(int(valid)), Bool(False)
    if not valid:
        return Int(0), Bool(True)
    if node.operator == 'json_length':
        if isinstance(parsed, dict | list):
            return Int(len(parsed)), Bool(False)
        return Int(1), Bool(False)
    if node.operator == 'json_type':
        if isinstance(parsed, dict):
            result = 'OBJECT'
        elif isinstance(parsed, list):
            result = 'ARRAY'
        elif isinstance(parsed, str):
            result = 'STRING'
        elif isinstance(parsed, bool):
            result = 'BOOLEAN'
        elif parsed is None:
            result = 'NULL'
        elif isinstance(parsed, int):
            result = 'INTEGER'
        else:
            result = 'DOUBLE'
        return Int(visitor.env.string_hash(result)), Bool(False)
    if node.operator == 'json_unquote':
        if isinstance(parsed, str):
            return Int(visitor.env.string_hash(parsed)), Bool(False)
        return Int(visitor.env.string_hash(str(parsed))), Bool(False)
    return None


def Max(args):
    def Max2(x, y):
        x_val, x_null, x_deleted = x
        y_val, y_null, y_deleted = y

        # val = If(
        #     Or([
        #         And([x_val <= y_val, Not(Or([x_null, y_null]))]),
        #         And([x_null, Not(y_null)])
        #     ]),
        #     y_val,
        #     x_val
        # )
        # null = And([x_null, y_null])
        # return val, null

        val = If(
            And([Not(x_deleted), y_deleted]),
            x_val,
            If(
                And([x_deleted, Not(y_deleted)]),
                y_val,
                If(
                    And([Not(x_deleted), Not(y_deleted)]),
                    If(
                        Or([
                            And([x_val <= y_val, Not(Or([x_null, y_null]))]),
                            And([x_null, Not(y_null)]),
                        ]),
                        y_val,
                        x_val
                    ),
                    Int(0)
                )
            )
        )
        null = And([Implies(Not(x_deleted), x_null), Implies(Not(y_deleted), y_null)])
        deleted = And([x_deleted, y_deleted])

        return val, null, deleted

    val, null, deleted = functools.reduce(Max2, args)
    return val, Or([null, deleted])


def Min(args):
    def Min2(x, y):
        x_val, x_null, x_deleted = x
        y_val, y_null, y_deleted = y

        val = If(
            And([Not(x_deleted), y_deleted]),
            x_val,
            If(
                And([x_deleted, Not(y_deleted)]),
                y_val,
                If(
                    And([Not(x_deleted), Not(y_deleted)]),
                    If(
                        Or([
                            And([x_val >= y_val, Not(Or([x_null, y_null]))]),
                            And([x_null, Not(y_null)]),
                        ]),
                        y_val,
                        x_val
                    ),
                    Int(0)
                )
            )
        )
        null = And([Implies(Not(x_deleted), x_null), Implies(Not(y_deleted), y_null)])
        deleted = And([x_deleted, y_deleted])

        return val, null, deleted

    val, null, deleted = functools.reduce(Min2, args)
    return val, Or([null, deleted])


def Count(args):
    val = Sum([If(And([Not(deleted), Not(null)]), Int(1), Int(0)) for _, null, deleted in args])
    return val, Bool(False)


def Count_Distinct(args):
    val = Sum([
        If(
            And([
                Not(deleted),
                Not(null),
                And([
                    Implies(
                        And([Not(prev_deleted), Not(prev_null)]),
                        val != prev_val
                    )
                    for prev_val, prev_null, prev_deleted in args[:idx]
                ])
            ]),
            Int(1),
            Int(0))
        for idx, (val, null, deleted) in enumerate(args)
    ])
    return val, Bool(False)


def AggSum(args):
    val = Sum([If(And([Not(deleted), Not(null)]), val, Int(0)) for val, null, deleted in args])
    return val, And([Or([null, deleted]) for _, null, deleted in args])


def Sum_Distinct(args):
    val = Sum([
        If(
            And([
                Not(deleted),
                Not(null),
                And([
                    Implies(
                        And([Not(prev_deleted), Not(prev_null)]),
                        val != prev_val
                    )
                    for prev_val, prev_null, prev_deleted in args[:idx]
                ])
            ]),
            val,
            Int(0))
        for idx, (val, null, deleted) in enumerate(args)
    ])
    return val, And([Or([null, deleted]) for _, null, deleted in args])


def Avg(args):
    sum_val, _ = AggSum(args)
    count_val, _ = Count(args)
    return sum_val / count_val, And([Or([null, deleted]) for _, null, deleted in args])


def Avg_Distinct(args):
    sum_distinct_val, _ = Sum_Distinct(args)
    count_distinct_val, _ = Count_Distinct(args)
    return sum_distinct_val / count_distinct_val, And([Or([null, deleted]) for _, null, deleted in args])


def Abs(x):
    return If(x >= Int(0), x, -x)


class ExpressionEncoder:
    def __init__(self, schema, env, outer_tuple_id=None, projected_list=None):
        self.table = schema
        self.tuple_idx = None
        self.env = env
        self.outer_tuple_id = outer_tuple_id
        self.projected_list = projected_list

        self.subquery_table_map = {}

    def expression_for_tuple(self, exp, idx: int):
        self.tuple_idx = idx

        val, null = exp.accept(self)
        val = EnsureInt(val)
        return val, null

    def visit_Variable(self, var):
        return var.VAL, var.NULL

    def visit_CaseWhen(self, node):
        def CaseWhen(case_idx):
            if case_idx >= len(node.cases):
                if node.default is not None:
                    default_val, default_null = node.default.accept(self)
                    default_val = EnsureInt(default_val)
                    return default_val, default_null
                else:
                    return Int(0), Bool(True)
            else:
                cond_val, cond_null = node.cases[case_idx][0].accept(self)
                cond_val = EnsureBool(cond_val)
                result_val, result_null = node.cases[case_idx][1].accept(self)
                result_val = EnsureInt(result_val)

                next_val, next_null = CaseWhen(case_idx + 1)
                val = If(
                    And([Not(cond_null), cond_val]),
                    result_val,
                    next_val
                )
                null = If(
                    And([Not(cond_null), cond_val]),
                    result_null,
                    next_null
                )
                return val, null

        return CaseWhen(0)

    def visit_Expression(self, node):
        if node.operator == 'div':
            return _literal_mysql_div(node)
        if node.operator in ['gt', 'gte', 'lt', 'lte', 'eq', 'neq']:
            literal_cmp = _literal_string_compare(node)
            if literal_cmp is not None:
                return literal_cmp
        if node.operator in ['like', 'not_like']:
            if len(node.args) != 2 or not isinstance(node.args[1], Literal) or \
                    not isinstance(node.args[1].value, str) or \
                    any(token in node.args[1].value for token in ['%', '_']):
                raise NotImplementedError
            args = [arg.accept(self) for arg in node.args]
            vals = [val for val, _ in args]
            null = Or([null for _, null in args])
            val = vals[0] == vals[1]
            if node.operator == 'not_like':
                val = Not(val)
            return val, null
        is_true_false_marker = len(node.args) == 2 and (
                (
                        isinstance(node.args[1], Literal) and node.args[1].value in [IS_TRUE, IS_FALSE]
                ) or (
                        isinstance(node.args[1], Attribute) and node.args[1].name.upper() in [IS_TRUE, IS_FALSE]
                )
        )
        if node.operator in ['eq', 'neq'] and is_true_false_marker:
            lhs_val, lhs_null = node.args[0].accept(self)
            lhs_bool = EnsureBool(lhs_val)
            marker = node.args[1].value if isinstance(node.args[1], Literal) else node.args[1].name.upper()
            if marker == IS_TRUE and node.operator == 'eq':
                val = And([Not(lhs_null), lhs_bool])
            elif marker == IS_TRUE and node.operator == 'neq':
                val = Or([lhs_null, Not(lhs_bool)])
            elif marker == IS_FALSE and node.operator == 'eq':
                val = And([Not(lhs_null), Not(lhs_bool)])
            else:
                val = Or([lhs_null, lhs_bool])
            return val, Bool(False)
        if isinstance(node.operator_callable, Operator):
            args = [arg.accept(self) for arg in node.args]
            vals = [val for val, _ in args]
            null = Or([null for _, null in args])
            if node.operator in ['gt', 'gte', 'lt', 'lte', 'eq', 'neq']:
                for i in range(len(vals)):
                    vals[i] = EnsureInt(vals[i])
                val = node.operator_callable()(*vals)
                return val, null
            elif node.operator == 'not':
                val = Not(EnsureBool(vals[0]))
                return val, null
            elif node.operator in ['add', 'sub', 'mul', 'div', 'neg']:
                val = node.operator_callable()(*vals)
                # division by zero = NULL
                if node.operator == 'div':
                    null = Or([null, vals[-1] == Int(0)])
                return val, null
            elif node.operator in ['and', 'or']:
                for i in range(len(vals)):
                    vals[i] = EnsureBool(vals[i])
                val = node.operator_callable()([*vals])
                if node.operator == 'or':
                    null = And([null, And([Implies(Not(null), Not(val)) for val, (_, null) in zip(vals, args)])])
                if node.operator == 'and':
                    null = And([null, And([Implies(Not(null), val) for val, (_, null) in zip(vals, args)])])
                return val, null
            else:
                raise NotImplementedError
        elif node.operator in ['eq!', 'ne!']:
            lhs_val, lhs_null = node.args[0].accept(self)
            rhs_val, rhs_null = node.args[1].accept(self)
            lhs_val = EnsureInt(lhs_val)
            rhs_val = EnsureInt(rhs_val)
            val = Or([
                And([lhs_null, rhs_null]),
                And([Not(lhs_null), Not(rhs_null), lhs_val == rhs_val]),
            ])
            if node.operator == 'ne!':
                val = Not(val)
            return val, Bool(False)
        elif node.operator == 'is_null' or node.operator == 'isnull':
            if isinstance(node.args[0], Attribute) and node.args[0].name.upper() in [IS_TRUE, IS_FALSE]:
                return Bool(False), Bool(False)
            if isinstance(node.args[0], Query):
                from polygon.visitors.query_encoder import QueryEncoder

                if str(node.args[0]) in self.subquery_table_map:
                    in_table = self.subquery_table_map[str(node.args[0])]
                else:
                    visitor = QueryEncoder(self.env)
                    in_table = node.args[0].accept(visitor)
                    self.subquery_table_map[str(node.args[0])] = in_table
                return And([Deleted(in_table.table_id, tuple_id) for tuple_id in range(in_table.bound)]), Bool(False)
            else:
                _, null = node.args[0].accept(self)
                return null, Bool(False)
        elif node.operator == 'is_not_null':
            if isinstance(node.args[0], Attribute) and node.args[0].name.upper() in [IS_TRUE, IS_FALSE]:
                return Bool(True), Bool(False)
            if isinstance(node.args[0], Query):
                from polygon.visitors.query_encoder import QueryEncoder

                if str(node.args[0]) in self.subquery_table_map:
                    in_table = self.subquery_table_map[str(node.args[0])]
                else:
                    visitor = QueryEncoder(self.env)
                    in_table = node.args[0].accept(visitor)
                    self.subquery_table_map[str(node.args[0])] = in_table
                return Or([Not(Deleted(in_table.table_id, tuple_id)) for tuple_id in range(in_table.bound)]), Bool(False)
            else:
                _, null = node.args[0].accept(self)
                return Not(null), Bool(False)
        elif node.operator == 'in':
            # rhs is a value set
            if isinstance(node.args[1], Attribute | Expression):
                node.args[1] = [node.args[1]]
            if isinstance(node.args[1], list):
                lhs_val, lhs_null = node.args[0].accept(self)
                exp_pairs = []
                for arg in node.args[1]:
                    exp_pairs.append(arg.accept(self))

                lhs_in_rhs = []
                for exp in exp_pairs:
                    lhs_in_rhs.append(And([
                        Not(lhs_null), Not(exp[1]),
                        lhs_val == exp[0]
                    ]))
                val = Or(lhs_in_rhs)

                null = Or([
                    lhs_null,
                    And([
                        Not(lhs_null),
                        Not(val),
                        Or([rhs_null for _, rhs_null in exp_pairs])
                    ])
                ])
                return val, null

            # rhs is a subquery
            from polygon.visitors.query_encoder import QueryEncoder

            if str(node.args[1]) in self.subquery_table_map:
                in_table = self.subquery_table_map[str(node.args[1])]
            else:
                visitor = QueryEncoder(self.env)
                in_table = node.args[1].accept(visitor)
                self.subquery_table_map[str(node.args[1])] = in_table

            # lhs is a list of [(exp1_val, exp1_null), (exp2_val, exp2_null), ...]
            lhs = []
            if isinstance(node.args[0], Attribute | Expression):
                assert len(in_table.columns) == 1
                lhs.append(node.args[0].accept(self))
            else:
                assert len(in_table.columns) == len(node.args[0])
                for arg in node.args[0]:
                    lhs.append(arg.accept(self))

            rhs = []
            for tuple_id in range(in_table.bound):
                rhs.append([
                    (self.env.cell(in_table.table_id, tuple_id, column_idx),
                     self.env.null(in_table.table_id, tuple_id, column_idx))
                    for column_idx in range(len(lhs))
                ])

            tuple_in_rhs = []
            for tuple_id, rhs_row in enumerate(rhs):
                row_in = [Not(Deleted(in_table.table_id, tuple_id))]
                for (lhs_val, lhs_null), (rhs_val, rhs_null) in zip(lhs, rhs_row):
                    row_in.append(And([
                        And([Not(lhs_null), Not(rhs_null)]),
                        lhs_val == rhs_val
                    ]))
                tuple_in_rhs.append(And(row_in))

            val = Or(tuple_in_rhs)

            return val, Bool(False)
        elif node.operator == 'nin':
            # rhs is a value set
            if isinstance(node.args[1], Attribute | Expression):
                node.args[1] = [node.args[1]]
            if isinstance(node.args[1], list):
                lhs_val, lhs_null = node.args[0].accept(self)
                exp_pairs = []
                for arg in node.args[1]:
                    exp_pairs.append(arg.accept(self))

                lhs_in_rhs = []
                for exp in exp_pairs:
                    lhs_in_rhs.append(And([
                        Not(lhs_null), Not(exp[1]),
                        lhs_val == exp[0]
                    ]))
                val = Not(Or(lhs_in_rhs))

                null = Or([
                    lhs_null,
                    And([
                        Not(lhs_null),
                        val,
                        Or([rhs_null for _, rhs_null in exp_pairs])
                    ])
                ])
                return val, null

            # rhs is a subquery
            from polygon.visitors.query_encoder import QueryEncoder

            if str(node.args[1]) in self.subquery_table_map:
                in_table = self.subquery_table_map[str(node.args[1])]
            else:
                visitor = QueryEncoder(self.env)
                in_table = node.args[1].accept(visitor)
                self.subquery_table_map[str(node.args[1])] = in_table

            lhs = []
            if isinstance(node.args[0], Attribute | Expression):
                assert len(in_table.columns) == 1
                lhs.append(node.args[0].accept(self))
            else:
                assert len(in_table.columns) == len(node.args[0])
                for arg in node.args[0]:
                    lhs.append(arg.accept(self))

            rhs = []
            for tuple_id in range(in_table.bound):
                rhs.append([
                    (self.env.cell(in_table.table_id, tuple_id, column_idx),
                     self.env.null(in_table.table_id, tuple_id, column_idx))
                    for column_idx in range(len(lhs))
                ])

            tuple_not_in_rhs = []
            for tuple_idx, rhs_row in enumerate(rhs):
                row_not_in = []
                for (lhs_val, lhs_null), (rhs_val, rhs_null) in zip(lhs, rhs_row):
                    row_not_in.append(
                        And([
                            Not(Or([lhs_null, rhs_null])),
                            lhs_val != rhs_val
                        ])
                    )
                tuple_not_in_rhs.append(
                    Implies(
                        Not(Deleted(in_table.table_id, tuple_idx)),
                        Or(row_not_in)
                    )
                )

            val = Or([
                And([Deleted(in_table.table_id, tuple_idx) for tuple_idx in range(in_table.bound)]),
                And(tuple_not_in_rhs)
            ])

            return val, Bool(False)
        elif node.operator == 'between':
            value_val, value_null = node.args[0].accept(self)
            lower_bound_val, lower_bound_null = node.args[1].accept(self)
            upper_bound_val, upper_bound_null = node.args[2].accept(self)

            val = And([value_val >= lower_bound_val, value_val <= upper_bound_val])
            null = Or([
                value_null,
                And([
                    Not(value_null), lower_bound_null, Not(upper_bound_null),
                    Not(value_val > upper_bound_val)
                ]),
                And([
                    Not(value_null), Not(lower_bound_null), upper_bound_null,
                    Not(value_val < lower_bound_val)
                ]),
                And([lower_bound_null, upper_bound_null])
            ])
            return val, null
        elif node.operator == 'not_between':
            value_val, value_null = node.args[0].accept(self)
            lower_bound_val, lower_bound_null = node.args[1].accept(self)
            upper_bound_val, upper_bound_null = node.args[2].accept(self)

            val = Or([value_val < lower_bound_val, value_val > upper_bound_val])
            null = Or([
                value_null,
                And([
                    Not(value_null), lower_bound_null, Not(upper_bound_null),
                    Not(value_val > upper_bound_val)
                ]),
                And([
                    Not(value_null), Not(lower_bound_null), upper_bound_null,
                    Not(value_val < lower_bound_val)
                ]),
                And([lower_bound_null, upper_bound_null])
            ])
            return val, null
        elif node.operator in ['like', 'not_like']:
            cell = node.args[0].accept(self)
            return self.env.underapproximator.encode(node.operator, cell, node.args[1].value)
        else:
            # function
            literal_string_result = _literal_string_function(node, self)
            if literal_string_result is not None:
                return literal_string_result
            literal_json_result = _literal_json_function(node, self)
            if literal_json_result is not None:
                return literal_json_result
            literal_numeric_result = _literal_numeric_function(node)
            if literal_numeric_result is not None:
                return literal_numeric_result

            if node.operator == 'abs':
                val, null = node.args[0].accept(self)
                return Abs(val), null

            if node.operator == 'if':
                condition_val, condition_null = node.args[0].accept(self)
                condition_val = EnsureBool(condition_val)
                then_val, then_null = node.args[1].accept(self)
                else_val, else_null = node.args[2].accept(self)
                val = If(
                    And([Not(condition_null), condition_val]),
                    then_val,
                    else_val
                )
                null = If(
                    And([Not(condition_null), condition_val]),
                    then_null,
                    else_null
                )
                return val, null

            if node.operator == 'ifnull':
                if_val, if_null = node.args[0].accept(self)
                default_val, default_null = node.args[1].accept(self)

                return If(Not(if_null), if_val, default_val), And([if_null, default_null])

            if node.operator == 'nullif':
                lhs_val, lhs_null = node.args[0].accept(self)
                rhs_val, rhs_null = node.args[1].accept(self)
                eq = And([Not(lhs_null), Not(rhs_null), lhs_val == rhs_val])
                return lhs_val, Or([lhs_null, eq])

            if node.operator == 'round':
                return node.args[0].accept(self)

            # aggregate functions
            if node.operator in ['min', 'max', 'count', 'sum', 'avg']:
                agg_exp_encoder = ExpressionEncoder(self.table, self.env)
                distinct = node.args[0]
                agg_arg = node.args[1]
                if isinstance(agg_arg, Expression) and agg_arg.operator == 'distinct':
                    distinct = True
                    agg_arg = agg_arg.args[0]

                # COUNT(*)
                if node.operator == 'count' and not distinct and isinstance(agg_arg, Attribute) and agg_arg.name == '*':
                    indicators = []
                    for tuple_id in range(self.table.bound):
                        deleted = Deleted(self.table.table_id, tuple_id)
                        if node.filter_clause is not None:
                            filter_val, filter_null = agg_exp_encoder.expression_for_tuple(node.filter_clause, tuple_id)
                            filter_val = EnsureBool(filter_val)
                            deleted = Or([deleted, filter_null, And([Not(filter_null), Not(filter_val)])])
                        indicators.append(Not(deleted))
                    return Sum(indicators), Bool(False)

                to_be_aggregated = []
                for tuple_id in range(self.table.bound):
                    # ret is a (val, null, deleted) pair
                    # ret = (
                    #     *agg_exp_encoder.expression_for_tuple(node.args[1], tuple_id),
                    #     Deleted(self.table.table_id, tuple_id)
                    # )
                    # to_be_aggregated.append(ret)
                    val, null = agg_exp_encoder.expression_for_tuple(agg_arg, tuple_id)
                    deleted = Deleted(self.table.table_id, tuple_id)

                    if node.filter_clause is not None:
                        filter_val, filter_null = agg_exp_encoder.expression_for_tuple(node.filter_clause, tuple_id)
                        filter_val = EnsureBool(filter_val)
                        deleted = Or([deleted, filter_null, And([Not(filter_null), Not(filter_val)])])

                    ret = (val, null, deleted)
                    to_be_aggregated.append(ret)

                match node.operator:
                    case 'max':
                        return Max(to_be_aggregated)
                    case 'min':
                        return Min(to_be_aggregated)
                    case 'count':
                        if distinct:
                            return Count_Distinct(to_be_aggregated)
                        return Count(to_be_aggregated)
                    case 'sum':
                        if distinct:
                            return Sum_Distinct(to_be_aggregated)
                        return AggSum(to_be_aggregated)
                    case 'avg':
                        if distinct:
                            return Avg_Distinct(to_be_aggregated)
                        return Avg(to_be_aggregated)
                    case _:
                        raise NotImplementedError

            if node.operator == 'coalesce':
                def Next(idx):
                    val, null = node.args[idx].accept(self)
                    if idx >= len(node.args) - 1:
                        return val, null
                    next_val, next_null = Next(idx + 1)
                    return If(Not(null), val, next_val), And([null, next_null])

                return Next(0)

            if node.operator == 'timestamp':
                assert len(node.args) == 2
                date_val, date_null = node.args[0].accept(self)
                time_val, time_null = node.args[1].accept(self)
                return time_val * Int(100000) + date_val, Or([date_null, time_null])

            if node.operator == 'date_add':
                date_val, date_null = node.args[0].accept(self)
                days_to_add, _ = node.args[1].accept(self)
                return date_val + days_to_add, date_null

            if node.operator == 'adddate':
                if isinstance(node.args[1], Literal):
                    date_val, date_null = node.args[0].accept(self)
                    return date_val + Int(node.args[1].value), date_null
                else:
                    date_val, date_null = node.args[0].accept(self)
                    days_to_add, _ = node.args[1].accept(self)
                    return date_val + days_to_add, date_null

            if node.operator == 'subdate':
                if isinstance(node.args[1], Literal):
                    date_val, date_null = node.args[0].accept(self)
                    return date_val - Int(node.args[1].value), date_null
                else:
                    date_val, date_null = node.args[0].accept(self)
                    days_to_sub, _ = node.args[1].accept(self)
                    return date_val - days_to_sub, date_null

            if node.operator == 'date_sub':
                date_val, date_null = node.args[0].accept(self)
                days_to_sub, _ = node.args[1].accept(self)
                return date_val - days_to_sub, date_null

            if node.operator == 'datediff':
                date1_val, date1_null = node.args[0].accept(self)
                date2_val, date2_null = node.args[1].accept(self)
                return date1_val - date2_val, Or([date1_null, date2_null])

            if node.operator == 'timestampdiff':
                if node.args[0].name.upper() == 'DAY':
                    date1_val, date1_null = node.args[1].accept(self)
                    date2_val, date2_null = node.args[2].accept(self)
                    return date2_val - date1_val, Or([date1_null, date2_null])
                else:
                    raise NotImplementedError

            if node.operator == 'str_to_date':
                return node.args[0].accept(self)

            if node.operator == 'interval':
                if node.args[1].name == 'day':
                    return Int(node.args[0].value), Bool(False)
                else:
                    raise NotImplementedError

            if node.operator == 'power':
                base_val, base_null = node.args[0].accept(self)
                _, exponent_null = node.args[1].accept(self)
                if not (
                        isinstance(node.args[1], Literal) and
                        isinstance(node.args[1].value, int) and
                        node.args[1].value >= 0
                ):
                    raise NotImplementedError
                if node.args[1].value == 0:
                    return Int(1), Or([base_null, exponent_null])
                val = base_val
                for _ in range(node.args[1].value - 1):
                    val = val * base_val
                return val, Or([base_null, exponent_null])

            if node.operator == 'cast':
                return node.args[0].accept(self)
                # if isinstance(node.args[0].value, datetime.date) and node.args[1].value == 'date':
                #     return node.args[0].accept(self)
                # else:
                #     raise NotImplementedError(repr(node))
            if node.operator == 'convert':
                if len(node.args) == 2 and isinstance(node.args[1], Attribute) and \
                        node.args[1].name.lower() in ['signed', 'unsigned', 'integer', 'int']:
                    return node.args[0].accept(self)
                raise NotImplementedError(repr(node))

            if node.operator == 'any_value':
                return node.args[0].accept(self)

            if node.operator in ['floor', 'ceil', 'ceiling']:
                return node.args[0].accept(self)

            if node.operator == 'sign':
                val, null = node.args[0].accept(self)
                return If(val > Int(0), Int(1), If(val < Int(0), Int(-1), Int(0))), null

            if node.operator == 'mod':
                lhs_val, lhs_null = node.args[0].accept(self)
                rhs_val, rhs_null = node.args[1].accept(self)
                abs_rhs = If(rhs_val < Int(0), -rhs_val, rhs_val)
                mysql_mod = If(lhs_val < Int(0), -Mod(-lhs_val, abs_rhs), Mod(lhs_val, abs_rhs))
                return mysql_mod, Or([lhs_null, rhs_null, rhs_val == Int(0)])

            # skipping operations in the outermost projection
            # for TPC benchmarks
            if node.operator == 'extract':
                if len(node.args) == 2 and isinstance(node.args[1], Literal) and isinstance(node.args[1].value, datetime.date):
                    unit = None
                    if isinstance(node.args[0], Literal):
                        unit = str(node.args[0].value).lower()
                    elif isinstance(node.args[0], Attribute):
                        unit = node.args[0].name.lower()
                    value = node.args[1].value
                    if unit == 'year':
                        return Int(value.year), Bool(False)
                    if unit == 'month':
                        return Int(value.month), Bool(False)
                    if unit in {'day', 'dayofmonth'}:
                        return Int(value.day), Bool(False)
                return node.args[1].accept(self)
            if node.operator == 'json_extract':
                if len(node.args) == 2 and all(isinstance(arg, Literal) for arg in node.args):
                    document, path = node.args[0].value, node.args[1].value
                    if isinstance(document, str) and isinstance(path, str) and path.startswith('$.'):
                        try:
                            extracted = json.loads(document)[path[2:]]
                        except (KeyError, TypeError, json.JSONDecodeError):
                            return Int(0), Bool(True)
                        if extracted is None:
                            return Int(0), Bool(True)
                        if isinstance(extracted, bool):
                            return Int(int(extracted)), Bool(False)
                        if isinstance(extracted, int):
                            return Int(extracted), Bool(False)
                raise NotImplementedError(repr(node))
            if node.operator == 'concat':
                if any(isinstance(arg, Literal) and arg.value is None for arg in node.args):
                    return Int(0), Bool(True)
                raise NotImplementedError(repr(node))
            if node.operator in ['greatest', 'least']:
                if any(isinstance(arg, Literal) and arg.value is None for arg in node.args):
                    return Int(0), Bool(True)
                return _encode_greatest_least(node, self)
            if node.operator in ['left', 'right', 'repeat', 'lpad', 'rpad', 'reverse']:
                if any(isinstance(arg, Literal) and arg.value is None for arg in node.args):
                    return Int(0), Bool(True)
                raise NotImplementedError(repr(node))
            if node.operator in [
                'sin', 'cos', 'tan', 'asin', 'acos', 'atan', 'atan2', 'cot',
                'log', 'ln', 'sqrt', 'exp', 'degrees', 'radians'
            ]:
                if any(isinstance(arg, Literal) and arg.value is None for arg in node.args):
                    return Int(0), Bool(True)
                raise NotImplementedError(repr(node))
            if node.operator in [
                'year', 'month', 'day', 'dayofmonth', 'hour', 'minute', 'second',
                'quarter', 'dayofyear', 'weekday', 'dayofweek', 'dayname', 'monthname'
            ]:
                if any(isinstance(arg, Literal) and arg.value is None for arg in node.args):
                    return Int(0), Bool(True)
                if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, datetime.date):
                    value = node.args[0].value
                    if node.operator == 'year':
                        return Int(value.year), Bool(False)
                    if node.operator == 'month':
                        return Int(value.month), Bool(False)
                    if node.operator in ['day', 'dayofmonth']:
                        return Int(value.day), Bool(False)
                    if node.operator == 'quarter':
                        return Int((value.month - 1) // 3 + 1), Bool(False)
                    if node.operator == 'dayofyear':
                        return Int(value.timetuple().tm_yday), Bool(False)
                    if node.operator == 'weekday':
                        return Int(value.weekday()), Bool(False)
                    if node.operator == 'dayofweek':
                        return Int((value.weekday() + 1) % 7 + 1), Bool(False)
                    if node.operator == 'dayname':
                        return Int(self.env.string_hash(value.strftime('%A'))), Bool(False)
                    if node.operator == 'monthname':
                        return Int(self.env.string_hash(value.strftime('%B'))), Bool(False)
                raise NotImplementedError(repr(node))
            if node.operator == 'last_day':
                if any(isinstance(arg, Literal) and arg.value is None for arg in node.args):
                    return Int(0), Bool(True)
                if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, datetime.date):
                    value = node.args[0].value
                    if value.month == 12:
                        next_month = datetime.date(value.year + 1, 1, 1)
                    else:
                        next_month = datetime.date(value.year, value.month + 1, 1)
                    last_day = next_month - datetime.timedelta(days=1)
                    first = datetime.date(1000, 1, 1)
                    return Int((last_day - first).days), Bool(False)
                raise NotImplementedError(repr(node))
            if node.operator == 'makedate':
                if (
                        len(node.args) == 2 and
                        isinstance(node.args[0], Literal) and isinstance(node.args[0].value, int) and
                        isinstance(node.args[1], Literal) and isinstance(node.args[1].value, int)
                ):
                    value = datetime.date(node.args[0].value, 1, 1) + datetime.timedelta(days=node.args[1].value - 1)
                    first = datetime.date(1000, 1, 1)
                    return Int((value - first).days), Bool(False)
                raise NotImplementedError(repr(node))
            if node.operator == 'time_to_sec':
                if len(node.args) == 1 and isinstance(node.args[0], Literal) and isinstance(node.args[0].value, time.struct_time):
                    value = node.args[0].value
                    return Int(value.tm_hour * 3600 + value.tm_min * 60 + value.tm_sec), Bool(False)
                raise NotImplementedError(repr(node))
            if node.operator in [
                'json_quote', 'json_unquote', 'json_type', 'json_valid', 'json_length',
                'ascii', 'ord', 'md5', 'sha1', 'sha2', 'hex', 'unhex', 'space'
            ]:
                if any(isinstance(arg, Literal) and arg.value is None for arg in node.args):
                    return Int(0), Bool(True)
                raise NotImplementedError(repr(node))
            literal_string_result = _literal_string_function(node, self)
            if literal_string_result is not None:
                return literal_string_result
            if node.operator in ['trim', 'ltrim', 'rtrim']:
                return node.args[0].accept(self)
            # print(self.table)
            raise NotImplementedError(repr(node))

    def visit_Attribute(self, node):
        try:
            return self.env.db[self.table.table_id, self.tuple_idx, self.table[node.name].column_id].accept(self)
        except SyntaxError:
            # expression used an alias in the select clause
            if self.projected_list is not None:
                for target in self.projected_list:
                    if target.alias == node.name:
                        return target.accept(self)

            # correlated subquery - try to locate the attribute from the main query table
            table = self.env.db.find_table_by_name(node.name.split('.')[0], self.env)
            if self.outer_tuple_id is None:
                raise AssertionError('outer tuple id is none')
            return self.env.db[table.table_id, self.outer_tuple_id, table[node.name].column_id].accept(self)

    def visit_Query(self, node):
        from polygon.visitors.query_encoder import QueryEncoder

        visitor = QueryEncoder(self.env, outer_tuple_id=self.tuple_idx)
        sub_table = node.accept(visitor)
        return self.env.cell(sub_table.table_id, 0, 0), self.env.null(sub_table.table_id, 0, 0)

    def visit_Literal(self, node):
        if node.value is None:
            return Int(0), Bool(True)
        elif isinstance(node.value, bool):
            return Bool(node.value), Bool(False)
        elif isinstance(node.value, int | float):
            return Int(node.value), Bool(False)
        elif isinstance(node.value, str):
            return Int(self.env.string_hash(node.value)), Bool(False)
        elif isinstance(node.value, datetime.date):
            first = datetime.date(1000, 1, 1)
            diff = node.value - first
            return Int(diff.days), Bool(False)
        elif isinstance(node.value, time.struct_time):
            zero = time.strptime('0:0:0', '%H:%M:%S')
            diff = int(time.mktime(node.value) - time.mktime(zero))
            return Int(diff), Bool(False)
        else:
            raise NotImplementedError
