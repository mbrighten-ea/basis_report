"""Dated volume accounting; none of an observed rate error is projected forward."""
from report_outputs import temporary_directory
from copy import deepcopy
import statistics
import unittest

from norway import forecast, production, ui


def flat_calendar(d):
    """Explicit synthetic input for unit tests; never used for private workbooks."""
    month=d['data_as_of'][:7]
    return {'version':'synthetic-flat','mapped_fields':1,'basis':'Synthetic flat workbook daily path',
        'daily_mcm_d':{month+f'-{i:02}':d['forecast_mcm_d'] for i in range(1,d['days_in_month']+1)}}


def dated_scenario(d,daily,assumptions,risk,controls,*args,**kwargs):
    kwargs.setdefault('workbook_calendar',flat_calendar(d))
    return forecast.practical_reconciliation(d,daily,assumptions,risk,controls,*args,**kwargs)


class MaintenanceResidualTests(unittest.TestCase):
    def case(self, values=(322.,322.89,327.39), capacity=3.3043695987654322, edit=0., known=0., prior=None):
        n=len(values)
        baseline=337.87417330671866
        early=338.15417330671863
        profile={f'2026-11-{d:02}':early if d<=3 else (baseline*30-early*3)/27 for d in range(1,31)}
        daily=[{'date':f'2026-11-{d:02}','actual_mcm_d':v} for d,v in enumerate(values,1)]
        d=production.diagnostics(baseline,statistics.mean(values),'2026-11',[r['date'] for r in daily])
        risk={'supported':capacity is not None,'central_remaining_mcm_d':capacity}
        controls=forecast.standard_maintenance({},d,risk)['controls']
        if prior:
            controls.update(maintenance_impact_method='Direct production loss',maintenance_direct_loss_mcm_d=prior['gas_rate'],
                maintenance_prior_sensitivity=prior)
        controls['known_maintenance_change']={'baseline':'workbook_calendar','baseline_reconciled':True,
            'overlap_reconciled':True,'change_mcm_d':known,'basis':'Explicit synthetic net gas change excluding embedded maintenance',
            'start':f'2026-11-{n+1:02}','end':'2026-11-30'}
        calendar={'version':'test','mapped_fields':1,'basis':'Synthetic exact monthly baseline','daily_mcm_d':profile}
        result=forecast.practical_reconciliation(d,daily,{},risk,controls,edit,workbook_calendar=calendar)
        return result,profile,daily

    def test_three_elapsed_days_have_only_one_tenth_of_the_rate_difference(self):
        r,p,a=self.case()
        rate=statistics.mean(v['actual_mcm_d']-p[v['date']] for v in a)
        realised=sum(v['actual_mcm_d']-p[v['date']] for v in a)/30
        self.assertAlmostEqual(rate,-14.0608399733853)
        self.assertAlmostEqual(realised,-1.40608399733853)
        self.assertAlmostEqual(r['calendar_comparison']['observed_full_month_effect_mcm_d'],realised)
        loss=3.3043695987654322*.5*27/30
        self.assertAlmostEqual(r['remaining_difference_mcm_d'],realised-loss)
        independently=(sum(v['actual_mcm_d'] for v in a)+sum(p[d]-3.3043695987654322*.5 for d in p if d>'2026-11-03'))/30
        self.assertAlmostEqual(r['scenario_outlook']['expected_month_end_mcm_d'],independently)
        self.assertNotIn('operating_persistence_full_month_effect_mcm_d',r['calendar_comparison'])
        self.assertNotIn('operating_deviation_persistence',r['recommendation_context'])

    def test_zero_partial_and_over_allocation_do_not_change_the_physical_outlook(self):
        base,_,_=self.case()
        for edit in (0.,-1.,-5.):
            result,_,_=self.case(edit=edit)
            self.assertEqual(base['scenario_outlook'],result['scenario_outlook'])
            self.assertAlmostEqual(result['unexplained_residual_mcm_d'],base['remaining_difference_mcm_d']-edit)

    def test_future_known_and_unknown_are_separate_monthly_weighted_effects(self):
        base,_,_=self.case()
        revised,_,_=self.case(known=-2.)
        self.assertAlmostEqual(revised['remaining_difference_mcm_d']-base['remaining_difference_mcm_d'],-2.*27/30)
        self.assertEqual(revised['scenario_outlook']['confirmed_volume_mcm'],sum((322.,322.89,327.39)))
        self.assertAlmostEqual(revised['extra_unplanned_risk_full_month_change_mcm_d'],base['extra_unplanned_risk_full_month_change_mcm_d'])
        self.assertEqual(len(ui.bridge_steps(revised)),4)

    def test_missing_risk_has_no_complete_outlook_requirement_or_residual(self):
        result,_,_=self.case(capacity=None)
        self.assertFalse(result['complete'])
        self.assertIsNone(result['scenario_outlook']['expected_month_end_mcm_d'])
        self.assertIsNone(result['remaining_difference_mcm_d'])
        self.assertIsNone(result['unexplained_residual_mcm_d'])
        self.assertFalse(result['recommendation_context']['automatic_balancing_allowed'])

    def test_no_implicit_future_baseline_can_come_from_observations(self):
        _,_,daily=self.case()
        d=production.diagnostics(337.87417330671866,324.0933333333333,'2026-11',[r['date'] for r in daily])
        result=forecast.month_end(d,daily)
        self.assertIsNone(result['expected_month_end_mcm_d'])
        self.assertNotEqual(result['baseline']['remaining_net_rate_mcm_d'],d['actual_mtd_mcm_d'])

    def test_prior_risk_is_a_dated_sensitivity_and_never_a_complete_target(self):
        prior={'as_of':'2026-11-02','remaining_days':28,'gas_rate':1.6295621279761905,
            'source_run_id':'synthetic prior vintage'}
        result,_,_=self.case(capacity=None,prior=prior)
        self.assertFalse(result['complete'])
        self.assertIsNone(result['remaining_difference_mcm_d'])
        self.assertIsNone(result['scenario_outlook']['expected_month_end_mcm_d'])
        self.assertAlmostEqual(result['extra_unplanned_risk_full_month_change_mcm_d'],-prior['gas_rate']*27/30)
        self.assertTrue(any('Prior risk sensitivity' in s for s in result['unresolved_components']))

    def test_frozen_two_day_inputs_are_recalculated_without_the_historical_term(self):
        from norway.tests.test_calendar_reconciliation import CalendarOutlookTests
        fixture=CalendarOutlookTests();fixture.setUp()
        r=fixture.calc()
        realised=sum(v['actual_mcm_d']-fixture.c['daily_mcm_d'][v['date']] for v in fixture.daily)/30
        self.assertAlmostEqual(r['remaining_difference_mcm_d'],realised-3.259124255952381*.5*28/30)
        self.assertAlmostEqual(r['remaining_difference_mcm_d'],-1.479480651003466)

    def test_risk_retry_changes_assessment_with_the_same_actuals_capture(self):
        import json
        from unittest.mock import patch
        from norway import production_actuals as actuals
        from norway.tests.test_production_actuals import SOURCE,response,NOW
        from norway.tests.test_maintenance_forecast import sample
        from norway.workbooks import ROOT
        path=ROOT/'outputs/norway_review/screen-review_20261102-01/final-bundle.json'
        if not path.exists():self.skipTest('Frozen local review absent')
        bundle=json.loads(path.read_text(encoding='utf-8'))
        snapshot=actuals.normalize(response({'2026-11-01':322.,'2026-11-02':322.89,'2026-11-03':327.39}),SOURCE,'2026-11',NOW)
        missing=actuals.attach(bundle,snapshot,maintenance_history={'samples':[]})
        evidence={'samples':[sample(y,11,2.,3.,remaining=27) for y in range(2021,2026)]}
        loaded=actuals.attach(bundle,snapshot,maintenance_history=evidence)
        self.assertNotEqual(missing['run_id'],loaded['run_id'])
        self.assertEqual(missing['sources'],loaded['sources'])
        self.assertEqual(missing['maintenance']['workbook_calendar'],loaded['maintenance']['workbook_calendar'])
        self.assertEqual(missing['actuals_snapshot'],loaded['actuals_snapshot'])
        loaded['run_id']=missing['run_id']  # Evidence identity also protects caller-held run IDs.
        with patch('norway.ui.st.session_state',{}):
            self.assertFalse(ui.maintenance_outlook(missing)['new_unplanned']['supported'])
            self.assertTrue(ui.maintenance_outlook(loaded)['new_unplanned']['supported'])
        self.assertNotIn('operating_deviation_persistence',json.dumps(loaded))
        self.assertNotIn('operating_persistence_full_month_effect_mcm_d',json.dumps(loaded))
        self.assertEqual(loaded['maintenance']['selected_scenario']['production_outlook'],
            loaded['production']['conditional_forecast'])

    def test_saved_daily_profile_requires_a_unique_embedded_mean_match(self):
        import json,hashlib,tempfile
        from pathlib import Path
        from norway import maintenance,workbook_calendar
        from norway.workbooks import ROOT,state_path
        from norway.tests.test_calendar_reconciliation import synthetic_calendar
        points=[6.]*2+[0.]*28
        book,evidence=synthetic_calendar(points)
        original=workbook_calendar.reconstruct(book,100,evidence,100.)
        evidence['as_of']='2026-11-02'
        evidence['daily_model_profiles'][0]['profile_mcm_d']=[1.]*30
        evidence['workbook_calendar']=workbook_calendar.reconstruct(book,100,evidence,100.)
        unchanged=deepcopy(evidence)
        identity={'reader':maintenance.SCHEMA,'kind':'daily','month':'2026-11','as_of_day':'2026-11-02'}
        sid=evidence['daily_model_profiles'][0]['sid']
        with temporary_directory('norway') as tmp:
            folder=state_path(tmp)/'source_cache/operational'/hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
            folder.mkdir(parents=True)
            def capture(name,values):
                record={'identity':identity,'retrieved_at':name,'data':{'records':{
                    sid:{'points':dict(zip(maintenance.calendar_dates('2026-11'),values))}}}}
                (folder/(name+'.json')).write_text(json.dumps(record),encoding='utf-8')
            capture('original',points);capture('revised',[1.]*30)
            recovered=workbook_calendar.recover_embedded(tmp,book,100,evidence,100.)
            self.assertEqual(recovered['daily_mcm_d'],original['daily_mcm_d'])
            self.assertEqual(recovered['mapped_fields'],1)
            capture('ambiguous',[0.]*2+[6.]*2+[0.]*26)
            unresolved=workbook_calendar.recover_embedded(tmp,book,100,evidence,100.)
            self.assertEqual(unresolved['mapped_fields'],0)
        self.assertEqual(evidence,unchanged)

    def test_new_live_horizon_attempts_once_and_navigation_does_not_read(self):
        import json
        from unittest.mock import patch
        from norway import production_actuals as actuals,ui_session,sources
        from norway.tests.test_production_actuals import response,NOW
        from norway.tests.test_maintenance_forecast import sample
        from norway.workbooks import ROOT
        path=ROOT/'outputs/norway_review/screen-review_20261102-01/final-bundle.json'
        if not path.exists():self.skipTest('Frozen local review absent')
        bundle=json.loads(path.read_text(encoding='utf-8'));bundle['embedded_calendar_checked']=True
        # Isolate horizon/provider I/O: supply the local audit from this fixture's
        # recorded Tracking points, rather than opening a placeholder state path.
        from norway.mtd_reconciliation import tracking_assessment
        bundle['production']['mtd_reconciliation']['tracking_actuals']=tracking_assessment(bundle['production']['daily_comparison'])
        snapshot=actuals.normalize(response({'2026-11-01':322.,'2026-11-02':322.89,'2026-11-03':327.39},source=actuals.NATIONAL_SOURCE),actuals.NATIONAL_SOURCE,'2026-11',NOW)
        result={'snapshot':snapshot,'status':'updated'}
        history={'samples':[sample(y,11,2.,3.,remaining=27) for y in range(2021,2026)]}
        policies=[]
        def read(*args):
            self.assertEqual(args[1:],('2026-11','2026-11-03',27))
            policies.append(sources.network_allowed())
            return history if policies[-1] else {'samples':[]}
        session={}
        # Field actuals are a separate provider read with their own tests; stub
        # them so this test isolates the national horizon and history reads.
        field_reads=[]
        def field_context(session,state,bundle,force=False):
            field_reads.append(force);return bundle
        with patch('norway.production_actuals.session_actuals',return_value=result),\
                patch('norway.field_actuals.context',side_effect=field_context),\
                patch('norway.maintenance.historical_forecast_data',side_effect=read),sources.read_policy(True):
            updated,_=ui_session.actuals_context(session,'unused isolated path',bundle)
            for _ in range(3):updated,_=ui_session.actuals_context(session,'unused isolated path',updated)
        self.assertEqual(policies,[False,True])
        self.assertTrue(field_reads)
        self.assertFalse(any(field_reads))  # navigation never forces a field refresh
        self.assertEqual(len(session['actuals_risk_attempts']),1)


if __name__=='__main__':
    unittest.main()
