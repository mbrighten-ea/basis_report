"""Static HTML contracts only: no JavaScript execution or layout claims."""
from html.parser import HTMLParser
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit


class ReportHTML(HTMLParser):
    def __init__(self, content):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.closed_tags = []
        self.headings = []
        self.text = []
        self.assets = []
        self.ids = []
        self.heading = None
        self.tables = []
        self.row = None
        self.cell = None
        self.feed(content)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append(tag)
        if tag in ('h1', 'h2', 'h3'):
            self.heading = []
        if tag == 'table':
            self.tables.append([])
        if tag == 'tr':
            self.row = []
        if tag in ('th', 'td'):
            self.cell = []
        if attrs.get('id'):
            self.ids.append(attrs['id'])
        for attr in ('src', 'href', 'poster', 'data'):
            if attrs.get(attr):
                self.assets.append(attrs[attr])

    def handle_endtag(self, tag):
        self.closed_tags.append(tag)
        if tag in ('th', 'td') and self.cell is not None:
            self.row.append(''.join(self.cell).strip())
            self.cell = None
        if tag == 'tr' and self.row is not None:
            self.tables[-1].append(self.row)
            self.row = None
        if tag in ('h1', 'h2', 'h3') and self.heading is not None:
            self.headings.append(''.join(self.heading).strip())
            self.heading = None

    def handle_data(self, data):
        self.text.append(data)
        if self.heading is not None:
            self.heading.append(data)
        if self.cell is not None:
            self.cell.append(data)


def validate_report(path, sections):
    path = Path(path)
    content = path.read_text(encoding='utf-8')
    report = ReportHTML(content)
    for tag in ('html', 'head', 'title', 'body', 'main'):
        assert report.tags.count(tag) == 1, f'Expected one {tag}'
    for tag in ('html', 'head', 'title', 'body', 'main', 'table', 'thead', 'tbody',
                'tr', 'th', 'td', 'details', 'summary', 'svg', 'h1', 'h2', 'h3'):
        assert report.tags.count(tag) == report.closed_tags.count(tag), f'Unclosed {tag}'
    assert '<!doctype html>' in content.lower()
    assert len(report.ids) == len(set(report.ids)), 'Duplicate element IDs'
    for section in sections:
        assert section in report.headings, f'Missing section: {section}'
    assert report.tags.count('table') == report.tags.count('thead') == report.tags.count('tbody')
    assert 'script' not in report.tags, 'This contract is for the static report only'
    assert not re.search(r'\b(?:NaN|Infinity)\b', ' '.join(report.text)), 'Non-finite report value'
    # Check CSS assets too. External URLs are inventoried, never fetched.
    report.assets.extend(re.findall(r'url\([\s\"\']*([^\)\"\']+)', content))
    for asset in report.assets:
        url = urlsplit(asset)
        if url.scheme or url.netloc:
            continue
        if not url.path:
            assert not url.fragment or unquote(url.fragment) in report.ids, f'Broken fragment: {asset}'
            continue
        target = (path.parent / unquote(url.path)).resolve()
        assert target.is_file(), f'Missing relative asset: {asset}'
    return report
