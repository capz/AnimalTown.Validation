"""Functional publication boundaries; synthetic files never qualify a target.

The positive tests concern ownership, immutable bytes and nonqualifying summary
construction. The strict process test runs the real CLI and must reject this
synthetic graph; no whole-verifier successful result is substituted.
"""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
PAYLOAD = ROOT / 'out/validation/repository/payload' if (ROOT / 'out/validation/repository/payload').is_dir() else ROOT
sys.path.insert(0, str(ROOT / 'tools'))
import resource_release as R
ACTUAL_METADATA = R.artifact_metadata
from resource_windows import WindowError
from resource_provenance import EvidenceError


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


G = load('release_graph_fixture', ROOT / 'tests/resource-session-graph.py')
GUEST = load('release_guest_fixture', ROOT / 'tests/guest-cases.py')


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else R.encoded(data))


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], stderr=subprocess.DEVNULL).decode().strip()


def commit(root):
    git(root, 'add', '.')
    git(root, '-c', 'commit.gpgsign=false', 'commit', '-qm', 'Fixture')
    return git(root, 'rev-parse', 'HEAD')


def initialize(root):
    root.mkdir(parents=True, exist_ok=True)
    git(root, 'init', '-q')
    for key, value in (('user.name', 'Release fixture'), ('user.email', 'release@example.invalid'), ('core.autocrlf', 'false')):
        git(root, 'config', key, value)


class ReleaseFixture:
    def __init__(self, base, *, setup_source=None, make_version=None):
        self.source = base / 'source'
        self.harness = self.source / 'out/validation/repository'
        initialize(self.harness)
        rows = []
        for folder in ('tools', 'docs/performance'):
            for path in sorted((PAYLOAD / folder).rglob('*')):
                if path.is_file() and '__pycache__' not in path.parts:
                    relative = path.relative_to(PAYLOAD).as_posix()
                    destination = self.harness / 'payload' / relative
                    write(destination, path.read_bytes())
                    rows.append({'path': relative, 'sha256': R.sha(path)})
        self.manifest = {'schema': 1, 'sourceRepository': 'capz/AnimalTown', 'files': rows}
        write(self.harness / 'payload.json', G.W.FIX.canonical(self.manifest))
        write(self.harness / 'Install-Validation.ps1', (PAYLOAD.parent / 'Install-Validation.ps1').read_bytes())
        harn = commit(self.harness)
        initialize(self.source)
        write(self.source / '.gitignore', b'/out/\n/tools/\n/docs/performance/\n')
        write(self.source / 'validation.lock.json', {'schema': 1, 'repository': 'capz/AnimalTown.Validation', 'commit': harn})
        write(self.source / 'shared/AnimalTown.Domain/CylinderWorld.cs',
              b'public static class CylinderWorld { public const float CameraFieldOfView = 53.54f; }\n')
        source = commit(self.source)
        if setup_source:
            setup_source(self.source, harn, source)
            source = commit(self.source)
        self.expected = {'source': source, 'main': source, 'harness': harn}
        self.version = make_version(self.source, source) if make_version else {'schema': 2, 'commit': source, 'mainCommit': source,
                        'version': '1.2.3+' + source[:12], 'tag': 'v1.2.3+' + source[:12], 'dirty': False}
        write(self.source / 'out/version.json', self.version)
        for row in rows:
            write(self.source / row['path'], (self.harness / 'payload' / row['path']).read_bytes())
        self.public = self.source / 'out/public-captures'
        self.public.mkdir()
        self.graph = G.GraphFixture(self.public, full=False, expected=self.expected, version=self.version, manifest=self.manifest)
        self.spec = self.graph.spec
        iso_name = 'AnimalTown-' + self.version['version'] + '.nkit.iso'
        (self.public / self.spec['build']['iso']).rename(self.public / iso_name)
        self.spec['build']['iso'] = iso_name
        receipt = json.loads((self.public / 'nkit-validation.json').read_bytes())
        receipt['compactFile'] = iso_name
        write(self.public / 'nkit-validation.json', receipt)
        for role in ('baseline', 'online'):
            path = self.public / role / 'online-play-build.json'
            receipt = json.loads(path.read_bytes());receipt['isoName'] = iso_name
            write(path, receipt)
        # Relocate paths only. IDs, original packets, counts, profiles and
        # synthetic recording bytes remain unchanged and cannot become proof.
        def rebase(value, parent, trail=()):
            if trail == ('fixture', 'initial_records'):
                return
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ('file', 'receipt', 'build_receipt') and isinstance(item, str) and Path(item).is_absolute():
                        value[key] = os.path.relpath(item, parent).replace('\\', '/')
                    else:
                        rebase(item, parent, trail + (key,))
            elif isinstance(value, list):
                for item in value:
                    rebase(item, parent, trail)
        for role, run in self.graph.reports.items():
            rebase(run, self.public / role)
            self.graph.save(role)
        self.inputs = self.public / 'inputs.json'
        write(self.inputs, self.spec)
        self.package = self.source / 'out/releases' / self.version['tag']
        self.summary = self.package / 'release-files/scenarios/online/resource-capture-summary.json'
        R.summarize(self.source, self.harness, source, self.inputs, self.summary)
        self.guests = GUEST.GuestEvidenceFixture(self.public, artifact=self.graph.artifact)
        self.guest_inputs = self.guests.catalog_path
        self.guest_summary = self.summary.with_name('guest-capture-summary.json')
        R.summarize_guests(self.source, self.harness, source, self.inputs, self.guest_inputs, self.guest_summary)
        self.depot = self.source / 'out' / ('AnimalTown-' + self.version['version'] + '-depot.zip')
        shutil.copyfile(self.public / self.spec['build']['depot'], self.depot)
        import zipfile
        with zipfile.ZipFile(self.depot, 'a') as archive:
            archive.writestr(R.SUMMARY, self.summary.read_bytes())
            archive.writestr(R.GUEST_SUMMARY, self.guest_summary.read_bytes())
        shutil.copyfile(self.public / self.spec['build']['iso'], self.source / 'out' / ('AnimalTown-' + self.version['version'] + '.nkit.iso'))
        for role in ('server', 'tools'):
            name = 'AnimalTown-' + role + '-' + self.version['version'] + '.zip'
            with zipfile.ZipFile(self.package / name, 'w') as archive:
                archive.writestr('AnimalTown.' + role.title() + '.dll', b'Explicit synthetic compiled bytes')
        write(self.source / 'out/tools-published-binaries/AnimalTown.Tools.dll', b'Explicit synthetic compiled bytes')
        write(self.package / 'release-files/update.json', {'version': self.version['version']})
        write(self.package / 'release-files/release-notes.md', b'Synthetic notes\n')
        self.receipt = self.package / 'prepared-release.json'
        paths = [self.source / 'out' / ('AnimalTown-' + self.version['version'] + '.nkit.iso'), self.depot,
                 self.package / ('AnimalTown-server-' + self.version['version'] + '.zip'),
                 self.package / ('AnimalTown-tools-' + self.version['version'] + '.zip'),
                 self.package / 'release-files/update.json', self.package / 'release-files/release-notes.md']
        write(self.receipt, {'commit': source, 'version': self.version['version'], 'tag': self.version['tag'],
                             'sha256': {path.name: R.sha(path) for path in paths}})
        write(self.source / 'out/version-context.json', {'schema': 1, 'mainCommit': source, 'configHash': '1' * 64, 'merges': []})
        write(self.source / 'out/validation-plan.json', {'schema': 3, 'commit': source, 'emulator': []})
        write(self.source / 'out/build-revisions.txt', (self.public / 'build-revisions.txt').read_bytes())
        write(self.source / 'out/server/BUILD.txt', ('Version: ' + self.version['version'] + '\nServer source: ' + source + '\nDirty: False\n').encode())
        write(self.source / 'out/validation/validation-harness.json', {
            'schema': 1, 'sourceCommit': source, 'validationRepository': 'capz/AnimalTown.Validation',
            'validationCommit': harn, 'files': len(rows)})


class ReleaseChecks(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()
        self.f = ReleaseFixture(self.root)
        self.metadata = patch.object(R, 'artifact_metadata', side_effect=lambda artifact_id, timeout: {
            'id': 123, 'expired': False, 'digest': 'sha256:' + R.sha(self.producer_archive),
            'size_in_bytes': self.producer_archive.stat().st_size,
            'workflow_run': {'id': 456, 'head_sha': self.f.expected['source']}})
        self.metadata.start()

    def tearDown(self):
        self.metadata.stop()
        self.temporary.cleanup()

    def graph(self, main=None):
        f = self.f
        return R.graph(f.source, f.harness, main or f.expected['main'], f.inputs)

    def verify(self):
        f = self.f
        binding = self.origin()
        return R.verify(f.source, f.harness, f.expected['main'], f.inputs, f.receipt, seconds=60, binding=binding,
                        guest_specification=f.guest_inputs)

    def origin(self):
        if hasattr(self, 'publication_binding'):
            return self.publication_binding
        bundle = self.transport()
        self.producer_archive = self.root / 'producer.zip'
        import zipfile
        with zipfile.ZipFile(self.producer_archive, 'w') as archive:
            for path in sorted(bundle.rglob('*')):
                if path.is_file():
                    archive.write(path, path.relative_to(bundle).as_posix())
        context = json.loads((bundle / 'publication-context.json').read_bytes())
        self.publication_binding = R.retain_origin(self.f.source, self.producer_archive, 123, R.sha(self.producer_archive), 456, context)
        return self.publication_binding

    def test_summary_is_capture_only_and_originals_are_unchanged(self):
        f = self.f
        before = {path: R.sha(path) for path in (f.inputs, *[f.public / f.spec[role + '_report'] for role in ('baseline', 'online')])}
        summary = self.graph()[-1]
        self.assertEqual(summary['qualification_decision'], 'not-evaluated')
        self.assertEqual(summary['expected']['source'], git(f.source, 'rev-parse', 'HEAD'))
        self.assertNotIn('depot', json.dumps(summary).lower())
        self.assertNotIn('prepared', json.dumps(summary).lower())
        self.assertNotIn('proof', summary)
        self.assertEqual(before, {path: R.sha(path) for path in before})

    def test_six_case_guest_summary_is_nonqualifying_and_has_no_final_asset_cycle(self):
        value = json.loads(self.f.guest_summary.read_bytes())
        self.assertEqual(value['qualification_decision'], 'not-evaluated')
        self.assertFalse(value['physical_hardware'])
        self.assertEqual([(row['mode'], row['slot']) for row in value['cases']], list(GUEST.G.CASES))
        self.assertEqual(len({row['run_id'] for row in value['cases']}), 6)
        self.assertFalse(any(key in value for key in ('passed', 'depotSha256', 'prepared_receipt', 'producer_artifact')))
        digest = value['capture_digest']
        with zipfile.ZipFile(self.f.public / self.f.spec['build']['depot'], 'a') as archive:
            archive.writestr('release/scenarios/online/extra-report.json', b'{"scope":"nonqualifying"}')
        expected = R.owning_expected(self.f.source, self.f.harness, self.f.expected['source'], self.f.expected['main'])
        self.assertEqual(R.guest_graph(self.f.source, expected, self.f.version, self.f.guest_inputs)['summary']['capture_digest'], digest)

    def test_guest_preview_guarded_cli_copies_fixed_originals_without_qualifying(self):
        f=self.f;f.guests.add_preview_records();f.guest_summary.unlink()
        command=[sys.executable,'-B',str(ROOT/'tools/resource_release.py'),'guest-summary',
                 '--source-root',str(f.source),'--harness-root',str(f.harness),'--main-commit',f.expected['main'],
                 '--inputs',str(f.inputs),'--guest-inputs',str(f.guest_inputs),'--output',str(f.guest_summary),
                 '--public-preview-directory',str(f.guest_summary.parent)]
        result=subprocess.run(command,capture_output=True,timeout=60)
        self.assertEqual(result.returncode,0,result.stderr.decode())
        summary=json.loads(f.guest_summary.read_bytes())
        self.assertEqual(summary['qualification_decision'],'not-evaluated')
        expected=R.owning_expected(f.source,f.harness,f.expected['source'],f.expected['main'])
        guest=R.guest_graph(f.source,expected,f.version,f.guest_inputs)
        plan=R.guest_preview_plan(guest)
        self.assertEqual(len(plan),50)
        for name,(original,_) in plan.items():self.assertEqual((f.guest_summary.parent/name).read_bytes(),original.read_bytes())
        for extra in ('../outside','other/scenarios/online'):
            wrong=list(command);wrong[-1]=str(f.source/extra)
            result=subprocess.run(wrong,capture_output=True,timeout=60)
            self.assertNotEqual(result.returncode,0)
        self.assertFalse((f.source/'other').exists())

    def test_guest_catalog_omitted_duplicate_or_swapped_case_cannot_export(self):
        f = self.f
        original = json.loads(f.guest_inputs.read_bytes())
        variants = []
        value = copy.deepcopy(original);value['cases'].pop();variants.append(value)
        value = copy.deepcopy(original);value['cases'][1] = value['cases'][0];variants.append(value)
        value = copy.deepcopy(original);value['cases'][0]['slot'] = 'B';variants.append(value)
        image = self.root / 'image.tar';write(image, b'Nonqualifying transport image')
        for at, value in enumerate(variants):
            with self.subTest(case=at):
                write(f.guest_inputs, value)
                output = self.root / ('rejected-export-' + str(at))
                with self.assertRaises((WindowError, EvidenceError)):
                    R.export_publication(f.source, f.harness, f.expected['main'], f.inputs, f.receipt,
                                         image, 'sha256:' + '1' * 64, output, f.guest_inputs)
                self.assertFalse(output.exists())
        write(f.guest_inputs, original)

    def test_installed_verifier_or_module_changes_are_rejected(self):
        for name in ('verify-online-resources.py', 'resource_provenance.py'):
            with self.subTest(name=name):
                path = self.f.source / 'tools' / name
                before = path.read_bytes()
                path.write_bytes(before + b'\n# changed installed bytes\n')
                with self.assertRaises((WindowError, EvidenceError)):
                    self.graph()
                path.write_bytes(before)

    def test_owner_pin_main_and_manifest_changes_are_rejected(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.graph('f' * 40)
        path = self.f.source / 'validation.lock.json'
        original = path.read_bytes()
        write(path, {'schema': 1, 'repository': 'capz/AnimalTown.Validation', 'commit': 'f' * 40})
        with self.assertRaises(ValueError):
            self.graph()
        path.write_bytes(original)
        write(self.f.harness / 'payload.json', {'schema': 1, 'files': []})
        with self.assertRaises(ValueError):
            self.graph()

    def test_development_or_unknown_graph_never_prepares(self):
        path = self.f.public / self.f.spec['baseline_report']
        run = json.loads(path.read_bytes())
        run['profile'] = 'development'
        write(path, run)
        with self.assertRaises(ValueError):
            self.graph()

    def test_prepared_asset_and_receipt_changes_are_rejected(self):
        f = self.f
        R.prepared(f.source, f.version, f.receipt)
        with f.depot.open('ab') as stream:
            stream.write(b'changed after preparation')
        with self.assertRaises(ValueError):
            R.prepared(f.source, f.version, f.receipt)

    def test_compiled_consumer_tools_must_match_prepared_archive(self):
        f = self.f
        write(f.source / 'out/tools-published-binaries/AnimalTown.Tools.dll', b'changed executable')
        with self.assertRaisesRegex(ValueError, 'Compiled verification tools differ'):
            R.prepared(f.source, f.version, f.receipt)

    def test_missing_real_verifier_capability_fails_closed(self):
        with patch.object(R, 'verifier_image', side_effect=FileNotFoundError('Docker unavailable')):
            with self.assertRaises(FileNotFoundError):
                self.verify()
        self.assertFalse(list(self.f.package.glob('resource-proof/*/release-proof.json')))

    def test_unbound_manual_graph_cannot_grant_public_acceptance(self):
        f = self.f
        with self.assertRaisesRegex(ValueError, 'Restore a verified immutable producer artifact'):
            R.verify(f.source, f.harness, f.expected['main'], f.inputs, f.receipt, seconds=60)

    def test_expired_forged_or_wrong_source_artifact_is_rejected(self):
        self.origin()
        valid = {'id': 123, 'expired': False, 'digest': 'sha256:' + R.sha(self.producer_archive),
                 'size_in_bytes': self.producer_archive.stat().st_size,
                 'workflow_run': {'id': 456, 'head_sha': self.f.expected['source']}}
        for change in ({'expired': True}, {'id': 999}, {'digest': 'sha256:' + '0' * 64},
                       {'workflow_run': {'id': 456, 'head_sha': 'f' * 40}},
                       {'workflow_run': {'id': 456}}, {'workflow_run': {'id': 456, 'head_sha': None}}):
            with self.subTest(change=change), patch.object(R, 'artifact_metadata', return_value={**valid, **change}), patch.object(R, 'verifier_image') as image:
                with self.assertRaisesRegex(ValueError, 'Producer artifact is expired or differs'):
                    self.verify()
                image.assert_not_called()

    def test_original_archive_and_restored_bytes_are_rehashed_before_scan(self):
        self.origin()
        file = self.f.source / 'out/version-context.json'
        write(file, b'changed ignored metadata')
        with patch.object(R, 'verifier_image') as image:
            with self.assertRaisesRegex(ValueError, 'Restored public graph differs'):
                self.verify()
            image.assert_not_called()

    def test_post_acceptance_byte_checker_rejects_later_original_mutation(self):
        # This isolates recheck's byte/stat binding, not acceptance. There is
        # deliberately no passing whole-verifier result in this fixture.
        self.origin()
        f = self.f
        expected = R.owning_expected(f.source, f.harness, f.expected['source'], f.expected['main'])
        _, assets = R.prepared(f.source, f.version, f.receipt)
        attempt = f.package / 'resource-proof' / ('a' * 32)
        attempt.mkdir(parents=True)
        write(attempt / 'strict-result.json', {'comparison': {'result': 'inconclusive'}, 'test_scope': 'byte checker only'})
        write(attempt / 'strict-guest-result.json', {'comparison': {'result': 'inconclusive'}, 'test_scope': 'byte checker only'})
        write(attempt / 'final-inputs.json', f.spec)
        original = f.source / 'out/version-context.json'
        proof = {'schema': 1, 'kind': R.KIND, 'expected': expected,
                 'prepared_receipt_sha256': R.sha(f.receipt),
                 'prepared_asset_set_sha256': hashlib.sha256(R.encoded(assets)).hexdigest(),
                 'strict_proof_sha256': R.sha(attempt / 'strict-result.json'),
                 'strict_guest_proof_sha256': R.sha(attempt / 'strict-guest-result.json'),
                 'final_inputs_sha256': R.sha(attempt / 'final-inputs.json'),
                 'original_files': [R.file_identity(original, f.source)]}
        file = attempt / 'release-proof.json'
        write(file, proof)
        fingerprint = R.sha(file)
        self.assertEqual(R.recheck(f.source, f.receipt, file, fingerprint), assets)
        guest_result = attempt / 'strict-guest-result.json'
        old_guest = guest_result.read_bytes()
        write(guest_result, b'Changed external guest result')
        with self.assertRaisesRegex(ValueError, 'Prepared bytes or strict evidence changed'):
            R.recheck(f.source, f.receipt, file, fingerprint)
        write(guest_result, old_guest)
        write(original, b'changed original after strict acceptance boundary')
        with self.assertRaisesRegex(ValueError, 'Original artifact file identity changed'):
            R.recheck(f.source, f.receipt, file, fingerprint)

    def test_artifact_metadata_uses_fixed_https_origin_and_never_redirects_token(self):
        captured = {}
        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, limit): return b'{"id":123}'
        class Opener:
            def open(self, request, timeout):
                captured['request'] = request
                return Response()
        with patch.dict(os.environ, {'GH_TOKEN': 'test-only-token'}), patch.object(R.urllib.request, 'build_opener', return_value=Opener()) as opener:
            self.assertEqual(ACTUAL_METADATA(123, 10), {'id': 123})
        self.assertEqual(captured['request'].full_url, 'https://api.github.com/repos/capz/AnimalTown/actions/artifacts/123')
        handler = opener.call_args.args[0]
        self.assertIsInstance(handler, R.NoArtifactRedirect)
        self.assertIsNone(handler.redirect_request(captured['request'], None, 302, 'redirect', {}, 'https://other.invalid'))

    def test_timeout_stops_only_its_owned_verifier_without_authorizing(self):
        calls = []
        real_run = subprocess.run
        def run(command, **options):
            if command[0] != 'docker':
                return real_run(command, **options)
            calls.append(command)
            if command[1] == 'run':
                raise subprocess.TimeoutExpired(command, options['timeout'])
            return subprocess.CompletedProcess(command, 0)
        with patch.object(R, 'verifier_image', return_value='sha256:' + '1' * 64), patch.object(R.subprocess, 'run', side_effect=run):
            with self.assertRaises(subprocess.TimeoutExpired):
                self.verify()
        self.assertEqual(len(calls), 2)
        name = calls[0][calls[0].index('--name') + 1]
        self.assertTrue(name.startswith('animaltown-resource-verify-'))
        self.assertEqual(calls[1], ['docker', 'stop', '--time', '5', name])
        self.assertFalse(list(self.f.package.glob('resource-proof/*/release-proof.json')))

    def test_expired_total_budget_never_starts_a_verifier(self):
        with patch.object(R.time, 'monotonic', side_effect=[0, 100]), patch.object(R, 'verifier_image') as image:
            with self.assertRaisesRegex(ValueError, 'Total resource verifier budget elapsed'):
                self.verify()
        image.assert_not_called()

    def test_private_or_outside_reference_cannot_enter_mounts(self):
        path = self.f.public / self.f.spec['baseline_report']
        run = json.loads(path.read_bytes())
        private = self.f.public / 'private-records/secret.raw'
        write(private, b'never mounted')
        run['extra'] = {'file': '../private-records/secret.raw', 'sha256': R.sha(private)}
        write(path, run)
        with self.assertRaises(ValueError):
            self.graph()

    def test_real_strict_cli_rejects_synthetic_pair_and_mounts_only_declared_files(self):
        real_run = subprocess.run
        seen = []
        def strict(command, **options):
            if command[0] != 'docker':
                return real_run(command, **options)
            self.assertEqual(command[:3], ['docker', 'run', '--rm'])
            mounts = [command[index + 1] for index, value in enumerate(command) if value == '--mount']
            self.assertEqual(len(mounts), 2)
            self.assertFalse(any('src=' + str(self.f.source) + ',' in mount for mount in mounts))
            first = mounts[0].split('src=', 1)[1].split(',dst=', 1)[0]
            attempt = Path(first)
            self.assertFalse((attempt / 'evidence/private-records').exists())
            self.assertFalse((attempt / 'evidence/.git').exists())
            declaration = json.loads((attempt / 'final-inputs.json').read_bytes())
            self.assertTrue(declaration['build']['depot'].startswith('/final/'))
            def translated(value):
                if isinstance(value, str):
                    return value.replace('/proof-inputs/', str(attempt) + os.sep).replace('/final/' + self.f.depot.name, str(self.f.depot))
                if isinstance(value, dict):
                    return {key: translated(item) for key, item in value.items()}
                return value
            local = attempt / 'test-local-paths.json'
            write(local, translated(declaration))
            args = [sys.executable, '-B', str(attempt / 'verifier/tools/verify-online-resources.py'), str(local)]
            args += command[command.index('--expected-source'):]
            result = real_run(args, **options)
            seen.append(json.loads(result.stdout))
            return result
        with patch.object(R, 'verifier_image', return_value='sha256:' + '1' * 64), patch.object(R.subprocess, 'run', side_effect=strict):
            with self.assertRaisesRegex(ValueError, 'Actual strict resource verifier failed'):
                self.verify()
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]['schema'], 2)
        self.assertFalse(seen[0]['qualification_provenance_verified'])
        self.assertEqual(seen[0]['comparison']['result'], 'inconclusive')
        self.assertFalse(list(self.f.package.glob('resource-proof/*/release-proof.json')))

    def transport(self):
        f = self.f
        image = self.root / 'owned-image.tar'
        write(image, b'Synthetic archive; no actual image/capability claim')
        bundle = self.root / 'transport'
        if bundle.exists():
            return bundle
        R.export_publication(f.source, f.harness, f.expected['main'], f.inputs, f.receipt,
                             image, 'sha256:' + '1' * 64, bundle, f.guest_inputs)
        return bundle

    def restored_source(self):
        f = self.f
        target = self.root / 'consumer'
        # Match the real pinned restore's byte-preserving checkout policy.
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '-c', 'core.autocrlf=false', str(f.source), str(target)], check=True)
        harness = target / 'out/validation/repository'
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '-c', 'core.autocrlf=false', str(f.harness), str(harness)], check=True)
        for row in f.manifest['files']:
            write(target / row['path'], (harness / 'payload' / row['path']).read_bytes())
        return target, harness

    def test_closed_transport_roundtrip_preserves_every_original_byte(self):
        bundle = self.transport()
        self.origin()
        # A consumer must retain manifest bytes even when the host normally
        # rewrites checkout line endings, as Windows hosted runners do.
        config = self.root / 'consumer-global.gitconfig'
        config.write_text('[core]\n\tautocrlf = true\n')
        with patch.dict(os.environ, {'GIT_CONFIG_GLOBAL': str(config), 'GIT_CONFIG_NOSYSTEM': '1'}):
            target, harness = self.restored_source()
            self.assertEqual(git(target, 'config', '--get', 'core.autocrlf'), 'false')
            self.assertEqual(git(harness, 'config', '--get', 'core.autocrlf'), 'false')
        output = self.root / 'github-output'
        result = R.restore_publication(target, harness, self.f.expected['main'], bundle, self.f.expected['source'],
                                       self.f.version['tag'], 'sha256:' + '1' * 64, self.producer_archive, 123,
                                       R.sha(self.producer_archive), 456, output)
        context = json.loads((bundle / 'publication-context.json').read_bytes())
        for row in context['files']:
            self.assertEqual(R.sha(target / row['path']), row['sha256'])
        self.assertEqual(result['resource_inputs'], self.f.inputs.relative_to(self.f.source).as_posix())
        self.assertEqual(result['guest_inputs'], self.f.guest_inputs.relative_to(self.f.source).as_posix())
        self.assertEqual(json.loads((target / result['guest_inputs']).read_bytes()), self.f.guests.catalog)
        case_ids = {mode + '-' + slot.lower() for mode, slot in GUEST.G.CASES}
        self.assertEqual(len([row for row in context['files'] if row['path'].endswith('/synthetic.avi') and
                              Path(row['path']).parent.name in case_ids]), 6)
        self.assertEqual(set(line.split('=', 1)[0] for line in output.read_text().splitlines()),
                         {'resource_inputs', 'guest_inputs', 'prepared_receipt', 'verifier_image_archive', 'verifier_image_id', 'publication_binding'})

    def test_transport_wrong_identity_extra_file_and_changed_asset_reject_before_copy(self):
        bundle = self.transport()
        self.origin()
        target, harness = self.restored_source()
        args = (target, harness, self.f.expected['main'], bundle, self.f.expected['source'], self.f.version['tag'],
                'sha256:' + '1' * 64, self.producer_archive, 123, R.sha(self.producer_archive), 456)
        with self.assertRaises(ValueError):
            R.restore_publication(*args[:6], 'sha256:' + '2' * 64, *args[7:])
        write(bundle / 'undeclared.txt', b'not copied')
        with self.assertRaises(ValueError):
            R.restore_publication(*args)
        (bundle / 'undeclared.txt').unlink()
        metadata = json.loads((bundle / 'publication-context.json').read_bytes())
        row = metadata['files'][0]
        write(bundle / 'files' / row['path'], b'changed artifact')
        with self.assertRaises(ValueError):
            R.restore_publication(*args)
        self.assertFalse((target / 'out/version.json').exists())

    def test_raw_artifact_digest_closed_zip_and_caller_disk_bound_are_required(self):
        bundle = self.transport()
        archive = self.root / 'artifact.zip'
        import zipfile
        with zipfile.ZipFile(archive, 'w') as stream:
            for path in sorted(bundle.rglob('*')):
                if path.is_file():
                    stream.write(path, path.relative_to(bundle).as_posix())
        digest = R.sha(archive)
        with self.assertRaises(ValueError):
            R.unpack_publication(archive, '0' * 64, self.root / 'wrong', 100 * 1024**2)
        with self.assertRaises(ValueError):
            R.unpack_publication(archive, digest, self.root / 'small', 1)
        output = R.unpack_publication(archive, digest, self.root / 'unpacked', 100 * 1024**2)
        self.assertEqual(R.sha(output / 'publication-context.json'), R.sha(bundle / 'publication-context.json'))
        with zipfile.ZipFile(archive, 'a') as stream:
            stream.writestr('../outside', b'forbidden')
        with self.assertRaises(ValueError):
            R.unpack_publication(archive, R.sha(archive), self.root / 'unsafe', 100 * 1024**2)

    def test_archive_symlink_is_rejected_before_extraction(self):
        bundle = self.transport()
        archive = self.root / 'linked.zip'
        import zipfile
        with zipfile.ZipFile(archive, 'w') as stream:
            for path in sorted(bundle.rglob('*')):
                if path.is_file():
                    stream.write(path, path.relative_to(bundle).as_posix())
            link = zipfile.ZipInfo('files/out/linked')
            link.create_system = 3
            link.external_attr = (0o120777 << 16)
            stream.writestr(link, b'/outside')
        output = self.root / 'linked-output'
        with self.assertRaisesRegex(ValueError, 'Unsafe, duplicate, linked'):
            R.unpack_publication(archive, R.sha(archive), output, 100 * 1024**2)
        self.assertFalse(output.exists())


PreviewChecks = load('release_guest_preview_checks', ROOT / 'tests/guest-preview.py').PreviewChecks

if __name__ == '__main__':
    unittest.main(verbosity=2)
