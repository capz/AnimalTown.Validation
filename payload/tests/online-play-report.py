"""Overall online qualification succeeds only after shutdown and canonical verification."""
from contextlib import redirect_stdout
import importlib.util
import io
import hashlib
import struct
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

    def guest(self,slot='B'):
        run='12345678123442348234123456789abc'
        report={'scenario':'online-play','online_mode':'guest-return','console_role':'guest','physical_hardware':False,
                'gameplay_passed':True,'fixture_run_id':run,'selected_card_slot':slot,'selected_profile':1,'local_slot':2,
                'remote_slots_drawn':[0,1],'distinct_destination':True,'ordered_return_journal':True,
                'ready_after_ack':True,'returned_home_world':True,'other_card_unchanged':True}
        report.update({name:True for name in ('sdk_https','sdk_wss','three_humans','remote_actors_drawn','sdk_movement','published_and_acknowledged')})
        report['movement']={'before':self.pose(1,10),'after':self.pose(2,10.5)}
        receipt=dict(VERIFIED,schema=1,kind='console-guest',role='guest',local_slot=2,run_id=run,selected_card_slot=slot,selected_profile=1)
        receipt.update({name:True for name in ('selected_card_origin','untouched_other_card','private_inventory','home_seed','resident_ids','distinct_destination')})
        receipt['untouched_other_card_scope']='logical-records'
        raw=self.root/('MemoryCard'+('A' if slot=='B' else 'B')+'.USA.raw');raw.write_bytes(b'Explicit synthetic unselected-card image')
        private=self.root/'private-inputs';private.mkdir(exist_ok=True)
        (private/'other-card.sha256').write_text(hashlib.sha256(raw.read_bytes()).hexdigest())
        self.write(report);self.verification_path.write_text(json.dumps(receipt));return report,receipt

    def pose(self,ack,x):
        return {'slot':2,'selected_profile':1,'room':0,'epoch':17,'connection_sha256':'a'*64,
                'visit_sha256':'b'*64,'reservation_sha256':'c'*64,'acknowledged_input':ack,
                'observed_pose':{'acknowledged_input':ack,'room':0,'x':x,'z':10}}

    def test_guest_slot_b_exports_selected_and_other_cards_before_its_oracle(self):
        self.guest();seen=[]
        self.finish(extract=lambda path:seen.append(path.name) or {})
        self.assertEqual(seen,['MemoryCardB.USA.raw','MemoryCardA.USA.raw'])
        self.assertEqual([call.args[0].name for call in self.export.call_args_list],['private-records','private-other-records'])
        self.assertFalse(self.read()['passed']);self.finalize();self.assertTrue(self.read()['passed'])

    def test_guest_raw_other_card_must_still_match_after_clean_shutdown(self):
        self.guest();(self.root/'MemoryCardA.USA.raw').write_bytes(b'Changed while emulator stopped')
        with self.assertRaisesRegex(AssertionError,'unselected raw card changed'):self.finish()
        self.assertTrue(self.read()['shutdown_passed']);self.assertFalse(self.read()['other_card_unchanged'])
        self.assertFalse(self.read()['card_exported']);self.export.assert_not_called()

    def test_guest_raw_baseline_is_frozen_before_mount_and_cannot_absorb_boot_writes(self):
        for slot in ('A','B'):(self.root/('MemoryCard'+slot+'.USA.raw')).write_bytes(b'Prepared card '+slot.encode())
        ONLINE.prepare_guest_cards(self.root,'B')
        original=(self.root/'private-inputs/other-card.sha256').read_bytes()
        self.assertTrue(ONLINE.original_other_card(self.root,'B'))
        (self.root/'MemoryCardA.USA.raw').write_bytes(b'Unexpected boot-time mutation')
        self.assertFalse(ONLINE.original_other_card(self.root,'B'))
        with self.assertRaises(FileExistsError):ONLINE.prepare_guest_cards(self.root,'B')
        self.assertEqual((self.root/'private-inputs/other-card.sha256').read_bytes(),original)

    def test_guest_movement_requires_fresh_acknowledged_input_in_the_same_session(self):
        before=self.pose(4,10);after=self.pose(5,10.5)
        self.assertTrue(ONLINE.accepted_guest_movement(before,after))
        for change in (lambda row:row['observed_pose'].update(acknowledged_input=4),
                       lambda row:row.update(acknowledged_input=4,observed_pose={'acknowledged_input':4,'room':0,'x':10.5,'z':10}),
                       lambda row:row.update(acknowledged_input=None,observed_pose=None),
                       lambda row:row.update(connection_sha256='d'*64),
                       lambda row:row.update(room=1),
                       lambda row:row.update(epoch=18)):
            value=json.loads(json.dumps(after));change(value)
            with self.subTest(value=value):self.assertFalse(ONLINE.accepted_guest_movement(before,value))
        self.assertFalse(ONLINE.accepted_guest_movement(after,before))

    def test_guest_receipt_cannot_substitute_other_run_card_or_profile(self):
        for field,value in (('run_id','aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'),('selected_card_slot','A'),('selected_profile',0),('local_slot',0),('role','owner')):
            with self.subTest(field=field):
                _,receipt=self.guest();self.finish();receipt[field]=value
                self.verification_path.write_text(json.dumps(receipt))
                with self.assertRaises(AssertionError):self.finalize()
                self.assertFalse(self.read()['passed'])

    def test_guest_requires_every_additional_oracle_and_actual_visit_fact(self):
        for field in ('selected_card_origin','untouched_other_card','private_inventory','home_seed','resident_ids','distinct_destination'):
            with self.subTest(field=field):
                _,receipt=self.guest();self.finish();receipt.pop(field);self.verification_path.write_text(json.dumps(receipt))
                with self.assertRaises(AssertionError):self.finalize()
                self.assertFalse(self.read()['passed'])
        for field,value in (('local_slot',0),('remote_slots_drawn',[1,2]),('distinct_destination',False),
                            ('ordered_return_journal',False),('ready_after_ack',False),('other_card_unchanged',False)):
            with self.subTest(field=field):
                self.guest();self.finish();report=self.read();report[field]=value;self.write(report)
                with self.assertRaises(AssertionError):self.finalize()
                self.assertFalse(self.read()['passed'])
        for field in ('sdk_https','sdk_wss','three_humans','remote_actors_drawn','sdk_movement','published_and_acknowledged'):
            with self.subTest(field=field):
                self.guest();self.finish();report=self.read();report.pop(field);self.write(report)
                with self.assertRaises(AssertionError):self.finalize()
                self.assertFalse(self.read()['passed'])

    def test_guest_role_cannot_be_removed_to_use_owner_finalization(self):
        self.guest();self.finish();report=self.read();report.pop('online_mode');report.pop('console_role');self.write(report)
        with self.assertRaises(AssertionError):self.finalize()
        self.assertFalse(self.read()['passed'])

    def test_guest_return_journal_requires_exact_revision_and_transition_order(self):
        text='ANIMALTOWN ONLINE JOURNAL phase 0 revision 8\n'
        start=len(text)
        for phase in (3,4,0):text+='ANIMALTOWN ONLINE JOURNAL phase '+str(phase)+' revision 9\n'
        self.assertTrue(ONLINE.guest_return_order(text,start,9))
        self.assertFalse(ONLINE.guest_return_order(text,start,8))
        self.assertFalse(ONLINE.guest_return_order(text,text.index('phase 4'),9))
        self.assertFalse(ONLINE.guest_return_order(text.replace('phase 4','phase 2'),start,9))

    def test_online_role_selection_preserves_owner_defaults_and_rejects_bad_options(self):
        self.assertEqual(ONLINE.online_mode([]),('owner','A'))
        self.assertEqual(ONLINE.online_mode(['--online-play-mode','guest-return','--online-play-card-slot','B']),('guest-return','B'))
        for args in (['--online-play-card-slot','B'],['--online-play-mode','other'],['--online-play-mode'],
                     ['--online-play-mode','guest-return','--online-play-mode','owner']):
            with self.subTest(args=args),self.assertRaises(ValueError):ONLINE.online_mode(args)

    def test_guest_picker_uses_actual_stored_profile_and_canonical_fixture_run(self):
        self.assertEqual(ONLINE.guest_profile_steps(1),[])
        self.assertEqual(ONLINE.guest_profile_steps(0),['D_RIGHT'])
        self.assertEqual(ONLINE.guest_profile_steps(3),['D_RIGHT','D_RIGHT'])
        for value in (True,-1,4,None):
            with self.subTest(value=value),self.assertRaises(ValueError):ONLINE.guest_profile_steps(value)
        self.assertEqual(ONLINE.guest_run_id('12345678123442348234123456789abc'),'12345678123442348234123456789abc')
        for value in (None,'not-a-run','12345678-1234-4234-8234-123456789abc'):
            with self.subTest(value=value),self.assertRaises(ValueError):ONLINE.guest_run_id(value)

    def test_guest_controller_cursor_retains_the_original_nonempty_avi_location(self):
        frames=self.root/'user/Dump/Frames';frames.mkdir(parents=True)
        chunk=b'00dc'+struct.pack('<I',2)+b'ab'
        content=b'AVI '+b'LIST'+struct.pack('<I',4+len(chunk))+b'movi'+chunk
        (frames/'original.avi').write_bytes(b'RIFF'+struct.pack('<I',len(content))+content)
        clock=ONLINE.guest_clock(self.root/'user')
        sys.path.insert(0,str(MODULE_PATH.parent))
        from resource_capture import PresentedInputs
        from resource_video import VideoIndex
        inputs=object.__new__(PresentedInputs);inputs.clock=clock
        cursor=inputs.cursor()
        self.assertEqual(cursor['presentations'],1)
        self.assertEqual(cursor['last_presentation']['file'],'original.avi')
        index=VideoIndex({'locations':clock.presentation_locations,'presentation_vis':clock.presentations,'total_vi':clock.frames()})
        self.assertEqual(index.cursor(cursor),1)

    def test_guest_control_requires_current_serialized_run_bound_ack(self):
        run='12345678-1234-4234-8234-123456789abc';inputs=types.SimpleNamespace(cursor=lambda:{'presentations':7})
        def wait(predicate,label,seconds):
            request=json.loads((self.root/'control.json').read_text())
            (self.root/'ack.json').write_text(json.dumps(dict(schema=1,kind='console-guest-control-ack',
                run_id=run,id=request['id'],op=request['op'],accepted=True,companions=[])))
            return predicate()
        control=ONLINE.GuestControl(self.root,run,wait,inputs)
        first=control.command('stage',companion=0);second=control.command('stop')
        self.assertEqual((first['id'],second['id']),(1,2));self.assertEqual(len(control.receipts),2)
        def stale(predicate,label,seconds):return predicate()
        control.wait=stale
        with self.assertRaises(AssertionError):
            # A different old acknowledgement is not this preceding request.
            (self.root/'ack.json').write_text(json.dumps(dict(first,run_id='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa')))
            control.command('fence')

    def test_guest_control_refuses_unknown_commands_before_writing(self):
        control=ONLINE.GuestControl(self.root,'12345678-1234-4234-8234-123456789abc',Mock(),Mock())
        for op,fields in (('teleport',{'x':1,'z':2}),('stage',{'companion':2}),('walk',{'companion':0,'point':'unknown'}),('enter-room',{'companion':0,'building':1}),('fence',{'companion':0})):
            with self.subTest(op=op),self.assertRaises(ValueError):control.command(op,**fields)
        self.assertFalse((self.root/'control.json').exists())


if __name__=='__main__':unittest.main()
