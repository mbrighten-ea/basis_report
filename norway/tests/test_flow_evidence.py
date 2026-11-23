"""Synthetic delivery responses are descriptive, never calibrated production loss."""
import unittest
from datetime import date,timedelta
from norway import flow_evidence as flow


class DeliveryEvidenceTests(unittest.TestCase):
    def test_identifiers_follow_tracking_definitions(self):
        book={'sheets':{'Tracking':{'B1':{'formula':r'={{sid=gassco\Synthetic@A:d}}','value':None}},
            'Elsewhere':{'A1':{'value':r'sid=gassco\NotTracking'}}}}
        self.assertEqual(flow.identifiers(book),[r'gassco\Synthetic'])

    def test_pre_during_post_with_full_calendar_coverage_and_coincidence(self):
        fields={'unit':'mcm','frequency':'intraday','lifecycle_stage':'actual'}
        points={(date(2025,10,1)+timedelta(days=i)).isoformat()+' 00:00:00':75. if i<10 or i>12 else 70. for i in range(31)}
        records=[{'sid':'synthetic delivery','fields':fields,'points':points}]
        events=[{'event_id':'fixture','asset':'Synthetic plant','daily_unavailable_mcm_d':{'2025-10-11':30.,'2025-10-12':30.,'2025-10-13':30.}},
            {'event_id':'coincident','asset':'Other plant','daily_unavailable_mcm_d':{'2025-10-12':5.}}]
        result,warnings=flow.response(records,events)
        self.assertEqual(warnings,[])
        r=result[0]; self.assertEqual(r['coincident_events'],['coincident'])
        c=r['delivery_comparisons'][0]
        self.assertEqual(c['during_minus_pre_mcm_d'],-5.)
        self.assertEqual(c['post_minus_during_mcm_d'],5.)
        self.assertIsNone(r['attributable_production_loss_mcm_d'])
        del points['2025-10-10 00:00:00']
        self.assertEqual(flow.response(records,events)[0][0]['delivery_comparisons'],[])
        fields['unit']='MWh'
        self.assertTrue(flow.response(records,events)[1])
