"""Production chart accounting, using real frozen October data and synthetic months."""
import calendar
import math
from copy import deepcopy
from datetime import date, timedelta
import unittest
import pandas as pd

from norway import forecast, production, review, ui
from norway.tests.reference import reference_opened
from norway.workbooks import cell, month_row


def synthetic(month, days):
    daily=[{'date':month+f'-{i:02}', 'actual_mcm_d':300.+i} for i in range(1,days+1)]
    d=production.diagnostics(300.,sum(r['actual_mcm_d'] for r in daily)/days,month,[r['date'] for r in daily])
    return d,daily,forecast.month_end(d,daily)


def traces(daily, expectation, target):
    return {t.name:t for t in ui.production_chart(daily,expectation,target).data}


class ProductionChartTests(unittest.TestCase):
    def test_october_reference_and_earlier_cutoffs(self):
        with reference_opened() as (_,books):
            target=cell(books['production'],production.SHEET,'HN'+str(month_row(books['production'],production.SHEET,'E','2026-10')))
            for day in (5,15,19):
                with self.subTest(day=day):
                    raw=review.daily_observations(books['flows'],'2026-10',f'2026-10-{day:02}')
                    daily=[{'date':r['date'],'actual_mcm_d':r['total']} for r in raw]
                    average=sum(r['total'] for r in raw)/len(raw)
                    d=production.diagnostics(target,average,'2026-10',[r['date'] for r in raw])
                    expectation=forecast.month_end(d,daily)
                    lines=traces(daily,expectation,target)
                    mtd=lines['MTD average']
                    self.assertEqual(mtd.y[-1],d['actual_mtd_mcm_d'])
                    for i,value in enumerate(mtd.y):
                        self.assertEqual(value,sum(r['actual_mcm_d'] for r in daily[:i+1])/(i+1))
                    self.assertEqual(set(lines),{'Daily production','MTD average','Workbook forecast','Required remaining rate'})
                    required=ui.production_required_rate(expectation,target)
                    self.assertAlmostEqual(sum(r['total'] for r in raw)+required*(31-day),target*31)
                    self.assertEqual(pd.Timestamp(mtd.x[-1]).date(),date(2026,10,day))
                    self.assertIn('full-month average',lines['Workbook forecast'].hovertemplate)
                    if day==19:
                        self.assertAlmostEqual(average,331.2857894736842)
                        self.assertAlmostEqual(required,319.269279501975)

    def test_calendar_and_source_changes_are_not_cached(self):
        for month in ('2026-01','2026-07','2026-12','2024-02'):
            with self.subTest(month=month):
                d,daily,e=synthetic(month,7)
                a=traces(daily,e,300.)
                changed=[{**r,'actual_mcm_d':r['actual_mcm_d']+10} for r in daily]
                new=production.diagnostics(300.,d['actual_mtd_mcm_d']+10,month,[r['date'] for r in changed])
                b=traces(changed,forecast.month_end(new,changed),300.)
                self.assertEqual(a['MTD average'].y[-1],d['actual_mtd_mcm_d'])
                self.assertEqual(b['MTD average'].y[-1],new['actual_mtd_mcm_d'])
                self.assertNotEqual(ui.production_required_rate(e,300.),ui.production_required_rate(forecast.month_end(new,changed),300.))

    def test_missing_and_incomplete_actuals_are_not_zero_or_projected(self):
        d,daily,_=synthetic('2026-07',5)
        gapped=daily[:1]+daily[2:]
        actual=sum(r['actual_mcm_d'] for r in gapped)/len(gapped)
        d=production.diagnostics(300.,actual,'2026-07',[r['date'] for r in gapped])
        e=forecast.month_end(d,gapped)
        lines=traces(gapped,e,300.)
        self.assertNotIn('Required remaining-day average',lines)
        self.assertIsNone(e['expected_month_end_mcm_d'])
        self.assertIsNone(lines['MTD average'].y[1])
        self.assertEqual(lines['MTD average'].y[-1],actual)
        self.assertEqual(lines['MTD average'].customdata[-1][1],4)
        invalid=deepcopy(daily); invalid[1]['actual_mcm_d']=None
        lines=traces(invalid,forecast.month_end(d,invalid),300.)
        self.assertIsNone(lines['Daily production'].y[1])
        self.assertIsNone(lines['MTD average'].y[1])

    def test_duplicate_days_are_rejected_and_future_actuals_not_plotted(self):
        d,daily,e=synthetic('2026-01',5)
        bad=deepcopy(e)
        bad['inputs']['daily_actuals']=daily+[daily[-1]]
        with self.assertRaisesRegex(ValueError,'Duplicate daily observation'):
            ui.production_chart(daily,bad,300.)
        future=deepcopy(e)
        future['inputs']['daily_actuals']=daily+[{'date':'2026-01-06','actual_mcm_d':999.}]
        lines=traces(daily,future,300.)
        for name in ('Daily production','MTD average'):
            self.assertTrue(all(pd.Timestamp(x).date()<=date(2026,1,5) for x in lines[name].x))
        self.assertEqual(lines['MTD average'].y[-1],d['actual_mtd_mcm_d'])

    def test_completed_month_and_one_remaining_day(self):
        for month in ('2026-01','2026-04','2024-02'):
            days=calendar.monthrange(int(month[:4]),int(month[5:7]))[1]
            for n in (days-1,days):
                with self.subTest(month=month,n=n):
                    d,daily,e=synthetic(month,n)
                    lines=traces(daily,e,300.)
                    self.assertEqual(lines['MTD average'].y[-1],d['actual_mtd_mcm_d'])
                    if n==days:
                        self.assertNotIn('Required remaining-day average',lines)
                        self.assertEqual(e['expected_month_end_mcm_d'],d['actual_mtd_mcm_d'])
                    else:
                        required=ui.production_required_rate(e,300.)
                        self.assertAlmostEqual(required,300.*days-sum(r['actual_mcm_d'] for r in daily))
                    self.assertEqual(len(lines),4)

    def test_maintenance_and_field_simulations_do_not_move_original_target(self):
        d,daily,base=synthetic('2026-10',19)
        inputs={'basis':'Explicit synthetic future rate','remaining_net_rate_mcm_d':300.}
        base=forecast.month_end(d,daily,inputs)
        loss=forecast.discrepancy_bridge(d,daily,inputs,maintenance_loss_mcm_d=1.44)
        field=forecast.discrepancy_bridge(d,daily,inputs,maintenance_loss_mcm_d=1.44,field_revision_mcm_d=4.)
        self.assertEqual(loss['scenario_outlook']['expected_month_end_mcm_d'],field['scenario_outlook']['expected_month_end_mcm_d'])
        self.assertNotEqual(base['expected_month_end_mcm_d'],loss['scenario_outlook']['expected_month_end_mcm_d'])
        baseline=traces(daily,base,300.)
        for e in (loss['scenario_outlook'],field['scenario_outlook']):
            lines=traces(daily,e,300.)
            for name in ('MTD average','Daily production','Workbook forecast'):
                self.assertEqual(list(lines[name].y),list(baseline[name].y))
        # Even an explicitly different accounting input cannot replace the chart's original target.
        revised=forecast.month_end({**d,'forecast_mcm_d':340.},daily)
        self.assertEqual(ui.production_required_rate(revised,300.),ui.production_required_rate(base,300.))

    def test_october_illustrative_average_from_confirmed_volume_and_selected_loss(self):
        with reference_opened() as (_,books):
            raw=review.daily_observations(books['flows'],'2026-10','2026-10-19')
        daily=[{'date':r['date'],'actual_mcm_d':r['total']} for r in raw]
        mtd=sum(r['actual_mcm_d'] for r in daily)/19
        d=production.diagnostics(326.634237226571,mtd,'2026-10',[r['date'] for r in daily])
        e=forecast.loss_sensitivity(d,daily,{'basis':'Illustrative explicit flat workbook future input','remaining_net_rate_mcm_d':d['forecast_mcm_d']},maintenance_loss_mcm_d=1.44)
        self.assertAlmostEqual(e['expected_month_end_mcm_d'],(mtd*19+(d['forecast_mcm_d']-1.44)*12)/31)


if __name__=='__main__': unittest.main()
