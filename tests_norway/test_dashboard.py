"""Exercise the rendered Streamlit application in isolated local state."""
from pathlib import Path
from datetime import date
import tempfile
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from norway.workbooks import ROOT, ingest


class DashboardTests(unittest.TestCase):
    def test_startup_and_scenario_interactions(self):
        p = ROOT / 'excel_files/Norwegian production model MB_COPY.xlsx'
        f = ROOT / 'excel_files/Norwegian flows model MB_COPY.xlsx'
        if not p.exists() or not f.exists():
            self.skipTest('Private reference workbooks not available')
        with tempfile.TemporaryDirectory(dir=ROOT / 'outputs', prefix='norway-ui-test-') as tmp:
            state = Path(tmp)
            ingest(p, f, state)
            with patch('norway.workbooks.DEFAULT_STATE', state):
                at = AppTest.from_file(str(ROOT / 'norway_dashboard.py')).run(timeout=90)
                month = next(x for x in at.text_input if x.label.startswith('Delivery month'))
                if month.value != '2026-10':
                    month.set_value('2026-10')
                    at.date_input[0].set_value(date(2026, 10, 19))
                    at.run(timeout=90)
                self.assertEqual(len(at.exception), 0, list(at.exception))
                self.assertEqual([x.value for x in at.subheader], ['Production', 'Flows', 'Review history'])
                aa = next(x for x in at.number_input if x.label.startswith('AA '))
                aa.set_value(-2.0)
                at.run(timeout=90)
                self.assertEqual(len(at.exception), 0, list(at.exception))
                self.assertTrue(any('no effect' in w.value for w in at.warning))
                ag = next(x for x in at.number_input if x.label.startswith('AG '))
                ag.set_value(200.0)
                at.run(timeout=90)
                self.assertEqual(len(at.exception), 0, list(at.exception))
                self.assertTrue(any('capacity exceeded' in w.value for w in at.warning))
