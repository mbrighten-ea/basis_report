"""Explicitly synthetic site scopes; never inferred operating observations."""
import copy
import unittest
import pandas as pd
from norway import site_impacts as sites


def records(month='2026-10', asset='Synthetic plant', identifier='2026-1', unavailable=30., days=None):
    dates=days or sites.maintenance.calendar_dates(month)
    points={}
    for day in dates:
        start=pd.Timestamp(day,tz='Europe/Oslo').tz_convert('UTC')
        stop=(pd.Timestamp(day,tz='Europe/Oslo')+pd.DateOffset(days=1)).tz_convert('UTC')
        for t in pd.date_range(start,stop,freq='h',inclusive='left'):
            points[str(t.tz_localize(None))]=unavailable
    return [{'sid':identifier+kind,'fields':{'unit':'mcm_d','frequency':'hourly','timezone':'Europe/Oslo',
        'source_obj':{'event_id':identifier,'affected_asset_or_unit':asset,'revision':1,
        'publication_date_time':month+'-01T00:00:00+00:00','capacity_type':kind}},
        'points':{t:100. if kind=='Technical Capacity' else 100.-v if kind=='Available Capacity' else v for t,v in points.items()}}
        for kind in sites.CAPACITIES]


def operating(month='2026-10',asset='Synthetic plant',group='Synthetic serial route'):
    return dict(asset=asset,effective_capacity_mcm_d=100.,normal_throughput_mcm_d=75.,unit='mcm/d',
        as_of=month+'-01',reporting_month=month,overlap_group=group,provenance='Synthetic verified scope fixture',
        **{k:True for k in ('scope_verified','throughput_verified','capacity_verified','baseline_reconciled','overlap_reconciled','routing_reconciled')})


class SiteImpactTests(unittest.TestCase):
    def test_capacity_identity_publication_and_units(self):
        rows=records()
        self.assertEqual(len(sites.triplets(rows,'2026-10-22T23:59:59')[0]),1)
        for key,value in (('unit','mcm'),('timezone','UTC')):
            bad=copy.deepcopy(rows); bad[0]['fields'][key]=value
            events,warnings=sites.triplets(bad,'2026-10-22T23:59:59')
            self.assertFalse(events); self.assertTrue(warnings)
        bad=copy.deepcopy(rows)
        bad[0]['fields']['source_obj']['publication_date_time']='2026-10-23T00:00:00+00:00'
        self.assertFalse(sites.triplets(bad,'2026-10-22T23:59:59')[0])
        bad=copy.deepcopy(rows); bad[0]['points'][next(iter(bad[0]['points']))]=99.
        self.assertFalse(sites.triplets(bad,'2026-10-22T23:59:59')[0])

    def test_binding_before_averaging_and_dst(self):
        for month,day in (('2026-01','31'),('2026-07','31'),('2026-10','25'),('2026-12','31')):
            with self.subTest(month=month):
                rows=records(month,unavailable=30.,days=[month+'-'+day])
                events,_=sites.triplets(rows,month+'-22T23:59:59')
                _,net=sites.loss_profiles(events,{'Synthetic plant':operating(month)},month)
                self.assertAlmostEqual(net[month+'-'+day],5.)
                self.assertAlmostEqual(sum(net.values()),5.)
        rows=records(unavailable=30.,days=['2026-10-23'])
        # Only half the day is restricted: 2.5 lost, not max(0,75-(100-15))=0.
        for r in rows: r['points']=dict(list(r['points'].items())[:12])
        events,_=sites.triplets(rows,'2026-10-22T23:59:59')
        self.assertAlmostEqual(sites.loss_profiles(events,{'Synthetic plant':operating()},'2026-10')[1]['2026-10-23'],2.5)

    def test_serial_shared_restrictions_not_added_independent_groups_are(self):
        rows=records()+records(asset='Synthetic field',identifier='2026-2',unavailable=35.)
        events,_=sites.triplets(rows,'2026-10-22T23:59:59')
        op={'Synthetic plant':operating(),'Synthetic field':operating(asset='Synthetic field')}
        self.assertAlmostEqual(sites.loss_profiles(events,op,'2026-10')[1]['2026-10-23'],10.)
        op['Synthetic field']['overlap_group']='Independent reconciled route'
        self.assertAlmostEqual(sites.loss_profiles(events,op,'2026-10')[1]['2026-10-23'],15.)

    def test_incremental_relative_to_observed_baseline_and_missing_evidence(self):
        d={'data_as_of':'2026-10-22','elapsed_days':22,'complete_daily_coverage':True}
        capture={'available':True,'data':{'records':records()}}
        unknown=sites.assess(capture,{},d)
        self.assertIsNone(unknown['known_incremental_daily_loss_mcm_d'])
        same=sites.assess(capture,{},d,[operating()])
        self.assertTrue(same['complete'])
        self.assertTrue(all(abs(v)<1e-10 for v in same['known_incremental_daily_loss_mcm_d'].values()))
        capture['data']['records']=records(days=[f'2026-10-{i}' for i in range(23,32)])
        new=sites.assess(capture,{},d,[operating()])
        self.assertTrue(all(abs(v-5)<1e-10 for v in new['known_incremental_daily_loss_mcm_d'].values()))
        capture['data']['records']=records(days=[f'2026-10-{i:02}' for i in range(1,23)])
        recovery=sites.assess(capture,{},d,[operating()])
        self.assertTrue(all(abs(v+5)<1e-10 for v in recovery['known_incremental_daily_loss_mcm_d'].values()))
        bad=operating(); bad['as_of']='2026-10-23'
        self.assertFalse(sites.assess(capture,{},d,[bad])['complete'])

    def test_nonbinding_capacity_does_not_become_gas_loss(self):
        rows=records(unavailable=20.)
        events,_=sites.triplets(rows,'2026-10-22T23:59:59')
        self.assertTrue(all(v==0 for v in sites.loss_profiles(events,{'Synthetic plant':operating()},'2026-10')[1].values()))

    def test_historical_replay_origin_evidence_and_complete_sample_requirement(self):
        samples=[]
        for year in (2023,2024,2025):
            month=f'{year}-10'
            outcome=records(month,days=[month+f'-{i}' for i in range(23,32)])
            for r in outcome: r['fields']['source_obj']['publication_date_time']=month+'-23T00:00:00+00:00'
            samples.append(dict(month=month,review_date=month+'-22',remaining_days=9,complete=True,
                origin_cutoff=month+'-22T23:59:59',outcome_cutoff=f'{year}-11-07T23:59:59',
                classification={'supported':True,'events':[{'event_id':'2026-1','relevance':'new unplanned event','new_family':True}]},
                site_replay_evidence={'catalogue_complete':True,'origin_records':[],
                    'outcome_records':outcome,
                    'operating_evidence':[operating(month)]}))
        risk={'samples':samples,'sample_count':3,'method':'Mean'}
        d={'data_as_of':'2026-10-22','remaining_days':9}
        replay=sites.replay(risk,d)
        self.assertTrue(replay['supported']); self.assertAlmostEqual(replay['central_remaining_loss_mcm_d'],5.)
        samples[0]['site_replay_evidence']['operating_evidence'][0]['as_of']='2023-10-23'
        self.assertFalse(sites.replay(risk,d)['supported'])
