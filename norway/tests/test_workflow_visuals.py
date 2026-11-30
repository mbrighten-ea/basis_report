"""Separate evidence, optional gas-loss assumptions and workbook simulations."""
import copy
import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest

from norway import forecast, production, ui
from norway.tests.test_maintenance_forecast import sample


class WorkflowVisualTests(unittest.TestCase):
    def setUp(self):
        self.daily = [{'date': f'2026-10-{i:02}', 'actual_mcm_d':331.2857894736842} for i in range(1,20)]
        self.d = production.diagnostics(326.6342372265713,331.2857894736842,'2026-10',[r['date'] for r in self.daily])
        self.bundle = {'registration_id':'snapshot','reporting_month':'2026-10','requested_as_of':'2026-10-19',
            'sources':{'production':{'sha256':'abc'}},'production':{'diagnostics':self.d,'daily_comparison':self.daily,
                'conditional_forecast':{'inputs':{'assumptions':{}}}},
            'flows':{'baseline':{'controls':{},'total_supply':self.d['forecast_mcm_d']}},
            'maintenance':{'forecast_history':{'samples':[sample(y,10,8.,2.8741) for y in range(2021,2026)]},
                'daily_unavailability':[{'date':f'2026-10-{i:02}','unavailability_mcm_d':25.} for i in range(1,32)],
                'historical_additions':{},'events':{'data':{}},'remaining_scheduled_mean_mcm_d':25.}}
        self.bundle['maintenance']['workbook_calendar']={'version':'synthetic-flat','mapped_fields':1,
            'basis':'Explicit synthetic flat workbook path',
            'daily_mcm_d':{f'2026-10-{i:02}':self.d['forecast_mcm_d'] for i in range(1,32)}}

    def test_capacity_loss_share_requires_explicit_opt_in(self):
        capacity = {'supported':True,'central_remaining_mcm_d':2.8741}
        absent = forecast.maintenance_production_assumption(capacity)
        self.assertIsNone(absent['assumed_production_loss_remaining_mcm_d'])
        self.assertIsNone(absent['estimated_production_loss_remaining_mcm_d'])
        selected = forecast.maintenance_production_assumption(capacity,50.)
        self.assertAlmostEqual(selected['assumed_production_loss_remaining_mcm_d'],1.43705)
        self.assertIsNone(selected['estimated_production_loss_remaining_mcm_d'])
        self.assertEqual(forecast.maintenance_production_assumption(capacity,0.)['assumed_production_loss_remaining_mcm_d'],0.)
        for invalid in (-1,101,float('nan'),'50'):
            with self.assertRaises(ValueError): forecast.maintenance_production_assumption(capacity,invalid)
        with self.assertRaises(ValueError): forecast.maintenance_production_assumption({'supported':False},50.)

    def test_bridge_buckets_are_weighted_once_and_independent_of_fields(self):
        controls={'maintenance_impact_method':'Direct production loss','maintenance_direct_loss_mcm_d':2.8741,
            'additional_loss_mcm_d':2.,'known_maintenance_change':{'baseline':'workbook_calendar',
            'baseline_reconciled':True,'overlap_reconciled':True,'basis':'Synthetic dated incremental known gas loss',
            'start':'2026-10-20','end':'2026-10-31','change_mcm_d':-1.}}
        b = forecast.practical_reconciliation(self.d,self.daily,{}, {'supported':False},controls,1.5,
            workbook_calendar=self.bundle['maintenance']['workbook_calendar'])
        self.assertAlmostEqual(b['maintenance_full_month_change_mcm_d'],-3.8741*12/31)
        self.assertAlmostEqual(b['manual_full_month_change_mcm_d'],-2*12/31)
        self.assertAlmostEqual(b['remaining_difference_mcm_d'],4.651552247112932*19/31-5.8741*12/31)
        self.assertAlmostEqual(b['unexplained_residual_mcm_d'],b['remaining_difference_mcm_d']-1.5)
        fig = ui.bridge_chart(b)
        self.assertEqual(list(fig.layout.xaxis.ticktext),['Realised<br>days','Incremental<br>known maintenance',
            'Unplanned<br>maintenance','Other selected<br>assumptions','Required<br>adjustment'])
        self.assertEqual(list(fig.data[0].measure).count('total'),1)
        self.assertAlmostEqual(sum(fig.data[0].y),b['remaining_difference_mcm_d'])
        unadjusted = forecast.practical_reconciliation(self.d,self.daily,{}, {'supported':False},controls,
            workbook_calendar=self.bundle['maintenance']['workbook_calendar'])
        self.assertEqual(b['scenario_outlook'],unadjusted['scenario_outlook'])

    def test_shared_controls_restore_optional_share_and_legacy_drafts(self):
        with patch('norway.ui.st.session_state',{}):
            controls = ui.forecast_draft(self.bundle)
            self.assertAlmostEqual(ui.production_outlook(self.bundle)['unexplained_residual_mcm_d'],4.651552247112932-2.8741*.5*12/31)
            controls.update(maintenance_loss_share_pct=100.)
            ui.draft(self.bundle)['simulation']={'gassco_change_mcm_d':1.}
            before = ui.production_outlook(self.bundle)
            self.assertAlmostEqual(before['remaining_difference_mcm_d'],4.651552247112932-2.8741*12/31)
            snapshot = ui.maintenance_snapshot(self.bundle)
            proposal = {'registration_id':'snapshot','reporting_month':'2026-10','source_hashes':{'production':'abc'},'maintenance_scenario':snapshot}
            controls['maintenance_loss_share_pct'] = None
            ui.use_maintenance_draft(self.bundle,proposal)
            self.assertEqual(ui.production_outlook(self.bundle),before)
            self.assertEqual(snapshot['production_loss_assumption']['assumed_effective_loss_share_pct'],100.)
            legacy = copy.deepcopy(proposal)
            del legacy['maintenance_scenario']['controls']['maintenance_loss_share_pct']
            ui.use_maintenance_draft(self.bundle,legacy)
            self.assertIsNone(controls['maintenance_loss_share_pct'])
            proposal['maintenance_scenario']['controls']['maintenance_loss_share_pct']=101.
            with self.assertRaises(ValueError): ui.use_maintenance_draft(self.bundle,proposal)
            self.assertIsNone(controls['maintenance_loss_share_pct'])

    def test_layered_chart_is_capacity_sensitivity_not_an_invented_daily_forecast(self):
        with patch('norway.ui.st.session_state',{}):
            estimate = ui.maintenance_outlook(self.bundle)
        fig = ui.maintenance_outlook_chart(self.bundle,estimate)
        known,combined=fig.data
        self.assertEqual(list(known.y),[25.]*31)
        self.assertEqual(list(combined.y),[None]*19+[25.+2.8741]*12)
        self.assertEqual(known.line.shape,'hv')
        self.assertEqual(combined.line.dash,'dash')
        self.assertIn('Unavailable capacity',fig.layout.yaxis.title.text)
        self.assertFalse(any(t.yaxis=='y2' for t in fig.data))
        chart = ui.production_chart(self.daily,forecast.month_end(self.d,self.daily),self.d['forecast_mcm_d'])
        self.assertEqual([t.name for t in chart.data],['Daily production','MTD average','Workbook forecast','Required remaining rate'])
        # Paired plots share one plot area (340px, accepted 26 Nov simplification);
        # the fixed 224px/no-autoexpand layout was retired so legends can wrap.
        for f in (chart,fig):
            self.assertEqual(f.layout.height-f.layout.margin.t-f.layout.margin.b,248)

    def test_capacity_chart_preserves_missing_known_days_and_missing_risk(self):
        estimate={'new_unplanned':{'supported':True,'central_remaining_mcm_d':3.}}
        self.bundle['maintenance']['daily_unavailability'][20]['unavailability_mcm_d']=None
        fig=ui.maintenance_outlook_chart(self.bundle,estimate)
        self.assertIsNone(fig.data[0].y[20])
        self.assertIsNone(fig.data[1].y[20])
        self.assertEqual(fig.data[1].y[21],28.)
        estimate['new_unplanned']['supported']=False
        fig=ui.maintenance_outlook_chart(self.bundle,estimate)
        self.assertTrue(all(v is None for v in fig.data[1].y))
        self.assertTrue(any('unavailable' in a.text for a in fig.layout.annotations))

    def test_capacity_chart_genuine_zero_risk_is_not_missing(self):
        fig=ui.maintenance_outlook_chart(self.bundle,{'new_unplanned':{'supported':True,'central_remaining_mcm_d':0.}})
        self.assertEqual(list(fig.data[1].y),[None]*19+[25.]*12)

    def test_history_graph_excludes_future_outcomes_and_incompatible_horizons(self):
        samples = self.bundle['maintenance']['forecast_history']['samples']
        samples += [sample(2026,10,1000,1000),sample(2025,9,1000,1000,remaining=11),sample(2024,9,2,1)]
        with patch('norway.ui.st.session_state',{}):
            fig = ui.maintenance_history_chart(self.bundle,ui.maintenance_outlook(self.bundle))
        values = [v for trace in fig.data if trace.type == 'box' for v in trace.y]
        self.assertEqual(len(values),6)
        self.assertNotIn(1000,values)
        self.assertEqual(list(fig.layout.xaxis.ticktext),['Sep','Oct'])

    def test_generic_month_negative_residual_and_completed_month(self):
        daily = [{'date':f'2026-04-{i:02}','actual_mcm_d':310.} for i in range(1,19)]
        d = production.diagnostics(320.,310.,'2026-04',[r['date'] for r in daily])
        b = forecast.discrepancy_bridge(d,daily,{'basis':'Explicit synthetic flat future path','remaining_net_rate_mcm_d':320.},maintenance_loss_mcm_d=2,field_revision_mcm_d=-3)
        self.assertAlmostEqual(b['unexplained_residual_mcm_d'],-10*18/30-2*12/30+3)
        self.assertIsNone(ui.bridge_chart(b))
        self.bundle['production']['diagnostics']['remaining_days']=0
        with patch('norway.ui.st.session_state',{}):
            controls=ui.forecast_draft(self.bundle)
            controls.update(maintenance_loss_share_pct=50.,additional_loss_mcm_d=5.)
            ui.maintenance_controls(self.bundle)
            self.assertIsNone(controls['maintenance_loss_share_pct'])
            self.assertEqual(controls['additional_loss_mcm_d'],0.)

    def test_optional_loss_control_updates_and_survives_widget_removal(self):
        script = '''import streamlit as st
from norway import ui
bundle = %r
page = st.selectbox('Page',['Production','Maintenance','Reviews'])
if page != 'Reviews':
    ui.maintenance_loss_control(bundle)
    result = ui.production_outlook(bundle)
    value=result['unexplained_residual_mcm_d']
    st.metric('Residual',f"{value:+.2f}" if value is not None else 'Incomplete')
''' % self.bundle
        at = AppTest.from_string(script).run(timeout=30)
        self.assertFalse(list(at.exception))
        self.assertEqual(at.metric[0].value,'+4.10')
        next(x for x in at.selectbox if x.label=='Forecast additional maintenance: gas-impact method').select('Effective loss share').run(timeout=30)
        at.number_input[0].set_value(50.).run(timeout=30)
        self.assertEqual(at.metric[0].value,'+4.10')
        at.selectbox[0].select('Reviews').run(timeout=30)
        at.selectbox[0].select('Maintenance').run(timeout=30)
        self.assertEqual(at.number_input[0].value,50.)
        self.assertEqual(at.metric[0].value,'+4.10')
        next(x for x in at.selectbox if x.label=='Forecast additional maintenance: gas-impact method').select('No loss selected').run(timeout=30)
        self.assertEqual(at.metric[0].value,'Incomplete')
        next(x for x in at.selectbox if x.label=='Forecast additional maintenance: gas-impact method').select('Effective loss share').run(timeout=30)
        self.assertEqual(at.number_input[0].value,50.)
        self.assertEqual(at.metric[0].value,'+4.10')
        self.assertFalse(list(at.exception))
