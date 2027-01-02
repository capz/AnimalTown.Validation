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
from resource_windows import GROUPS, SETUP, WindowError
from resource_provenance import EvidenceError, verify_pair

spec = importlib.util.spec_from_file_location('original_graph_fixture', Path(__file__).with_name('resource-session-graph.py'))
G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)


class DevelopmentGraph(G.GraphFixture):
    development=True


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
        with patch.object(A, 'video_frames', side_effect=decoder):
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
                            value['observer_presentations'] >= 2 for value in measurements))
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
        changes = [lambda run: run['windows'][0]['observation'].__setitem__('sha256', 'f' * 64),
                   lambda run: run['windows'][0]['recording_end'].__setitem__('vi_frames', 0),
                   lambda run: run.__setitem__('dol_sha256', 'f'*64),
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

    def test_digest_changes_with_verified_observer_file(self):
        before=self.audit()
        row=self.fixture.reports['baseline']['windows'][0]
        path=Path(row['observation']['file']);original=path.read_bytes()
        try:
            data=json.loads(original)
            data['frames'][0]['memory']['min_ordinary_block']-=1
            row['observation']=self.fixture.write_json(str(path),data)
            self.fixture.save('baseline')
            self.assertNotEqual(before['semantic_digest'],self.audit()['semantic_digest'])
        finally:path.write_bytes(original)


if __name__=='__main__':unittest.main()
