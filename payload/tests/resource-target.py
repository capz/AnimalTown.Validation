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
        text=('N[OSREPORT]: ANIMALTOWN TOWN LOAD BEGIN\n'
              'N[OSREPORT]: ANIMALTOWN MODEL LOAD READY '+private+'\n'
              'N[OSREPORT]: ANIMALTOWN ASSET LOAD FAILED '+private+'\n'+private)
        run='12345678-1234-4234-8234-123456789abc';original=copy.deepcopy(actions)
        summary=target.startup_observation(run,'baseline','home-wait',text,actions,3)
        self.assertEqual(summary['markers']['town-load'],1)
        self.assertEqual(summary['markers']['asset-failed'],1)
        self.assertEqual(summary['controller'],{'started':2,'completed':1,'phase':'held','cleanup_failed':True})
        self.assertNotIn(private,json.dumps(summary));self.assertEqual(actions,original)
        self.assertEqual(checked_startup(summary,run,'baseline'),summary)

    def test_startup_typed_allowlist_rejects_extra_missing_and_malformed_fields(self):
        from resource_capture import checked_startup
        run='12345678-1234-4234-8234-123456789abc'
        valid=target.startup_observation(run,'baseline','profile-wait','',[],1)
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
        run.startup_active=True;run.startup_sample_at=0;run.event_anchors=[]
        run.c={'check_runtime_failure':lambda:None,'p':types.SimpleNamespace(poll=lambda:None),
               'runtime_log_text':lambda:'ANIMALTOWN TITLE READY'}
        run.observe_events=lambda text:None;samples=[]
        run.persist=lambda:samples.append('boot')
        with patch.object(target.time,'monotonic',return_value=1):run.alive()
        run.startup_active=False
        with patch.object(target.time,'monotonic',return_value=100):run.alive()
        self.assertEqual(samples,['boot'])

    @staticmethod
    def frozen_packet_line(session=42):
        import profile_wire
        total = sum(profile_wire.QUALIFICATION_LAYOUTS[2].values())
        words = [0x4151, 2, session, 0, 77, 0, 1, 0, 3, 2, 0, total, 0, 0, 0, 0]
        words[-1] = profile_wire.crc(words[:-1])
        return 'ANIMALTOWN QUALIFICATION PACKET ' + ' '.join(f'{word:04x}' for word in words)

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
    def test_marker_offsets_are_original_utf8(self):
        line = 'ANIMALTOWN QUALIFICATION START 0000002a fffffffe 89abcdef 12345678'
        text = 'snow \u96ea\r\n' + line + '\r\n'
        marker, = target.starts(text)
        self.assertEqual(marker['log_byte_offset'], len('snow \u96ea\r\n'.encode()))
        self.assertEqual(marker['clock_us'], 0x1234567889abcdef)
        self.assertEqual(marker['sequence'], 0xfffffffe)
        self.assertEqual(text.encode()[marker['log_byte_offset']:].decode().splitlines()[0], marker['line'])

    def test_native_event_keeps_actual_clock_and_payload(self):
        event, = target.events('x ANIMALTOWN QUALIFICATION EVENT 00000003 12345678 001a62ec 00000004 89abcdef 12345678\n')
        self.assertEqual((event['kind'], event['session'], event['a'], event['b']), (3, 0x12345678, 1729260, 4))
        self.assertEqual(event['clock_us'], 0x1234567889abcdef)

    def test_setup_handoff_retains_original_prefix_and_excludes_later_expiry(self):
        marker = 'ANIMALTOWN QUALIFICATION START 0000002a 00000000 00000000 00000000'
        ready = 'ANIMALTOWN ONLINE WORLD SYNC READY'
        prefix = 'snow \u96ea\r\nANIMALTOWN ONLINE WORLD EXIT\r\n' + marker + '\r\nANIMALTOWN ONLINE CONNECT BEGIN\r\n'
        text = prefix + ready + '\r\n' + self.frozen_packet_line() + '\r\nANIMALTOWN ONLINE WORLD EXIT\r\n' + ready + '\r\n'
        boundary = target.setup_handoff(text, target.starts(text)[0])
        self.assertEqual(boundary['world_exits_before_sync'], 1)
        self.assertEqual(boundary['world_sync_ready'], {'line': ready, 'log_byte_offset': len(prefix.encode())})

    def test_setup_handoff_rejects_missing_ambiguous_stale_or_reordered_boundaries(self):
        marker = 'ANIMALTOWN QUALIFICATION START 0000002a 00000000 00000000 00000000'
        ready, connect = 'ANIMALTOWN ONLINE WORLD SYNC READY', 'ANIMALTOWN ONLINE CONNECT BEGIN'
        packet = self.frozen_packet_line()
        invalid = ([marker, connect, packet], [marker, connect, ready, ready, packet],
                   [ready, marker, connect, packet], [marker, ready, connect, packet],
                   [connect, marker, ready, packet], [marker, connect, packet, ready],
                   [marker, connect, ready], [marker, connect, ready, self.frozen_packet_line(7)],
                   [marker, connect, ready, marker.replace('0000002a', '0000002b'), packet])
        for lines in invalid:
            with self.subTest(lines=lines), self.assertRaises(AssertionError):
                text = '\n'.join(lines) + '\n';target.setup_handoff(text, target.starts(text)[0])
        text = '\n'.join([marker, connect, ready, packet]) + '\n'
        wrong = {**target.starts(text)[0], 'log_byte_offset': 1}
        with self.assertRaisesRegex(AssertionError, 'original log location'): target.setup_handoff(text, wrong)
        corrupt = text.replace(packet, packet[:-4] + ('0000' if packet[-4:] != '0000' else '0001'))
        with self.assertRaises(ValueError): target.setup_handoff(corrupt, target.starts(corrupt)[0])

    def test_setup_does_not_consume_a_world_exit_arriving_during_frozen_export(self):
        run = object.__new__(target.ResourceRun)
        marker = 'ANIMALTOWN QUALIFICATION START 0000002a 00000000 00000000 00000000'
        lines = ['ANIMALTOWN ONLINE WORLD EXIT'];run.c = {'runtime_log_text': lambda: '\n'.join(lines) + '\n'}
        def start(name):
            lines.extend([marker, 'ANIMALTOWN ONLINE RECONNECT BEGIN', 'ANIMALTOWN ONLINE WORLD SYNC READY',
                          self.frozen_packet_line(), 'ANIMALTOWN READY 1'])
            run.current = {'start_marker': target.starts(run.c['runtime_log_text']())[0]}
            return run.current
        run.start_window = start;run.persist = lambda: None
        def wait(predicate, *unused):
            result = predicate();self.assertTrue(result);return result
        run.wait = wait
        def exported(**unused):
            lines.extend(['ANIMALTOWN ONLINE WORLD EXIT', 'ANIMALTOWN ONLINE WORLD SYNC READY']);run.current = None
        run.finish_window = exported
        with patch.object(target, 'packet_log', return_value=('', 242)): run.setup('renewal')
        self.assertEqual(run.handled_world_exits, 1)
        self.assertGreater(run.c['runtime_log_text']().count('ANIMALTOWN ONLINE WORLD EXIT'), run.handled_world_exits)

    def test_sequence_requires_forward_progress_including_wrap(self):
        self.assertEqual(target.progress(1, 0xfffffffe), 3)
        for a, b in ((1, 1), (0, 1), (0x80000000, 0)):
            with self.subTest(a=a, b=b), self.assertRaises(ValueError): target.progress(a, b)

    def test_pairing_requires_the_first_actual_adapter_after_start(self):
        run = object.__new__(target.ResourceRun)
        marker = 'ANIMALTOWN QUALIFICATION START 0000002a 00000000 00000000 00000000'
        run.current = {'start_marker': {'line': marker}}
        text = [marker]
        run.c = {'runtime_log_text': lambda: '\n'.join(text)}
        with self.assertRaises(AssertionError): run.pairing_boundary()
        text[:] = ['ANIMALTOWN ONLINE ADAPTER BEGIN', marker]
        with self.assertRaises(AssertionError): run.pairing_boundary()
        text[:] = [marker, 'ANIMALTOWN ONLINE ADAPTER BEGIN']
        run.pairing_boundary()
        self.assertEqual(run.current['adapter_begin_line'], 'ANIMALTOWN ONLINE ADAPTER BEGIN')

    def test_band_samples_real_display_geometry(self):
        words = [0x4152, 1] + [0x5a5a] * 14
        for origin, width, height in ((0, 640, 480), (28, 584, 480), (0, 800, 600)):
            with self.subTest(origin=origin, width=width):
                pixels = bytearray(800 * 600 * 3)
                for bit in range(256):
                    if words[bit // 16] & 1 << (bit % 16):
                        x = origin + int((bit % 64 + .5) * width / 64)
                        y = int((370 + bit // 64 * 4) * height / 480)
                        pixels[(y * 800 + x) * 3:(y * 800 + x) * 3 + 3] = bytes([240]) * 3
                self.assertEqual(target.band(pixels, origin=origin, rendered_width=width, rendered_height=height), words)
        with self.assertRaises(ValueError): target.band(b'partial')

    def test_packet_log_retains_duplicates_and_other_sessions_are_separate(self):
        raw = 'first\npacket42\npacket7\npacket42\n'
        packets = {'packet42': [0, 0, 42, 0], 'packet7': [0, 0, 7, 0]}
        with patch.dict(sys.modules, {'profile_wire': types.SimpleNamespace(qualification_log_packet=lambda line: packets.get(line.strip()))}):
            text, unique = target.packet_log(raw, 42)
        self.assertEqual(text, 'packet42\npacket42\n');self.assertEqual(unique, 1)

    def test_frozen_pixels_require_crc_identity_and_canonical_packet_index(self):
        import profile_wire
        layouts = getattr(profile_wire, 'QUALIFICATION_LAYOUTS', {1: profile_wire.QUALIFICATION_LENGTHS})
        def image(words):
            pixels = bytearray(800 * 600 * 3)
            for bit in range(256):
                if words[bit // 16] & 1 << (bit % 16):
                    x = bit % 64 * 10 + 5;y = 370 + bit // 64 * 4
                    pixels[(y * 800 + x) * 3:(y * 800 + x) * 3 + 3] = bytes([240]) * 3
            return pixels
        for schema, layout in layouts.items():
            with self.subTest(schema=schema):
                packet = [0x4151, schema, 42, 0, 77, 0, 3, 3, 3, 0, 0, 0, 0, 0, 0, 0]
                packet[15] = profile_wire.crc(packet[:15])
                decoded = target.frozen_image(image(packet), (42, 77))
                self.assertEqual(decoded['packet_index'], 1 + (layout[2] + 2) // 3 + 1)
                self.assertEqual(decoded['words'], packet)
                self.assertIsNone(target.frozen_image(image(packet), (42, 78)))
                packet[10] ^= 1
                self.assertIsNone(target.frozen_image(image(packet), (42, 77)))

    def test_export_requires_two_actual_wraps_not_loading_presentation_count(self):
        with tempfile.TemporaryDirectory(prefix='animaltown-resource-export-check-') as folder:
            run = object.__new__(target.ResourceRun);run.root = Path(folder);run.current = {};run.sample_id = 0
            class Inputs:
                count = 0
                def cursor(self):
                    self.count += 100
                    return {'presentations': self.count, 'vi_frames': self.count}
                def wait(self, count): return self.cursor()
            run.inputs = Inputs();run.alive = lambda: None;run.persist = lambda: None
            run.c = {'screenshot': lambda name: (run.root / name).write_bytes(b'actual image placeholder'), 'rgb': lambda name: b''}
            packet = {'packet_index': 42, 'words': [0] * 16, 'session': 42, 'sequence': 77}
            with patch.object(target, 'frozen_image', return_value=packet), patch.object(target.time, 'monotonic', side_effect=[0, 1, 2, 301]):
                with self.assertRaisesRegex(TimeoutError, 'actual packet cycle'): run.export_cycle((42, 77))
            self.assertGreater(run.inputs.count, 500);self.assertNotIn('export_cycle_end', run.current)
            packets = [{**packet, 'packet_index': value} for value in (230, 4, 50, 200, 3)]
            with patch.object(target, 'frozen_image', side_effect=packets), patch.object(target.time, 'monotonic', return_value=0):
                run.export_cycle((42, 77))
            self.assertEqual(run.current['export_cycle_observations'][-1]['observed_wraps'], 2)
            self.assertIn('export_cycle_end', run.current)

    def test_failed_pixel_cycle_keeps_the_original_frozen_log(self):
        import profile_wire
        with tempfile.TemporaryDirectory(prefix='animaltown-resource-log-check-') as folder:
            run = object.__new__(target.ResourceRun);run.root = Path(folder)
            run.current = {'id': 1, 'start_marker': {'session': 42}}
            run.prefix = lambda *args: None;run.persist = lambda: None
            run.wait = lambda *args: ('original frozen native packet\n', 242)
            def failed_cycle(*args): raise TimeoutError('pixel cycle incomplete')
            run.export_cycle = failed_cycle
            with patch.object(profile_wire, 'qualification_log_packet', return_value=[0, 0, 42, 0, 77, 0] + [0] * 10):
                with self.assertRaisesRegex(TimeoutError, 'pixel cycle incomplete'): run.finish_window()
            self.assertEqual((run.root / 'resource-window-1-qualification.log').read_text(), 'original frozen native packet\n')
            self.assertIn('qualification_log', run.current);self.assertNotEqual(run.current.get('status'), 'collected')

    def test_sync_requires_real_commit_verify_publish_and_ready_in_same_session(self):
        run = object.__new__(target.ResourceRun)
        marker = 'ANIMALTOWN QUALIFICATION START 0000002a 00000000 00000000 00000000'
        run.current = {'start_marker': {'session': 42, 'line': marker}}
        run.fixture_data = {'checkpoint_bytes': 1729116}
        text = [marker]
        run.c = {'runtime_log_text': lambda: '\n'.join(text)}
        run.wait = lambda predicate, *unused: self.assertTrue(predicate())
        def event(kind, session=42, length=1729116):
            return f'ANIMALTOWN QUALIFICATION EVENT {kind:08x} {session:08x} {length:08x} 00000004 00000000 00000000'
        for missing in (2, 3, 4, 'ready'):
            with self.subTest(missing=missing):
                text[:] = [marker] + [event(kind) for kind in (2, 3, 4) if kind != missing]
                if missing != 'ready': text.append('ANIMALTOWN ONLINE JOURNAL phase 0 revision 1')
                with self.assertRaises(AssertionError): run.wait_sync()
        text[:] = [marker, event(2), event(3, session=7), event(4), 'ANIMALTOWN ONLINE JOURNAL phase 0 revision 1']
        with self.assertRaises(AssertionError): run.wait_sync()
        text[:] = [marker, 'ANIMALTOWN ONLINE JOURNAL phase 0 revision 1', event(2), event(3), event(4)]
        with self.assertRaises(AssertionError): run.wait_sync()
        text[:] = [marker, event(4), event(3), event(2), 'ANIMALTOWN ONLINE JOURNAL phase 0 revision 1']
        with self.assertRaises(AssertionError): run.wait_sync()
        text[:] = [marker, event(2), event(3), event(4), 'ANIMALTOWN ONLINE JOURNAL phase 0 revision 1']
        run.wait_sync()

    def test_live_waypoint_requires_observed_position_and_matching_capture(self):
        run = object.__new__(target.ResourceRun);run.current = {'start_marker': {'session': 42}, 'waypoint_acks': []}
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
        run.current = {'start_marker': {'session': 42}, 'waypoint_acks': [entry]};run.persist = lambda: None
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
            run.current = {'start_marker': {'session': 42}, 'waypoint_acks': [entry]};run.persist = lambda: None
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
        run.start_window = lambda *unused: setattr(run, 'current', {'start_marker': {'session': 42}, 'waypoint_acks': []})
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
        run.start_window = lambda *unused: setattr(run, 'current', {'start_marker': {'session': 42}, 'waypoint_acks': []})
        run.press = lambda *unused: None
        entry = {'world': {'session': 42, 'sequence': 10, 'room': 18}, 'screenshot': {'file': 'entry.png'}}
        run.sample = lambda *unused: entry
        run.persist = lambda: saved.append(len(run.current['waypoint_acks']))
        def failed(*unused): raise TimeoutError('No later source scene')
        run.settle_portal = failed
        with self.assertRaises(TimeoutError): run.cold_rooms()
        self.assertEqual(saved, [1]);self.assertEqual(run.current['waypoint_acks'], [entry]);self.assertNotIn('settled', entry)

    def test_cached_camera_packets_keep_individual_original_ranges_and_images(self):
        with tempfile.TemporaryDirectory(prefix='animaltown-resource-camera-check-') as folder:
            run = object.__new__(target.ResourceRun);run.root = Path(folder);run.last = {};run.sample_id = 0
            class Inputs:
                sequence = 0
                def cursor(self):
                    self.sequence += 1
                    return {'presentations': self.sequence, 'vi_frames': self.sequence}
            run.inputs = Inputs()
            run.c = {'screenshot': lambda name: (run.root / name).write_bytes(bytes([run.inputs.sequence])), 'rgb': lambda name: b''}
            def wait(predicate, *unused):
                for _ in range(3):
                    result = predicate()
                    if result: return result
                self.fail('expected a world acknowledgement')
            run.wait = wait
            packets = [{'session': 42, 'sequence': 1, 'kind': 'camera_eye', 'coordinates': [1, 2, 3]},
                       {'session': 42, 'sequence': 2, 'kind': 'camera_target', 'coordinates': [4, 5, 6]},
                       {'session': 42, 'sequence': 3, 'kind': 'world', 'flags': 9, 'room': 0}]
            with patch.object(target, 'live_image', side_effect=packets): ack = run.sample(0)
            self.assertEqual((ack['camera_eye']['sequence'], ack['camera_target']['sequence'], ack['world']['sequence']), (1, 2, 3))
            eye, target_camera = [ack['camera_evidence'][kind] for kind in ('camera_eye', 'camera_target')]
            self.assertLess(eye['recording_after']['presentations'], target_camera['recording_before']['presentations'])
            self.assertLess(target_camera['recording_after']['presentations'], ack['recording_before']['presentations'])
            images = [eye['screenshot'], target_camera['screenshot'], ack['screenshot']]
            self.assertEqual(len({image['file'] for image in images}), 3)
            for image in images:self.assertEqual(target.sha256(run.root / image['file']), image['sha256'])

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

    def test_prefix_releases_x_but_preserves_lr_for_pre_request_boundary(self):
        run = object.__new__(target.ResourceRun);sent = []
        class Inputs:
            poisoned = False
            actions = []
            def cursor(self): return {'vi_frames': 1}
            def wait(self, count): return {'vi_frames': count}
            def _send(self, commands): sent.append(commands)
            def _cleanup(self, action, commands): sent.append(commands)
        run.inputs = Inputs();action = run.prefix('X')
        self.assertTrue(action['completed']);self.assertIn('RELEASE X', sent[-1])
        self.assertNotIn('RELEASE L', sent[-1]);self.assertNotIn('RELEASE R', sent[-1])
        run.prefix('X', release=True)
        self.assertIn('RELEASE L', sent[-1]);self.assertIn('RELEASE R', sent[-1])

    def test_prefix_cleanup_cannot_replace_original_failure(self):
        run = object.__new__(target.ResourceRun)
        class Inputs:
            poisoned = False
            actions = []
            def cursor(self): return {}
            def _send(self, commands): raise TimeoutError('original')
            def _cleanup(self, action, commands): return OSError('cleanup')
        run.inputs = Inputs()
        with self.assertRaisesRegex(TimeoutError, 'original'): run.prefix('X')
        self.assertFalse(run.inputs.actions[-1]['completed'])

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
