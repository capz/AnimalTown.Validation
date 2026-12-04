"""Ownership/export tests with real Git/files, never target qualification."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import resource_pilot as P
import resource_pilot_audit as A


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(data, bytes):
        data = (json.dumps(data, indent=2) + '\n').encode()
    path.write_bytes(data)
    return {'file': str(path), 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def initialize(root, files):
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    for key, value in (('user.name', 'Pilot fixture'), ('user.email', 'pilot@example.invalid'), ('core.autocrlf', 'false')):
        subprocess.run(['git', '-C', str(root), 'config', key, value], check=True)
    for name, value in files.items():
        write(root / name, value)
    subprocess.run(['git', '-C', str(root), 'add', '.'], check=True)
    subprocess.run(['git', '-C', str(root), '-c', 'commit.gpgsign=false', 'commit', '-qm', 'Fixture'], check=True)
    return subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD']).decode().strip()


class PilotChecks(unittest.TestCase):
    def startup_report(self,sequence=1,run='12345678-1234-4234-8234-123456789abc'):
        from resource_capture import startup_observation
        return {'schema':1,'producer':'animaltown-resource-target','run_id':run,'role':'baseline',
                'profile':'development','qualification_decision':'not-evaluated','stages':{},
                'failure_reason':'PRIVATE-ERROR-SENTINEL',
                'startup':startup_observation(run,'baseline','home-wait','ANIMALTOWN GAME CONSTRUCT BEGIN',
                    [{'completed':True},{'held':{},'completed':False}],sequence)}

    def test_startup_sampling_missing_malformed_and_raced_reads_never_reuse_old_data(self):
        pair=self.root/'startup';path=pair/'baseline/resource-run.json';write(path,self.startup_report())
        measurements={'roles':{}};identities={}
        def sample():P.sample_role_reports(pair,measurements,identities,1);return measurements['roles']['baseline']
        self.assertIn('startup',sample());self.assertNotIn('PRIVATE',json.dumps(measurements))
        path.unlink();path.parent.rmdir();self.assertNotIn('startup',sample())
        path.parent.mkdir()
        path.write_text('{');self.assertNotIn('startup',sample())
        write(path,self.startup_report());self.assertIn('startup',sample())
        original=P.read_json
        def race(file):
            value=original(file);file.write_text(json.dumps(value)+'\n\n');return value
        with patch.object(P,'read_json',side_effect=race):self.assertNotIn('startup',sample())
        self.assertEqual(sample()['startup']['sequence'],1)
        value=self.startup_report(2);value['startup']['raw']='PRIVATE';write(path,value)
        self.assertNotIn('startup',sample());self.assertNotIn('PRIVATE',json.dumps(measurements))

    def test_startup_identity_replacement_and_stale_progress_remain_unavailable(self):
        for replacement in ('run','role','sequence','counter'):
            with self.subTest(replacement=replacement):
                pair=self.root/replacement;path=pair/'baseline/resource-run.json'
                measurements={'roles':{}};identities={};write(path,self.startup_report(2))
                P.sample_role_reports(pair,measurements,identities,1)
                value=self.startup_report(3)
                if replacement=='run':value=self.startup_report(3,'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa')
                elif replacement=='role':value['role']='online'
                elif replacement=='sequence':value['startup']['sequence']=1
                else:value['startup']['markers']['construct-begin']=0
                write(path,value);P.sample_role_reports(pair,measurements,identities,2)
                self.assertNotIn('startup',measurements['roles']['baseline'])
                write(path,self.startup_report(4));P.sample_role_reports(pair,measurements,identities,3)
                self.assertNotIn('startup',measurements['roles']['baseline'])

    def test_failed_collection_finally_samples_current_public_startup(self):
        source,harness,sha,_,cache=self.context_fixture()
        context_path=P.prepare(source,harness,sha,sha,cache);pair=context_path.parent
        context,_,_=P.load_context(context_path,validate_source=True)
        report=pair/'baseline/resource-run.json';calls=[0]
        class Process:
            returncode=1
            def poll(self):calls[0]+=1;return None if calls[0]==1 else 1
        def launch(*args,**kwargs):write(report,self.startup_report(1));return Process()
        def sleep(seconds):write(report,self.startup_report(2))
        environment={'GITHUB_REPOSITORY':'capz/AnimalTown.Validation','GITHUB_RUN_ID':'1','GITHUB_RUN_ATTEMPT':'1'}
        with patch.object(P,'require_ci'),patch.object(P,'load_context',return_value=(context,pair,source)),patch.dict(P.os.environ,environment),\
             patch.object(P.subprocess,'Popen',side_effect=launch),patch.object(P.time,'sleep',side_effect=sleep):
            with self.assertRaises(P.PilotError):P.collect(context_path)
        public=json.loads((pair/'failure-public/collection-measurements.json').read_bytes())
        self.assertEqual(public['roles']['baseline']['startup']['sequence'],2)
        self.assertFalse(public['completed']);self.assertEqual(public['qualification_decision'],'not-evaluated')
        self.assertNotIn('completion_observed_seconds',public['roles']['baseline'])
        self.assertNotIn('PRIVATE',json.dumps(public))

    def setUp(self):
        output = ROOT.parent / 'out/resource-pilot-checks'
        output.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix='owned-pilot-', dir=output)
        self.root = Path(self.temporary.name).resolve()
        self.space = patch.object(P.shutil, 'disk_usage', return_value=SimpleNamespace(free=64 * 1024**3))
        self.space.start()

    def tearDown(self):
        self.space.stop()
        self.temporary.cleanup()

    def context_fixture(self):
        source = self.root / 'source'
        harness = source / 'out/validation/repository'
        manifest = {'schema': 1, 'sourceRepository': 'capz/AnimalTown',
                    'files': [{'path': 'tests/fixture.bin', 'sha256': '0' * 64}]}
        harness_sha = initialize(harness, {'payload.json': manifest})
        sdk, engine = '0.1.0-preview.392.1', '0.1.0-preview.55.1'
        source_sha = initialize(source, {
            '.gitignore': b'/out/\n',
            'validation.lock.json': {'schema': 1, 'repository': 'capz/AnimalTown.Validation', 'commit': harness_sha},
            'global.json': {'msbuild-sdks': {'DolphinDotNet.Sdk': sdk}},
            'game/AnimalTown.GameCube/packages.lock.json': {'dependencies': {'net8.0': {'Capz.Hypercube.GameCube': {'resolved': engine}}}},
        })
        version = {'schema': 2, 'commit': source_sha, 'mainCommit': source_sha,
                   'version': '1.2.3+fixture', 'tag': 'v1.2.3+fixture', 'dirty': False}
        write(source / 'out/version.json', version)
        for name in ('AnimalTown-1.2.3+fixture.nkit.iso', 'AnimalTown-1.2.3+fixture-depot.zip',
                     'nkit-validation.json', 'depot-build.json', 'build-revisions.txt'):
            write(source / 'out' / name, b'Explicit build fixture; not a console package')
        write(source / 'out/validation/validation-harness.json', {
            'schema': 1, 'sourceCommit': source_sha, 'validationRepository': 'capz/AnimalTown.Validation',
            'validationCommit': harness_sha, 'files': 1})
        cache = self.root / 'cache'
        for name, version in (('dolphindotnet.sdk', sdk), ('capz.hypercube.gamecube', engine)):
            write(cache / name / version / (name + '.' + version + '.nupkg'), b'Explicit package fixture')
        return source, harness, source_sha, harness_sha, cache

    def test_prepare_owns_git_ids_build_files_and_a_fresh_pair(self):
        source, harness, sha, harness_sha, cache = self.context_fixture()
        output = self.root / 'outputs'
        context_path = P.prepare(source, harness, sha, sha, cache, output)
        context, pair, actual_source = P.load_context(context_path, validate_source=True)
        self.assertEqual(actual_source, source)
        self.assertEqual(context['expected']['source'], sha)
        self.assertEqual(context['expected']['harness'], harness_sha)
        self.assertEqual(context['expected']['harness_manifest_sha256'], hashlib.sha256((harness / 'payload.json').read_bytes()).hexdigest())
        self.assertEqual((pair / context['build']['iso']).read_bytes(), (source / context['original_iso']['file']).read_bytes())
        self.assertEqual(context['qualification_decision'], 'not-evaluated')
        self.assertEqual(set(line.split('=', 1)[0] for line in output.read_text().splitlines()), {'context', 'public', 'failure_public'})
        self.assertEqual({path.name for path in (pair / 'failure-public').iterdir()}, {'context.json', 'status.json'})
        other = P.prepare(source, harness, sha, sha, cache)
        self.assertNotEqual(other.parent, pair)

    def test_wrong_owner_same_count_manifest_and_stale_build_are_rejected(self):
        source, harness, sha, _, cache = self.context_fixture()
        with self.assertRaises(P.PilotError):
            P.prepare(source, harness, 'f' * 40, sha, cache)
        original = (harness / 'payload.json').read_bytes()
        data = json.loads(original)
        data['files'][0]['sha256'] = '1' * 64
        write(harness / 'payload.json', data)
        with self.assertRaises(P.PilotError):
            P.prepare(source, harness, sha, sha, cache)
        (harness / 'payload.json').write_bytes(original)
        version = json.loads((source / 'out/version.json').read_bytes())
        version['mainCommit'] = 'f' * 40
        write(source / 'out/version.json', version)
        with self.assertRaisesRegex(P.PilotError, 'version'):
            P.prepare(source, harness, sha, sha, cache)

    def test_attempt_cannot_be_reused_and_frozen_bytes_cannot_change(self):
        source, harness, sha, _, cache = self.context_fixture()
        with patch.object(P.uuid, 'uuid4', return_value=SimpleNamespace(hex='a' * 32)):
            context_path = P.prepare(source, harness, sha, sha, cache)
            original = context_path.read_bytes()
            with self.assertRaises(FileExistsError):
                P.prepare(source, harness, sha, sha, cache)
            self.assertEqual(context_path.read_bytes(), original)
        context = json.loads(original)
        (context_path.parent / context['build']['iso']).write_bytes(b'changed staged image')
        with self.assertRaisesRegex(P.PilotError, 'changed'):
            P.load_context(context_path)

    def test_disk_reserve_and_non_ci_collection_are_explicit_failures(self):
        source, harness, sha, _, cache = self.context_fixture()
        with patch.object(P.shutil, 'disk_usage', return_value=SimpleNamespace(free=1)):
            with self.assertRaisesRegex(P.PilotError, 'free-disk'):
                P.prepare(source, harness, sha, sha, cache)
        for environment in ({}, {'GITHUB_ACTIONS': 'true'}, {'GITHUB_ACTIONS': 'true', 'RUNNER_ENVIRONMENT': 'github-hosted',
                            'GITHUB_REPOSITORY': 'someone/Other', 'GITHUB_RUN_ID': '1', 'GITHUB_RUN_ATTEMPT': '1'}):
            with self.assertRaisesRegex(P.PilotError, 'genuine'):
                P.require_ci(environment)

    def graph_fixture(self):
        pair = self.root / ('b' * 32)
        pair.mkdir()
        context = {'build': {}, 'build_sha256': {}}
        for key in P.BUILD_KEYS:
            path = pair / 'build-inputs' / key / ('candidate.nkit.iso' if key == 'iso' else key + '.json')
            ref = write(path, b'Explicit original ' + key.encode())
            context['build'][key] = path.relative_to(pair).as_posix()
            context['build_sha256'][key] = ref['sha256']
        record = {'file': 'AT-Town0', 'bytes': 3, 'sha256': hashlib.sha256(b'ABC').hexdigest()}
        fixture = {'records': [record], 'companions': [{'role': 'companion-1', 'records': [record]}, {'role': 'companion-2', 'records': [record]}]}
        prepared = pair / 'prepared'
        fixture_ref = write(prepared / 'fixture.json', fixture)
        for role in ('baseline', 'online', 'companion-1', 'companion-2'):
            write(prepared / role / 'records/AT-Town0', b'ABC')
        receipt = write(pair / 'resource-build.json', {'fixture': True})
        for role in ('baseline', 'online'):
            root = pair / role
            native = write(root / 'emulator.log', b'Original console bytes\r\n')
            observed = write(root / 'resource-native.log', b'Original console bytes\n')
            video = write(root / 'original.avi', b'Original recording fixture')
            options = write(root / 'Dolphin.ini', b'[Core]\nCPUCore = 1\n')
            proof = write(pair / (role + '-card-verification.json'), {'passed': True, 'physical_hardware': False})
            canonical = write(prepared / role / 'canonical.bin', b'Original public canonical bytes')
            status = write(root / 'resource-fixture-status.json', {'kind': 'resource-target'})
            packets = write(root / 'window-1.log', b'Original source packet bytes')
            screenshot = write(root / 'ack-1.png', b'\x89PNG\r\n\x1a\nOriginal pixels')
            report = {'role': role, 'profile': 'development', 'qualification_decision': 'not-evaluated',
                      'recordings': [video], 'native_logs': [native], 'native_log': observed,
                      'configurations': {'Dolphin.ini': options},
                      'artifacts': {'iso': {'file': str(pair / context['build']['iso']), 'sha256': context['build_sha256']['iso']},
                                    'build_receipt': receipt['file']},
                      'stages': {'card_verification': {'receipt': proof['file'], 'sha256': proof['sha256']}},
                      'fixture': {'receipt': fixture_ref, 'canonical': canonical, 'initial_records': [record], 'protocol_status': status},
                      'windows': [{'qualification_log': packets, 'waypoint_acks': [{'screenshot': screenshot}],
                                   'export_cycle_observations': [{'screenshot': screenshot}]}]}
            write(root / 'resource-run.json', report)
        write(pair / 'fixture/online/card/AT-Credential0', b'PRIVATE-SYNTHETIC-SENTINEL')
        write(pair / 'baseline/MemoryCardA.USA.raw', b'PRIVATE-SYNTHETIC-SENTINEL')
        return context, pair

    def test_export_rebases_only_explicit_public_refs_and_preserves_originals(self):
        context, pair = self.graph_fixture()
        originals = {role: (pair / role / 'resource-run.json').read_bytes() for role in ('baseline', 'online')}
        public, reports = P.export_graph(context, pair)
        P.validate_exported_references(public, reports)
        for role in ('baseline', 'online'):
            self.assertEqual((pair / role / 'resource-run.json').read_bytes(), originals[role])
            self.assertEqual((public / role / 'original-resource-run.json').read_bytes(), originals[role])
            changed = json.loads(reports[role].read_bytes())
            self.assertEqual(changed['profile'], 'development')
            self.assertEqual(changed['fixture']['initial_records'][0]['file'], 'AT-Town0')
            self.assertEqual((reports[role].parent / changed['native_logs'][0]['file']).read_bytes(), b'Original console bytes\r\n')
        for path in public.rglob('*'):
            if path.is_file():
                self.assertNotIn(b'PRIVATE-SYNTHETIC-SENTINEL', path.read_bytes())
        with self.assertRaises(FileExistsError):
            P.export_graph(context, pair)

    def test_private_or_unhandled_explicit_reference_cannot_enter_export(self):
        context, pair = self.graph_fixture()
        with self.assertRaisesRegex(P.PilotError, 'Malformed explicit'):
            P.relative_file(pair, 'build-inputs\\iso\\candidate.nkit.iso')
        report_path = pair / 'baseline/resource-run.json'
        report = json.loads(report_path.read_bytes())
        private = pair / 'fixture/online/card/AT-Credential0'
        report['native_log'] = {'file': str(private), 'sha256': hashlib.sha256(private.read_bytes()).hexdigest()}
        write(report_path, report)
        with self.assertRaisesRegex(P.PilotError, 'Private'):
            P.export_graph(context, pair)
        # A future unhandled reference must be detected even when it is hidden
        # in an unrelated similarly named metadata group.
        other = self.root / 'other-public'
        other.mkdir()
        unknown = self.root / 'outside-original.json'
        write(unknown, b'Uncopied original')
        ref_report = other / 'resource-run.json'
        write(ref_report, {'extra': {'initial_records': [{'file': str(unknown), 'sha256': hashlib.sha256(unknown.read_bytes()).hexdigest()}]}})
        with self.assertRaisesRegex(P.PilotError, 'escaped'):
            P.validate_exported_references(other, {'baseline': ref_report})

    def test_explicit_export_reaudits_actual_development_component_graph(self):
        # Only the AVI decoder boundary is substituted. The real artifact,
        # frozen source, native, video cursor, controller and public card
        # component readers must accept both original and exported graphs.
        spec = importlib.util.spec_from_file_location('pilot_development_fixture',
            Path(__file__).with_name('resource-pilot-audit.py'))
        fixture_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture_module)
        pair = self.root / 'component-graph'
        pair.mkdir()
        fixture = fixture_module.DevelopmentGraph(pair)
        context = {'schema': 1, 'kind': A.KIND, 'profile': 'development',
                   'build': fixture.artifact.inputs['build'], 'expected': fixture.artifact.expected}
        context['build_sha256'] = {key: P.digest(pair / value) for key, value in context['build'].items()}
        originals = {role: (pair / role / 'resource-run.json').read_bytes() for role in ('baseline', 'online')}
        write(pair / 'fixture/online/card/AT-Credential0', b'PRIVATE-SYNTHETIC-SENTINEL')
        def audit(root, reports):
            with patch.object(A, 'video_packets', side_effect=lambda inputs, rows: fixture.videos[inputs.base.name]):
                return A.audit_pair(context, root, reports)
        original = audit(pair, {role: pair / role / 'resource-run.json' for role in ('baseline', 'online')})
        public, reports = P.export_graph(context, pair)
        P.validate_exported_references(public, reports)
        exported = audit(public, reports)
        self.assertEqual(original['semantic_digest'], exported['semantic_digest'])
        self.assertTrue(exported['audit_complete'])
        self.assertFalse(exported['qualification_provenance_verified'])
        self.assertEqual(exported['qualification_decision'], 'not-evaluated')
        for role in ('baseline', 'online'):
            self.assertEqual((pair / role / 'resource-run.json').read_bytes(), originals[role])
            self.assertEqual(json.loads(reports[role].read_bytes())['profile'], 'development')
        for path in public.rglob('*'):
            if path.is_file():
                self.assertNotIn(b'PRIVATE-SYNTHETIC-SENTINEL', path.read_bytes())


if __name__ == '__main__':
    unittest.main(verbosity=2)
