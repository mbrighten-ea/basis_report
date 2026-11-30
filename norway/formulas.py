"""Small, closed Excel expression interpreter. No eval, UDFs or network calls."""
import calendar
from datetime import date, datetime
import operator
import re
from functools import lru_cache

from openpyxl.formula.tokenizer import Tokenizer
from openpyxl.utils.cell import range_boundaries, get_column_letter


class Unverified(ValueError):
    pass


class ExcelNA(Unverified):
    """A supported exact lookup has no match; distinct from unsupported logic."""


@lru_cache(maxsize=8192)
def tree(formula):
    tokens = [t for t in Tokenizer(formula).items if t.type != 'WHITE-SPACE']
    i = 0
    precedence = {'=': 1, '<>': 1, '<': 1, '>': 1, '<=': 1, '>=': 1,
                  '&': 2, '+': 3, '-': 3, '*': 4, '/': 4, '^': 5}

    def expression(minimum=0):
        nonlocal i
        if i >= len(tokens):
            raise Unverified('Incomplete formula')
        t = tokens[i]
        i += 1
        if t.type == 'OPERAND':
            if t.subtype == 'NUMBER':
                left = ('literal', float(t.value))
            elif t.subtype == 'TEXT':
                left = ('literal', t.value[1:-1].replace('""', '"'))
            elif t.subtype == 'LOGICAL':
                left = ('literal', t.value == 'TRUE')
            elif t.subtype == 'RANGE':
                left = ('reference', t.value)
            else:
                raise Unverified(f'Unsupported operand {t.value}')
        elif t.type == 'OPERATOR-PREFIX':
            left = ('unary', t.value, expression(6))
        elif t.type in ('PAREN', 'FUNC') and t.subtype == 'OPEN':
            args = [expression()]
            while i < len(tokens) and tokens[i].type == 'SEP':
                i += 1
                args.append(expression())
            if i >= len(tokens) or tokens[i].subtype != 'CLOSE':
                raise Unverified('Unclosed formula')
            i += 1
            left = args[0] if t.type == 'PAREN' else ('call', t.value[:-1].upper().replace('_XLFN.', ''), args)
        else:
            raise Unverified(f'Unsupported syntax {t.value}')
        while i < len(tokens):
            t = tokens[i]
            if t.type == 'OPERATOR-POSTFIX' and t.value == '%':
                i += 1
                left = ('binary', '/', left, ('literal', 100.0))
            elif t.type == 'OPERATOR-INFIX' and t.value in precedence and precedence[t.value] >= minimum:
                i += 1
                left = ('binary', t.value, left, expression(precedence[t.value] + 1))
            else:
                break
        return left

    result = expression()
    if i != len(tokens):
        raise Unverified('Unsupported formula tail')
    return result


def references(node):
    if node[0] == 'reference':
        return [node[1]]
    if node[0] == 'binary':
        return references(node[2]) + references(node[3])
    if node[0] == 'unary':
        return references(node[2])
    if node[0] == 'call':
        return [r for arg in node[2] for r in references(arg)]
    return []


@lru_cache(maxsize=16384)
def addresses(reference, default_sheet):
    # Pure and called thousands of times per review (each formula reference is
    # re-expanded on every evaluation). Tuples keep the shared cached grid
    # immutable; callers only iterate and index it.
    if '!' in reference:
        sheet, reference = reference.rsplit('!', 1)
        sheet = sheet.strip("'").replace("''", "'")
    else:
        sheet = default_sheet
    reference = reference.replace('$', '')
    if not re.fullmatch(r'[A-Z]+\d+(?::[A-Z]+\d+)?', reference):
        raise Unverified(f'Unsupported name/range {reference}')
    a, b, c, d = range_boundaries(reference)
    if (c - a + 1) * (d - b + 1) > 200000:
        raise Unverified('Range too large')
    return sheet, tuple(tuple(f'{get_column_letter(col)}{row}' for col in range(a, c + 1)) for row in range(b, d + 1))


def flatten(value):
    if isinstance(value, list):
        return [v for row in value for v in flatten(row)]
    return [value]


def evaluate(node, resolve, sheet):
    kind = node[0]
    if kind == 'literal':
        return node[1]
    if kind == 'reference':
        sn, rows = addresses(node[1], sheet)
        values = [[resolve(sn, address) for address in row] for row in rows]
        return values[0][0] if len(values) == len(values[0]) == 1 else values
    if kind == 'unary':
        return evaluate(node[2], resolve, sheet) * (-1 if node[1] == '-' else 1)
    if kind == 'binary':
        a, b = evaluate(node[2], resolve, sheet), evaluate(node[3], resolve, sheet)
        ops = {'+': operator.add, '-': operator.sub, '*': operator.mul, '/': operator.truediv,
               '^': operator.pow, '=': operator.eq, '<>': operator.ne, '<': operator.lt,
               '>': operator.gt, '<=': operator.le, '>=': operator.ge, '&': lambda a, b: str(a) + str(b)}
        return ops[node[1]](a, b)
    name, args = node[1:]
    run = lambda n: evaluate(n, resolve, sheet)
    if name == 'IF':
        return run(args[1] if run(args[0]) else args[2])
    # Only an explicit Excel #N/A is recoverable. Unsupported functions and
    # missing model inputs remain unverified even inside IFERROR.
    if name in ('IFERROR', 'IFNA'):
        try:
            return run(args[0])
        except ExcelNA:
            return run(args[1])
    if name == 'INDEX' and args[0][0] == 'reference':
        sn, rows = addresses(args[0][1], sheet)
        row = int(run(args[1]))
        column = int(run(args[2])) if len(args) > 2 else 1
        if row < 1 or column < 1:
            raise Unverified('INDEX requires positive row and column')
        return resolve(sn, rows[row - 1][column - 1])
    if name not in {'SUM', 'MIN', 'MAX', 'AVERAGE', 'AND', 'OR', 'INDEX', 'MATCH', 'YEAR', 'MONTH', 'DAY', 'EDATE', 'EOMONTH'}:
        raise Unverified(f'Unsupported function {name}')
    values = [run(a) for a in args]
    flat = flatten(values)
    numbers = [v for v in flat if isinstance(v, (float, int)) and not isinstance(v, bool)]
    if name in ('SUM', 'MIN', 'MAX', 'AVERAGE'):
        if not numbers and name != 'SUM':
            raise Unverified('No numeric operands')
        return {'SUM': sum, 'MIN': min, 'MAX': max, 'AVERAGE': lambda ns: sum(ns) / len(ns)}[name](numbers)
    if name in ('AND', 'OR'):
        return (all if name == 'AND' else any)(flat)
    if name == 'MATCH':
        if len(values) != 3 or values[2] != 0:
            raise Unverified('Only exact MATCH supported')
        try:
            return flatten(values[1]).index(values[0]) + 1
        except ValueError as exc:
            raise ExcelNA('Exact MATCH value absent from the workbook lookup') from exc
    if name == 'INDEX':
        grid, row = values[:2]
        column = int(values[2]) if len(values) > 2 else 1
        return grid[int(row) - 1][column - 1]
    instant = datetime.fromisoformat(values[0]) if isinstance(values[0], str) else values[0]
    if name in ('YEAR', 'MONTH', 'DAY'):
        return getattr(instant, name.lower())
    offset = int(values[1])
    year, month0 = divmod(instant.year * 12 + instant.month - 1 + offset, 12)
    day = calendar.monthrange(year, month0 + 1)[1]
    return date(year, month0 + 1, day if name == 'EOMONTH' else min(instant.day, day)).isoformat() + 'T00:00:00'
