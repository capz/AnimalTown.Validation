"""Synthetic session relationships; these fixtures never establish target proof.

No cards, credentials, original target recordings or execution attestations are
fabricated. Small public receipt files exercise the existing CI trust boundary:
the actual collector must run the separate C# verifier before private cleanup.
"""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
import subprocess

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))


def load(name, path):
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


import resource_sessions as SESSIONS
WINDOW_FIXTURES = load('synthetic_window_fixtures', ROOT / 'tests' / 'resource-windows.py')
from resource_provenance import EvidenceError, Inputs
from resource_windows import GROUPS, PLAN, WindowError, validate_groups, validate_window
from resource_video import VideoIndex


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class PublicCardFixture:
    """Only receipt schema and public identities, not a substitute card verifier."""
    def __init__(self, root, role):
        self.root, self.role = root, role
        self.fixture = {'checkpoint_sha256': 'c' * 64, 'canonical_sha256': 'd' * 64}
        receipt = self.write('fixture.json', {'schema': 1, 'synthetic': True})
        self.status = {
            'schema': 1, 'kind': 'resource-target', 'physical_hardware': False,
            'fixture_sha256': receipt['sha256'], 'canonical_sha256': self.fixture['canonical_sha256'],
            'checkpoint_sha256': self.fixture['checkpoint_sha256'],
            'seen_owner_active': role == 'online', 'returned': role == 'online',
            'fingerprint': 'e' * 64, 'revision': 7,
            'upgrades': [self.upgrade(1, 1), self.upgrade(2, 1), self.upgrade(1, 2), self.upgrade(2, 2)]}
        self.proof = {'schema': 1, 'passed': True, 'physical_hardware': False}
        if role == 'baseline':
            self.proof.update(original_records_unchanged=True, checkpoint_sha256=self.fixture['checkpoint_sha256'])
        else:
            self.proof.update(home_identity=True, private_home_loaded=True, ready_journal=True,
                              acknowledged_fingerprint=True, checkpoint_sha256=self.status['fingerprint'])
        self.run = {'fixture': {'receipt': receipt}, 'stages': {
            'scenario_complete': True, 'card_exported': True,
            'shutdown': {'returncode': 0, 'clean_exit': True, 'forced_kill': False}}}
        self.text = ('ANIMALTOWN ONLINE JOURNAL phase 0 revision 6\n'
                     'ANIMALTOWN ONLINE JOURNAL phase 0 revision 7\n')
        self.refresh()

    @staticmethod
    def upgrade(slot, generation):
        return {'slot': slot, 'http_status': 101, 'subprotocol': 'animaltown.v1',
                'wire_version': 1, 'type': 'Pong', 'epoch': 17,
                'device_generation': generation, 'membership_sha256': str(slot) * 64}

    def write(self, name, value):
        data = json.dumps(value, sort_keys=True, separators=(',', ':')).encode()
        (self.root / name).write_bytes(data)
        return {'file': name, 'sha256': sha256(data)}

    def refresh(self):
        self.run['fixture']['protocol_status'] = self.write('protocol-status.json', self.status)
        proof = self.write('card-proof.json', self.proof)
        self.run['stages']['card_verification'] = {
            'receipt': proof['file'], 'sha256': proof['sha256'], 'verifier_exit_code': 0}

    def checked(self):
        return SESSIONS.card(Inputs(self.root), self.run, self.fixture, self.text, self.role)


def fixed_windows(role='online'):
    prefix = ['cold-rooms'] if role == 'baseline' else ['pairing', 'maximum-sync', 'wss-setup', 'cold-rooms', 'reconnect']
    result = [{'name': name} for name in prefix]
    for name in GROUPS:
        count = PLAN['extended_segments'] if name == 'extended-dense' else PLAN['steady_segments']
        for segment in range(1, count + 1):
            qualified, records, start, events = WINDOW_FIXTURES.sample(role, name)
            window = validate_window(qualified, records, name, role, WINDOW_FIXTURES.FIXTURE, start, events)
            window['segment'] = segment
            result.append(window)
    return result


def comparison_run(minimum=33000, maximum=33249):
    qualified, _, _, _ = WINDOW_FIXTURES.sample()
    return {'groups': {'steady-dense-1': {'intervals': 8000, 'segments': 4,
                'p95': {'minimum_us': minimum, 'maximum_us': maximum}}},
            'windows': [{'name': 'steady-dense-1', 'segment':1,'qualified': qualified}]}


class CardRelationshipChecks(unittest.TestCase):
    def make(self, role='online'):
        temporary = tempfile.TemporaryDirectory(prefix='animaltown-public-session-tests-')
        self.addCleanup(temporary.cleanup)
        return PublicCardFixture(Path(temporary.name), role)

    def rejected(self, fixture, pattern=None):
        with self.assertRaises((WindowError, EvidenceError)) as caught:
            fixture.checked()
        if pattern is not None:
            self.assertRegex(str(caught.exception), pattern)

    def test_existing_baseline_and_online_public_verifier_schemas_join(self):
        for role in ('baseline', 'online'):
            with self.subTest(role=role):
                fixture = self.make(role)
                result = fixture.checked()
                self.assertEqual(result['checkpoint_sha256'], fixture.proof['checkpoint_sha256'])
                self.assertIn('C#', result['owning_verifier'])

    def test_shutdown_and_export_cannot_be_overridden_by_successful_proof(self):
        mutations = (
            lambda value: value['stages']['shutdown'].__setitem__('returncode', -11),
            lambda value: value['stages']['shutdown'].__setitem__('returncode', False),
            lambda value: value['stages']['shutdown'].__setitem__('clean_exit', False),
            lambda value: value['stages']['shutdown'].__setitem__('forced_kill', True),
            lambda value: value['stages'].__setitem__('scenario_complete', False),
            lambda value: value['stages'].__setitem__('card_exported', False))
        for number, mutate in enumerate(mutations):
            with self.subTest(mutation=number):
                fixture = self.make(); mutate(fixture.run)
                self.rejected(fixture, 'clean-exit/export')

    def test_actual_successful_verifier_invocation_and_hashed_proof_are_required(self):
        for exit_code in (1, -11, False, None):
            with self.subTest(exit_code=exit_code):
                fixture = self.make()
                fixture.run['stages']['card_verification']['verifier_exit_code'] = exit_code
                self.rejected(fixture, 'verifier did not exit')
        fixture = self.make()
        fixture.write('card-proof.json', dict(fixture.proof, checkpoint_sha256='f' * 64))
        self.rejected(fixture, 'file changed')
        fixture = self.make(); fixture.proof['passed'] = False; fixture.refresh()
        self.rejected(fixture, 'C# card proof')

    def test_baseline_requires_unchanged_checkpoint_and_no_active_session(self):
        mutations = (
            lambda value: value.proof.__setitem__('original_records_unchanged', False),
            lambda value: value.proof.__setitem__('checkpoint_sha256', 'e' * 64),
            lambda value: value.status.__setitem__('seen_owner_active', True),
            lambda value: value.status.__setitem__('checkpoint_sha256', 'f' * 64))
        for number, mutate in enumerate(mutations):
            with self.subTest(mutation=number):
                fixture = self.make('baseline'); mutate(fixture); fixture.refresh()
                self.rejected(fixture)

    def test_online_proof_joins_prepared_fixture_canonical_checkpoint_and_final_fingerprint(self):
        for field in ('fixture_sha256', 'canonical_sha256', 'checkpoint_sha256', 'fingerprint'):
            with self.subTest(field=field):
                fixture = self.make(); fixture.status[field] = 'f' * 64; fixture.refresh()
                self.rejected(fixture)
        for field in ('home_identity', 'private_home_loaded', 'ready_journal', 'acknowledged_fingerprint'):
            with self.subTest(proof=field):
                fixture = self.make(); fixture.proof[field] = False; fixture.refresh()
                self.rejected(fixture, 'Ready-journal proof')
        for field in ('returned', 'seen_owner_active'):
            with self.subTest(status=field):
                fixture = self.make(); fixture.status[field] = False; fixture.refresh()
                self.rejected(fixture)

    def test_final_source_journal_revision_is_required_not_an_earlier_ready(self):
        for text in ('', 'ANIMALTOWN ONLINE JOURNAL phase 0 revision 6\n',
                     'ANIMALTOWN ONLINE JOURNAL phase 0 revision 7\nANIMALTOWN ONLINE JOURNAL phase 0 revision 8\n'):
            with self.subTest(text=text):
                fixture = self.make(); fixture.text = text
                self.rejected(fixture, 'journal.*revision differ')

    def test_protocol_requires_both_actual_upgrades_and_validated_pong_fields(self):
        for field, value in (('http_status', 200), ('subprotocol', 'other'), ('wire_version', 2),
                             ('type', 'Pose'), ('epoch', 0), ('device_generation', 0),
                             ('membership_sha256', 'X' * 64), ('slot', True)):
            with self.subTest(field=field):
                fixture = self.make(); fixture.status['upgrades'][0][field] = value; fixture.refresh()
                self.rejected(fixture, 'protocol/generation')
        fixture = self.make()
        fixture.status['upgrades'] = [row for row in fixture.status['upgrades'] if row['slot'] == 1]
        fixture.refresh(); self.rejected(fixture, 'renewal')

    def test_renewal_cannot_reuse_generation_reorder_or_change_visit(self):
        for generations in ((1, 1), (2, 1)):
            fixture = self.make()
            for row, generation in zip((row for row in fixture.status['upgrades'] if row['slot'] == 1), generations):
                row['device_generation'] = generation
            fixture.refresh(); self.rejected(fixture, 'renewal')
        fixture = self.make(); fixture.status['upgrades'][2]['membership_sha256'] = 'f' * 64
        fixture.refresh(); self.rejected(fixture, 'renewal')


class FixedPlanChecks(unittest.TestCase):
    def test_full_fixed_plans_with_explicit_positioning_and_renewal_are_accepted(self):
        for role in ('baseline', 'online'):
            SESSIONS.plan_order(fixed_windows(role), role)
        windows = fixed_windows()
        windows.insert(5, {'name': 'positioning'})
        windows[10:10] = [{'name': 'renewal'}, {'name': 'positioning'}]
        SESSIONS.plan_order(windows, 'online')

    def test_plan_cannot_drop_repeat_reorder_or_replace_required_windows(self):
        mutations = (
            lambda value: value.pop(),
            lambda value: value.append(copy.deepcopy(value[-1])),
            lambda value: value.__setitem__(slice(0, 2), list(reversed(value[:2]))),
            lambda value: value.__setitem__(6, {'name': 'positioning'}),
            lambda value: value.insert(8, {'name': 'positioning'}))
        for number, mutate in enumerate(mutations):
            with self.subTest(mutation=number):
                windows = fixed_windows(); mutate(windows)
                with self.assertRaises(WindowError): SESSIONS.plan_order(windows, 'online')
        windows = fixed_windows('baseline'); windows[2:2] = [{'name': 'renewal'}, {'name': 'positioning'}]
        with self.assertRaises(WindowError): SESSIONS.plan_order(windows, 'baseline')

    def test_segment_indices_duration_and_counts_cannot_select_best_samples(self):
        windows = fixed_windows()[5:]
        groups = validate_groups(windows, 'online', PLAN)
        self.assertEqual(groups['steady-dense-1']['intervals'], 8000)
        self.assertEqual(groups['extended-dense']['intervals'], 42000)
        mutations = (
            lambda value: value.pop(),
            lambda value: value[1].__setitem__('segment', 1),
            lambda value: value.__setitem__(slice(0, 2), list(reversed(value[:2]))),
            lambda value: value[0].__setitem__('end_us', value[0]['start_us'] + 57_999_999))
        for number, mutate in enumerate(mutations):
            with self.subTest(mutation=number):
                changed = copy.deepcopy(windows); mutate(changed)
                with self.assertRaises(WindowError): validate_groups(changed, 'online', PLAN)
        with self.assertRaises(WindowError):
            validate_groups(windows, 'online', dict(PLAN, id='dense-winter-development-v1'))

    def test_slow_or_overflow_segment_is_pooled_instead_of_discarded(self):
        windows = fixed_windows()[5:]
        # A quarter of the first group's original intervals fall in overflow.
        windows[3]['records'][4] = [0] * 512
        windows[3]['records'][4][511] = windows[3]['records'][2][2]
        windows[3]['records'][2][3] = 128000
        groups = validate_groups(windows, 'online', PLAN)
        self.assertEqual(groups['steady-dense-1']['p95'], {'minimum_us': 127750, 'maximum_us': None})
        self.assertEqual(groups['steady-dense-1']['intervals'], 8000)


class MatchedGroupChecks(unittest.TestCase):
    def compare(self, baseline, online):
        return SESSIONS.compare_group(baseline, online, 'steady-dense-1')['comparison']

    def test_conservative_p95_bounds_pass_fail_and_inconclusive(self):
        baseline = comparison_run()
        for lower, upper, expected in ((33750, 33999, 'pass'), (34000, 34249, 'inconclusive'),
                                       (34500, 34749, 'fail')):
            with self.subTest(online_bin=(lower, upper)):
                decision = self.compare(baseline, comparison_run(lower, upper))
                self.assertEqual(decision['result'], expected)
                self.assertEqual(decision['minimum_added_p95_us'], lower - 33249)
                self.assertEqual(decision['maximum_added_p95_us'], upper - 33000)

    def test_histogram_overflow_never_becomes_a_pass(self):
        for role in ('baseline', 'online'):
            baseline, online = comparison_run(), comparison_run()
            (baseline if role == 'baseline' else online)['groups']['steady-dense-1']['p95'] = {
                'minimum_us': 127750, 'maximum_us': None}
            self.assertEqual(self.compare(baseline, online)['result'], 'inconclusive')

    def test_actual_particle_weather_matches_without_requiring_snowfall(self):
        baseline, online = comparison_run(), comparison_run()
        self.assertEqual(self.compare(baseline, online)['result'], 'pass')
        online['windows'][0]['qualified']['observations']['weather_any'] |= 4
        with self.assertRaisesRegex(WindowError, 'Particle|weather/particle'): self.compare(baseline, online)
        # Conditions are pooled across every segment, including a late sample.
        online = comparison_run();online['windows'].append(copy.deepcopy(online['windows'][0]));online['windows'][1]['segment']=2
        baseline['windows'].append(copy.deepcopy(baseline['windows'][0]));baseline['windows'][1]['segment']=2
        online['windows'][1]['qualified']['observations']['weather_all'] &= ~128
        with self.assertRaisesRegex(WindowError, 'weather/particle'): self.compare(baseline, online)

    def test_equal_aggregate_weather_cannot_hide_different_sample_workloads(self):
        baseline,online=comparison_run(),comparison_run()
        for run in (baseline,online):
            run['windows']=[dict(copy.deepcopy(run['windows'][0]),segment=segment) for segment in range(1,5)]
        for run,count in ((baseline,3),(online,1)):
            for window in run['windows'][:count]:
                for field in ('weather_all','weather_any'):window['qualified']['observations'][field]|=4
        self.assertEqual(SESSIONS.group_conditions(baseline['windows'],'steady-dense-1')['weather_any'],
                         SESSIONS.group_conditions(online['windows'],'steady-dense-1')['weather_any'])
        with self.assertRaisesRegex(WindowError,'weather/particle'):self.compare(baseline,online)
        for run in (baseline,online):
            for window in run['windows']:window['qualified']['observations']['weather_any']|=4
        with self.assertRaisesRegex(WindowError,'distribution'):self.compare(baseline,online)

    def test_camera_and_player_comparison_bounds_are_not_relaxed(self):
        for field in ('camera_eye_bounds', 'camera_target_bounds'):
            for edge in ('minimum', 'maximum'):
                with self.subTest(field=field, edge=edge):
                    baseline, online = comparison_run(), comparison_run()
                    online['windows'][0]['qualified']['observations'][field][edge][0] += .25
                    self.assertEqual(self.compare(baseline, online)['result'], 'pass')
                    online['windows'][0]['qualified']['observations'][field][edge][0] += 1 / 65536
                    with self.assertRaisesRegex(WindowError, 'camera bounds'): self.compare(baseline, online)
        for edge in ('x_min', 'x_max', 'z_min', 'z_max'):
            with self.subTest(player=edge):
                baseline, online = comparison_run(), comparison_run()
                online['windows'][0]['qualified']['observations']['player_bounds'][edge] += .25 + 1 / 65536
                with self.assertRaisesRegex(WindowError, 'player bounds'): self.compare(baseline, online)


class CompanionAndNativeChecks(unittest.TestCase):
    def setUp(self):
        locations=[{'file':'original.avi','file_presentation':at,'file_vi':at*2,'chunk_offset':100+at*32,
                    'payload_offset':108+at*32,'payload_bytes':16} for at in range(1,11)]
        self.video={'locations':locations,'presentation_vis':[at*2 for at in range(1,11)],'total_vi':21}
        self.index=VideoIndex(self.video)
    def cursor(self,count):
        return {'presentations':count,'vi_frames':count*2,'last_presentation':self.video['locations'][count-1] if count else None}
    def journal(self):
        rows=[]
        for number,operation in enumerate(('fence','prepare'),1):
            request={'schema':1,'id':number,'operation':operation}
            ack={'schema':1,'id':number,'operation':operation,'status':'complete','error':'','companions':[
                {'slot':slot,'epoch':17,'room':0,'x':36.5,'z':29.5,'connected':True,'membership_sha256':str(slot)*64} for slot in (1,2)]}
            if operation=='prepare':request['seconds']=300;ack['prepared_access_seconds']=[590,591]
            rows.append({'request':request,'ack':ack,'status':'complete','recording_before':self.cursor(number*2-2),
                         'recording_after':self.cursor(number*2)})
        run={'role':'online','companion_commands':rows}
        proof={'protocol_status':{'upgrades':[PublicCardFixture.upgrade(slot,1) for slot in (1,2)],'fenced':True,'reconnected':True,
                                 'prepare_count':1,'maximum_prepares':127,'maximum_upgrades':256,'last_command_id':2}}
        return run,proof
    def test_actual_companion_acknowledgements_and_explicit_lease_preparation(self):
        run,proof=self.journal();SESSIONS.companion_journal(run,self.index,[],proof)
        SESSIONS.companion_journal({'role':'baseline'},self.index,[],{})
    def test_failed_mixed_or_reordered_companion_control_cannot_pass(self):
        changes=(lambda r:r['companion_commands'][0]['ack'].__setitem__('status','rejected'),
                 lambda r:r['companion_commands'][0]['ack']['companions'][0].__setitem__('epoch',18),
                 lambda r:r['companion_commands'][0]['ack']['companions'][0].__setitem__('connected',False),
                 lambda r:r['companion_commands'][1]['ack'].__setitem__('prepared_access_seconds',[299,600]),
                 lambda r:r['companion_commands'][1]['request'].__setitem__('seconds',601),
                 lambda r:r['companion_commands'].reverse(),
                 lambda r:r['companion_commands'][1].__setitem__('recording_before',self.cursor(1)))
        for change in changes:
            run,proof=self.journal();change(run)
            with self.assertRaises(WindowError):SESSIONS.companion_journal(run,self.index,[],proof)
    def test_companion_replacement_during_static_sample_is_rejected(self):
        run,proof=self.journal()
        with self.assertRaisesRegex(WindowError,'inside a static'):
            SESSIONS.companion_journal(run,self.index,[{'name':'steady-dense-1','video_bounds':(3,8)}],proof)
        run['role']='baseline'
        with self.assertRaises(WindowError):SESSIONS.companion_journal(run,self.index,[],proof)
    def test_complete_history_cap_and_extra_preparation_are_bounded_without_trimming(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        value=PublicCardFixture(Path(temporary.name),'online')
        value.status['upgrades']=[PublicCardFixture.upgrade(slot,generation) for generation in range(1,129) for slot in (1,2)]
        value.refresh();self.assertEqual(len(value.checked()['protocol_status']['upgrades']),256)
        value.status['upgrades'].append(PublicCardFixture.upgrade(1,129));value.refresh()
        with self.assertRaisesRegex(WindowError,'bounded'):value.checked()
        run,proof=self.journal();run['companion_commands']=[copy.deepcopy(run['companion_commands'][0])]+[
            copy.deepcopy(run['companion_commands'][1]) for _ in range(128)]
        proof['protocol_status'].update(prepare_count=128,last_command_id=129)
        with self.assertRaisesRegex(WindowError,'bounded fixture'):SESSIONS.companion_journal(run,self.index,[],proof)
    def test_outside_same_session_packets_cannot_extend_the_measured_video_span(self):
        # Four in-window presentations cover 0.1s. An outside replay at60s
        # previously supplied enough apparent time for this short range.
        locations=self.video['locations'];self.video['presentation_vis']=[2,4,6,8,10,12,14,16,18,3600]
        index=VideoIndex(self.video)
        self.video['live']={(42,1,'world'):{'locations':[locations[0],locations[9]]},
                            (42,2,'world'):{'locations':[locations[3]]}}
        with self.assertRaisesRegex(WindowError,'fixed guest-time'):
            SESSIONS.fixed_video_span(self.video,index,{'session':42,'video_bounds':(0,4)})
        SESSIONS.fixed_video_span(self.video,index,{'session':42,'video_bounds':(0,10)})
    def test_native_markers_offsets_deadline_and_observation_order_are_original(self):
        start='ANIMALTOWN QUALIFICATION START 0000002a 00000000 000003e8 00000000'
        event='ANIMALTOWN QUALIFICATION EVENT 00000001 0000002a 000f4240 00000000 000007d0 00000000'
        text='snow \u96ea\n'+start+'\n'+event+'\n'
        run={'start_markers':[{'session':42,'sequence':0,'clock_us':1000,'line':start,
                              'log_byte_offset':len('snow \u96ea\n'.encode())}],
             'native_events':[{'kind':1,'session':42,'a':1000000,'b':0,'clock_us':2000,'line':event,
                               'recording_observed':self.cursor(2)}]}
        SESSIONS.native_claims(run,text,self.index)
        changed=copy.deepcopy(run);changed['start_markers'][0]['log_byte_offset']-=1
        with self.assertRaises(WindowError):SESSIONS.native_claims(changed,text,self.index)
        changed_text=text.replace('000f4240','ffffffff');changed=copy.deepcopy(run)
        changed['native_events'][0].update(a=0xffffffff,line=event.replace('000f4240','ffffffff'))
        with self.assertRaisesRegex(WindowError,'lifetime'):SESSIONS.native_claims(changed,changed_text,self.index)


class SchemaTwoDispatchChecks(unittest.TestCase):
    def make(self):
        temporary=tempfile.TemporaryDirectory(prefix='animaltown-schema-two-tests-');self.addCleanup(temporary.cleanup)
        return WINDOW_FIXTURES.FIX.EvidenceFixture(Path(temporary.name))
    def test_real_build_join_remains_inconclusive_without_reports_or_original_video(self):
        value=self.make();spec={'schema':2,'build':value.inputs['build'],'baseline_report':'absent.json','online_report':'absent.json'}
        result=SESSIONS.verify_session_pair(spec,value.root,value.expected)
        self.assertTrue(result['artifact_provenance_verified'],result);self.assertFalse(result['qualification_provenance_verified'])
        self.assertEqual(result['comparison']['result'],'inconclusive');self.assertIn('Missing evidence',result['comparison']['reason'])
        expected=dict(value.expected,main='f'*40)
        result=SESSIONS.verify_session_pair(spec,value.root,expected)
        self.assertFalse(result['artifact_provenance_verified']);self.assertEqual(result['comparison']['result'],'inconclusive')
    def test_real_schema_two_cli_dispatch_preserves_incomplete_exit_status(self):
        value=self.make();spec={'schema':2,'build':value.inputs['build'],'baseline_report':'absent.json','online_report':'absent.json'}
        value.write_json('schema2.json',spec)
        command=[sys.executable,'-B',str(ROOT/'tools/verify-online-resources.py'),str(value.root/'schema2.json')]
        for key in ('source','main','harness','harness_manifest_sha256'):
            command+=['--expected-'+key.replace('_','-'),value.expected[key]]
        result=subprocess.run(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=False,timeout=30)
        self.assertEqual(result.returncode,2,result.stderr.decode())
        proof=json.loads(result.stdout);self.assertEqual(proof['schema'],2)
        self.assertTrue(proof['artifact_provenance_verified']);self.assertFalse(proof['qualification_provenance_verified'])
        self.assertEqual(proof['comparison']['result'],'inconclusive')


if __name__ == '__main__':
    unittest.main(verbosity=2)
