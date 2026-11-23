"""One authoritative CLI method, with no retired selector."""
from contextlib import redirect_stdout,redirect_stderr
import io
import json
import unittest
from unittest.mock import patch
from norway.__main__ import main,parser


class CaseCliTests(unittest.TestCase):
    def test_saved_evidence_replay_is_explicit_and_reaches_the_same_engine(self):
        output=io.StringIO()
        with patch('norway.experiments.workbench.run',return_value={'replay':True}) as run,redirect_stdout(output):
            self.assertEqual(main(['recommend-fields','--output','outputs/replay','--registration','frozen','--replay']),0)
        self.assertEqual(run.call_args.args[2],'frozen')
        self.assertIs(run.call_args.args[-1],True)

    def test_legacy_method_switch_is_not_a_cli_option(self):
        with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            parser().parse_args(['analyse','--field-method','legacy'])

    def test_default_reaches_the_shared_calculation_and_preserves_null_evidence(self):
        bundle={'run_id':'synthetic','production':{'field_method':{'id':'case-based'},
            'field_reviews':[{'column':'J','decision':{'suggested_change_mcm_d':None}}]}}
        output=io.StringIO()
        with patch('norway.review.analyse',return_value=bundle) as analyse,patch('norway.history.save_run') as save,redirect_stdout(output):
            self.assertEqual(main(['analyse']),0)
        self.assertNotIn('field_method',analyse.call_args.kwargs)
        self.assertEqual(json.loads(output.getvalue()),bundle)
        save.assert_called_once()

