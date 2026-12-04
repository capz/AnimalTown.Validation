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
sys.path.insert(0,str(MODULE_PATH.parent))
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
        self.root=Path(self.temporary.name).resolve()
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
        for row in control.receipts:
            self.assertEqual(set(row),{'request','ack','request_file','ack_file','recording_before','recording_after'})
            for name in ('request','ack'):
                reference=row[name+'_file'];original=(self.root/reference['file']).read_bytes()
                self.assertEqual(json.loads(original),row[name])
                self.assertEqual(hashlib.sha256(original).hexdigest(),reference['sha256'])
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

    def test_guest_original_export_is_closed_and_never_copies_blanket_logs_or_cards(self):
        user=self.root/'user';(user/'Config').mkdir(parents=True);(user/'Dump/Frames').mkdir(parents=True)
        for name in ('Dolphin.ini','GFX.ini','GCPadNew.ini','Logger.ini'):(user/'Config'/name).write_bytes((name+' original\n').encode())
        (user/'Dump/Frames/first.avi').write_bytes(b'original AVI bytes')
        (self.root/'emulator.log').write_text('PRIVATE-LOG-SENTINEL')
        (self.root/'MemoryCardA.USA.raw').write_text('PRIVATE-CARD-SENTINEL')
        package=self.root/'package.json';package.write_bytes(b'{"schema":1}')
        report={'fixture_run_id':'12345678123442348234123456789abc','controller_actions':[],
                'companion_controls':[]}
        with patch.object(ONLINE,'DOLPHIN_PACKAGE',package),patch.object(ONLINE,'guest_markers',return_value=(b'ANIMALTOWN READY\n',{'kind':'explicit-test-derivation'})):
            ONLINE.guest_original_evidence({'root':self.root,'user':user,'runtime_log_text':lambda:'PRIVATE-LOG-SENTINEL'},report)
        original=report['originals']
        self.assertEqual(set(original),{'native_markers','marker_derivation','recordings','configurations','dolphin_package','controller_journal','control_journal'})
        self.assertEqual(len(original['recordings']),1)
        self.assertNotIn('controller_actions',report);self.assertNotIn('companion_controls',report)
        self.assertEqual((self.root/original['native_markers']['file']).read_bytes(),b'ANIMALTOWN READY\n')
        self.assertEqual((self.root/original['recordings'][0]['file']).read_bytes(),b'original AVI bytes')
        public=json.dumps(original)
        self.assertNotIn('PRIVATE',public);self.assertNotIn('MemoryCard',public);self.assertNotIn('emulator.log',public)
        self.assertEqual(report['return_marker_end'],len(b'ANIMALTOWN READY\n'))
        with patch.object(ONLINE,'DOLPHIN_PACKAGE',package),patch.object(ONLINE,'guest_markers',return_value=(b'ANIMALTOWN READY\n',{})),self.assertRaises(FileExistsError):
            ONLINE.guest_original_evidence({'root':self.root,'user':user,'runtime_log_text':lambda:''},report)

    def test_guest_original_reference_rejects_escape_and_replacement(self):
        path=self.root/'original.json';path.write_bytes(b'original')
        reference=ONLINE.guest_file(path,self.root)
        self.assertEqual(reference['bytes'],8)
        self.assertEqual(reference['sha256'],hashlib.sha256(b'original').hexdigest())
        with self.assertRaises(ValueError):ONLINE.guest_file(MODULE_PATH,self.root)
        with self.assertRaises(FileExistsError):
            ONLINE.guest_original(self.root,'online-guest-original.json',b'a')
            ONLINE.guest_original(self.root,'online-guest-original.json',b'b')

    def test_guest_assembler_keeps_report_out_of_hash_cycle_and_requires_same_build(self):
        # This is an assembler contract fixture, not a synthetic target pass:
        # no recording/video verifier is replaced by the assembler's result.
        report,receipt=self.guest();self.finish();self.finalize()
        report=self.read();fixture=self.root/'fixture';fixture.mkdir()
        (fixture/'card-verification.json').write_bytes(self.verification_path.read_bytes())
        (fixture/'status.json').write_text(json.dumps({'run_id':report['fixture_run_id'],'returned':True}))
        build=self.root/'build.json';build.write_bytes(b'{"frozen":"owning-build"}')
        report.update(build_receipt=ONLINE.guest_original(self.root,'online-guest-build.json',build.read_bytes()),
                      fixture_public=ONLINE.guest_json(self.root,'online-guest-fixture.json',{'run_id':report['fixture_run_id']}),
                      windows=[],return_marker_start=0,return_marker_end=1,return_recording={'recording_before':{},'recording_after':{}})
        native=self.root/'native.log';native.write_text('\n')
        status=ONLINE.guest_json(self.root,'online-guest-status-movement.json',{'run_id':report['fixture_run_id']})
        report['movement'].update(status_before={'reference':status},status_after={'reference':status},
                                  recording_before={},recording_after={},input_actions=[0])
        report['originals']={'native_markers':ONLINE.guest_file(native,self.root),'marker_derivation':{},'recordings':[],
                             'configurations':{},'dolphin_package':status,'controller_journal':status,'control_journal':status}
        self.write(report);before=self.report_path.read_bytes()
        result=ONLINE.write_guest_run(self.root,fixture,build)
        self.assertEqual(before,self.report_path.read_bytes())
        run=json.loads(result.read_text())
        self.assertEqual(run['report']['sha256'],hashlib.sha256(before).hexdigest())
        self.assertNotIn(result.name,json.dumps(report));self.assertNotIn('passed',run)
        result.unlink();build.write_text('{"changed":"build"}')
        with self.assertRaisesRegex(AssertionError,'context changed'):ONLINE.write_guest_run(self.root,fixture,build)

    def test_guest_settling_uses_new_source_scenes_and_rejects_mask_loss(self):
        scenes=object.__new__(ONLINE.GuestScenes);scenes.current={'name':'house','observations':[]}
        scenes.persist=lambda:None;scenes.control=types.SimpleNamespace(receipts=[])
        scenes.status_snapshot=lambda name:(None,{'reference':{'file':name+'.json'}})
        scenes.module=types.SimpleNamespace(progress=lambda after,before:(after-before)&0xffffffff)
        goal={'room':1,'x':2,'z':1.35};world=lambda sequence,mask=3:dict(sequence=sequence,session=5,room=1,local_slot=2,roster_mask=7,remote_draw_mask=mask,player_x=2,player_z=1.35)
        scenes.observed=lambda name,*args:dict(name=name,world=world(10))
        rows=iter([{'world':world(30)},{'world':world(109)},{'world':world(110)}]);scenes.sample=lambda *a,**k:next(rows)
        scenes.pair('inside-both',goal,3)
        self.assertEqual([row['name'] for row in scenes.current['observations']],['inside-both-entry','inside-both-settled'])
        self.assertEqual(scenes.current['settles'],[{'entry':'inside-both-entry','exit':'inside-both-settled','min_scene_delta':100}])
        scenes.sample=lambda *a,**k:{'world':world(111,1)}
        with self.assertRaisesRegex(AssertionError,'mask or pose'):scenes.pair('inside-both',goal,3)

    def test_guest_catalog_requires_fixed_six_fresh_cases_from_same_build(self):
        keys=('version','iso','nkit_receipt','depot','revisions','depot_build_receipt','package_lock','sdk_package',
              'engine_package','sdk_config','validation_lock','validation_receipt','validation_manifest')
        build={}
        for key in keys:
            path=self.root/(key+'.original');path.write_bytes(key.encode());build[key]=path.name
        build_map=self.root/'build-map.json';build_map.write_text(json.dumps(build))
        paths=[];receipts=[]
        for index,(mode,slot) in enumerate((mode,slot) for mode in ONLINE.ONLINE_MODES[1:] for slot in ('A','B')):
            directory=self.root/(mode+'-'+slot);directory.mkdir();identifier=format(index+1,'032x')
            receipt={name:'same-owning-'+name for name in ('commit','mainCommit','harnessCommit','harnessManifestSha256','version','tag','isoName','isoSha256')}
            receipt.update(fixtureRunId=identifier,onlineMode=mode,selectedCardSlot=slot)
            receipt_path=directory/'build.json';receipt_path.write_text(json.dumps(receipt));receipts.append(receipt_path)
            run={'mode':mode,'slot':slot,'run_id':identifier,'build_receipt':ONLINE.guest_file(receipt_path,directory)}
            path=directory/'run.json';path.write_text(json.dumps(run));paths.append(path)
        output=self.root/'catalog.json';ONLINE.write_guest_catalog(build_map,output,paths)
        catalog=json.loads(output.read_text())
        self.assertEqual(len(catalog['cases']),6);self.assertEqual(catalog['build'],build)
        self.assertNotIn('passed',catalog)
        with self.assertRaises(ValueError):ONLINE.write_guest_catalog(build_map,output,paths)
        output.unlink()
        with self.assertRaisesRegex(ValueError,'case order'):ONLINE.write_guest_catalog(build_map,output,paths[::-1])
        changed=json.loads(receipts[-1].read_text());changed['commit']='another-source';receipts[-1].write_text(json.dumps(changed))
        run=json.loads(paths[-1].read_text());run['build_receipt']=ONLINE.guest_file(receipts[-1],paths[-1].parent);paths[-1].write_text(json.dumps(run))
        with self.assertRaisesRegex(ValueError,'different owning builds'):ONLINE.write_guest_catalog(build_map,output,paths)
        build['version']='missing.json';build_map.write_text(json.dumps(build))
        with self.assertRaises(ValueError):ONLINE.write_guest_catalog(build_map,output,paths)

    def test_guest_capture_adapts_original_b4_screenshot_refs_without_editing_them(self):
        path=self.root/'observed.png';path.write_bytes(b'original PNG stand-in, no video qualification')
        original={'file':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
        capture={'observations':[{'screenshot':dict(original),'camera_evidence':{'camera_eye':{'screenshot':dict(original)}}}],
                 'export_cycle_observations':[{'screenshot':dict(original)}]}
        result=ONLINE.guest_capture_references(self.root,capture)
        expected=ONLINE.guest_file(path,self.root)
        self.assertEqual(result['observations'][0]['screenshot'],expected)
        self.assertEqual(result['observations'][0]['camera_evidence']['camera_eye']['screenshot'],expected)
        self.assertEqual(result['export_cycle_observations'][0]['screenshot'],expected)
        self.assertNotIn('bytes',capture['observations'][0]['screenshot'])
        path.write_bytes(b'mutated original')
        with self.assertRaisesRegex(AssertionError,'screenshot changed'):ONLINE.guest_capture_references(self.root,capture)

    def test_guest_fenced_reconnect_requires_new_connection_and_same_membership(self):
        before={'console':self.pose(1,10)};after={'console':dict(self.pose(1,10),connection_sha256='d'*64),'reconnected':True}
        # Pose inputs are explicit synthetic protocol observations; no target
        # or acceptance is claimed by this membership predicate.
        for row in (before,after):row['console'].update(x=10,z=10)
        self.assertTrue(ONLINE.guest_reconnected(before,after))
        for key,value in (('visit_sha256','e'*64),('reservation_sha256','f'*64),('epoch',18),('selected_profile',0),('slot',0)):
            changed=json.loads(json.dumps(after));changed['console'][key]=value
            with self.subTest(key=key),self.assertRaises(AssertionError):ONLINE.guest_reconnected(before,changed)
        changed=json.loads(json.dumps(after));changed['console']['connection_sha256']='a'*64
        self.assertFalse(ONLINE.guest_reconnected(before,changed))
        changed['console']['connection_sha256']='';self.assertRaises(AssertionError,ONLINE.guest_reconnected,before,changed)
        after['reconnected']=False;self.assertFalse(ONLINE.guest_reconnected(before,after))

    def test_reconnect_readiness_disambiguates_old_ack_without_replacing_required_movement(self):
        # A new source pose pump restarts numbering. A cached observer ACK100
        # cannot be treated as the new connection's movement baseline.
        stage={'kind':'world','room':0,'local_slot':2,'roster_mask':7,'remote_draw_mask':3,'player_x':10,'player_z':10}
        def status(ack,x,connection):
            return {'console':dict(self.pose(ack,x),x=x,z=10,connection_sha256=connection),'reconnected':True}
        old=status(100,10,'a'*64);cached=status(100,10,'d'*64);fresh=status(1,10.4,'d'*64)
        self.assertTrue(ONLINE.guest_stage_ready(old,stage))
        self.assertFalse(ONLINE.guest_warmup_ready(old,cached,stage))
        self.assertTrue(ONLINE.guest_warmup_ready(old,fresh,stage))
        self.assertFalse(ONLINE.accepted_guest_movement(cached['console'],fresh['console']))
        # Readiness is separate. A second movement still needs both a forward
        # actual ACK and further displacement in the fresh membership.
        second=status(2,10.9,'d'*64)
        self.assertTrue(ONLINE.accepted_guest_movement(fresh['console'],second['console']))
        second['console']['acknowledged_input']=second['console']['observed_pose']['acknowledged_input']=1
        self.assertFalse(ONLINE.accepted_guest_movement(fresh['console'],second['console']))
        for change in (lambda row:row['console'].pop('observed_pose'),
                       lambda row:row['console'].update(x=20),lambda row:row.update(reconnected=False)):
            value=json.loads(json.dumps(fresh));change(value)
            self.assertFalse(ONLINE.guest_warmup_ready(old,value,stage))
        self.assertFalse(ONLINE.guest_warmup_ready(old,fresh,dict(stage,remote_draw_mask=0)))

    def test_guest_room_plan_uses_portals_aisles_and_both_hidden_peer_cases(self):
        # Model only the controller/fixture protocol, not game or video success.
        # Real source-domain route/collision/movement checks live in C#.
        points={name:{'name':name,'room':24 if name.startswith('shop-') and name not in ('shop-approach',) else
                      1 if name.startswith('house-') and name not in ('house-approach',) else 0,
                      'building':7 if name.startswith('shop-') else 0,'x':0,'z':0} for name in ONLINE.GUEST_POINTS}
        console={'room':0,'goal':None};peers={0:0,1:0};calls=[];pairs=[]
        def walk(goal):
            self.assertEqual(console['room'],goal['room']);console['goal']=goal['name'];calls.append(('console-walk',goal['name']))
        def press(button):
            self.assertEqual(button,'A');name=console['goal']
            self.assertTrue(name.endswith(('-approach','-exit')))
            console['room']=(1 if name.startswith('house-') else 24) if name.endswith('-approach') else 0
            calls.append(('console-portal',console['room']))
        def command(op,**fields):
            peer=fields['companion'];calls.append((op,peer,fields.get('point',fields.get('building'))))
            if op=='walk':self.assertEqual(peers[peer],points[fields['point']]['room'])
            elif op=='enter-room':self.assertEqual(peers[peer],0);peers[peer]=1 if fields['building']==0 else 24
            elif op=='exit-room':self.assertIn(peers[peer],(1,24));peers[peer]=0
            elif op=='stage':self.assertEqual(peers[peer],0)
            else:self.fail('Unexpected control '+op)
        def pair(name,goal,mask):
            self.assertEqual(console['room'],goal['room']);pairs.append((name,mask))
            if name.startswith('inside-'):
                other=24 if console['room']==1 else 1
                self.assertEqual(peers,{peer:console['room'] if mask&(1<<peer) else other for peer in (0,1)})
            elif name=='outside-both':self.assertEqual(peers,{0:0,1:0})
            else:self.assertEqual(set(peers.values()),{1 if goal['name'].startswith('house-') else 24})
        scenes=types.SimpleNamespace(walk=walk,sample=lambda room:self.assertEqual(console['room'],room),
                                     start=lambda name:calls.append(('capture',name)),finish=lambda:calls.append(('freeze',)),pair=pair,
                                     inputs=types.SimpleNamespace(move=lambda x,y,frames:calls.append(('face-north',x,y,frames))))
        ONLINE.GuestRooms(scenes,points,types.SimpleNamespace(command=command),press,lambda:{}).run()
        expected=list(zip(('outside-before','inside-both','inside-owner-only','inside-other-guest-only','outside-after','outside-both'),(0,3,1,2,0,3)))
        self.assertEqual(pairs,expected*2)
        self.assertEqual([row for row in calls if row[0]=='face-north'],[('face-north',.5,1,2)]*2)
        console_shop=[row[1] for row in calls if row[0]=='console-walk' and row[1].startswith('shop-')]
        self.assertEqual(console_shop,['shop-approach','shop-approach','shop-aisle-south','shop-aisle-north','shop-visible-console',
                                      'shop-aisle-north','shop-aisle-south','shop-exit','shop-approach'])

    def test_actual_producer_catalog_prepares_originals_but_synthetic_video_stays_inconclusive(self):
        # Exercise the real two components together. This graph intentionally
        # has invalid AVI/PNG content, never a successful target/verifier stand-in.
        fixture_path=MODULE_PATH.parents[1]/'tests/guest-cases.py'
        spec=importlib.util.spec_from_file_location('guest_producer_pair_fixture',fixture_path)
        fixtures=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixtures)
        import guest_cases as guest
        fixture=fixtures.GuestEvidenceFixture(self.root);runs=[]
        for case in fixture.catalog['cases']:
            key=case['mode']+'-'+case['slot'].lower();original=fixture.runs[key];root=self.root/key
            status=json.loads((root/original['protocol_status']['file']).read_text())
            proof=dict(VERIFIED,schema=1,kind='console-guest',role='guest',run_id=case['run_id'],
                       local_slot=2,selected_profile=1,selected_card_slot=case['slot'],target_qualified=False,
                       untouched_other_card_scope='logical-records',checkpoint_sha256='d'*64)
            proof.update({name:True for name in ('selected_card_origin','untouched_other_card','private_home_loaded',
                         'private_inventory','home_seed','resident_ids','distinct_destination')})
            inputs=root/'assembly-inputs';inputs.mkdir()
            (inputs/'status.json').write_text(json.dumps(status));(inputs/'card-verification.json').write_text(json.dumps(proof))
            text='ANIMALTOWN VIDEO 0 0 output 640x480\n'
            windows=[]
            for index,capture in enumerate(original['captures'],1):
                text+='ANIMALTOWN QUALIFICATION START '+format(index,'08x')+' 00000001 00000001 00000000\n'
                window=json.loads(json.dumps(capture));window.update(id=index,name=capture['label'],status='collected',
                    start_marker={'session':index,'sequence':1,'clock_us':1})
                # The actual reused B4 producer emits two-field screenshots.
                def b4_refs(value):
                    if type(value) is list:return [b4_refs(item) for item in value]
                    if type(value) is not dict:return value
                    return {name:({'file':item['file'],'sha256':item['sha256']} if name=='screenshot' else b4_refs(item)) for name,item in value.items()}
                windows.append(b4_refs(window))
            markers,derivation=guest.native_marker_export(text,fixture.manifest)
            native=root/original['native_markers']['file'];native.write_bytes(markers)
            original['native_markers']=ONLINE.guest_file(native,root);original['marker_derivation']=derivation
            movement=original['movement']
            report={'scenario':'online-play','online_mode':case['mode'],'console_role':'guest','fixture_run_id':case['run_id'],
                    'physical_hardware':False,'selected_card_slot':case['slot'],'selected_profile':1,'local_slot':2,
                    'remote_slots_drawn':[0,1],'shutdown':CLEAN,'build_receipt':original['build_receipt'],
                    'fixture_public':original['fixture_public'],'windows':windows,'reconnect':original['reconnect'],
                    'originals':{name:original[name] for name in ('native_markers','marker_derivation','recordings',
                               'configurations','dolphin_package','controller_journal','control_journal')},
                    'movement':{'before':self.pose(1,10),'after':self.pose(2,10.5),
                        'status_before':{'reference':movement['before_status']},'status_after':{'reference':movement['after_status']},
                        'recording_before':movement['recording_before'],'recording_after':movement['recording_after'],'input_actions':[0]},
                    'return_recording':{name:original['return'][name] for name in ('recording_before','recording_after')},
                    'return_marker_start':0,'return_marker_end':len(markers)}
            report.update({name:True for name in ('passed','gameplay_passed','shutdown_passed','card_exported','card_verification_passed',
                         'sdk_https','sdk_wss','three_humans','remote_actors_drawn','sdk_movement','published_and_acknowledged',
                         'distinct_destination','ordered_return_journal','ready_after_ack','returned_home_world','other_card_unchanged')})
            (root/'online-play-report.json').write_text(json.dumps(report))
            runs.append(ONLINE.write_guest_run(root,inputs,root/original['build_receipt']['file']))
        build_map=self.root/'producer-build-map.json';build_map.write_text(json.dumps(fixture.catalog['build']))
        catalog=self.root/'producer-guests.json';ONLINE.write_guest_catalog(build_map,catalog,runs)
        prepared=guest.prepare_guest_summary(json.loads(catalog.read_text()),self.root,fixture.expected)
        self.assertEqual(prepared['summary']['qualification_decision'],'not-evaluated')
        self.assertEqual(len(prepared['summary']['cases']),6)
        self.assertTrue(all('MemoryCard' not in row['file'] and 'assembly-inputs' not in row['file'] for row in prepared['inventory']['files']))
        result=self.root/'producer-strict-result.json'
        command=[sys.executable,str(MODULE_PATH.with_name('verify-online-guests.py')),str(catalog),'--output',str(result)]
        for name,value in fixture.expected.items():
            option='camera-fov' if name=='camera_fov_degrees' else name.replace('_','-')
            command+=['--expected-'+option,str(value)]
        completed=subprocess.run(command,capture_output=True,text=True)
        self.assertEqual(completed.returncode,2,completed.stderr)
        self.assertFalse(json.loads(result.read_text())['qualification_provenance_verified'])


if __name__=='__main__':unittest.main()
