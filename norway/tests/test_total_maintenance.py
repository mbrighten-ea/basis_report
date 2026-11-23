"""Synthetic vintage-safe monthly exposure accounting and conditional comparisons."""
import calendar
import copy
import unittest
from norway import total_maintenance as total,maintenance_forecast as model,production
from norway.tests.test_maintenance_forecast import sample


def fixture(month='2026-10',day=22,realised=30.,known=28.1,net=2.,risk=1.07):
    days=calendar.monthrange(int(month[:4]),int(month[5:]))[1]
    daily=[{'date':month+f'-{d:02}','unavailability_mcm_d':realised if d<=day else known} for d in range(1,days+1)]
    diagnostics=production.diagnostics(320.,330.,month,[r['date'] for r in daily[:day]])
    return {'daily_unavailability':daily},diagnostics,{'supported':True,'central_remaining_mcm_d':net,'sample_count':5}, {'supported':True,'central_remaining_mcm_d':risk}


class TotalMaintenanceTests(unittest.TestCase):
    def test_signed_reconciliation_and_capacity_units(self):
        e,d,n,u=fixture()
        for rate in (2.,-2.,0.):
            r=total.reconcile(e,d,{**n,'central_remaining_mcm_d':rate},u)
            self.assertEqual(r['realised_exposure_mcm'],660.)
            self.assertAlmostEqual(r['announced_future_exposure_mcm'],252.9)
            self.assertAlmostEqual(r['further_net_exposure_mcm'],rate*9)
            self.assertAlmostEqual(r['expected_final_month_exposure_mcm'],660+252.9+rate*9)
            self.assertAlmostEqual(r['further_net_full_month_mcm_d'],rate*9/31)
            self.assertAlmostEqual(r['new_unplanned_envelope_exposure_mcm'],1.07*9)
            self.assertTrue(r['total_is_derived_from_direct_changes'])
        r=total.reconcile(e,d,{**n,'central_remaining_mcm_d':-100.},u)
        self.assertAlmostEqual(r['expected_final_month_exposure_mcm'],660.)
        self.assertTrue(r['future_exposure_floor_applied'])

    def test_calendar_missing_and_completed_month(self):
        for month in ('2026-01','2026-07','2026-10','2026-12'):
            days=calendar.monthrange(int(month[:4]),int(month[5:]))[1]
            for day in (2,15,22,days):
                e,d,n,u=fixture(month,day)
                r=total.reconcile(e,d,n,u)
                self.assertAlmostEqual(r['announced_future_exposure_mcm'],28.1*(days-day))
                self.assertAlmostEqual(r['further_net_exposure_mcm'],2.*(days-day))
                if day==days: self.assertEqual(r['selected_method'],'Completed month')
        e,d,n,u=fixture(); e['daily_unavailability'][0]['unavailability_mcm_d']=None
        self.assertIsNone(total.reconcile(e,d,n,u)['expected_final_month_exposure_mcm'])
        e['daily_unavailability'][-1]['unavailability_mcm_d']=None
        self.assertIsNone(total.reconcile(e,d,n,u)['announced_future_exposure_mcm'])

    def test_analogue_conditions_on_current_maintenance_no_extrapolation(self):
        train=[{'origin_cutoff':f'{y}-10-22','realised_mean':float(v),'known_mean':float(v),
            'final_future_mean':float(v+3),'month':f'{y}-10'} for y,v in zip(range(2020,2026),(10,20,30,40,50,60))]
        low=total.analogue(train,20.,20.)
        high=total.analogue(train,50.,50.)
        self.assertGreater(high['future_rate_mcm_d'],low['future_rate_mcm_d'])
        self.assertIsNone(total.analogue(train,1000.,1000.))
        self.assertIsNone(total.analogue(train[:3],20.,20.))

    def test_common_rolling_holdouts_and_no_future_outcomes(self):
        samples=[]
        for year in range(2016,2026):
            for number in (9,10,11):
                s=sample(year,number,3.,2.,remaining=9)
                days=calendar.monthrange(year,number)[1]; elapsed=days-9
                level=float(20+(year+number)%4)
                s.update(origin_profile_mcm_d=[level]*days,outcome_profile_mcm_d=[level]*elapsed+[level+3]*9)
                samples.append(s)
        rows,check=total.compare(samples,'2026-10','2026-10-22',9)
        self.assertTrue(check['scores'])
        self.assertEqual(check['scores'][0]['holdout_count'],check['scores'][1]['holdout_count'])
        for fold in check['predictions']: self.assertLess(fold['latest_training_outcome'],fold['review_cutoff'])
        future=copy.deepcopy(samples[-1]); future['outcome_cutoff']='2026-11-07T23:59:59'
        future['outcome_profile_mcm_d']=[100000.]*len(future['outcome_profile_mcm_d'])
        self.assertEqual(total.compare(samples,'2026-10','2026-10-22',9),total.compare(samples+[future],'2026-10','2026-10-22',9))
        # Old elapsed-day revisions cannot masquerade as future losses.
        s=copy.deepcopy(samples[0]); s['outcome_profile_mcm_d'][0]+=100.
        self.assertEqual(total.sample(s)['final_future_mean'],total.sample(samples[0])['final_future_mean'])
        self.assertAlmostEqual(total.sample(s)['past_revision_exposure_mcm'],100.)

    def test_better_conditional_total_method_can_be_selected(self):
        samples=[]
        for year in range(2016,2026):
            for number in (9,10,11):
                known=float(10+((year+number)%4)*10)
                s=sample(year,number,30.-known,2.,remaining=9)
                days=calendar.monthrange(year,number)[1]; elapsed=days-9
                s.update(origin_profile_mcm_d=[30.]*elapsed+[known]*9,outcome_profile_mcm_d=[30.]*days)
                samples.append(s)
        e,d,n,u=fixture(known=29.); e['forecast_history']={'samples':samples}
        r=total.reconcile(e,d,n,u)
        self.assertEqual(r['selected_method'],'A')
        self.assertAlmostEqual(r['expected_final_month_exposure_mcm'],30.*31)
