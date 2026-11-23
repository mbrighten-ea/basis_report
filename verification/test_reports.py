"""Regenerate the existing static report from saved results, never invent findings."""
import json
import shutil
from xml.etree import ElementTree as ET

import pytest

from norway.analysis.forecast_decision_validation import exports
from norway.workbooks import ROOT
from verification.html_checks import validate_report


SECTIONS = [
    '1. November: calendar consistency is established; recovery is conditional',
    '2. Future unknown maintenance: useful capacity history, unvalidated gas conversion',
    '3. The seven current recommendations: one independent case, six allocations',
    '4. Exact balance is an implementation choice, not forecast skill',
    'For analyst approval', 'Evidence that would change the decision',
]
REFERENCE = ROOT / 'outputs/norway_review/forecast-decision-validation_20261103-01'


@pytest.fixture
def saved_analysis():
    path = REFERENCE / 'analysis.json'
    if not path.is_file():
        pytest.skip('Private saved analysis absent; no fabricated production replacement')
    return json.loads(path.read_text(encoding='utf-8'))


@pytest.fixture
def generated_report(saved_analysis, evidence_dir):
    for name in ('evidence.xlsx', 'summary.md'):
        source = REFERENCE / name
        if not source.is_file():
            pytest.skip(f'Private report companion absent: {name}')
        shutil.copyfile(source, evidence_dir / name)
    exports.export_html(saved_analysis, evidence_dir)
    return evidence_dir / 'report.html'


def test_generated_html_sections_values_tables_assets_and_svg(generated_report, saved_analysis, evidence_dir):
    report = validate_report(generated_report, SECTIONS)
    assert report.tags.count('table') == 5
    assert report.tags.count('svg') == 1
    content = ' '.join(report.text)
    for key in ('workbook', 'conditional', 'observed', 'comparable_workbook'):
        assert exports.number(saved_analysis['anchors'][key]) in content
    assert exports.number(saved_analysis['anchors']['target'], True) in content
    assert report.tables[0][0] == ['Full-month-average bridge', 'mcm/d', 'Evidence']
    assert report.tables[0][-1][:2] == [
        'Conditional change to Excel', exports.number(saved_analysis['anchors']['target'], True)]
    for package, row in zip(saved_analysis['packages'], report.tables[-1][1:], strict=True):
        assert row == [package['package'], exports.number(package['signed_net_change_mcm_d'], True),
                       exports.number(package['revised_workbook_mcm_d']),
                       exports.number(package['unallocated_residual_mcm_d'], True)]
    assert 'not a validated production forecast' in content
    assert set(report.assets) == {'evidence.xlsx', 'summary.md'}
    svg = exports.daily_svg(saved_analysis['daily'], saved_analysis['anchors']['workbook'])
    assert svg in generated_report.read_text(encoding='utf-8')
    # Preserve the generator's exact SVG geometry; add only the standalone namespace.
    svg = svg.replace('<svg ', '<svg xmlns="http://www.w3.org/2000/svg" ', 1)
    chart = ET.fromstring(svg)
    assert chart.attrib['viewBox'] == '0 0 900 280'
    assert len(chart.findall('{http://www.w3.org/2000/svg}circle')) == 2
    assert len(chart.findall('{http://www.w3.org/2000/svg}polyline')) == 2
    (evidence_dir / 'report-chart.svg').write_text(svg, encoding='utf-8')


def test_saved_report_calculations_separately(saved_analysis):
    # Independent accounting identities, not a fresh forecast or provider audit.
    r = saved_analysis
    a = r['anchors']
    assert sum(day['workbook_implied_net_mcm_d'] for day in r['daily']) / len(r['daily']) == pytest.approx(a['workbook'])
    actuals = [day['reported_national_mcm_d'] for day in r['daily'] if day['reported_national_mcm_d'] is not None]
    assert sum(actuals) / len(actuals) == pytest.approx(a['observed'])
    assert a['conditional'] - a['workbook'] == pytest.approx(a['target'])
    for package in r['packages']:
        assert package['conditional_target_mcm_d'] - package['signed_net_change_mcm_d'] == pytest.approx(package['unallocated_residual_mcm_d'])


@pytest.mark.parametrize('damage', ['section', 'asset', 'fragment', 'nonfinite', 'unclosed'])
def test_html_checker_rejects_broken_reports(tmp_path, damage):
    (tmp_path / 'chart.svg').write_text('<svg/>', encoding='utf-8')
    content = '<!doctype html><html><head><title>Test</title></head><body><main><h2>Results</h2><img src="chart.svg"></main></body></html>'
    content = {
        'section': content.replace('Results', 'Removed'),
        'asset': content.replace('chart.svg', 'missing.svg'),
        'fragment': content.replace('chart.svg', '#missing'),
        'nonfinite': content.replace('Results</h2>', 'Results</h2><p>NaN</p>'),
        'unclosed': content.replace('</main>', ''),
    }[damage]
    path = tmp_path / 'report.html'
    path.write_text(content, encoding='utf-8')
    with pytest.raises(AssertionError):
        validate_report(path, ['Results'])


def test_optional_weasyprint_static_pdf(generated_report, evidence_dir):
    pytest.importorskip('weasyprint', reason='Optional WeasyPrint is not installed; do not change shared environment')
    from weasyprint import HTML, default_url_fetcher

    def local_asset(url):
        assert url.startswith(('file:', 'data:')), 'PDF trial must remain offline'
        return default_url_fetcher(url)

    pdf = evidence_dir / 'report-weasyprint.pdf'
    HTML(filename=str(generated_report), url_fetcher=local_asset).write_pdf(pdf)
    assert pdf.read_bytes().startswith(b'%PDF-')
