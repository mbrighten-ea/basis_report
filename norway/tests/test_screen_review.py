"""Decision-screen contracts: units, source provenance and material actions."""
from copy import deepcopy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from norway import field_allocation, field_evidence, field_scenarios, ui
from norway.tests import test_calendar_reconciliation as calendar_tests
from norway.tests.test_field_allocation import candidate, simulator, ranked_example
from norway.tests.test_field_workflow import model_for
from norway.tests.test_candidates import fixture


class ScreenReviewTests(unittest.TestCase):
    def setUp(self):
        self.calendar=calendar_tests.CalendarOutlookTests()
        self.calendar.setUp()

    def test_four_traces_even_with_selected_and_recommended_scenarios(self):
        r=self.calendar.calc()
        fig=ui.production_chart([],r['scenario_outlook'],self.calendar.d['forecast_mcm_d'],show_scenario=True,
            recommended_package={'selected_forecasts':{'A':1.},'recommended_total_mcm_d':-.5},
            simulation={'field_assumptions':[{'column':'A'}],'gassco_change_mcm_d':-.3})
        # Spec: the workbook with selected fields is shown separately when the
        # selection changes the total (-0.3 here); recommendations add no trace.
        self.assertEqual([t.name for t in fig.data],['Daily production','MTD average','Workbook forecast',
            'Required remaining rate',ui.FIELD_SCENARIO_LABEL])
        self.assertEqual([t.line.color for t in fig.data],[ui.NAVY,ui.BLUE,ui.BLUE,ui.NAVY,ui.ADJUSTED])
        self.assertEqual([t.line.dash or 'solid' for t in fig.data],['solid','solid','dash','dot','dashdot'])
        self.assertEqual([len(t.x) for t in fig.data],[2,2,2,28,2])
        self.assertAlmostEqual(fig.data[4].y[0],self.calendar.d['forecast_mcm_d']-.3)
        self.assertIn('full-month average',fig.data[2].hovertemplate)
        self.assertTrue(all(t.showlegend is not False for t in fig.data))

    def test_default_monthly_waterfall_units_values_alignment(self):
        r=self.calendar.calc()
        fig=ui.bridge_chart(r);waterfall=fig.data[0]
        self.assertEqual(list(fig.layout.xaxis.ticktext),['Realised<br>days','Incremental<br>known maintenance',
            'Unplanned<br>maintenance','Required<br>adjustment'])
        self.assertEqual(list(waterfall.x),list(fig.layout.xaxis.tickvals))
        self.assertEqual(list(waterfall.measure),['relative']*3+['total'])
        for got,want in zip(waterfall.y,[.621660026614677*2/30,0.,-1.520924652777778,0.]):
            self.assertAlmostEqual(got,want)
        self.assertAlmostEqual(sum(waterfall.y),r['remaining_difference_mcm_d'])
        self.assertFalse(fig.layout.annotations)
        self.assertIn('Full-month',fig.layout.yaxis.title.text)

    def test_known_zero_selection_is_not_physical_zero_and_recovery_has_own_basis(self):
        text=' '.join(ui.maintenance_status(self.calendar.calc()))
        self.assertIn('Recovery already in Excel: +16.07',text)
        self.assertIn('remaining-day rate versus elapsed days',text)
        self.assertIn('Extra known effect not in Excel: Not determined',text)
        selection={'baseline':'workbook_calendar','baseline_reconciled':True,'overlap_reconciled':True,
            'basis':'Synthetic deliberately selected zero, physical mapping still unresolved',
            'change_mcm_d':0.,'start':'2026-11-03','end':'2026-11-30'}
        r=self.calendar.calc(known_maintenance_change=selection)
        self.assertIn('Extra adjustment selected: +0.00',' '.join(ui.maintenance_status(r)))
        self.assertEqual(len(ui.bridge_chart(r).data[0].x),4)
        self.assertIsNone(r['unmatched_known_incremental_production_change_mcm_d'])

    def test_loss_share_bridges_reconcile_without_field_edits(self):
        for share in (0.,50.,100.):
            r=self.calendar.calc(maintenance_loss_share_pct=share)
            self.assertAlmostEqual(sum(ui.bridge_chart(r).data[0].y),r['remaining_difference_mcm_d'])

    def test_selected_field_sign_closes_gap_without_changing_outlook(self):
        baseline=self.calendar.calc()
        for selected in (0.,-.6,.2):
            r=deepcopy(baseline)
            r['proposed_field_revision_mcm_d']=selected
            r['unexplained_residual_mcm_d']=r['remaining_difference_mcm_d']-selected
            steps=ui.bridge_steps(r)
            self.assertAlmostEqual(steps[-1]['display_mcm_d'],baseline['remaining_difference_mcm_d'])
            self.assertAlmostEqual(r['unexplained_residual_mcm_d'],baseline['remaining_difference_mcm_d']-selected)
            self.assertEqual(r['scenario_outlook'],baseline['scenario_outlook'])

    def test_known_curve_excludes_future_unknown_loss_and_field_choices(self):
        original=self.calendar.calc()
        changed=self.calendar.calc(maintenance_loss_share_pct=100.)
        curves=[ui.production_chart([],r['scenario_outlook'],self.calendar.d['forecast_mcm_d']).data[-1] for r in (original,changed)]
        self.assertEqual(curves[0].y,curves[1].y)
        self.assertEqual(str(curves[0].x[0])[:10],'2026-11-03')
        self.assertIn('Requirement, not a prediction',curves[0].hovertemplate)
        partial=deepcopy(original['scenario_outlook'])
        partial['workbook_expected_daily_mcm_d'].pop('2026-11-04')
        chart=ui.production_chart([],partial,self.calendar.d['forecast_mcm_d'])
        self.assertEqual(chart.data[-1].y,curves[0].y)
        self.assertFalse(chart.data[-1].connectgaps)
        self.assertEqual(chart.layout.meta['required_remaining_rate_mcm_d'],ui.production_required_rate(partial,self.calendar.d['forecast_mcm_d']))

    def test_known_curve_uses_each_month_and_future_window(self):
        from norway.tests.test_production_chart import synthetic
        for month,n in (('2024-02',2),('2026-04',18),('2026-12',30)):
            _,daily,e=synthetic(month,n)
            e['workbook_expected_daily_mcm_d']={month+f'-{i:02}':300.+(i%3) for i in range(1,e['inputs']['calendar_days']+1)}
            fig=ui.production_chart(daily,e,300.)
            future=fig.data[-1]
            self.assertEqual([str(x)[:10] for x in future.x],e['inputs']['remaining_dates'])
            self.assertEqual(list(future.y),[ui.production_required_rate(e,300.)]*len(e['inputs']['remaining_dates']))

    def test_inspect_callback_uses_stable_source_row_and_preserves_draft(self):
        from norway import production_page
        draft={'field_choices':{'CO':{'include':True,'forecast':.7}},'field_search':'Draugen'}
        state={'click':{'row':1,'label':'Inspect'},'scenario_drafts':{'scope':draft}}
        with patch.object(production_page.st,'session_state',state),patch.object(production_page.st,'switch_page') as switch:
            production_page.inspect_field('click',['FU','CO'])
            self.assertEqual(state['inspection_column'],'CO')
            self.assertEqual(state['_inspect_field'],'CO')
            self.assertIs(state['scenario_drafts']['scope'],draft)
            switch.assert_called_once_with(str(ui.ROOT/'norway/fields_page.py'))

    def test_minimum_uses_unrounded_values_and_preserves_honest_gap(self):
        self.assertFalse(field_allocation.actionable(.0499))
        self.assertFalse(field_allocation.actionable(-.049999999))
        self.assertTrue(field_allocation.actionable(.05))
        self.assertTrue(field_allocation.actionable(-.05))
        for sign in (-1,1):
            p=field_allocation.allocate([candidate('A',sign*.0499),candidate('B',sign*.2)],sign*.23,simulator())
            self.assertNotIn('A',p['selected_forecasts'])
            self.assertAlmostEqual(p['recommended_total_mcm_d'],sign*.2)
            self.assertAlmostEqual(p['remaining_mcm_d'],sign*.03)
            self.assertTrue(all(abs(a['change_mcm_d'])>=.05 for a in p['allocations'].values()))
            self.assertEqual(p['simulation'],simulator()(p['selected_forecasts']))
        manual=field_allocation.allocate([candidate('B',.2)],.23,simulator(),pinned={'A':5.03})
        self.assertAlmostEqual(manual['recommended_total_mcm_d'],.23)

    def test_rank_filters_small_suggestion_without_destroying_ranges(self):
        field,record,option=ranked_example('small',forecast=9.98)
        ranked,rows=field_allocation.rank([field],[record],{'small':option},-.2)
        self.assertTrue(all(abs(c['suggested_change_mcm_d'])>=.05 for c in ranked))
        self.assertEqual(rows[0]['adjustment_ranges'],field_allocation.adjustment_ranges(field,record,option))

    def test_independent_small_action_filtered_manual_scenario_still_allowed(self):
        model,bundle,books,options=model_for(fixture(values=(6.,)))
        record=bundle['production']['field_reviews'][0]
        case=deepcopy(record['decision']['cases'][0])
        case.update(id='small-independent',forecast_mcm_d=6.0499,allocation_eligible=True)
        record['decision']['cases'].append(case)
        record['decision'].update(selected_case=case['id'],suggested_change_mcm_d=.0499,suggested_forecast_mcm_d=6.0499)
        package=field_scenarios._calculate_package(bundle,books,0.,(),())
        self.assertFalse(package['independent_forecasts'])
        self.assertEqual(package['recommended_total_mcm_d'],0.)
        field_scenarios.editor_changes(model,['J'],{0:{'Change':-.03,'Apply':True}})
        self.assertTrue(field_scenarios.update(model,bundle,books,options))
        self.assertAlmostEqual(model['simulation']['gassco_change_mcm_d'],-.03)

    def test_draugen_august_reported_and_formula_estimates_join_to_forecast(self):
        path=Path(__file__).resolve().parents[2]/'outputs/norway_review/calendar-reconciliation_20261102-01/final-bundle.json'
        if not path.is_file():self.skipTest('Saved current-source November evidence absent')
        b=json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(b['sources']['production']['sha256'],'a943ea6012687e2bd6644f62e690e96b5f8e69fc1c76f5c3a9c101faa1108e89')
        field=next(f for f in b['production']['field_registry'] if f['field']=='DRAUGEN')
        source=field['case_review']['generated_evidence']['source']
        calendar=b['maintenance']['workbook_calendar']
        for day,rate in ((3,334.9783399733853),(4,339.4033399733853),(24,333.1033399733853),(25,337.3033399733853),(26,339.4033399733853)):
            self.assertAlmostEqual(calendar['daily_mcm_d'][f'2026-11-{day:02}'],rate)
        self.assertAlmostEqual(sum(calendar['daily_mcm_d'].values())/30,337.87417330671866)
        aug=next(p for p in source['history'] if p['month']=='2026-08')
        self.assertEqual(aug['volume_bcm'],.020893)
        self.assertAlmostEqual(aug['mcm_d'],.020893*1000/31)
        self.assertEqual(aug['source_cells'],['NPD_raw!AB445'])
        self.assertTrue(aug['independent_observation'])
        self.assertEqual([p['month'] for p in source['estimated_history']],['2026-09','2026-10'])
        self.assertTrue(all(p['original_formula'] and not p['independent_observation'] for p in source['estimated_history']))
        chart=field_evidence.monthly_chart(field,'2026-11',field['case_review'])
        traces={t.name:t for t in chart.data}
        estimated=traces['Workbook estimates']
        self.assertEqual(estimated.line.dash,'dash')
        self.assertEqual(estimated.marker.symbol,'circle-open')
        self.assertEqual(str(estimated.x[0])[:7],'2026-08')
        join=traces['Transition to forecast']
        self.assertEqual([str(x)[:7] for x in join.x],['2026-10','2026-11'])
        self.assertEqual(join.line.dash,'dash');self.assertFalse(join.showlegend)
        self.assertEqual(traces['Workbook forecast'].line.color,ui.BLUE)
        bars=field_evidence.supporting_chart(field['case_review'])
        self.assertEqual(bars.data[0].marker.color,ui.BLUE)
        self.assertEqual(bars.data[0].textposition,'outside')
        self.assertTrue(all(shape.line.color==ui.NAVY for shape in bars.layout.shapes))


if __name__=='__main__':unittest.main()
