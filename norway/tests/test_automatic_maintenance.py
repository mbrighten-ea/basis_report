"""Automatic standard hierarchy, explicit overrides and reproducible review state."""
import copy
import unittest
from unittest.mock import patch

from norway.tests.test_maintenance_residual import dated_scenario, flat_calendar
from norway import forecast,policy,ui
from norway.tests import test_practical_maintenance as fixtures


class AutomaticMaintenanceTests(unittest.TestCase):
    def setUp(self):
        f=fixtures.PracticalMaintenanceTests()
        f.setUp()
        self.d,self.daily,self.risk,self.headroom,self.bundle=f.d,f.daily,f.risk,f.headroom,f.bundle
        self.verified={'verified':True,'reporting_month':'2026-10','as_of':'2026-10-19',
            'baseline_reconciled':True,'overlap_reconciled':True,'provenance':'Verified test fixture; not a real asset',
            'inputs':self.headroom}

    def test_heuristic_configuration_drives_default_without_changing_calculation(self):
        s=forecast.standard_maintenance({},self.d,self.risk)
        self.assertEqual(s['controls']['maintenance_loss_share_pct'],50.)
        self.assertEqual(s['provenance']['origin'],'provisional heuristic')
        self.assertFalse(s['provenance']['configuration']['empirically_calibrated'])
        r=dated_scenario(self.d,self.daily,{},self.risk,s['controls'])
        self.assertAlmostEqual(r['remaining_difference_mcm_d'],(4.651552247112932*19/31-1.43705*12/31))
        self.assertAlmostEqual(-r['maintenance_full_month_change_mcm_d'],1.43705*12/31)
        other=forecast.standard_maintenance({},self.d,self.risk,{**policy.MAINTENANCE_IMPACT,'heuristic_effective_loss_share_pct':25.})
        self.assertEqual(other['controls']['maintenance_loss_share_pct'],25.)

    def test_verified_headroom_precedes_even_validated_historical_response(self):
        response={**self.verified,'validated':True,'backtest_supported':True,
            'target':'new_unplanned_capacity_envelope','effective_production_loss_share':.8}
        e={'production_impact_assessment':{'verified_headroom':self.verified,'validated_response':response}}
        s=forecast.standard_maintenance(e,self.d,self.risk)
        self.assertEqual(s['provenance']['origin'],'verified asset headroom')
        self.assertIsNone(s['controls']['maintenance_loss_share_pct'])
        r=dated_scenario(self.d,self.daily,{},self.risk,s['controls'])
        self.assertEqual(r['maintenance_production_assumption']['assumed_production_loss_remaining_mcm_d'],0.)
        self.assertAlmostEqual(r['remaining_difference_mcm_d'],(4.651552247112932*19/31))

    def test_validated_response_precedes_fallback_and_requires_matching_evidence(self):
        response={**self.verified,'validated':True,'backtest_supported':True,
            'target':'new_unplanned_capacity_envelope','effective_production_loss_share':.7}
        e={'production_impact_assessment':{'validated_response':response}}
        self.assertEqual(forecast.standard_maintenance(e,self.d,self.risk)['controls']['maintenance_loss_share_pct'],70.)
        for key,value in (('as_of','2026-10-20'),('reporting_month','2026-09'),('baseline_reconciled',False),
            ('target','raw capacity revisions'),('validated',False),('overlap_reconciled',False)):
            bad={'production_impact_assessment':{'validated_response':{**response,key:value}}}
            self.assertEqual(forecast.standard_maintenance(bad,self.d,self.risk)['provenance']['origin'],'provisional heuristic')

    def test_incomplete_headroom_is_not_promoted_to_verified_evidence(self):
        bad={**self.verified,'inputs':{**self.headroom,'normal_throughput_mcm_d':101.}}
        e={'production_impact_assessment':{'verified_headroom':bad}}
        self.assertEqual(forecast.standard_maintenance(e,self.d,self.risk)['controls']['maintenance_loss_share_pct'],50.)
        e['production_impact_assessment']['verified_headroom']={**self.verified,'verified':False}
        self.assertEqual(forecast.standard_maintenance(e,self.d,self.risk)['provenance']['origin'],'provisional heuristic')

    def test_new_review_initialises_once_overrides_and_reset_are_stable(self):
        state={}
        with patch('norway.ui.st.session_state',state):
            controls=ui.forecast_draft(self.bundle)
            self.assertEqual(controls['maintenance_mode'],'standard')
            self.assertAlmostEqual(ui.production_outlook(self.bundle)['remaining_difference_mcm_d'],(4.651552247112932-1.43705*12/31))
            state['change']=80.
            ui.remember(controls,'maintenance_loss_share_pct','change')
            after=copy.deepcopy(ui.production_outlook(self.bundle))
            self.assertEqual(ui.forecast_draft(self.bundle)['maintenance_loss_share_pct'],80.)
            self.assertEqual(ui.maintenance_selection(self.bundle)['selection_mode'],'override')
            self.assertEqual(ui.production_outlook(self.bundle),after)
            snapshot=ui.maintenance_snapshot(self.bundle)
            self.assertEqual(snapshot['analyst_overrides']['maintenance_loss_share_pct'],80.)
            ui.reset_maintenance_standard(self.bundle)
            self.assertEqual(controls['maintenance_loss_share_pct'],50.)
            self.assertEqual(controls['maintenance_mode'],'standard')
            proposal={'registration_id':'snapshot','reporting_month':'2026-10','source_hashes':{'production':'abc'},'maintenance_scenario':snapshot}
            ui.use_maintenance_draft(self.bundle,proposal)
            self.assertEqual(ui.production_outlook(self.bundle),after)

    def test_exported_allowance_is_not_deducted_again_on_reopening(self):
        with patch('norway.ui.st.session_state',{}):
            snapshot=ui.maintenance_snapshot(self.bundle)
            expected=ui.production_outlook(self.bundle)['scenario_outlook']
        reopened=copy.deepcopy(self.bundle)
        reopened['maintenance']['selected_scenario']=snapshot
        reopened['production']['conditional_forecast']=expected
        with patch('norway.ui.st.session_state',{}):
            self.assertEqual(ui.forecast_draft(reopened)['forecast_inputs'],{})
            self.assertEqual(ui.production_outlook(reopened)['scenario_outlook'],expected)

    def test_missing_history_month_end_and_existing_allowances_remain_explicit(self):
        s=forecast.standard_maintenance({},self.d,{'supported':False})
        self.assertEqual(s['controls']['maintenance_impact_method'],'No loss selected')
        self.assertEqual(s['provenance']['origin'],'insufficient capacity history')
        end=forecast.standard_maintenance({},{**self.d,'remaining_days':0},self.risk)
        self.assertEqual(end['provenance']['origin'],'confirmed full month')
        embedded={'losses':[{'classification':'unplanned'}]}
        s=forecast.standard_maintenance({},self.d,self.risk,operating_assumptions=embedded)
        self.assertEqual(s['controls']['maintenance_impact_method'],'No loss selected')
        self.assertEqual(s['provenance']['origin'],'explicit operating allowance')

    def test_announced_unplanned_event_does_not_replace_future_unknown_risk(self):
        for loss in ({'classification':'unplanned','announced':True},
                     {'classification':'unplanned','maintenance_case':'known_events'}):
            result=forecast.standard_maintenance({},self.d,self.risk,operating_assumptions={'losses':[loss]})
            self.assertEqual(result['controls']['maintenance_impact_method'],'Effective loss share')
            self.assertEqual(result['controls']['maintenance_loss_share_pct'],50.)

    def test_new_asof_or_source_scope_gets_standard_without_overwriting_previous_override(self):
        with patch('norway.ui.st.session_state',{}):
            original=ui.forecast_draft(self.bundle)
            original.update(maintenance_loss_share_pct=80.,maintenance_mode='override')
            other=copy.deepcopy(self.bundle)
            other['requested_as_of']='2026-10-20'
            self.assertEqual(ui.forecast_draft(other)['maintenance_loss_share_pct'],50.)
            other['registration_id']='another snapshot'
            self.assertEqual(ui.forecast_draft(other)['maintenance_loss_share_pct'],50.)
            self.assertEqual(ui.forecast_draft(self.bundle)['maintenance_loss_share_pct'],80.)

    def test_refreshed_evidence_upgrades_standard_but_keeps_explicit_override(self):
        self.bundle['run_id']='initial'
        refreshed=copy.deepcopy(self.bundle)
        refreshed['run_id']='refreshed'
        refreshed['maintenance']['production_impact_assessment']={'verified_headroom':self.verified}
        state={}
        with patch('norway.ui.st.session_state',state):
            self.assertEqual(ui.forecast_draft(self.bundle)['maintenance_loss_share_pct'],50.)
            state['_impact_method_test']='Effective loss share'
            self.assertEqual(ui.forecast_draft(refreshed)['maintenance_impact_method'],'Capacity headroom')
            self.assertNotIn('_impact_method_test',state)
        with patch('norway.ui.st.session_state',{}):
            controls=ui.forecast_draft(self.bundle)
            controls.update(maintenance_mode='override',maintenance_loss_share_pct=80.)
            self.assertEqual(ui.forecast_draft(refreshed)['maintenance_loss_share_pct'],80.)
            self.assertEqual(ui.forecast_draft(refreshed)['maintenance_impact_method'],'Effective loss share')
