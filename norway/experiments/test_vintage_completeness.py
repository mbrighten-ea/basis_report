"""Isolated source-quality proposal and frozen follow-up invariants."""
from copy import deepcopy
import unittest

from norway.experiments import vintage_completeness as experiment
from norway.experiments.maintenance_risk import frozen


class ObservationPolicyTests(unittest.TestCase):
    def test_nomination_is_never_confirmed_physical_production(self):
        status = experiment.observation_status('nomination', '2026-10-22T04:00:00+00:00',
                                                '2026-10-22T09:03:30+00:00', final=True)
        self.assertTrue(status['period_complete'])
        self.assertFalse(status['confirmed_production_actual'])
        self.assertEqual(status['status'], 'Completed nomination proxy')

    def test_unfinished_period_and_unknown_boundaries_stay_provisional(self):
        for end in ('2026-10-23T04:00:00+00:00', None):
            status = experiment.observation_status('nomination', end, '2026-10-22T09:03:30+00:00')
            self.assertFalse(status['confirmed_production_actual'])
            self.assertEqual(status['status'], 'Provisional nomination proxy')

    def test_measured_values_need_both_period_completion_and_finality(self):
        args = ('measured_production', '2026-10-22T04:00:00+00:00', '2026-10-22T09:03:30+00:00')
        self.assertFalse(experiment.observation_status(*args)['confirmed_production_actual'])
        self.assertTrue(experiment.observation_status(*args, final=True)['confirmed_production_actual'])
        self.assertFalse(experiment.observation_status('measured_production',
            '2026-10-23T04:00:00+00:00', args[2], final=True)['confirmed_production_actual'])

    def test_timezone_required_and_daylight_saving_boundaries(self):
        with self.assertRaises(ValueError):
            experiment.observation_status('nomination', None, '2026-10-22T09:00:00')
        self.assertEqual(experiment.month_end_cutoff('2024-09'), '2024-09-30T21:59:59')
        self.assertEqual(experiment.month_end_cutoff('2024-10'), '2024-10-31T22:59:59')
        self.assertEqual(experiment.month_end_cutoff('2024-02'), '2024-02-29T22:59:59')


class FrozenFollowUpTests(unittest.TestCase):
    def test_production_cutoff_preserves_values_information_and_loss_volume(self):
        bundle = frozen()
        original = deepcopy(bundle)
        result = experiment.production_analysis(experiment.OUTPUT, bundle)
        old, new = result['cutoff_sensitivity']
        self.assertEqual(bundle, original)
        self.assertEqual((new['observed_days'], new['remaining_days']), (21, 10))
        self.assertAlmostEqual(new['mtd_mcm_d'], 331.53)
        self.assertAlmostEqual(new['required_remaining_mcm_d'], 315.5622474762773)
        self.assertAlmostEqual(new['illustrative_month_end_mcm_d'], 331.37451612903226)
        self.assertEqual(old['maintenance_loss_profile_mcm_d'], new['maintenance_loss_profile_mcm_d'])
        self.assertEqual(new['maintenance_information_cutoff_utc'], old['maintenance_information_cutoff_utc'])
        self.assertAlmostEqual(new['maintenance_gas_loss_volume_mcm'], 4.82)
        self.assertNotIn('2026-10-22', new['maintenance_loss_profile_mcm_d'])
        self.assertAlmostEqual(new['residual_before_fields_mcm_d'] -
            new['package_residuals_mcm_d']['Broad-coverage'], 2.485425114605448)

    def test_month_end_training_and_scores_reproduce_original_experiment(self):
        result = experiment.maintenance_analysis(experiment.OUTPUT, frozen())
        self.assertTrue(result['consistent_training_target_equivalent'])
        self.assertEqual(len(result['fixed_origins']), 7)
        self.assertEqual(len(result['training_profile_checks']), 16)
        for row in result['aggregate_outcomes']:
            self.assertAlmostEqual(row['post_month_end_net_change_mcm'], 0.)
            self.assertAlmostEqual(row['net_revisions_month_end_mcm'],
                                   row['before_day_net_revisions_mcm'] + row['after_day_starts_net_change_mcm'])
        self.assertEqual(result['frozen_prediction_scores']['Plus seven'],
                         result['frozen_prediction_scores']['Month end'])
        self.assertAlmostEqual(result['frozen_prediction_scores']['Month end']['Direct']['mae_mcm'], 87.51075833333334)
        self.assertAlmostEqual(result['frozen_prediction_scores']['Month end']['Zero']['mae_mcm'], 133.9602857142857)

    def test_no_false_physical_actual_from_latest_workbook_row(self):
        bundle = frozen()
        captured = bundle['sources']['flows']['registered_at']
        status = experiment.observation_status('nomination', None, captured)
        self.assertIsNone(status['period_complete'])
        self.assertFalse(status['confirmed_production_actual'])


if __name__ == '__main__':
    unittest.main()
