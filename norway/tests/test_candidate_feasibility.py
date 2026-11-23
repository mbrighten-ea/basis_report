"""Separate forecast concerns from uncertain and verified operating constraints."""
import copy
import json
import unittest
from unittest.mock import patch

from norway import candidates, history, production, review
from norway.tests.test_candidates import fixture, run
from norway.tests.reference import reference_opened
from norway.workbooks import DEFAULT_STATE, digest
from norway import candidate_rules as rules,field_allocation
from norway.tests.test_field_allocation import candidate,simulator


class VerifiedControlTests(unittest.TestCase):
    def test_shared_constraints_across_fields_months_and_directions(self):
        for month in ('2026-01','2026-07','2026-10','2026-12'):
            for target in (5.,10.):
                f=shared(fixture(month=month),.5)
                check=rules.feasibility(f[1][0],f[1][0]['operational_evidence'],target,month,month+'-15')
                self.assertAlmostEqual(check['maximum_forecast_mcm_d'],6.5)
                self.assertEqual(check['shared_capacity_checks'][0]['available_headroom_mcm_d'],.5)

    def test_uncertain_or_incompatible_capacity_is_not_a_verified_ceiling(self):
        for changes in ({'verified':False},{'unit':'bcm'},{'rate_basis':'remaining_days_mean'},
                {'field_response_mcm_d_per_mcm_d':None},{'available_at':'2027-01-01'}):
            f=shared(fixture(),0.,**changes)
            check=rules.feasibility(f[1][0],f[1][0]['operational_evidence'],9.,'2026-10','2026-10-15')
            self.assertIsNone(check['maximum_forecast_mcm_d']); self.assertTrue(check['uncertainties'])

    def test_zero_headroom_blocks_increase_without_erasing_evidence(self):
        f=shared(fixture(),0.)
        check=rules.feasibility(f[1][0],f[1][0]['operational_evidence'],9.,'2026-10','2026-10-15')
        self.assertEqual(check['outcome'],'Adjustment contradicted')
        self.assertEqual(check['diagnostic_target_mcm_d'],9.)
        self.assertEqual(check['bounded_target_mcm_d'],6.)

    def test_nonbinding_capacity_is_not_production_loss(self):
        f=shared(fixture(),10.)
        check=rules.feasibility(f[1][0],f[1][0]['operational_evidence'],9.,'2026-10','2026-10-15')
        self.assertEqual(check['bounded_target_mcm_d'],9.)
        self.assertNotIn('production_loss_mcm_d',check)

    def test_field_response_factor_converts_verified_headroom(self):
        f=shared(fixture(),1.,field_response_mcm_d_per_mcm_d=2.)
        check=rules.feasibility(f[1][0],f[1][0]['operational_evidence'],9.,'2026-10','2026-10-15')
        self.assertEqual(check['maximum_forecast_mcm_d'],6.5)

    def test_expired_or_future_events_do_not_change_current_constraints(self):
        events={'matching_events':[{'event_id':'future','publication_at':'2026-10-20','end_inclusive':'2026-10-31'},
            {'event_id':'ended','start':'2026-10-01','end_inclusive':'2026-10-10'}]}
        current=rules.current_constraints(events,'2026-10','2026-10-15')
        self.assertFalse(current['matching_events']); self.assertEqual(len(current['excluded_matches']),2)

    def test_joint_allocation_does_not_double_spend_shared_headroom(self):
        result=field_allocation.allocate([candidate('A',.7),candidate('B',.7)],1.2,simulator(limit=.8))
        self.assertAlmostEqual(result['recommended_total_mcm_d'],.8,places=7)
        self.assertAlmostEqual(result['remaining_mcm_d'],.4,places=7)


def shared(f, headroom=None, **changes):
    for field in f[1]:
        field['operational_evidence'] = {'matching_events': [{'asset':'Synthetic plant', 'relationship':'shared infrastructure',
            'start':f[2]['data_as_of'], 'end_inclusive':f[2]['data_as_of'][:7]+'-28'}],
            'event_read_available':True, 'coverage_warnings':[]}
        if headroom is not None:
            field['shared_facility_capacity'] = [{'asset':'Synthetic plant','verified':True,
                'month':f[2]['data_as_of'][:7], 'unit':'mcm/d','rate_basis':'monthly_average',
                'effective_capacity_mcm_d':100.+headroom,'expected_throughput_mcm_d':100.,
                'field_response_mcm_d_per_mcm_d':1., 'evidence':'Explicit synthetic operating assessment', **changes}]
    return f


def all_reviews(f):
    return candidates.generate(f[0],100,f[2],f[1],f[3],{'difference_from_workbook_mcm_d':8.})[1:]




