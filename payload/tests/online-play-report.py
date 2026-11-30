"""Overall online qualification succeeds only after shutdown and canonical verification."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

sys.dont_write_bytecode=True
MODULE_PATH=Path(__file__).resolve().parents[1]/'tools/online-play-smoke.py'
SPEC=importlib.util.spec_from_file_location('online_play_smoke',MODULE_PATH)
ONLINE=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ONLINE)
CLEAN={'forced_kill':False,'clean_exit':True,'returncode':0}
VERIFIED={field:True for field in ('passed','home_identity','private_wallet','ready_journal','acknowledged_fingerprint')}
VERIFIED['physical_hardware']=False


class OnlineReportChecks(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name)
        self.report_path=self.root/'online-play-report.json'
        self.verification_path=self.root/'card-verification.json'
        self.write({'scenario':'online-play','physical_hardware':False,'passed':False,'gameplay_passed':True})
        self.verification_path.write_text(json.dumps(VERIFIED))
        self.export=Mock()
        self.addCleanup(patch.stopall)
        patch.dict(sys.modules,{'jobs_smoke':types.SimpleNamespace(write_records=self.export)}).start()

    def write(self,report):self.report_path.write_text(json.dumps(report))
    def read(self):return json.loads(self.report_path.read_text())
    def finish(self,shutdown=CLEAN,extract=None):
        with redirect_stdout(io.StringIO()):
            ONLINE.finish({'root':self.root,'options_card_files':extract or (lambda _: {})},shutdown)
    def finalize(self,exit_code=0):ONLINE.finalize_report(self.report_path,self.verification_path,exit_code)

    def test_success_requires_canonical_verifier_after_export(self):
        self.finish()
        exported=self.read()
        self.assertTrue(exported['gameplay_passed'])
        self.assertTrue(exported['shutdown_passed'])
        self.assertTrue(exported['card_exported'])
        self.assertFalse(exported['card_verification_passed'])
        self.assertFalse(exported['passed'])
        self.export.assert_called_once()
        self.finalize()
        self.assertTrue(self.read()['card_verification_passed'])
        self.assertTrue(self.read()['passed'])

    def test_failed_shutdown_never_exports_or_passes(self):
        for shutdown in ({'forced_kill':False,'clean_exit':False,'returncode':-11},
                         {'forced_kill':True,'clean_exit':False,'returncode':-9},
                         {'forced_kill':False,'clean_exit':True,'returncode':7}):
            with self.subTest(shutdown=shutdown):
                # An old provisional success must be revoked before inspection.
                self.write({'passed':True,'gameplay_passed':True})
                with self.assertRaisesRegex(AssertionError,'clean emulator shutdown'):self.finish(shutdown)
                self.assertFalse(self.read()['passed'])
                self.assertFalse(self.read()['shutdown_passed'])
                self.assertEqual(self.read()['failure_stage'],'shutdown')
        self.export.assert_not_called()

    def test_failed_gameplay_cannot_be_exported(self):
        self.write({'passed':False,'gameplay_passed':False,'failure_stage':'gameplay'})
        self.finish()
        self.export.assert_not_called()
        self.assertFalse(self.read()['passed'])

    def test_raw_card_extraction_failure_persists_false_before_work(self):
        def fail(_):
            self.assertFalse(self.read()['passed'])
            self.assertFalse(self.read()['card_exported'])
            raise OSError('injected card read failure')
        with self.assertRaises(OSError):self.finish(extract=fail)
        self.assertFalse(self.read()['passed'])
        self.assertTrue(self.read()['shutdown_passed'])
        self.assertFalse(self.read()['card_exported'])
        self.assertEqual(self.read()['failure_stage'],'card_export')

    def test_export_write_failure_is_not_verified(self):
        self.export.side_effect=OSError('injected export write failure')
        with self.assertRaises(OSError):self.finish()
        self.assertFalse(self.read()['passed'])
        self.assertFalse(self.read()['card_exported'])

    def test_failed_canonical_verifier_rejects_even_a_success_receipt(self):
        self.finish()
        with self.assertRaisesRegex(AssertionError,'canonical home-card verifier failed'):self.finalize(1)
        self.assertFalse(self.read()['passed'])
        self.assertFalse(self.read()['card_verification_passed'])

    def test_missing_or_malformed_receipt_fails_closed(self):
        for contents in (None,'not-json'):
            with self.subTest(contents=contents):
                self.reset_report()
                if contents is None:self.verification_path.unlink()
                else:self.verification_path.write_text(contents)
                with self.assertRaises((OSError,ValueError)):self.finalize()
                self.assertFalse(self.read()['passed'])
                self.assertFalse(self.read()['card_verification_passed'])

    def reset_report(self):
        self.write({'scenario':'online-play','physical_hardware':False,'passed':False,'gameplay_passed':True})
        self.finish()

    def test_every_required_canonical_fact_must_have_verified(self):
        for field in VERIFIED:
            with self.subTest(field=field):
                self.reset_report()
                receipt=dict(VERIFIED);receipt.pop(field)
                self.verification_path.write_text(json.dumps(receipt))
                with self.assertRaises(AssertionError):self.finalize()
                self.assertFalse(self.read()['passed'])

    def test_missing_stage_does_not_get_overridden_by_verified_card(self):
        for stage in ('gameplay_passed','shutdown_passed','card_exported'):
            with self.subTest(stage=stage):
                self.reset_report()
                report=self.read();report.pop(stage);report['passed']=True;self.write(report)
                with self.assertRaisesRegex(AssertionError,'stage did not pass'):self.finalize()
                self.assertFalse(self.read()['passed'])

    def test_recorded_failure_cannot_be_overridden_by_later_success(self):
        self.finish()
        with self.assertRaises(AssertionError):self.finalize(1)
        with self.assertRaisesRegex(AssertionError,'cannot be finalized'):self.finalize(0)
        self.assertFalse(self.read()['passed'])
        self.assertEqual(self.read()['failure_stage'],'card_verification')

    def test_cli_consumes_verifier_result(self):
        self.finish()
        failed=subprocess.run([sys.executable,str(MODULE_PATH),'--finalize-report',str(self.report_path),str(self.verification_path),'9'],capture_output=True,text=True)
        self.assertNotEqual(failed.returncode,0)
        self.assertFalse(self.read()['passed'])
        self.reset_report()
        completed=subprocess.run([sys.executable,str(MODULE_PATH),'--finalize-report',str(self.report_path),str(self.verification_path),'0'],capture_output=True,text=True)
        self.assertEqual(completed.returncode,0,completed.stderr)
        self.assertTrue(self.read()['passed'])


if __name__=='__main__':unittest.main()
