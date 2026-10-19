"""Read OOXML bytes, never load an Excel application or save a workbook."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import posixpath
import re
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from openpyxl.formula.translate import Translator
from openpyxl.styles.numbers import BUILTIN_FORMATS, is_date_format
from openpyxl.utils.datetime import from_excel, CALENDAR_MAC_1904

PARSER_VERSION = 'ooxml-1'
NS = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STATE = ROOT / 'outputs' / 'norway_review'


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


@contextmanager
def unchanged(paths):
    before = {str(Path(p)): digest(p) for p in paths}
    try:
        yield before
    finally:
        for path, sha in before.items():
            if digest(path) != sha:
                raise ValueError(f'Source changed during operation: {Path(path).name}')


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def state_path(value=DEFAULT_STATE):
    path = Path(value).resolve()
    if not path.is_relative_to((ROOT / 'outputs').resolve()):
        raise ValueError('Review state must be inside this repository outputs directory')
    path.mkdir(parents=True, exist_ok=True)
    private_ignore = path / '.gitignore'
    if not private_ignore.exists():
        with private_ignore.open('x', encoding='utf-8') as stream:
            stream.write('*\n')
    return path


def parse(path):
    sheets = {}
    with ZipFile(path) as z:
        book = ET.fromstring(z.read('xl/workbook.xml'))
        rels = {e.get('Id'): e.get('Target') for e in ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
        strings = []
        if 'xl/sharedStrings.xml' in z.namelist():
            strings = [''.join(e.itertext()) for e in ET.fromstring(z.read('xl/sharedStrings.xml'))]
        styles = ET.fromstring(z.read('xl/styles.xml'))
        formats = dict(BUILTIN_FORMATS)
        for e in styles.findall('s:numFmts/s:numFmt', NS):
            formats[int(e.get('numFmtId'))] = e.get('formatCode')
        xfs = styles.find('s:cellXfs', NS)
        date_styles = {i for i, e in enumerate(xfs) if is_date_format(formats.get(int(e.get('numFmtId')), ''))}
        fills = []
        for e in styles.findall('s:fills/s:fill', NS):
            fg = e.find('s:patternFill/s:fgColor', NS)
            fills.append(dict(fg.attrib) if fg is not None else {})
        pr = book.find('s:workbookPr', NS)
        mac = pr is not None and pr.get('date1904') in ('1', 'true')
        for sheet in book.find('s:sheets', NS):
            rid = sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
            target = rels[rid]
            target = target.lstrip('/') if target.startswith('/') else posixpath.normpath('xl/' + target)
            cells, shared = {}, {}
            for cell in ET.fromstring(z.read(target)).iterfind('.//s:sheetData/s:row/s:c', NS):
                address, typ = cell.get('r'), cell.get('t')
                v, f = cell.find('s:v', NS), cell.find('s:f', NS)
                value = v.text if v is not None else None
                if typ == 's' and value is not None:
                    value = strings[int(value)]
                elif typ == 'inlineStr':
                    value = ''.join(cell.find('s:is', NS).itertext())
                elif typ == 'b' and value is not None:
                    value = value == '1'
                elif value is not None and typ not in ('str', 'e'):
                    value = float(value)
                    if int(cell.get('s', '0')) in date_styles:
                        value = (from_excel(value, CALENDAR_MAC_1904) if mac else from_excel(value)).isoformat()
                formula = None
                if f is not None:
                    formula = '=' + (f.text or '')
                    if f.get('t') == 'shared':
                        si = f.get('si')
                        if f.text:
                            shared[si] = (address, formula)
                        else:
                            origin, base = shared[si]
                            formula = Translator(base, origin=origin).translate_formula(address)
                style = int(cell.get('s', '0'))
                fill_id = int(xfs[style].get('fillId', '0'))
                if formula is not None or value is not None:
                    cells[address] = {'value': value, 'formula': formula, 'type': typ,
                                      'fill': fills[fill_id]}
            sheets[sheet.get('name')] = cells
        calculation = book.find('s:calcPr', NS)
    return {'parser_version': PARSER_VERSION, 'sheets': sheets,
            'calculation_properties': dict(calculation.attrib) if calculation is not None else {}}


def cell(book, sheet, address, formula=False):
    return book['sheets'].get(sheet, {}).get(address, {}).get('formula' if formula else 'value')


def month_row(book, sheet, column, month):
    anchor = {'Production mcm_d': 'HN', 'Forecasts': 'E', 'maintenance': 'B'}.get(sheet)
    matches = [int(a[len(column):]) for a, c in book['sheets'][sheet].items()
               if re.fullmatch(column + r'\d+', a) and isinstance(c['value'], str)
               and c['value'][:10] == month[:7] + '-01'
               and (anchor is None or isinstance(cell(book, sheet, anchor + a[len(column):]), (int, float)))]
    if len(matches) != 1:
        raise ValueError(f'Expected one dated row for {sheet} {month}; found {matches}')
    return matches[0]


def ingest(production, flows, state=DEFAULT_STATE, force=False):
    state = state_path(state)
    sources = {}
    with unchanged([production, flows]) as hashes:
        for role, path in [('production', Path(production)), ('flows', Path(flows))]:
            sha = hashes[str(path)]
            snapshot = state / 'snapshots' / (sha + '.xlsx')
            parsed = state / 'parsed' / f'{sha}-{PARSER_VERSION}.json'
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            if not snapshot.exists():
                with snapshot.open('xb') as out, path.open('rb') as inp:
                    import shutil
                    shutil.copyfileobj(inp, out)
            if digest(snapshot) != sha:
                raise ValueError('Snapshot hash mismatch')
            if force or not parsed.exists():
                data = parse(snapshot)
                if not parsed.exists():
                    write_json(parsed, data)
                elif json.loads(parsed.read_text(encoding='utf-8')) != data:
                    raise ValueError('Parser changed without a version increment')
            sources[role] = {'name': path.name, 'sha256': sha, 'original_path': str(path.resolve()),
                             'registered_at': now(), 'source_vintage': None}
    record = {'schema_version': '1.0', 'id': hashlib.sha256((sources['production']['sha256'] +
              sources['flows']['sha256']).encode()).hexdigest(), 'sources': sources, 'registered_at': now()}
    folder = state / 'registrations'
    dest = folder / (record['id'] + '.json')
    if not dest.exists():
        write_json(dest, record)
    return record


@contextmanager
def opened(state=DEFAULT_STATE, registration=None):
    state = state_path(state)
    if registration is None:
        paths = sorted((state / 'registrations').glob('*.json'), key=lambda p: p.stat().st_mtime_ns)
        if not paths:
            raise ValueError('No registered workbooks. Run ingest first.')
        registration = paths[-1].stem
    if not re.fullmatch('[a-f0-9]{64}', registration):
        raise ValueError('Invalid registration ID')
    record = json.loads((state / 'registrations' / (registration + '.json')).read_text(encoding='utf-8'))
    paths = [state / 'snapshots' / (s['sha256'] + '.xlsx') for s in record['sources'].values()]
    originals = [Path(s['original_path']) for s in record['sources'].values() if Path(s['original_path']).is_file()]
    with unchanged(paths + originals) as hashes:
        books = {}
        for role, source in record['sources'].items():
            snap = state / 'snapshots' / (source['sha256'] + '.xlsx')
            if hashes[str(snap)] != source['sha256']:
                raise ValueError('Immutable snapshot changed')
            books[role] = json.loads((state / 'parsed' / f"{source['sha256']}-{PARSER_VERSION}.json").read_text(encoding='utf-8'))
        record['original_file_status'] = {role: ('unchanged since registration' if Path(s['original_path']).is_file()
            and hashes.get(str(Path(s['original_path']))) == s['sha256'] else
            'original absent or changed; register refreshed files before reviewing current results')
            for role, s in record['sources'].items()}
        yield record, books
