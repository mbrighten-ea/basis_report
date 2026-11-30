"""Read OOXML bytes, never load an Excel application or save a workbook."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import posixpath
import re
import uuid
import streamlit as st
from zipfile import BadZipFile, ZipFile
from xml.etree import ElementTree as ET
from . import performance

from openpyxl.formula.translate import Translator
from openpyxl.styles.numbers import BUILTIN_FORMATS, is_date_format
from openpyxl.utils.datetime import from_excel, CALENDAR_MAC_1904
from openpyxl.utils import column_index_from_string, get_column_letter

PARSER_VERSION = 'ooxml-1'
NS = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STATE = ROOT / 'outputs' / 'norway_review'


def now():
    return datetime.now(timezone.utc).isoformat()


@performance.timed('workbook.fingerprint')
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
    encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        stream.write(encoded)


def publish_json(path, value):
    """Append-only, all-or-nothing write for content-keyed caches.

    Large entries take seconds to write, so another session must never see a
    partial file: write a uniquely named sibling, then rename it into place.
    Rename refuses to replace an existing entry; an identical key means an
    identical result, so the earlier entry is kept. A failed write (disk,
    permissions) only loses the reuse, never the calculated result.
    """
    path = Path(path)
    temporary = path.with_name(f'{path.name}.{uuid.uuid4().hex}.partial')
    try:
        write_json(temporary, value)
        temporary.rename(path)
    except OSError:
        temporary.unlink(missing_ok=True)


def read_saved_json(path):
    """Return a saved cache entry, or None when absent or unreadable."""
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


@st.cache_data(show_spinner=False, max_entries=2)
@performance.timed('workbook.parsed_json')
def parsed_book(path, signature):
    """Immutable hash-named parse; cache_data gives each caller its own copy."""
    return json.loads(Path(path).read_text(encoding='utf-8'))


def read_parsed(path):
    stat = path.stat()
    return parsed_book(str(path), (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))


def workbook_last_saved(path):
    """Read the optional embedded save time from the immutable workbook."""
    try:
        with ZipFile(path) as workbook:
            core = ET.fromstring(workbook.read('docProps/core.xml'))
        modified = core.findtext('{http://purl.org/dc/terms/}modified')
        return datetime.fromisoformat(modified).isoformat() if modified else None
    except (OSError, BadZipFile, KeyError, ET.ParseError, ValueError):
        return None


def review_path(value=DEFAULT_STATE):
    path = Path(value).resolve()
    if path.name == '.state':
        path = path.parent
    outputs = (ROOT / 'outputs').resolve()
    if path == outputs or not path.is_relative_to(outputs):
        raise ValueError('Review state must be inside this repository outputs directory')
    path.mkdir(parents=True, exist_ok=True)
    private_ignore = path / '.gitignore'
    if not private_ignore.exists():
        with private_ignore.open('x', encoding='utf-8') as stream:
            stream.write('*\n')
    return path


def state_path(value=DEFAULT_STATE):
    """Keep persistent audit/cache machinery behind one internal directory."""
    root = review_path(value)
    internal = root / '.state'
    internal.mkdir(exist_ok=True)
    # One-time migration of known internal paths only; never merge or discard audit state.
    for name in ('snapshots', 'parsed', 'registrations', 'source_cache', 'review.sqlite'):
        source, target = root / name, internal / name
        if source.exists():
            if source.resolve().parent != root or not target.resolve().is_relative_to(internal):
                raise ValueError('Internal state migration path escapes review directory')
            if target.exists():
                raise ValueError(f'Both old and new review state exist for {name}; preserve and reconcile them first')
            source.rename(target)
    return internal


@performance.timed('workbook.parse')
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


def production_column(book, column):
    """Support the original layout and the two-column Skarv satellite split."""
    sheet = 'Production mcm_d'
    forecast_header = cell(book, sheet, 'HN23')
    if forecast_header in (None, 'GASSCO mcm/d'):
        return column
    expected = {'GN23': 'ALVE NORD', 'GO23': 'IDUN NORD', 'GP23': 'ØRN',
                'HD23': 'TROLL', 'HI23': 'TOTAL mcm/d',
                'HP23': 'GASSCO mcm/d', 'HR23': 'Current month'}
    if not all(cell(book, sheet, address) == value for address, value in expected.items()):
        raise ValueError('Unsupported production workbook column layout')
    index = column_index_from_string(column)
    return get_column_letter(index + 2) if index >= column_index_from_string('GO') else column


def month_row(book, sheet, column, month):
    anchor = {'Production mcm_d': 'HN', 'Forecasts': 'E', 'maintenance': 'B'}.get(sheet)
    if sheet == 'Production mcm_d':
        anchor = production_column(book, anchor)
    matches = [int(a[len(column):]) for a, c in book['sheets'][sheet].items()
               if re.fullmatch(column + r'\d+', a) and isinstance(c['value'], str)
               and c['value'][:10] == month[:7] + '-01'
               and (anchor is None or isinstance(cell(book, sheet, anchor + a[len(column):]), (int, float)))]
    if len(matches) != 1:
        raise ValueError(f'Expected one dated row for {sheet} {month}; found {matches}')
    return matches[0]


def ingest(production, flows, state=DEFAULT_STATE, force=False, *, validator=None):
    state = state_path(state)
    sources, books = {}, {}
    with unchanged([production, flows]) as hashes:
        for role, path in [('production', Path(production)), ('flows', Path(flows))]:
            sha = hashes[str(path)]
            snapshot = state / 'snapshots' / (sha + '.xlsx')
            parsed = state / 'parsed' / f'{sha}-{PARSER_VERSION}.json'
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            if not snapshot.exists():
                import shutil
                import tempfile
                with tempfile.NamedTemporaryFile(dir=snapshot.parent, suffix='.tmp', delete=False) as out:
                    temporary = Path(out.name)
                    try:
                        with path.open('rb') as inp:
                            shutil.copyfileobj(inp, out)
                    except BaseException:
                        out.close()
                        temporary.unlink(missing_ok=True)
                        raise
                try:
                    if digest(temporary) != sha:
                        raise ValueError(f'Source changed while copying: {path.name}')
                    temporary.replace(snapshot)
                finally:
                    temporary.unlink(missing_ok=True)
            if digest(snapshot) != sha:
                raise ValueError('Snapshot hash mismatch')
            if force or not parsed.exists():
                data = parse(snapshot)
                if not parsed.exists():
                    write_json(parsed, data)
                elif json.loads(parsed.read_text(encoding='utf-8')) != data:
                    raise ValueError('Parser changed without a version increment')
            if validator is not None:
                books[role] = read_parsed(parsed)
            sources[role] = {'name': path.name, 'sha256': sha, 'original_path': str(path.resolve()),
                             'registered_at': now(), 'source_vintage': None}
    if validator is not None:
        validator(books)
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
    # Rendering a verified snapshot must survive originals being replaced mid-copy.
    # Only immutable snapshots are calculation inputs here.
    with unchanged(paths) as hashes:
        books = {}
        for role, source in record['sources'].items():
            snap = state / 'snapshots' / (source['sha256'] + '.xlsx')
            if hashes[str(snap)] != source['sha256']:
                raise ValueError('Immutable snapshot changed')
            books[role] = read_parsed(state / 'parsed' / f"{source['sha256']}-{PARSER_VERSION}.json")
        record['original_file_status'] = {}
        for role, source in record['sources'].items():
            try:
                matches = digest(source['original_path']) == source['sha256']
            except OSError:
                matches = False
            record['original_file_status'][role] = ('unchanged since registration' if matches else
                'original absent or changed; displaying immutable snapshot')
        yield record, books
