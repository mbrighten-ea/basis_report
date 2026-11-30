"""General recovery tests: no real field name drives a recommendation."""
from copy import deepcopy
import unittest
from norway import case_review, field_allocation, field_evidence, case_ui, field_scenarios, ui
from norway.tests.test_case_catalogue import example, run
from norway.tests import test_recovery_context as recovery_tests
from norway.tests.test_field_allocation import candidate, simulator


def recovery_example():
    e=recovery_tests.EstimatedRecoveryTests().evidence(estimate=5.)
    e[0]['profile_diagnostics']={'history':[
        {'month':'2026-10','cached_mcm_d':10.}, {'month':'2026-11','cached_mcm_d':9.9}]}
    return e


def with_controls(e,low=7.5,high=12.5):
    r=run(e)
    r['decision']['executable_control_range']={'minimum_forecast_mcm_d':low,'maximum_forecast_mcm_d':high,
        'software_minimum_mcm_d':7.5,'software_maximum_mcm_d':12.5,'legacy_continuity_fraction':.25}
    o={'scenario_available':True,'changes':[{}]}
    r['decision']['adjustment_ranges']=field_allocation.adjustment_ranges(e[0],r,o)
    return r,o


class RecoveryDecisionTests(unittest.TestCase):
    def test_dependent_dip_retains_recovery_and_optional_downside(self):
        for name in ('Unnamed satellite','Synthetic mature field'):
            e=recovery_example();e[0]['field']=name
            r,o=with_controls(e)
            self.assertEqual(r['decision']['suggested_change_mcm_d'],0.)
            self.assertTrue(r['generated_evidence']['recovery']['reasonable_workbook_recovery'])
            down=r['decision']['adjustment_ranges']['down']
            self.assertEqual(down['unbounded_case_mcm_d'],4.)
            persistence=next(c for c in down['options'] if c['case_id']=='completed-estimate-persistence')
            self.assertEqual(persistence['unbounded_forecast_mcm_d'],5.)
            self.assertEqual(down['change_mcm_d'],-2.5)
            self.assertIn('Software',down['binding_reason'])
            self.assertIsNone(down['physical_deliverability_limit'])
            auto,_=field_allocation.directional_cases(e[0],r,o,-1)
            self.assertNotIn('completed-estimate-persistence',[c['case_id'] for c in auto])

    def test_confirmed_delayed_or_limited_restart_and_structural_change(self):
        for evidence in ('delayed_restart_confirmed','limited_recovery_confirmed','structural_change'):
            e=recovery_example()
            e[3].append({'id':'dated-gas','published_at':'2026-10-20','effective_from':'2026-10-01',
                evidence:True,'scope':'licence-field gas','unit':'mcm/d','operating_case_mcm_d':8.,'source':'local operating capture'})
            r=run(e)
            self.assertEqual(r['decision']['suggested_forecast_mcm_d'],8.)
            self.assertEqual(r['decision']['suggested_change_mcm_d'],-2.)
            e[3][0]['scope']='host unavailable capacity'
            self.assertEqual(run(e)['decision']['suggested_change_mcm_d'],0.)

    def test_ended_interruption_and_schedule_end_do_not_imply_persistence(self):
        e=recovery_example()
        e[1]['operating_events']={'matching_events':[{'start':'2026-09-01','end_inclusive':'2026-09-24'}]}
        self.assertEqual(run(e)['decision']['suggested_change_mcm_d'],0.)
        e[3].append({'id':'returned','published_at':'2026-10-20','effective_from':'2026-10-01','recovery_supported':True})
        self.assertEqual(run(e)['decision']['suggested_change_mcm_d'],0.)

    def test_old_interruption_does_not_promote_current_formula_persistence(self):
        e=recovery_example()
        e[3].append({'id':'old','published_at':'2025-10-01','effective_from':'2025-09-01','interruption_period':'2025-09'})
        r,o=with_controls(e)
        self.assertFalse(r['generated_evidence']['recovery']['named_interruption_timing'])
        options,_=field_allocation.directional_cases(e[0],r,o,-1)
        self.assertNotIn('completed-estimate-persistence',[c['case_id'] for c in options])

    def test_scope_matched_operating_correction_outranks_optional_dip(self):
        e=recovery_example()
        e[3].append({'id':'current','published_at':'2026-10-20','effective_from':'2026-10-01',
            'delayed_restart_confirmed':True,'scope':'licence-field gas','unit':'mcm/d',
            'operating_case_mcm_d':8.,'source':'local gas update','interruption_period':'2026-09'})
        r,o=with_controls(e)
        choices,_=field_allocation.directional_cases(e[0],r,o,-1)
        self.assertEqual(choices[0]['case_id'],'structural-current')
        self.assertEqual(choices[0]['priority'],2)

    def test_long_decline_not_relabelled_recovery(self):
        e=example([20.-i*.2 for i in range(32)],13.)
        e[1].update(forecast_construction='generic production-age profile')
        r=run(e)
        self.assertEqual(r['generated_evidence']['operating']['operating_behaviour'],'persistent decline')
        self.assertFalse(r['generated_evidence']['recovery']['workbook_rebound'])
        self.assertEqual(r['decision']['suggested_change_mcm_d'],0.)

    def test_small_both_sided_options_and_target_independence(self):
        e=example([10.+(.1 if i%2 else -.1) for i in range(32)],10.)
        r,o=with_controls(e);original=deepcopy(r)
        ranges=r['decision']['adjustment_ranges']
        self.assertEqual(r['decision']['suggested_change_mcm_d'],0.)
        self.assertLess(ranges['down']['change_mcm_d'],0.)
        self.assertGreater(ranges['up']['change_mcm_d'],0.)
        for target in (None,-2.,0.,2.):
            first=field_allocation.rank([e[0]],[r],{'J':o},target)
            self.assertEqual(first,field_allocation.rank([e[0]],[r],{'J':o},target))
            self.assertEqual(r,original)
            self.assertEqual(first[1][0]['adjustment_ranges'],ranges)

    def test_unknown_endpoint_is_not_zero_and_evidence_bound_is_separate(self):
        e=example([10.]*32,10.);r,o=with_controls(e)
        self.assertIsNone(r['decision']['adjustment_ranges']['up']['change_mcm_d'])
        self.assertEqual(r['decision']['suggested_change_mcm_d'],0.)
        e=recovery_example();r,o=with_controls(e,low=9.)
        self.assertEqual(r['decision']['adjustment_ranges']['down']['change_mcm_d'],-1.)
        self.assertEqual(r['decision']['adjustment_ranges']['executable_control_range']['software_minimum_mcm_d'],7.5)
        unavailable=field_allocation.adjustment_ranges(e[0],r,{'scenario_available':False,'review_only':True})
        self.assertIsNone(unavailable['executable_control_range'])
        self.assertIsNone(unavailable['down']['scenario_editability_bound_mcm_d'])
        self.assertEqual(r['decision']['executable_control_range']['software_minimum_mcm_d'],7.5)

    def test_independent_endpoint_survives_a_narrower_software_control(self):
        e=recovery_example()
        e[3].append({'id':'restricted','published_at':'2026-10-20','effective_from':'2026-10-01',
            'delayed_restart_confirmed':True,'scope':'licence-field gas','unit':'mcm/d',
            'operating_case_mcm_d':6.,'source':'local dated gas update'})
        r,o=with_controls(e)
        down=r['decision']['adjustment_ranges']['down']
        self.assertEqual(down['evidence_supported_endpoint_mcm_d'],6.)
        self.assertEqual(down['scenario_editability_bound_mcm_d'],7.5)
        self.assertIsNone(down['physical_deliverability_limit'])
        self.assertFalse(any(c['case_id']=='structural-restricted' for c in down['options']))

    def test_optional_aggregate_attribution_and_shortfall(self):
        for target in (-.4,-1.):
            c=candidate(maximum=-.5,priority=4)
            p=field_allocation.allocate([c],target,simulator())
            self.assertAlmostEqual(p['optional_balancing_total_mcm_d'],p['recommended_total_mcm_d'])
            self.assertAlmostEqual(p['remaining_mcm_d'],target-p['recommended_total_mcm_d'])
            self.assertEqual(p['complete'],target==-.4)

    def test_optional_extension_does_not_relabel_an_earlier_supported_stage(self):
        supported=candidate(maximum=.2,priority=2)
        optional={**candidate(maximum=.6,priority=4),'case_id':'outer-sensitivity'}
        p=field_allocation.allocate([supported,optional],.5,simulator())
        self.assertAlmostEqual(p['recommended_total_mcm_d'],.5)
        self.assertAlmostEqual(p['optional_balancing_total_mcm_d'],.3)


class ChartAndTextTests(unittest.TestCase):
    def test_connected_estimated_segment_and_review_month_ranges(self):
        e=recovery_example();r,o=with_controls(e)
        fig=field_evidence.monthly_chart(e[0],'2026-10',r,9.,package_value=9.)
        traces={t.name:t for t in fig.data}
        provisional=traces['Workbook estimates']
        self.assertEqual(str(provisional.x[0])[:7],'2026-08')
        self.assertEqual(str(provisional.x[-1])[:7],'2026-09')
        self.assertEqual(provisional.line.dash,'dash')
        self.assertEqual(provisional.marker.symbol,'circle-open')
        self.assertIn('Estimated | Based on workbook formula',provisional.customdata[-1])
        span=traces['Conditional scenario range']
        self.assertEqual(span.error_y.arrayminus[0],2.5)
        self.assertEqual(span.error_y.array[0],0.)
        self.assertEqual(len(span.x),1)
        suggested=traces['Suggested scenario \u00b7 optional balancing']
        selected=traces['Selected adjusted forecast']
        self.assertEqual(list(suggested.y),[9.,9.9])
        self.assertEqual(list(selected.y),[9.,9.9])
        self.assertEqual(suggested.line.color,ui.GREEN)
        self.assertEqual(selected.line.color,ui.RED)
        self.assertEqual(list(traces['Workbook forecast'].y),[10.,9.9])
        self.assertIn('Independent field view',traces['Workbook forecast'].customdata[0])
        self.assertFalse(any('Selected adjusted forecast' in t.name for t in field_evidence.monthly_chart(e[0],'2026-10',r).data))

    def test_both_overlay_ends_and_absent_range(self):
        e=example([9.9,10.1]*16,10.);e[0]['profile_diagnostics']={'history':[]}
        r,o=with_controls(e)
        span=next(t for t in field_evidence.monthly_chart(e[0],'2026-10',r).data if t.name=='Conditional scenario range')
        self.assertGreater(span.error_y.array[0],0.);self.assertGreater(span.error_y.arrayminus[0],0.)
        r['decision']['adjustment_ranges']={}
        self.assertFalse(any(t.name=='Conditional scenario range' for t in field_evidence.monthly_chart(e[0],'2026-10',r).data))

    def test_four_short_sections_with_no_internal_dump(self):
        e=recovery_example();r,o=with_controls(e)
        sections=case_ui.explanation_sections(e[0],r,'2026-10',9.7)
        self.assertEqual(list(sections),['Workbook forecast','Why might it change?','Reasonable adjustment range','Your selection'])
        text=' '.join(sections.values())
        for forbidden in ('package','comparable references','specialised construction','windows agree','executable scope exhausted','J100','YEAR(','source vintage'):
            self.assertNotIn(forbidden,text)
        self.assertIn('estimated from the workbook formula',text)
        self.assertIn('best-supported field view',text)
        self.assertIn('not a verified physical maximum',text)
        self.assertIn('-0.3000',sections['Your selection'])
        self.assertIn('Not included',case_ui.explanation_sections(e[0],r,'2026-10')['Your selection'])
