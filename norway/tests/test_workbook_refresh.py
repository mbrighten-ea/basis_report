"""Real OOXML replacements, with synthetic caches; no analyst originals are edited."""
from report_outputs import temporary_directory
from contextlib import ExitStack
from copy import deepcopy
import json
import os
import shutil
from pathlib import Path
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_STORED

from norway import flows, history, reporting, ui_session
from norway.tests.test_workflow import books_fixture
from norway.workbooks import ROOT, digest, parse, opened


def fixture(month='2026-10', last=19, field=6., supply=14.5, uk=5.):
    books = books_fixture(month, last)
    p = books['production']['sheets']['Production mcm_d']
    for col in ('J','HB','HG','HN','HM'):
        value = field if col == 'J' else field+8.5
        if col == 'HM': value *= p['D100']['value']/1000
        p[col+'100']['value'] = value
    p['J100']['formula'] = f'={field}+0'
    f = books['flows']['sheets']['Forecasts']
    inputs = flows.Inputs(supply,0.,2.,30.,uk,30.,.4,30.,.6,60.)
    result = flows.calculate(inputs)
    def put(col, value, formula=None):
        f[col+'100'] = {'value':value,'formula':formula,'type':None,'fill':{}}
    for col, value in dict(E=supply,F=supply*p['D100']['value']/1000,H=0.,I=2.,J=30.,Q=uk,R=30.,
            X=.4,Z=30.,AD=.6,AF=result['stages']['AF'],K=0.,S=0.,AA=0.,AG=0.).items():
        put(col,value,'=60-L100' if col=='AF' else None)
    for col, formula in flows.TEMPLATES.items():
        put(col,result['stages'][col],formula.format(r=100))
    return books


def write_book(path, book):
    """Store formula caches explicitly (Excel/openpyxl recalculation is unnecessary)."""
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    with ZipFile(path,'w',compression=ZIP_STORED) as z:
        sheets, rels = [], []
        for i,(name,cells) in enumerate(book['sheets'].items(),1):
            sheets.append(f'<sheet name="{name}" sheetId="{i}" r:id="r{i}"/>')
            rels.append(f'<Relationship Id="r{i}" Target="worksheets/sheet{i}.xml"/>')
            root = ET.Element('worksheet',xmlns=ns)
            data = ET.SubElement(root,'sheetData')
            rows = {}
            for address,entry in cells.items():
                number = ''.join(c for c in address if c.isdigit())
                row = rows.setdefault(number, ET.Element('row',r=number))
                value,formula = entry.get('value'),entry.get('formula')
                attrs = {'r':address,'s':'1' if entry.get('fill',{}).get('rgb')=='FFFFFF00' else '0'}
                if isinstance(value,str): attrs['t']='str' if formula else 'inlineStr'
                c = ET.SubElement(row,'c',attrs)
                if formula: ET.SubElement(c,'f').text = formula[1:]
                if isinstance(value,str) and not formula:
                    ET.SubElement(ET.SubElement(c,'is'),'t').text=value
                elif value is not None:
                    ET.SubElement(c,'v').text=str(value)
            for number in sorted(rows,key=int): data.append(rows[number])
            z.writestr(f'xl/worksheets/sheet{i}.xml',ET.tostring(root))
        z.writestr('xl/workbook.xml',f'<workbook xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'+''.join(sheets)+'</sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels','<Relationships>'+''.join(rels)+'</Relationships>')
        z.writestr('xl/styles.xml',f'<styleSheet xmlns="{ns}"><fills><fill><patternFill><fgColor rgb="00000000"/></patternFill></fill><fill><patternFill><fgColor rgb="FFFFFF00"/></patternFill></fill></fills><cellXfs><xf numFmtId="0" fillId="0"/><xf numFmtId="0" fillId="1"/></cellXfs></styleSheet>')


class WorkbookRefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp = temporary_directory('norway')
        self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.state=root/'review'
        self.paths={r:root/f'Norwegian {r} model.xlsx' for r in ('production','flows')}
        self.stack=ExitStack(); self.addCleanup(self.stack.close)
        self.stack.enter_context(patch('norway.reporting.DEFAULT_PRODUCTION',self.paths['production']))
        self.stack.enter_context(patch('norway.reporting.DEFAULT_FLOWS',self.paths['flows']))
        self.stack.enter_context(patch('norway.sources.connection',side_effect=AssertionError('No implicit network')))
        # Provenance is independent of the fixture calculations and tested elsewhere.
        self.stack.enter_context(patch('norway.review.code_version',return_value={'files_sha256':{'fixture':'v1'}}))
        self.books=fixture()
        self.write()

    def write(self, roles=('production','flows')):
        for role in roles: write_book(self.paths[role],self.books[role])

    def load(self, previous=None, hashes=None):
        bundle, hashes, warning, changed=ui_session.current_workbooks(self.state,previous,hashes)
        self.assertIsNone(warning,warning)
        self.assertIsNotNone(bundle)
        return bundle,hashes,changed

    def test_startup_same_name_same_size_same_timestamp_content_reaches_calculations(self):
        a, hashes, _=self.load()
        path=self.paths['production']; stat=path.stat()
        self.assertEqual(a['production']['diagnostics']['forecast_mcm_d'],14.5)
        self.books=fixture(field=7.)
        self.write(('production',))
        os.utime(path,ns=(stat.st_atime_ns,stat.st_mtime_ns))
        self.assertEqual(path.stat().st_size,stat.st_size)
        self.assertEqual(path.stat().st_mtime_ns,stat.st_mtime_ns)
        b,new_hashes,changed=self.load(a,hashes)
        self.assertTrue(changed); self.assertNotEqual(hashes,new_hashes)
        self.assertEqual(b['production']['diagnostics']['forecast_mcm_d'],15.5)
        self.assertNotEqual(a['production']['field_registry'],b['production']['field_registry'])
        self.assertEqual(b['flows']['baseline'],a['flows']['baseline'])
        # Reload uses current defaults, independent of cwd and newest registration time.
        c,_,_=self.load()
        self.assertEqual(c['registration_id'],b['registration_id'])

    def test_unchanged_preserves_manual_dates_without_parsing_registration_or_requests(self):
        a,hashes,_=self.load()
        manual=ui_session.change_period(self.state,a,'2026-10','2026-10-15')
        registrations=list((self.state/'.state/registrations').glob('*.json'))
        with patch('norway.ui_session.ingest',side_effect=AssertionError('Duplicate ingestion')),\
             patch('norway.workbooks.parse',side_effect=AssertionError('Duplicate parse')),\
             patch('norway.ui_session.calculate',side_effect=AssertionError('Unnecessary calculation')):
            b,_,changed=self.load(manual,hashes)
        self.assertIs(b,manual); self.assertFalse(changed)
        self.assertEqual(registrations,list((self.state/'.state/registrations').glob('*.json')))

    def test_flows_only_changes_daily_actuals_dates_allocations_and_maintenance_cutoff(self):
        a,hashes,_=self.load()
        self.books=fixture(last=22,uk=6.)
        self.write(('flows',))
        b,_,_=self.load(a,hashes)
        self.assertEqual(b['requested_as_of'],'2026-10-22')
        self.assertNotEqual(a['production']['diagnostics']['actual_mtd_mcm_d'],b['production']['diagnostics']['actual_mtd_mcm_d'])
        self.assertNotEqual(a['flows']['baseline']['outputs'],b['flows']['baseline']['outputs'])
        self.assertEqual(b['production']['diagnostics']['forecast_mcm_d'],14.5)
        self.assertEqual(b['maintenance']['effective_as_of'],'2026-10-22')
        self.assertNotEqual(a['production']['conditional_forecast'],b['production']['conditional_forecast'])

    def test_new_month_waits_for_compatible_pair_and_preserves_saved_review(self):
        a,hashes,_=self.load()
        saved=ui_session.save_scenario(self.state,a,{'kind':'production','changes':[]},'Keep review')
        original=deepcopy(history.proposal(self.state,saved))
        self.books=fixture('2026-11',last=12,field=7.,supply=15.5)
        self.write(('production',))
        rejected,_,warning,_=ui_session.current_workbooks(self.state,a,hashes)
        self.assertIs(rejected,a); self.assertIn('reporting periods disagree',warning)
        self.write(('flows',))
        b,_,_=self.load(a,hashes)
        self.assertEqual((b['reporting_month'],b['requested_as_of']),('2026-11','2026-11-12'))
        self.assertEqual(history.proposal(self.state,saved),original)
        self.assertEqual(b['production']['diagnostics']['forecast_mcm_d'],15.5)

    def test_missing_partial_schema_and_required_cache_failures_retain_verified_context(self):
        a,hashes,_=self.load()
        for defect in ('missing','partial','schema','cache'):
            with self.subTest(defect=defect):
                self.books=fixture(); self.write()
                path=self.paths['flows']
                if defect=='missing': path.unlink()
                elif defect=='partial': path.write_bytes(b'PK partial file')
                else:
                    if defect=='schema': del self.books['flows']['sheets']['Tracking']
                    else: self.books['flows']['sheets']['Forecasts']['Q100']['value']=None
                    self.write(('flows',))
                b,_,warning,_=ui_session.current_workbooks(self.state,a,hashes)
                self.assertIs(b,a); self.assertIn('flows',warning)
                self.assertIn('not active',warning)
                # Failure remains visible after a browser reload too.
                b,_,warning,_=ui_session.current_workbooks(self.state)
                self.assertEqual(b['registration_id'],a['registration_id'])
                self.assertIn('not active',warning)
        self.books=fixture(); self.write()
        b,_,_=self.load(a,hashes)
        self.assertEqual(b['production']['diagnostics'],a['production']['diagnostics'])

    def test_dashboard_refreshes_on_navigation_resets_draft_and_labels_failure(self):
        from streamlit.testing.v1 import AppTest
        with patch('norway.workbooks.DEFAULT_STATE',self.state),\
             patch('norway.maintenance_loading.load',side_effect=lambda state,bundle,**kw:bundle):
            app=AppTest.from_file(str(ROOT/'norway/dashboard.py')).run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            first=app.session_state['review_bundle']
            app.switch_page('fields_page.py').run(timeout=60)
            selector=next(s for s in app.selectbox if s.label=='Field')
            selector.select('J').run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            app.session_state['scenario_drafts']={'stale-source':{'fields':{'J':99.}}}
            self.books=fixture(last=22,field=7.,uk=6.)
            self.write()
            app.switch_page('reviews_page.py').run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            self.assertEqual(app.session_state['review_bundle']['registration_id'],first['registration_id'])
            self.assertTrue(any('remains pinned' in w.value for w in app.warning))
            next(x for x in app.button if x.label=='Settings').click().run(timeout=60)
            next(x for x in app.button if x.label=='Reload forecast').click().run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            new=app.session_state['review_bundle']
            self.assertNotEqual(first['registration_id'],new['registration_id'])
            self.assertEqual(new['requested_as_of'],'2026-10-22')
            self.assertIn('stale-source',app.session_state['scenario_drafts'],'Previous incompatible draft remains separately recoverable')
            self.assertNotEqual(app.session_state['active_draft_scope'],'stale-source')
            app.switch_page('maintenance_page.py').run(timeout=60)
            self.assertEqual(app.session_state['review_bundle']['registration_id'],new['registration_id'])
            app.switch_page('production_page.py').run(timeout=60)
            self.assertTrue(any('Workbook forecast **15.5 mcm/d**' in item.value for item in app.markdown))
            self.assertTrue(any('Workbook with selected fields **15.5 mcm/d**' in item.value for item in app.markdown))
            active=app.session_state['scenario_drafts'][app.session_state['active_draft_scope']]
            self.assertFalse(active['active_fields'])
            self.assertEqual(active['simulation']['gassco_change_mcm_d'],0.)
            self.assertFalse(any('Selected assumption' in c.proto.spec for c in app.get('plotly_chart')))
            self.paths['production'].write_bytes(b'partial workbook')
            app.run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            self.assertTrue(any('remains pinned' in w.value for w in app.warning))
            next(x for x in app.button if x.label=='Settings').click().run(timeout=60)
            next(x for x in app.button if x.label=='Reload forecast').click().run(timeout=60)
            self.assertTrue(any('Could not activate production' in w.value for w in app.warning))
            self.assertTrue(any('Last verified snapshot' in c.value for c in app.caption))
            self.assertEqual(app.session_state['review_bundle']['registration_id'],new['registration_id'])


class CurrentWorkbookTests(unittest.TestCase):
    def test_current_analyst_files_load_from_disposable_copies(self):
        originals={role:ROOT/'excel_files'/f'Norwegian {role} model.xlsx' for role in ('production','flows')}
        if not all(p.is_file() for p in originals.values()):
            self.skipTest('Private current workbooks unavailable')
        before={role:digest(p) for role,p in originals.items()}
        with temporary_directory('norway') as tmp:
            root=Path(tmp); paths={role:root/p.name for role,p in originals.items()}
            for role,path in paths.items(): shutil.copyfile(originals[role],path)
            with patch('norway.reporting.DEFAULT_PRODUCTION',paths['production']),\
                 patch('norway.reporting.DEFAULT_FLOWS',paths['flows']),\
                 patch('norway.sources.connection',side_effect=AssertionError('No implicit network')):
                bundle,hashes,warning,_=ui_session.current_workbooks(root/'review')
            self.assertIsNone(warning,warning); self.assertIsNotNone(bundle)
            self.assertEqual(hashes,before)
            self.assertTrue(bundle['validation']['production_aggregate']['verified'])
            # Current workbook horizons roll forward (November has 50 rows).
            # The immutable October 51-case regression is asserted separately.
            with opened(root/'review',bundle['registration_id']) as (_,books):
                expected=flows.benchmark(books['flows'])
            self.assertGreater(len(expected),0)
            self.assertEqual(bundle['validation']['flow_benchmark'],expected)
            self.assertTrue(all(case['verified'] for case in bundle['validation']['flow_benchmark']))
            self.assertEqual(bundle['requested_as_of'],bundle['reporting_context']['latest_complete_actual_date'])
        self.assertEqual(before,{role:digest(p) for role,p in originals.items()})


if __name__=='__main__': unittest.main()
