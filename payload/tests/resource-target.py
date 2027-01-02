"""Collector failure boundaries; these tests do not qualify Dolphin/hardware."""
import importlib.util
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
spec = importlib.util.spec_from_file_location('resource_target', Path(__file__).resolve().parents[1] / 'tools/resource-target-smoke.py')
target = importlib.util.module_from_spec(spec);spec.loader.exec_module(target)


class CollectorChecks(unittest.TestCase):
    def test_startup_observation_exposes_only_fixed_types_and_progress(self):
        from resource_capture import checked_startup
        private='PRIVATE-ENDPOINT-CREDENTIAL-ERROR-SPECIES-SENTINEL'
        actions=[{'before':private,'buttons':[private],'completed':True},
                 {'pressed':private,'held':private,'completed':False,'cleanup_failure_kind':private}]
        events=[{'kind':'town_load_begin'}, {'kind':'model_load_ready','species':private},
                {'kind':'asset_failed','detail':private},{'kind':private}]
        run='12345678-1234-4234-8234-123456789abc';original=copy.deepcopy(actions)
        summary=target.startup_observation(run,'baseline','home-wait',events,actions,3)
        self.assertEqual(summary['markers']['town-load'],1)
        self.assertEqual(summary['markers']['asset-failed'],1)
        self.assertEqual(summary['controller'],{'started':2,'completed':1,'phase':'held','cleanup_failed':True})
        self.assertNotIn(private,json.dumps(summary));self.assertEqual(actions,original)
        self.assertEqual(checked_startup(summary,run,'baseline'),summary)

    def test_startup_typed_allowlist_rejects_extra_missing_and_malformed_fields(self):
        from resource_capture import checked_startup
        run='12345678-1234-4234-8234-123456789abc'
        valid=target.startup_observation(run,'baseline','profile-wait',[],[],1)
        changes=[lambda x:x.update(raw='PRIVATE'),lambda x:x.pop('markers'),
                 lambda x:x['markers'].update(species=5),lambda x:x['markers'].update(title=True),
                 lambda x:x['markers'].update(title=65536),lambda x:x['controller'].update(button='PRIVATE'),
                 lambda x:x['controller'].update(started=True),lambda x:x['controller'].update(phase='PRIVATE'),
                 lambda x:x.update(sequence=0),lambda x:x.update(role='online')]
        for change in changes:
            value=copy.deepcopy(valid);change(value)
            with self.subTest(value=value),self.assertRaises((ValueError,TypeError)):checked_startup(value,run,'baseline')

    def test_startup_sampling_stops_before_measured_gameplay(self):
        run=object.__new__(target.ResourceRun)
        run.startup_active=True;run.startup_sample_at=0;run.observer=types.SimpleNamespace(frames=lambda:[])
        run.c={'check_runtime_failure':lambda:None,'p':types.SimpleNamespace(poll=lambda:None),
               'runtime_log_text':lambda:''}
        samples=[]
        run.persist=lambda:samples.append('boot')
        with patch.object(target.time,'monotonic',return_value=1):run.alive()
        run.startup_active=False
        with patch.object(target.time,'monotonic',return_value=100):run.alive()
        self.assertEqual(samples,['boot'])

    def test_preparation_overflow_retains_rejected_attempt_before_any_backend_write(self):
        run=object.__new__(target.ResourceRun)
        run.request_id=127;run.inputs=types.SimpleNamespace(cursor=lambda:{})
        run.report={'companion_commands':[{'request':{'operation':'prepare'}} for _ in range(127)]}
        persisted=[];run.persist=lambda:persisted.append(json.loads(json.dumps(run.report)))
        with self.assertRaisesRegex(AssertionError,'preparation limit'):
            run.command('prepare',seconds=300)
        self.assertEqual(len(run.report['companion_commands']),128)
        self.assertEqual(run.report['companion_commands'][-1]['status'],'rejected')
        self.assertEqual(run.report['companion_commands'][-1]['failure_kind'],'ResourcePreparationLimit')
        self.assertEqual(persisted[-1],run.report)
    def test_sequence_requires_forward_progress_including_wrap(self):
        self.assertEqual(target.progress(1, 0xfffffffe), 3)
        for a, b in ((1, 1), (0, 1), (0x80000000, 0)):
            with self.subTest(a=a, b=b), self.assertRaises(ValueError): target.progress(a, b)

    def test_live_waypoint_requires_observed_position_and_matching_capture(self):
        run = object.__new__(target.ResourceRun);run.current = {'id': 42, 'waypoint_acks': []}
        run.persist = lambda: None;movements = []
        run.inputs = types.SimpleNamespace(move=lambda *args: movements.append(args))
        samples = iter([{'world': {'sequence': 1, 'session': 42, 'player_x': 0, 'player_z': 0}},
                        {'world': {'sequence': 2, 'session': 42, 'player_x': 1, 'player_z': 2}}])
        run.sample = lambda *args: next(samples)
        result = run.walk({'name': 'actual', 'room': 0, 'x': 1, 'z': 2})
        self.assertEqual(result['world']['sequence'], 2);self.assertEqual(len(movements), 1)
        self.assertEqual(len(run.current['waypoint_acks']), 1)
        run.sample = lambda *args: {'world': {'sequence': 3, 'session': 7, 'player_x': 1, 'player_z': 2}}
        with self.assertRaises(AssertionError): run.walk({'name': 'wrong-session', 'room': 0, 'x': 1, 'z': 2})

    def test_portal_settling_keeps_entry_and_independent_later_ack_evidence(self):
        run = object.__new__(target.ResourceRun);entry = {'world': {'session': 42, 'sequence': 10, 'room': 18},
            'goal': {'name': 'inside-3', 'room': 18, 'building': 3}, 'portal_only': True, 'screenshot': {'file': 'entry.png'}}
        run.current = {'id': 42, 'waypoint_acks': [entry]};run.persist = lambda: None
        samples = iter([{'world': {'session': 42, 'sequence': value, 'room': 18}, 'screenshot': {'file': f'scene-{value}.png'},
                         'camera_evidence': {'original': value}} for value in (11, 109, 110)])
        requested = []
        def sample(**keywords):
            requested.append(keywords);return next(samples)
        run.sample = sample
        with patch.object(target.time, 'monotonic', return_value=0): settled = run.settle_portal(entry)
        self.assertEqual([request['fresh'] for request in requested], [10, 11, 109])
        self.assertTrue(all(request['seconds'] == 180 for request in requested))
        self.assertEqual(settled['world']['sequence'], 110);self.assertEqual(settled['min_scene_delta'], 100)
        self.assertEqual(settled['goal'], entry['goal']);self.assertTrue(settled['portal_only'])
        self.assertEqual(entry['world']['sequence'], 10);self.assertEqual(entry['screenshot']['file'], 'entry.png')
        self.assertEqual(entry['settled']['camera_evidence'], {'original': 110})
        self.assertEqual(run.current['waypoint_acks'], [entry])

    def test_portal_settling_rejects_stale_reversed_wrong_capture_or_room_and_is_bounded(self):
        for sequence, session, room in ((10, 42, 18), (9, 42, 18), (110, 7, 18), (110, 42, 0)):
            run = object.__new__(target.ResourceRun);entry = {'world': {'session': 42, 'sequence': 10, 'room': 18}}
            run.current = {'id': 42, 'waypoint_acks': [entry]};run.persist = lambda: None
            run.sample = lambda **unused: {'world': {'session': session, 'sequence': sequence, 'room': room}}
            with self.subTest(sequence=sequence, session=session, room=room), self.assertRaises((ValueError, AssertionError)):
                run.settle_portal(entry)
            self.assertNotIn('settled', entry)
        run.sample = lambda **unused: self.fail('Expired settling cannot request another observation')
        with patch.object(target.time, 'monotonic', side_effect=[0, 181]), self.assertRaises(TimeoutError): run.settle_portal(entry)

    def test_cold_room_next_portal_waits_for_nested_settled_ack_without_reordering_route(self):
        run = object.__new__(target.ResourceRun)
        route = [{'name': 'dense-view', 'room': 0}, {'name': 'inside-3', 'room': 18, 'building': 3},
                 {'name': 'exit-3', 'room': 0, 'building': 3}, {'name': 'return-dense-view', 'room': 0}]
        run.fixture_data = {'route': route};run.persist = lambda: None
        run.start_window = lambda *unused: setattr(run, 'current', {'id': 42, 'waypoint_acks': []})
        def walk(goal, *unused): run.current['waypoint_acks'].append({'goal': goal})
        run.walk = walk;pressed = []
        def press(button):
            self.assertTrue(all('settled' in ack for ack in run.current['waypoint_acks'] if ack.get('portal_only')))
            pressed.append(button)
        run.press = press
        samples = iter([{'world': {'session': 42, 'sequence': sequence, 'room': room}}
                        for sequence, room in ((10, 18), (109, 18), (110, 18), (111, 0), (211, 0))])
        run.sample = lambda *args, **keywords: next(samples)
        run.settle_dense = lambda: None;run.finish_window = lambda: None
        run.cold_rooms()
        self.assertEqual(pressed, ['A', 'A'])
        self.assertEqual([ack['goal'] for ack in run.current['waypoint_acks']], route)
        self.assertEqual([ack['settled']['world']['sequence'] for ack in run.current['waypoint_acks'] if ack.get('portal_only')], [110, 211])
        self.assertTrue(run.position_ready)

    def test_cold_room_failed_settling_retains_entry_ack_before_failure(self):
        run = object.__new__(target.ResourceRun);goal = {'name': 'inside-3', 'room': 18, 'building': 3}
        run.fixture_data = {'route': [goal]};saved = []
        run.start_window = lambda *unused: setattr(run, 'current', {'id': 42, 'waypoint_acks': []})
        run.press = lambda *unused: None
        entry = {'world': {'session': 42, 'sequence': 10, 'room': 18}, 'screenshot': {'file': 'entry.png'}}
        run.sample = lambda *unused: entry
        run.persist = lambda: saved.append(len(run.current['waypoint_acks']))
        def failed(*unused): raise TimeoutError('No later source scene')
        run.settle_portal = failed
        with self.assertRaises(TimeoutError): run.cold_rooms()
        self.assertEqual(saved, [1]);self.assertEqual(run.current['waypoint_acks'], [entry]);self.assertNotIn('settled', entry)

    def test_camera_and_world_come_from_same_debugger_presentation(self):
        run=object.__new__(target.ResourceRun)
        run.current={'id':42,'recording_start':{'presentations':0}}
        run.inputs=types.SimpleNamespace(cursor=lambda:{'presentations':1})
        frame={'presentation':1,'world':{'scene_kind':0,'room':0,'player_x':1,'player_z':2},
               'camera':{'width':640,'height':480,'eye':[0,0,1],'target':[0,0,0]}}
        run.observer=types.SimpleNamespace(frames=lambda:[frame])
        run.wait=lambda predicate,*args:predicate()
        result=run.sample(0)
        self.assertEqual(result['camera'],frame['camera'])
        self.assertEqual(result['world']['session'],42)
        self.assertEqual(result['world']['sequence'],1)
        self.assertIsNone(run.sample(0,fresh=1))
        self.assertIsNone(run.sample(2))

    def test_static_dense_window_never_corrects_a_drifting_pose(self):
        run = object.__new__(target.ResourceRun);run.position_ready = True
        run.fixture_data = {'route': [{'name': 'dense-view', 'room': 0, 'x': 1., 'z': 2.}]}
        run.start_window = lambda *args, **kwargs: setattr(run, 'current', {'waypoint_acks': []})
        run.sample = lambda *args: {'world': {'player_x': 1.2, 'player_z': 2.}}
        def forbidden_walk(*args): self.fail('corrective walking cannot occur inside a static sample')
        run.walk = forbidden_walk
        with self.assertRaisesRegex(AssertionError, 'drifted'): run.dense('steady-dense-1', 600)

    def test_position_settling_uses_tighter_tolerance_and_actual_later_pose(self):
        run = object.__new__(target.ResourceRun)
        goal = {'name': 'dense-view', 'room': 0, 'x': 1., 'z': 2.}
        run.fixture_data = {'route': [goal]};run.current = {'waypoint_acks': []};run.persist = lambda: None
        tolerances = [];waits = [];sequence = iter((1, 3))
        def walk(point, tolerance):
            self.assertEqual(point, goal);tolerances.append(tolerance)
            return {'world': {'sequence': next(sequence)}}
        run.walk = walk;run.inputs = types.SimpleNamespace(wait=waits.append)
        observed = iter([{'world': {'sequence': 2, 'player_x': 1.2, 'player_z': 2.}},
                         {'world': {'sequence': 4, 'player_x': 1.05, 'player_z': 2.}}])
        run.sample = lambda *args: next(observed)
        run.settle_dense()
        self.assertEqual(tolerances, [.10, .10]);self.assertEqual(waits, [10, 10])
        self.assertEqual(run.current['waypoint_acks'][-1]['world']['sequence'], 4)

    def test_finalization_fails_closed_and_never_qualifies_resources(self):
        with tempfile.TemporaryDirectory(prefix='animaltown-resource-target-check-') as folder:
            path, proof = Path(folder) / 'run.json', Path(folder) / 'proof.json'
            good = {'stages': {'scenario_complete': True, 'card_exported': True,
                               'shutdown': {'clean_exit': True, 'forced_kill': False, 'returncode': 0}},
                    'qualification_decision': 'not-evaluated'}
            target.save(proof, {'passed': True, 'physical_hardware': False})
            for mutation in ('scenario', 'shutdown', 'forced', 'returncode', 'export', 'failure', 'exit', 'receipt'):
                with self.subTest(mutation=mutation):
                    report = json.loads(json.dumps(good));report['stages']['card_verification'] = {'stale': True}
                    code = 0
                    if mutation == 'scenario': report['stages']['scenario_complete'] = False
                    if mutation == 'shutdown': report['stages']['shutdown'].pop('clean_exit')
                    if mutation == 'forced': report['stages']['shutdown']['forced_kill'] = True
                    if mutation == 'returncode': report['stages']['shutdown']['returncode'] = -11
                    if mutation == 'export': report['stages']['card_exported'] = False
                    if mutation == 'failure': report['failure_kind'] = 'TimeoutError'
                    if mutation == 'exit': code = 1
                    target.save(proof, {'passed': mutation != 'receipt', 'physical_hardware': False})
                    target.save(path, report)
                    with self.assertRaises(AssertionError): target.finalize(path, proof, code)
                    self.assertNotIn('card_verification', json.loads(path.read_text())['stages'])
            target.save(path, good);target.save(proof, {'passed': True, 'physical_hardware': False})
            target.finalize(path, proof, 0);report = json.loads(path.read_text())
            self.assertIn('card_verification', report['stages'])
            self.assertEqual(report['qualification_decision'], 'not-evaluated');self.assertNotIn('passed', report)

    def test_failed_shutdown_retains_original_files_without_exporting_card(self):
        with tempfile.TemporaryDirectory(prefix='animaltown-resource-shutdown-check-') as folder:
            root = Path(folder);user = root / 'user';(user / 'Config').mkdir(parents=True)
            (user / 'Dump/Frames').mkdir(parents=True);(user / 'Logs').mkdir()
            movie = user / 'Dump/Frames/original.avi';movie.write_bytes(b'original incomplete AVI')
            (root / 'emulator.log').write_text('shutdown failed')
            for name in ('Dolphin.ini', 'GFX.ini', 'GCPadNew.ini', 'Logger.ini'): (user / 'Config' / name).write_text('original config')
            target.save(root / 'resource-run.json', {'stages': {'scenario_complete': True}, 'configurations': {}, 'fixture': {}})
            driver = types.SimpleNamespace(fixture=root / 'fixture', event_anchors=[], observe_events=lambda text: None)
            def no_export(*args): raise AssertionError('export must not run')
            context = {'root': root, 'user': user, 'resource_driver': driver, 'options_card_files': no_export, 'runtime_log_text': lambda: 'original log\n'}
            with self.assertRaisesRegex(AssertionError, 'clean emulator exit'):
                target.finish(context, {'returncode': -11, 'clean_exit': False, 'forced_kill': False})
            report = json.loads((root / 'resource-run.json').read_text())
            self.assertFalse(report['stages']['card_exported'])
            self.assertEqual(report['stages']['shutdown']['returncode'], -11)
            self.assertEqual(report['recordings'][0]['sha256'], target.sha256(movie))
            self.assertEqual(report['native_log']['sha256'], target.sha256(root / 'resource-native.log'))
            self.assertNotIn('passed', report)


if __name__ == '__main__': unittest.main()
