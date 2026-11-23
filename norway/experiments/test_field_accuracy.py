"""Diagnostic validity checks, independent of unavailable historical controls."""
import unittest

from norway.experiments import field_accuracy as experiment


class FieldAccuracyTests(unittest.TestCase):
    def test_metrics_compare_each_method_to_the_same_baseline(self):
        scores = experiment.metrics([{'baseline': 10., 'prediction': 12., 'actual': 11.},
                                     {'baseline': 10., 'prediction': 12., 'actual': 9.}])
        self.assertEqual(scores['n'], 2)
        self.assertEqual(scores['bias'], 2.)
        self.assertEqual(scores['mae'], 2.)
        self.assertEqual(scores['percent_improved'], 0.)
        self.assertEqual(scores['largest_deterioration'], 2.)
        self.assertIsNone(experiment.metrics([])['mae'])

    def test_routes_require_all_dates_and_net_aliases(self):
        records = [{'sid': f'gassco\\route{i}', 'fields': {'unit': 'mcm',
                    'frequency': 'intraday', 'lifecycle_stage': 'actual'},
                    'points': {'2024-09-01 00:00:00': 1.}} for i in range(7)]
        records += [{'sid': 'gassco\\StFergus', 'fields': records[0]['fields'],
                     'points': {'2024-09-01 00:00:00': 0.}}]
        records += [{'sid': 'gassco\\St_Fergus', 'fields': records[0]['fields'],
                     'points': {'2024-09-01 00:00:00': 0.}}]
        self.assertEqual(experiment.basket(records, ['2024-09-01'])[0], 7.)
        self.assertIsNone(experiment.basket(records, ['2024-09-01', '2024-09-02'])[0])
        records[-1]['points']['2024-09-01 00:00:00'] = 1.
        with self.assertRaises(ValueError):
            experiment.basket(records, ['2024-09-01'])


if __name__ == '__main__':
    unittest.main()
