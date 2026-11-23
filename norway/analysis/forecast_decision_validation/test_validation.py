"""Focused arithmetic, source timing, allocation and export checks; no providers."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
import argparse
import json
import statistics
import unittest
from html.parser import HTMLParser

import run
from norway import forecast, maintenance_forecast

OUTPUT=run.ROOT/'outputs/norway_review/forecast-decision-validation_20261103-01'


class Validation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r=run.read_json(OUTPUT/'analysis.json')

    def test_matching_source_and_november_anchors(self):
        a=self.r['anchors']
        expected={'workbook':337.87417330671866,'comparable_workbook':322.8783399733853,
            'embedded_release_remaining_rate':16.06696428571421,
            'unknown_full_month':-1.520924652777778,'conditional':336.9749086805554,
            'target':-.8992646261632444}
        self.assertEqual(self.r['identity']['sources']['production']['sha256'],
            'a943ea6012687e2bd6644f62e690e96b5f8e69fc1c76f5c3a9c101faa1108e89')
        for key,value in expected.items():self.assertAlmostEqual(a[key],value,places=9)

    def test_daily_mean_and_five_dated_anchors(self):
        daily={r['date']:r for r in self.r['daily']}
        self.assertEqual(len(daily),30)
        self.assertAlmostEqual(statistics.mean(r['workbook_implied_net_mcm_d'] for r in daily.values()),self.r['anchors']['workbook'],places=10)
        for day,value in ((3,334.9783399733853),(4,339.4033399733853),(24,333.1033399733853),
                          (25,337.3033399733853),(26,339.4033399733853)):
            self.assertAlmostEqual(daily[f'2026-11-{day:02}']['workbook_implied_net_mcm_d'],value,places=9)
        self.assertEqual([r['reported_national_mcm_d'] for r in self.r['daily'][:2]],[322.,325.])
        self.assertTrue(all(r['reported_national_mcm_d'] is None for r in self.r['daily'][2:]))

    def test_volume_weighting_and_signed_bridge(self):
        a=self.r['anchors']; b=self.r['bridge']
        expected=(322+325+28*(a['remaining_workbook']+a['comparable_deviation']-.5*a['risk_capacity_remaining']))/30
        self.assertAlmostEqual(expected,a['conditional'],places=10)
        self.assertAlmostEqual(sum(v for k,v in b.items() if k!='target'),a['target'],places=10)
        self.assertNotAlmostEqual(b['calendar'],a['embedded_release_remaining_rate'],places=3)

    def test_selected_signs_and_no_double_loss(self):
        target=self.r['anchors']['target']
        for selected,expected in ((-.6,-.2992646261632444),(.2,-1.0992646261632444),(0.,target)):
            self.assertAlmostEqual(target-selected,expected,places=10)
            self.assertAlmostEqual(target+(-selected),expected,places=10)
        for package in self.r['packages']:
            self.assertAlmostEqual(package['conditional_outlook_mcm_d'],self.r['anchors']['conditional'],places=12)
            self.assertAlmostEqual(package['conditional_target_mcm_d']-package['signed_net_change_mcm_d'],package['unallocated_residual_mcm_d'],places=12)
            self.assertAlmostEqual(self.r['anchors']['workbook']+package['signed_net_change_mcm_d'],package['revised_workbook_mcm_d'],places=10)

    def test_threshold_is_unrounded_and_not_physical(self):
        for value in (.0499,-.0499,0.):self.assertFalse(run.actionable(value))
        for value in (.05,-.05,.05001):self.assertTrue(run.actionable(value))
        fields=[f for f in self.r['fields'] if f['package_change_mcm_d']]
        self.assertEqual(len(fields),7)
        self.assertTrue(all(run.actionable(f['package_change_mcm_d']) for f in fields))
        package=next(p for p in self.r['packages'] if p['fields']==7)
        self.assertAlmostEqual(sum(f['package_change_mcm_d'] for f in fields),package['signed_net_change_mcm_d'],places=10)

    def test_independent_opposite_sign_and_honest_remainder(self):
        duva=next(f for f in self.r['fields'] if f['column']=='FU')
        self.assertGreater(duva['independent_change_mcm_d'],0)
        independent=next(p for p in self.r['packages'] if p['package']=='Independent Duva only')
        self.assertLess(independent['unallocated_residual_mcm_d'],-1.)
        nonzero=next(p for p in self.r['packages'] if p['fields']==3)
        self.assertAlmostEqual(nonzero['unallocated_residual_mcm_d'],-.8169504783284651,places=10)

    def test_risk_estimators_are_alternatives(self):
        self.assertEqual(run.choose_risk(self.r['risk'])['sample_count'],16)
        self.assertEqual(run.choose_risk(self.r['risk'],'net_revisions')['sample_count'],5)
        with self.assertRaises(ValueError):run.choose_risk(self.r['risk'],'sum')
        a=self.r['anchors']
        self.assertAlmostEqual(-a['risk_capacity_remaining']*.5*28/30,a['unknown_full_month'],places=12)

    def test_asof_training_and_capture_exclusion(self):
        self.assertTrue(self.r['capacity_validation']['all_training_outcomes_precede_origin'])
        for path,record in self.r['capture_reads'].items():
            self.assertLessEqual(record['captured_at'],run.CAPTURE_CEILING)
        for item in self.r['later_capture_comparison']:
            self.assertGreater(item['later_capture'],run.CAPTURE_CEILING)
        samples=self.r['risk']['new_unplanned']['samples']
        future={**samples[0],'outcome_cutoff':'2027-01-01T00:00:00'}
        eligible=maintenance_forecast.eligible(samples+[future],'2026-11-02T23:59:59',11,28,'Same season','new_unplanned_remaining_mcm_d')
        self.assertEqual(len(eligible),16)
        self.assertNotIn(future,eligible)

    def test_event_family_overlap_and_disclosure(self):
        def event(identity,rate,publication):
            return {'event_id':identity,'asset':'A','revision':1,'classification':'unplanned',
                'publication_at':publication,'daily_unavailable_mcm_d':{'2026-11-03':rate}}
        known=event('2026-1',4.,'2026-11-01T00:00:00+00:00')
        new=event('2026-2',10.,'2026-11-03T00:00:00+00:00')
        overlap=event('2026-2-B',8.,'2026-11-03T01:00:00+00:00')
        before={'events':[known],'cutoff':'2026-11-02T23:59:59','catalogue_complete':True,'row_count':1}
        after={'events':[known,new,overlap],'cutoff':'2026-12-07T23:59:59','catalogue_complete':True,'row_count':3}
        classified=maintenance_forecast.classified_additions(before,after,'2026-11',2,True)
        self.assertAlmostEqual(classified['lower_remaining_mcm_d'],6/28)
        before['events']=[new]
        with self.assertRaises(ValueError):maintenance_forecast.classified_additions(before,after,'2026-11',2,True)

    def test_embedded_known_loss_not_subtracted_twice(self):
        diagnostics={'data_as_of':'2026-11-02','remaining_days':28,'actual_mtd_mcm_d':100.,
            'days_in_month':30,'elapsed_days':2,'complete_daily_coverage':True,'forecast_mcm_d':100.}
        daily=[{'date':'2026-11-01','actual_mcm_d':100.},{'date':'2026-11-02','actual_mcm_d':100.}]
        with self.assertRaisesRegex(ValueError,'deducted again'):
            forecast.month_end(diagnostics,daily,{'remaining_net_rate_mcm_d':100.,'basis':'Already net',
                'embedded_daily_production_loss_mcm_d':{'2026-11-03':5.}})
        result=forecast.month_end(diagnostics,daily,{'remaining_net_rate_mcm_d':100.,'basis':'Already net'})
        self.assertEqual(result['expected_month_end_mcm_d'],100.)
        # Smaller manual changes remain valid; recommendation threshold is not a model bound.
        small=forecast.month_end(diagnostics,daily,{'remaining_net_rate_mcm_d':100.01,'basis':'Manual sensitivity'})
        self.assertGreater(small['expected_month_end_mcm_d'],100.)

    def test_recovery_and_loss_sensitivities(self):
        cases=self.r['scenarios']
        zero=next(c for c in cases if c.get('recovery')==0.)
        half=next(c for c in cases if c.get('recovery')==.5)
        self.assertAlmostEqual(zero['forecast_mcm_d'],321.9790753472222,places=9)
        self.assertAlmostEqual(half['forecast_mcm_d'],329.47699201388883,places=9)
        for persistence in (0.,.5,1.):
            group=[c for c in cases if c.get('persistence')==persistence and c.get('recovery')==1.]
            self.assertEqual(len(group),5)
            self.assertTrue(all(a['forecast_mcm_d']>b['forecast_mcm_d'] for a,b in zip(group,group[1:])))

    def test_unknown_site_effects_are_missing(self):
        self.assertEqual(len(self.r['event_audit']),11)
        self.assertEqual(len(self.r['site_priorities']),8)
        self.assertTrue(all(e['incremental_physical_loss_mcm_d'] is None for e in self.r['event_audit']))
        direct=[m for m in self.r['mapping'] if m.get('embedding')=='direct' and m['quantified']]
        self.assertEqual(len(direct),16)

    def test_draugen_source_provenance(self):
        points=[p for p in self.r['observations'] if p['column']=='CO']
        august=next(p for p in points if p['month']=='2026-08')
        self.assertTrue(august['independent_observation'])
        self.assertAlmostEqual(august['mcm_d'],.020893*1000/31,places=12)
        for month in ('2026-09','2026-10'):
            self.assertFalse(next(p for p in points if p['month']==month)['independent_observation'])

    def test_artifacts_open_and_reconcile(self):
        from openpyxl import load_workbook
        workbook=load_workbook(OUTPUT/'evidence.xlsx',read_only=True,data_only=False)
        rows=list(workbook['Overview'].values)
        values={r[0]:r[1] for r in rows[1:]}
        for key,value in self.r['anchors'].items():self.assertAlmostEqual(values[key],value,places=10)
        for tab in workbook:
            for row in tab:
                self.assertTrue(all(c.data_type!='f' for c in row))
        self.assertEqual(workbook['Known events'].max_row,12)
        workbook.close()
        html=(OUTPUT/'report.html').read_text(encoding='utf-8')
        parser=HTMLParser(); parser.feed(html); parser.close()
        for key in ('workbook','conditional','target'):
            self.assertIn(format(self.r['anchors'][key],'.6f'),html)
        self.assertNotIn('<script',html.lower()); self.assertNotIn('<iframe',html.lower())


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--output',type=Path,default=OUTPUT)
    args,other=parser.parse_known_args(); OUTPUT=args.output
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(Validation)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    receipt={'tests_run':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),
             'skips':len(result.skipped),'provider_access':'Blocked in calculation; no provider use in tests',
             'checks':'Anchors, weighting, risk/known overlap, signed net packages, as-of exclusion, field provenance, HTML/XLSX consistency'}
    (OUTPUT/'validation.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8')
    sys.exit(not result.wasSuccessful())
