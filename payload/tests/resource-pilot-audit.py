"""Synthetic development graph; only the original AVI decoder is substituted.

Packets, source logs, build files, public proofs and all cursor relationships
exercise the actual readers. This is never an emulator or performance result.
"""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import resource_pilot_audit as A
from profile_wire import QualificationAssembler, crc
from resource_windows import GROUPS, SETUP, WindowError
from resource_provenance import EvidenceError, verify_pair

spec = importlib.util.spec_from_file_location('original_graph_fixture', Path(__file__).with_name('resource-session-graph.py'))
G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)


class DevelopmentGraph(G.GraphFixture):
    """Use the existing artifact/packet builders with genuine short samples."""
    def make_run(self, role):
        online = role == 'online'
        video = {'locations': [], 'presentation_vis': [], 'total_vi': 0,
                 'frozen': {}, 'live': {}, 'invalid': [], 'unrecognized': []}
        run = {'schema': 1, 'producer': 'animaltown-resource-target',
               'run_id': str(__import__('uuid').uuid4()), 'role': role, 'profile': 'development',
               'physical_hardware': False, 'qualification_decision': 'not-evaluated',
               'plan': copy.deepcopy(A.DEVELOPMENT_PLAN), 'actions': [], 'windows': [],
               'start_markers': [], 'native_events': [], 'companion_commands': [],
               'artifacts': {'iso': self.write(role + '/exact.iso', (self.root / 'AnimalTown-test.nkit.iso').read_bytes()),
                             'build_receipt': 'online-play-build.json'}, 'configurations': {},
               'fixture': {'receipt': self.fixture_ref, 'initial_records': self.fixture['records'],
                           'canonical': self.write(role + '/canonical-public.bin', b'synthetic public canonical bytes')}}
        for name, path in self.artifact.inputs[role]['configurations'].items():
            run['configurations'][name] = self.write(role + '/' + name, (self.root / path).read_bytes())
        names = ['cold-rooms'] if not online else ['pairing', 'maximum-sync', 'wss-setup', 'cold-rooms', 'reconnect', 'positioning']
        names += list(GROUPS)
        text, clock, generation = [], 1000, 0
        def line(value):
            text.append(value + '\n')
        def event(kind, sid, first, second, when):
            value = f'ANIMALTOWN QUALIFICATION EVENT {kind:08x} {sid:08x} {first:08x} {second:08x} {when&0xffffffff:08x} {when>>32:08x}'
            line(value)
            run['native_events'].append({'kind': kind, 'session': sid, 'a': first, 'b': second,
                'clock_us': when, 'line': value, 'recording_observed': self.cursor(video)})
        def command(operation):
            before = self.cursor(video)
            self.add_frame(video)
            number = len(run['companion_commands']) + 1
            request = {'schema': 1, 'id': number, 'operation': operation}
            ack = {'schema': 1, 'id': number, 'operation': operation, 'status': 'complete', 'error': '',
                   'companions': [{'slot': slot, 'epoch': 17, 'room': 0, 'x': 36.5, 'z': 29.5,
                    'connected': True, 'membership_sha256': str(slot) * 64} for slot in (1, 2)]}
            if operation == 'prepare':
                request['seconds'] = 300
                ack['prepared_access_seconds'] = [590, 590]
            run['companion_commands'].append({'request': request, 'ack': ack, 'status': 'complete',
                'recording_before': before, 'recording_after': self.cursor(video)})
        for name in names:
            if online and name == 'reconnect':
                command('fence')
            if online and name in GROUPS:
                command('prepare')
            self.add_frame(video)
            sid = (1000 if online else 100) + len(run['windows'])
            row = {'id': len(run['windows']) + 1, 'name': name, 'attempt': 1, 'status': 'collected',
                   'recording_start': self.cursor(video), 'waypoint_acks': [], 'actions': []}
            intervals = 3600 if name == 'extended-dense' else 1800 if name == 'cold-rooms' else 600
            _, records, _, _ = G.W.sample(role, name, intervals)
            end = clock + (intervals + 1) * 33333
            obs = records[9]
            obs[6:10] = [clock & 0xffffffff, clock >> 32, end & 0xffffffff, end >> 32]
            if name in ('wss-setup', 'reconnect'):
                generation += 1
            if online and name not in SETUP:
                obs[56] = obs[57] = generation
            if name == 'pairing':
                obs[62:64] = [(clock + 1000) & 0xffffffff, (clock + 1000) >> 32]
            if name == 'cold-rooms':
                obs[12] = 1 | (1 << 18) | (1 << 24)
            marker = f'ANIMALTOWN QUALIFICATION START {sid:08x} 00000000 {clock&0xffffffff:08x} {clock>>32:08x}'
            row['start_marker'] = {'session': sid, 'sequence': 0, 'clock_us': clock,
                'line': marker, 'log_byte_offset': len(''.join(text).encode())}
            row['start_marker_observed'] = self.cursor(video)
            run['start_markers'].append(row['start_marker'])
            line(marker)
            if name == 'pairing':
                line('ANIMALTOWN ONLINE ADAPTER BEGIN')
                deadline = clock + 599000000
                event(1, sid, deadline & 0xffffffff, deadline >> 32, clock + 2000)
            if name == 'maximum-sync':
                for kind in (2, 3, 4):
                    event(kind, sid, self.fixture['checkpoint_bytes'], 0 if kind == 2 else 5 if kind == 3 else 10, clock + kind * 1000)
                line('ANIMALTOWN ONLINE JOURNAL phase 0 revision 6')
            if name in ('wss-setup', 'reconnect'):
                line('ANIMALTOWN ONLINE ' + ('CONNECT BEGIN' if name == 'wss-setup' else 'RECONNECT BEGIN'))
                line('ANIMALTOWN ONLINE WSS BEGIN')
                line('ANIMALTOWN ONLINE WSS READY')
                value = 'ANIMALTOWN ONLINE WORLD SYNC READY'
                row['world_sync_ready'] = {'line': value, 'log_byte_offset': len(''.join(text).encode())}
                row['world_exits_before_sync'] = 0
                line(value)
            schedule = ('world', 'world', 'camera_eye', 'camera_eye', 'world', 'world', 'camera_target', 'camera_target')
            for sequence in range(1, intervals + 1):
                location = self.add_frame(video)
                if name in SETUP:
                    continue
                kind = schedule[(sequence - 1) % 8]
                packet = {'session': sid, 'sequence': sequence, 'kind': kind}
                if kind == 'world':
                    room = 18 if name == 'cold-rooms' and 200 <= sequence < 600 else 24 if name == 'cold-rooms' and sequence >= 600 else 0
                    packet.update(room=room, local_slot=0 if online else None, flags=159 if online else 153,
                                  roster_mask=7 if online else 0, remote_draw_mask=6 if online else 0,
                                  player_x=36.5, player_z=30.5)
                else:
                    packet['coordinates'] = [36.5, 10, 40.5] if kind == 'camera_eye' else [36.5, 0, 20.5]
                video['live'][(sid, sequence, kind)] = {'decoded': packet, 'locations': [location]}
            if name == 'cold-rooms':
                for goal, sequence in zip(self.route, (101, 301, 701)):
                    ack = self.ack(role, video, row, sequence, goal, goal['room'] != 0)
                    if goal['room']:
                        ack['settled'] = dict(self.ack(role, video, row, sequence + 104, goal, True), min_scene_delta=100)
                    row['waypoint_acks'].append(ack)
            if name in GROUPS or name == 'positioning':
                row['waypoint_acks'].append(self.ack(role, video, row, 101, self.route[0]))
            packets = G.W.FIX.QUAL.packets(records)
            assembler = QualificationAssembler()
            for packet in packets:
                packet[2:6] = [sid & 65535, sid >> 16, (intervals + 1) & 65535, (intervals + 1) >> 16]
                packet[15] = crc(packet[:15])
                assembler.add(packet)
            frozen_lines = ['ANIMALTOWN QUALIFICATION PACKET ' + ' '.join(f'{word:04x}' for word in packet) for packet in packets]
            row['qualification_log'] = self.write(role + '/window-' + str(row['id']) + '.log', ('\n'.join(frozen_lines) + '\n').encode())
            for value in frozen_lines:
                line(value)
            row['export_cycle_begin'] = self.cursor(video)
            written, observations = [], []
            for number, packet in enumerate(packets * 3):
                before = self.cursor(video)
                location = self.add_frame(video)
                written.append({'words': packet, 'location': location})
                if number in (230, 246, 292, 442, 487):
                    observations.append({'words': packet, 'packet_index': number % 242,
                        'observed_wraps': 0 if number == 230 else 1 if number < 484 else 2,
                        'recording_before': before, 'recording_after': self.cursor(video),
                        'screenshot': self.image(role, str(sid) + '-export-' + str(number))})
            row['export_cycle_observations'] = observations
            row['export_cycle_end'] = row['recording_end'] = self.cursor(video)
            video['frozen'][(sid, intervals + 1)] = {'assembler': assembler, 'packets': written}
            run['windows'].append(row)
            clock = end + 1000000
        line('ANIMALTOWN ONLINE JOURNAL phase 0 revision 7' if online else 'synthetic baseline end')
        encoded = ''.join(text).encode()
        run['native_log'] = self.write(role + '/observed.log', encoded)
        run['native_logs'] = [self.write(role + '/emulator.log', b''), self.write(role + '/original-native.log', encoded)]
        run['recordings'] = [self.write(role + '/synthetic.avi', b'SYNTHETIC decoder substitution; never a recording proof')]
        status = {'schema': 1, 'kind': 'resource-target', 'physical_hardware': False, 'returned': online,
            'seen_owner_active': online, 'fixture_sha256': self.fixture_ref['sha256'],
            'canonical_sha256': self.fixture['canonical_sha256'], 'checkpoint_sha256': 'c' * 64,
            'fingerprint': 'e' * 64, 'revision': 7, 'fenced': online, 'reconnected': online,
            'prepare_count': sum(row['request']['operation'] == 'prepare' for row in run['companion_commands']),
            'maximum_prepares': 127, 'maximum_upgrades': 256, 'last_command_id': len(run['companion_commands']),
            'upgrades': [{'slot': slot, 'epoch': 17, 'http_status': 101, 'subprotocol': 'animaltown.v1',
                'wire_version': 1, 'type': 'Pong', 'device_generation': generation,
                'membership_sha256': str(slot) * 64} for generation in (1, 2) for slot in (1, 2)]}
        run['fixture']['protocol_status'] = self.write_json(role + '/status.json', status)
        proof = {'schema': 1, 'passed': True, 'physical_hardware': False, 'checkpoint_sha256': 'e' * 64 if online else 'c' * 64}
        proof.update({'home_identity': True, 'private_home_loaded': True, 'ready_journal': True, 'acknowledged_fingerprint': True}
                     if online else {'original_records_unchanged': True})
        receipt = self.write_json(role + '/card-proof.json', proof)
        run['stages'] = {'scenario_complete': True, 'card_exported': True,
            'shutdown': {'returncode': 0, 'clean_exit': True, 'forced_kill': False},
            'card_verification': {'receipt': receipt['file'], 'sha256': receipt['sha256'], 'verifier_exit_code': 0}}
        self.reports[role], self.videos[role] = run, video
        self.save(role)


class AuditChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='synthetic-development-pilot-')
        # Generate references from the same canonical root the auditor binds;
        # Windows temporary paths can otherwise retain a short-name alias.
        cls.fixture = DevelopmentGraph(Path(cls.temporary.name).resolve())
        cls.context = {'schema': 1, 'kind': A.KIND, 'profile': 'development',
                       'build': cls.fixture.artifact.inputs['build'], 'expected': cls.fixture.artifact.expected}
        cls.originals = copy.deepcopy(cls.fixture.reports)
    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()
    def tearDown(self):
        self.fixture.reports = copy.deepcopy(self.originals)
        for role in ('baseline', 'online'):
            self.fixture.save(role)
    def audit(self, root=None, context=None):
        root = root or self.fixture.root
        def decoder(inputs, rows):
            role = inputs.path(rows[0]['file']).parent.name
            return self.fixture.videos[role]
        with patch.object(A, 'video_packets', side_effect=decoder):
            return A.audit_pair(context or self.context, root,
                {role: root / role / 'resource-run.json' for role in ('baseline', 'online')})
    def mutate(self, role, change):
        change(self.fixture.reports[role])
        self.fixture.save(role)
    def test_development_audit_preserves_profile_and_never_qualifies(self):
        result = self.audit()
        self.assertTrue(result['audit_complete'])
        self.assertFalse(result['qualification_provenance_verified'])
        self.assertEqual(result['qualification_decision'], 'not-evaluated')
        self.assertEqual(result['profile'], 'development')
        self.assertNotIn('passed', result)
        self.assertEqual(len(result['semantic_digest']), 64)
        self.assertGreater(result['roles']['online']['source_scene_frames'], 6000)
        self.assertGreater(result['roles']['online']['vi_frames'], 0)
        self.assertGreater(result['roles']['online']['avi_bytes'], 0)
        self.assertGreaterEqual(result['roles']['online']['decode_wall_seconds'], 0)
        measurements = result['roles']['online']['window_measurements']
        self.assertEqual(len(measurements), result['roles']['online']['windows'])
        self.assertTrue(all(value['source_elapsed_us'] > 0 and value['valid_intervals'] > 0 and
                            value['export_presentations'] >= 500 for value in measurements))
        self.assertEqual(next(value for value in measurements if value['name'] == 'pairing')['scene_frames'], 0)
        self.assertEqual(self.fixture.reports, self.originals)
        result = verify_pair(self.fixture.spec, self.fixture.root, self.fixture.artifact.expected)
        self.assertEqual(result['comparison']['result'], 'inconclusive')
        self.assertFalse(result['qualification_provenance_verified'])
    def test_rebased_export_has_identical_semantics_without_rewriting_source_words(self):
        before = self.audit()
        with tempfile.TemporaryDirectory(prefix='synthetic-export-') as name:
            exported = (Path(name) / 'pair').resolve()
            shutil.copytree(self.fixture.root, exported)
            def rebase(value, role):
                if isinstance(value, list):
                    return [rebase(item, role) for item in value]
                if isinstance(value, dict):
                    return {key: (os.path.relpath(exported / Path(item).relative_to(self.fixture.root), exported / role)
                                  if key in ('file', 'receipt') and isinstance(item, str) and Path(item).is_absolute()
                                  else rebase(item, role)) for key, item in value.items()}
                return value
            for role in ('baseline', 'online'):
                (exported / role / 'resource-run.json').write_text(json.dumps(rebase(self.originals[role], role)))
            after = self.audit(exported)
            self.assertEqual(before['semantic_digest'], after['semantic_digest'])
            for role in ('baseline', 'online'):
                self.assertEqual((self.fixture.root / role / 'original-native.log').read_bytes(),
                                 (exported / role / 'original-native.log').read_bytes())
    def test_stale_hash_cursor_and_source_identity_are_rejected(self):
        changes = [lambda run: run['windows'][0]['qualification_log'].__setitem__('sha256', 'f' * 64),
                   lambda run: run['windows'][0]['recording_end'].__setitem__('vi_frames', 0),
                   lambda run: run['windows'][0]['start_marker'].__setitem__('session', 123),
                   lambda run: run['windows'][0]['waypoint_acks'][0]['world'].__setitem__('session', 123)]
        for change in changes:
            with self.subTest(change=change):
                self.mutate('baseline', change)
                with self.assertRaises((WindowError, EvidenceError)):
                    self.audit()
                self.tearDown()
    def test_outside_paths_and_missing_original_files_are_rejected(self):
        for name in ('/etc/hosts', '../escaped.json', 'absent.json'):
            with self.subTest(name=name):
                self.mutate('baseline', lambda run: run['native_log'].__setitem__('file', name))
                with self.assertRaises((WindowError, EvidenceError)):
                    self.audit()
                self.tearDown()
        context = copy.deepcopy(self.context)
        context['build']['version'] = str(self.fixture.root / context['build']['version'])
        with self.assertRaisesRegex(WindowError, 'relative'):
            self.audit(context=context)
    def test_failed_cleanup_omitted_attempt_and_profile_promotion_are_rejected(self):
        for change in (lambda run: run['stages']['shutdown'].__setitem__('forced_kill', True),
                       lambda run: run['windows'].pop(),
                       lambda run: run.__setitem__('profile', 'full'),
                       lambda run: run['plan'].__setitem__('steady_intervals', 6000),
                       lambda run: run['windows'][0].__setitem__('status', 'failed'),
                       lambda run: run['windows'][0]['waypoint_acks'][1]['settled'].__setitem__('min_scene_delta', 99)):
            with self.subTest(change=change):
                self.mutate('baseline', change)
                with self.assertRaises((WindowError, EvidenceError)):
                    self.audit()
                self.tearDown()
    def test_wrong_expected_source_and_extra_unchecked_reference_cannot_pass(self):
        context = copy.deepcopy(self.context)
        context['expected']['source'] = 'f' * 40
        with self.assertRaises((WindowError, EvidenceError)):
            self.audit(context=context)
        self.mutate('online', lambda run: run.__setitem__('extra_original', {'file': '/etc/hosts', 'sha256': '0' * 64}))
        with self.assertRaises((WindowError, EvidenceError)):
            self.audit()

    def test_extra_initial_records_cannot_hide_a_reference_and_raw_links_are_rejected(self):
        self.mutate('online', lambda run: run.__setitem__('extra', {
            'initial_records': [{'file': '/etc/hosts', 'sha256': '0' * 64}]}))
        with self.assertRaises((WindowError, EvidenceError)):
            self.audit()
        self.tearDown()
        with tempfile.TemporaryDirectory(prefix='synthetic-link-') as name:
            link = self.fixture.root / 'linked-directory'
            try:
                link.symlink_to(name, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest('Host cannot create a test symlink')
            try:
                # This normalizes lexically to an existing in-pair file. The
                # actual spelling traverses a link before its parent segment.
                candidate = str(link) + '/../version.json'
                with self.assertRaisesRegex(WindowError, 'symlink'):
                    A.AuditInputs(self.fixture.root, self.fixture.root).path(candidate)
            finally:
                link.unlink()

    def test_digest_changes_with_valid_original_source_counter_words(self):
        before = self.audit()
        role = 'baseline'
        run = self.fixture.reports[role]
        row = run['windows'][-1]
        identity = row['start_marker']['session'], 3601
        frozen = self.fixture.videos[role]['frozen'][identity]
        records = copy.deepcopy(frozen['assembler'].records())
        records[2][3] += 1  # A still-valid maximum in the same histogram bin.
        packets = G.W.FIX.QUAL.packets(records)
        assembler = QualificationAssembler()
        for packet in packets:
            packet[2:6] = [identity[0] & 65535, identity[0] >> 16, identity[1], 0]
            packet[15] = crc(packet[:15])
            assembler.add(packet)
        original_log = (self.fixture.root / row['qualification_log']['file']).read_bytes()
        replacement = ('\n'.join('ANIMALTOWN QUALIFICATION PACKET ' + ' '.join(f'{word:04x}' for word in packet)
                                  for packet in packets) + '\n').encode()
        saved = {str(self.fixture.root / row['qualification_log']['file']): original_log}
        saved_frozen, saved_observations = copy.deepcopy(frozen), copy.deepcopy(row['export_cycle_observations'])
        try:
            row['qualification_log'] = self.fixture.write(role + '/window-' + str(row['id']) + '.log', replacement)
            for key in ('native_log',):
                path = Path(run[key]['file'])
                saved[str(path)] = path.read_bytes()
                run[key] = self.fixture.write(str(path.relative_to(self.fixture.root)), saved[str(path)].replace(original_log, replacement))
            native = run['native_logs'][-1]
            path = Path(native['file'])
            saved[str(path)] = path.read_bytes()
            run['native_logs'][-1] = self.fixture.write(str(path.relative_to(self.fixture.root)), saved[str(path)].replace(original_log, replacement))
            frozen['assembler'] = assembler
            for at, item in enumerate(frozen['packets']):
                item['words'] = packets[at % 242]
            for observation in row['export_cycle_observations']:
                observation['words'] = packets[observation['packet_index']]
            self.fixture.save(role)
            self.assertNotEqual(before['semantic_digest'], self.audit()['semantic_digest'])
        finally:
            for path, data in saved.items():
                Path(path).write_bytes(data)
            self.fixture.videos[role]['frozen'][identity] = saved_frozen
            row['export_cycle_observations'] = saved_observations


if __name__ == '__main__':
    unittest.main(verbosity=2)
