"""Evidence-based completeness labels cannot alter immutable review arithmetic."""
from copy import deepcopy
import unittest

from norway import observation_quality as quality


class ObservationQualityTests(unittest.TestCase):
    def test_missing_includes_invalid_numeric_values_but_not_zero(self):
        for value in (None, '', True, -1., float('nan'), float('inf')):
            self.assertEqual(quality.classify(value), 'Missing')
        self.assertEqual(quality.classify(0.), 'Unverified')

    def test_elapsed_date_actual_lifecycle_and_nomination_do_not_prove_finality(self):
        for evidence in ({}, {'date': '2000-01-01'}, {'lifecycle_stage': 'actual'},
                         {'source_status': 'nomination'}, {'source_status': 'final'}):
            self.assertEqual(quality.classify(300.7, evidence), 'Unverified')

    def test_explicit_preliminary_or_estimate_is_provisional(self):
        for status in ('estimate', 'preliminary', 'incomplete', 'provisional'):
            self.assertEqual(quality.classify(300.7, {'source_status': status}), 'Provisional')

    def test_confirmed_needs_finality_verified_period_and_timezone(self):
        evidence = {'source_status': 'final', 'reporting_convention_verified': True,
                    'period_end': '2026-10-22T06:00:00+02:00',
                    'source_cutoff': '2026-10-22T09:03:30+00:00'}
        self.assertEqual(quality.classify(300.7, evidence), 'Confirmed')
        for key in evidence:
            missing = {k: v for k, v in evidence.items() if k != key}
            self.assertEqual(quality.classify(300.7, missing), 'Unverified')
        for end in ('invalid', '2026-10-22T06:00:00'):
            self.assertEqual(quality.classify(300.7, {**evidence, 'period_end': end}), 'Unverified')
        self.assertEqual(quality.classify(300.7, {**evidence, 'reporting_convention_verified': 'false'}), 'Unverified')
        evidence['period_end'] = '2026-10-23T06:00:00+02:00'
        self.assertEqual(quality.classify(300.7, evidence), 'Provisional')

    def test_latest_label_is_unverified_and_summary_preserves_original_values(self):
        bundle = {'production': {'daily_comparison': [
            {'date': '2026-10-22', 'actual_mcm_d': 300.7},
            {'date': '2026-10-21', 'actual_mcm_d': 326.1}]}}
        before = deepcopy(bundle)
        result = quality.summary(bundle)
        self.assertEqual(result['status'], 'Unverified')
        self.assertEqual(result['date'], '2026-10-22')
        self.assertEqual(result['counts']['Unverified'], 2)
        self.assertEqual(bundle, before)
        self.assertEqual(quality.summary({'production': {'daily_comparison': []}})['status'], 'Missing')


if __name__ == '__main__':
    unittest.main()
