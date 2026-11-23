"""Partial bridges keep pending effects missing and field implementation separate."""
import unittest
from norway import ui
from norway.tests import test_maintenance_residual as residual


class DecisionBridgeTests(unittest.TestCase):
    def test_current_workbook_registration_cutoff_recovery_replays_offline(self):
        import json
        from pathlib import Path
        from unittest.mock import patch
        from norway import sources,workbook_calendar
        from norway.workbooks import ROOT,DEFAULT_STATE,opened
        evidence=ROOT/'outputs/norway_review/balancing-workflow_20261105-01/diagnostic.json'
        if not evidence.exists():self.skipTest('Private current workbook recovery receipt absent')
        record=json.loads(evidence.read_text(encoding='utf-8'))
        bundle=json.loads(Path(record['pin']).read_text(encoding='utf-8'))
        original=json.dumps(bundle,sort_keys=True)
        with sources.read_policy(False),patch('norway.sources.connection',side_effect=AssertionError('Offline recovery requested provider')),opened(DEFAULT_STATE,bundle['registration_id']) as (_,books):
            calendar=workbook_calendar.recover_embedded(DEFAULT_STATE,books['production'],bundle['validation']['production_row'],
                bundle['maintenance'],bundle['production']['diagnostics']['forecast_mcm_d'],bundle['sources']['production'])
            later_source={**bundle['sources']['production'],'registered_at':'2026-11-05T12:26:08+00:00'}
            same_forecast=workbook_calendar.recover_embedded(DEFAULT_STATE,books['production'],bundle['validation']['production_row'],
                bundle['maintenance'],bundle['production']['diagnostics']['forecast_mcm_d'],later_source)
            self.assertEqual(same_forecast['daily_mcm_d'],calendar['daily_mcm_d'])
        self.assertTrue(all(r['quantified'] for r in calendar['mapping']))
        self.assertEqual(calendar['daily_mcm_d'],record['calendar']['daily_mcm_d'])
        self.assertAlmostEqual(sum(calendar['daily_mcm_d'].values())/30,bundle['production']['diagnostics']['forecast_mcm_d'])
        self.assertEqual(json.dumps(bundle,sort_keys=True),original)

    def test_frozen_four_november_quantified_requirement_excludes_unquantified_known_risk(self):
        import json
        from pathlib import Path
        from norway import production_actuals
        from norway.workbooks import ROOT
        path=ROOT/'outputs/norway_review/maintenance-residual_20261104-01/prepared.json'
        if not path.exists():self.skipTest('Frozen local 4 November evidence absent')
        old=json.loads(path.read_text(encoding='utf-8'))
        refreshed=production_actuals.attach(old,old['actuals_snapshot'],maintenance_history=old['maintenance']['forecast_history'])
        bridge=refreshed['forecast_discrepancy_bridge']
        self.assertTrue(bridge['complete'])
        d=refreshed['production']['diagnostics']
        expected=d['actual_mtd_mcm_d']-d['forecast_mcm_d']+bridge['extra_unplanned_risk_full_month_change_mcm_d']
        self.assertAlmostEqual(bridge['remaining_difference_mcm_d'],expected)
        self.assertIsNone(bridge['known_incremental_production_change_mcm_d'])
        self.assertTrue(bridge['excluded_known_risks'])
        self.assertAlmostEqual(ui.decision_bridge_chart(bridge).data[0].y[3],bridge['remaining_difference_mcm_d'])

    def test_missing_mapping_prevents_a_subtotal_even_with_an_explicit_zero(self):
        from norway.tests.test_calendar_reconciliation import CalendarOutlookTests
        fixture=CalendarOutlookTests();fixture.setUp()
        fixture.c['mapping']=[{'field':'Missing synthetic deduction','quantified':False}]
        result=fixture.calc()
        self.assertFalse(result['daily_baseline_valid'])
        self.assertIsNone(result['calendar_comparison'])
        self.assertIsNone(result['quantified_subtotal_mcm_d'])
        self.assertIsNone(result['remaining_difference_mcm_d'])

    def test_selected_edits_and_overallocation_use_negative_continuous_bridge(self):
        from norway.tests.test_monthly_review import MonthlyReviewTests
        for edit in (0.,-1.,-5.):
            bridge=MonthlyReviewTests().case(selected=edit)
            fig=ui.decision_bridge_chart(bridge)
            self.assertAlmostEqual(fig.data[0].y[-1],bridge['remaining_difference_mcm_d']-edit)
            self.assertAlmostEqual(fig.data[0].y[-2],-edit)
            self.assertEqual(list(fig.data[0].measure),['relative']*3+['absolute','relative','absolute'])

    def test_unquantified_known_risk_is_annotated_without_blocking_target(self):
        from norway.tests.test_monthly_review import MonthlyReviewTests
        bridge=MonthlyReviewTests().case(known_change=None)
        fig=ui.decision_bridge_chart(bridge)
        self.assertEqual(fig.data[0].y[1],0.)
        self.assertIsNotNone(fig.data[0].y[3])
        self.assertTrue(fig.layout.annotations)
        self.assertIsNone(bridge['known_incremental_production_change_mcm_d'])

    def test_invalid_daily_excel_mapping_is_not_an_input_to_monthly_review(self):
        from norway.tests.test_monthly_review import MonthlyReviewTests
        bridge=MonthlyReviewTests().case(workbook_calendar={'mapping':[{'quantified':False}]})
        self.assertTrue(bridge['complete'])
        self.assertIsNotNone(ui.decision_bridge_chart(bridge).data[0].y[3])
