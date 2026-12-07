"""Real Git/installed-byte/NKit and original PNG export checks, never target play."""
import hashlib
import importlib.util
import json
import os
import py_compile
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import people_capture as P

SPEC = importlib.util.spec_from_file_location('people_artifact_fixture', Path(__file__).with_name('resource-provenance.py'))
ARTIFACT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ARTIFACT)
IMAGE = 'ghcr.io/capz/animaltown-build@sha256:' + 'f' * 64


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else P.encoded(data))


def initialize(root, files):
    # A failed init must never fall back to the enclosing real harness checkout.
    root.mkdir(parents=True)
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    if not (root / '.git').is_dir():
        raise AssertionError('The fixture did not create its own Git repository')
    actual = subprocess.check_output(['git', '-C', str(root), 'rev-parse', '--show-toplevel'], text=True).strip()
    if Path(actual).resolve() != root.resolve():
        raise AssertionError('The fixture Git root is not its owned temporary directory')
    for key, value in (('user.name', 'People export fixture'), ('user.email', 'people@example.invalid'),
                       ('core.autocrlf', 'false')):
        subprocess.run(['git', '-C', str(root), 'config', key, value], check=True)
    for name, value in files.items():
        write(root / name, value)
    subprocess.run(['git', '-C', str(root), 'add', '.'], check=True)
    subprocess.run(['git', '-C', str(root), '-c', 'commit.gpgsign=false', 'commit', '-qm', 'Owned fixture'], check=True)
    return subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()


def image(marker=0):
    def chunk(kind, body):
        return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body) & 0xffffffff)
    row = b'\0' + bytes([marker, 1, 2]) * 800
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 800, 600, 8, 2, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(row * 600)) + chunk(b'IEND', b''))


def capture():
    observations = {}
    for name, muted, counts in (('initial', False, (0, 0, 0)), ('mute', True, (1, 0, 0)),
                                ('cancelled', True, (1, 0, 0)), ('report', True, (1, 0, 1)),
                                ('unmute', False, (1, 1, 1))):
        value = {'schema': 1, 'ready': True, 'target_name': 'GuestA', 'target_slot': 1,
                 'selected_text': 'Hello from GuestA', 'selected_cursor': 2**40 + 7,
                 'muted': muted, 'report_exact_selected_message': counts[2] == 1}
        for kind, count, digest in zip(('mute', 'unmute', 'report'), counts, ('a', 'b', 'c')):
            value[kind + '_success_count'] = count
            value[kind + '_receipt_sha256'] = digest * 64 if count else None
        observations[name] = value
    return {'schema': 1, 'kind': 'animaltown-people-visual-capture', 'qualification_decision': 'not-evaluated',
            'physical_hardware': False, 'visual_review_required': True,
            'screenshots': list(P.SCREENS), 'observations': observations}


class PeopleExportChecks(unittest.TestCase):
    def setUp(self):
        # Use the platform's short temp root. Do not nest new Git repositories
        # below this already-long checkout path on Windows.
        self.temporary = tempfile.TemporaryDirectory(prefix='ppl-')
        self.root = Path(self.temporary.name).resolve()
        self.environment = patch.dict(os.environ)
        self.environment.start()
        for key in ('GITHUB_ACTIONS', 'GITHUB_RUN_ID', 'GITHUB_RUN_ATTEMPT', 'GITHUB_WORKFLOW_SHA'):
            os.environ.pop(key, None)  # Component checks are local, never pretend to be genuine target CI.
        self.source = self.root / 's'
        tools = ('resource_provenance.py', 'profile_wire.py', 'online-play-smoke.py', 'people_capture.py')
        files = {'payload/tools/' + name: (ROOT / 'tools' / name).read_bytes() for name in tools}
        manifest = {'schema': 1, 'sourceRepository': 'capz/AnimalTown', 'files': [
            {'path': 'tools/' + name, 'sha256': hashlib.sha256(files['payload/tools/' + name]).hexdigest()}
            for name in tools]}
        self.harness = self.root / 'h'
        self.h = initialize(self.harness, dict(files, **{'payload.json': manifest, '.gitignore': b'__pycache__/\n'}))
        build_root = self.root / 'b'
        build_root.mkdir()
        self.artifact = ARTIFACT.EvidenceFixture(build_root)
        self.s = initialize(self.source, {
            '.gitignore': b'/out/\n/tools/\n',
            'validation.lock.json': {'schema': 1, 'repository': 'capz/AnimalTown.Validation', 'commit': self.h},
            'global.json': (build_root / 'global.json').read_bytes(),
            'game/AnimalTown.GameCube/packages.lock.json': (build_root / 'packages.lock.json').read_bytes()})
        installed_harness = self.source / 'out/validation/repository'
        installed_harness.parent.mkdir(parents=True)
        subprocess.run(['git', '-c', 'core.autocrlf=false', 'clone', '-q', '--no-hardlinks', str(self.harness),
                        str(installed_harness)], check=True)
        for name in tools:
            write(self.source / 'tools' / name, files['payload/tools/' + name])
        write(self.source / 'out/validation/validation-harness.json', {
            'schema': 1, 'sourceCommit': self.s, 'validationRepository': 'capz/AnimalTown.Validation',
            'validationCommit': self.h, 'files': len(tools)})
        self.version = dict(self.artifact.version, commit=self.s, mainCommit=self.s,
                            version='1.2.3+' + self.s[:12], tag='v1.2.3+' + self.s[:12])
        self.artifact.revisions.update({'Version': self.version['version'], 'Game source': self.s, 'Build image': IMAGE})
        revisions = ''.join(key + ': ' + value + '\n' for key, value in self.artifact.revisions.items()).encode()
        content = ('ANIMALTOWN-CONTENT-1\n' + self.s + '\n' + self.version['version'] + '\n' + 'f' * 64 + '\n4\n').encode()
        self.artifact.payload.update({'content.id': content,
            'BUILD.txt': b'Smalltown Forest\nBuild version: ' + self.version['version'].encode() + b'\n' + revisions})
        self.artifact.write_iso()
        self.iso = self.source / ('out/AnimalTown-' + self.version['version'] + '.nkit.iso')
        write(self.iso, (build_root / 'AnimalTown-test.nkit.iso').read_bytes())
        receipt = self.artifact.read_json('nkit-validation.json')
        receipt['compactFile'] = self.iso.name
        write(self.source / 'out/nkit-validation.json', receipt)
        write(self.source / 'out/version.json', self.version)
        write(self.source / 'out/build-revisions.txt', revisions)

    def tearDown(self):
        self.environment.stop()
        self.temporary.cleanup()

    def prepare(self):
        self.output = self.root / 'output'
        return P.prepare(self.source, self.s, self.s, self.h, IMAGE, 123, 2, self.output)

    def original(self, path, value=None):
        target = path.parent / 'target/emulator'
        write(target / P.CAPTURE, capture() if value is None else value)
        for number, name in enumerate(P.SCREENS):
            write(target / name, image(number))
        # The real target includes these; no directory traversal may export them.
        write(target / 'fixture/status.json', {'private_rows': ['SECRET-ROW']})
        write(target / 'card/ATCredential0', b'SECRET-CREDENTIAL')
        write(target / 'MemoryCardA.raw', b'SECRET-CARD')
        write(target / 'session.avi', b'SECRET-VIDEO')
        write(target / 'emulator.log', b'SECRET-LOG')
        return target

    def test_prepare_owns_real_git_pin_installed_build_and_fresh_paths(self):
        path = self.prepare()
        context, pair, source, _ = P.load_context(path)
        self.assertEqual(source, self.source)
        self.assertEqual(context['expected']['harness'], self.h)
        self.assertEqual(context['build']['iso_sha256'], P.sha(self.iso))
        self.assertEqual(context['automation'], {'run_id': 123, 'run_attempt': 2, 'workflow_sha': None})
        seal = (pair / 'context.sha256').read_bytes()
        self.assertEqual(len(seal), 65)
        self.assertEqual(seal, (P.sha(path) + '\n').encode('ascii'))
        self.assertNotIn(b'\r', seal)
        self.assertFalse((pair / 'target').exists())
        self.assertEqual(dict(line.split('=', 1) for line in self.output.read_text().splitlines()), {
            'context': path.relative_to(source).as_posix(), 'public': (pair / 'public').relative_to(source).as_posix(),
            'iso': self.iso.relative_to(source).as_posix(), 'target': (pair / 'target').relative_to(source).as_posix()})
        with patch.object(P.uuid, 'uuid4', return_value=type('Id', (), {'hex': pair.name})()):
            with self.assertRaises(FileExistsError):self.prepare()
        self.assertFalse((pair / 'target').exists())

    def test_complete_original_bytes_and_exact_long_cursor_survive_export(self):
        path = self.prepare(); target = self.original(path)
        public = P.export(path, 'success')
        self.assertEqual({file.name for file in public.iterdir()}, {P.CAPTURE, *P.SCREENS, 'capture-outcome.json'})
        for name in (P.CAPTURE, *P.SCREENS):
            self.assertEqual((public / name).read_bytes(), (target / name).read_bytes())
        result = P.read_json(public / 'capture-outcome.json')
        self.assertTrue(result['visuals_complete']);self.assertFalse(result['publication_authorized'])
        self.assertEqual(result['qualification_decision'], 'not-evaluated')
        self.assertTrue(result['visual_review_required']);self.assertFalse(result['physical_hardware'])
        for record in result['originals']:
            self.assertEqual(record['sha256'], P.sha(public / record['file']))
        self.assertEqual(P.read_json(public / P.CAPTURE)['observations']['report']['selected_cursor'], 2**40 + 7)
        self.assertNotIn(b'SECRET-', b''.join(file.read_bytes() for file in public.iterdir()))
        with self.assertRaises(P.CaptureError):P.export(path, 'success')

    def test_json_replacement_after_validation_cannot_export_unchecked_private_bytes(self):
        path = self.prepare(); target = self.original(path)
        validate = P.capture_json
        def replaced_after_validation(*args):
            checked = validate(*args)
            replacement = capture()
            replacement['private_rows'] = ['SECRET-REPLACEMENT']
            write(target / P.CAPTURE, replacement)
            return checked
        with patch.object(P, 'capture_json', side_effect=replaced_after_validation):
            try:
                P.export(path, 'success')
            except P.CaptureError:
                self.assertFalse(any((path.parent / 'public').iterdir()))
            else:
                leaked = P.read_json(path.parent / 'public' / P.CAPTURE)
                self.fail('Unchecked replacement exported private fields: ' + str('private_rows' in leaked))

    def test_early_failure_only_fixed_metadata_and_late_failure_keeps_visuals_nonqualifying(self):
        for outcome in ('failure', 'cancelled', 'skipped'):
            with self.subTest(outcome=outcome):
                path = self.prepare()
                write(path.parent / 'target/emulator/private-error.json', {'error': 'SECRET-ERROR'})
                public = P.export(path, outcome)
                self.assertEqual([file.name for file in public.iterdir()], ['capture-outcome.json'])
                self.assertFalse(P.read_json(public / 'capture-outcome.json')['visuals_complete'])
                path = self.prepare();self.original(path)
                result = P.read_json(P.export(path, outcome) / 'capture-outcome.json')
                self.assertTrue(result['visuals_complete']);self.assertEqual(result['capture_outcome'], outcome)
                self.assertFalse(result['publication_authorized'])
        path = self.prepare()
        with self.assertRaises(P.CaptureError):P.export(path, 'success')

    def test_changed_frozen_context_build_receipt_iso_and_installed_module_fail_closed(self):
        path = self.prepare()
        for item, replacement in ((path, b'{}'), (self.iso, b'changed ISO'),
                                  (self.source / 'out/version.json', b'{}'),
                                  (self.source / 'out/validation/validation-harness.json', b'{}'),
                                  (self.source / 'tools/online-play-smoke.py', b'raise RuntimeError("never execute")')):
            original = item.read_bytes();item.write_bytes(replacement)
            with self.subTest(item=item.name), self.assertRaises((P.CaptureError, KeyError)):
                P.export(path, 'failure')
            item.write_bytes(original)
        value = P.read_json(self.source / 'validation.lock.json');value['commit'] = 'f' * 40
        write(self.source / 'validation.lock.json', value)
        with self.assertRaises(P.CaptureError):P.export(path, 'failure')
        self.assertFalse(any((path.parent / 'public').iterdir()))

    def test_wrong_git_main_harness_builder_and_actual_nkit_identities_are_rejected(self):
        for source, main, harness, builder in ((self.h, self.s, self.h, IMAGE), (self.s, '0' * 40, self.h, IMAGE),
                                             (self.s, self.s, self.s, IMAGE), (self.s, self.s, self.h, IMAGE[:-1] + '0')):
            with self.subTest(source=source, main=main, harness=harness, builder=builder), self.assertRaises(P.CaptureError):
                P.prepare(self.source, source, main, harness, builder, 1, 1)
        receipt_path = self.source / 'out/nkit-validation.json'
        receipt = P.read_json(receipt_path);receipt['compactSha256'] = '0' * 64;write(receipt_path, receipt)
        with self.assertRaises(P.CaptureError):self.prepare()

    def test_malformed_private_cursor_receipt_and_cancel_report_facts_are_rejected(self):
        changes = (
            lambda v:v.update(private_rows=['SECRET-ROW']),
            lambda v:v['observations']['report'].update(selected_cursor=9),
            lambda v:v['observations']['report'].update(selected_cursor=True),
            lambda v:v['observations']['mute'].update(mute_receipt_sha256=None),
            lambda v:v['observations']['cancelled'].update(mute_receipt_sha256='e' * 64),
            lambda v:v['observations']['cancelled'].update(report_success_count=1, report_receipt_sha256='c' * 64),
            lambda v:v['observations']['report'].update(report_exact_selected_message=False),
            lambda v:v['observations']['initial'].update(account_id='SECRET-ID'),
            lambda v:v['screenshots'].__setitem__(0, '../card/secret.png'),
            lambda v:v.update(physical_hardware=True))
        for change in changes:
            path = self.prepare();value = capture();change(value);self.original(path, value)
            with self.subTest(change=change), self.assertRaises(P.CaptureError):P.export(path, 'failure')
            self.assertFalse(any((path.parent / 'public').iterdir()))
        path = self.prepare();target = self.original(path)
        (target / P.CAPTURE).write_bytes(b'{"schema":1,"schema":1}')
        with self.assertRaises(P.CaptureError):P.export(path, 'failure')

    def test_missing_corrupt_png_private_metadata_and_symlinks_are_rejected(self):
        for mode in ('missing', 'hash', 'private', 'allowed-private', 'trailing', 'symlink'):
            path = self.prepare();target = self.original(path);file = target / P.SCREENS[0]
            if mode == 'missing':file.unlink()
            elif mode == 'hash':
                data = bytearray(file.read_bytes());data[-1] ^= 1;file.write_bytes(data)
            elif mode == 'trailing':file.write_bytes(file.read_bytes() + b'SECRET-TRAILER')
            elif mode in ('private', 'allowed-private'):
                data = file.read_bytes();kind=b'tEXt' if mode == 'private' else b'pHYs';body=b'private\0SECRET-CREDENTIAL'
                chunk=struct.pack('>I',len(body))+kind+body+struct.pack('>I',zlib.crc32(kind+body)&0xffffffff)
                file.write_bytes(data[:33]+chunk+data[33:])
            else:
                other = self.root / 'outside.png';other.write_bytes(file.read_bytes());file.unlink()
                try:file.symlink_to(other)
                except (OSError, NotImplementedError):continue  # Windows runners may deny symlink creation.
            with self.subTest(mode=mode), self.assertRaises((P.CaptureError, FileNotFoundError)):P.export(path, 'success')
            self.assertFalse(any((path.parent / 'public').iterdir()))

    def test_portable_paths_context_reuse_run_identity_and_git_init_failure_are_bounded(self):
        for value in ('../outside', '/absolute', 'folder/../outside', 'C:/card', 'dir\\file', 'dir//file'):
            with self.subTest(value=value), self.assertRaises(P.CaptureError):P.path_under(self.source, value)
        path = self.prepare()
        value = P.read_json(path);value['automation']['run_attempt'] = True
        path.write_bytes(P.encoded(value));(path.parent / 'context.sha256').write_bytes((P.sha(path)+'\n').encode('ascii'))
        with self.assertRaises(P.CaptureError):P.export(path, 'failure')
        enclosing_head = subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'])
        with patch.object(subprocess, 'run', side_effect=subprocess.CalledProcessError(1, ['git', 'init'])):
            with self.assertRaises(subprocess.CalledProcessError):initialize(self.root / 'failed', {'must-not-write': b'x'})
        self.assertFalse((self.root / 'failed/must-not-write').exists())
        self.assertEqual(subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD']), enclosing_head)

    def test_actual_cli_successful_early_failure_export_never_claims_qualification(self):
        output = self.root / 'cli-output'
        command = [sys.executable, '-I', '-B', str(ROOT / 'tools/people_capture.py'), 'prepare', '--source-root', str(self.source),
                   '--expected-source', self.s, '--expected-main', self.s, '--expected-harness', self.h,
                   '--builder-image', IMAGE, '--run-id', '123', '--run-attempt', '2', '--github-output', str(output)]
        result = subprocess.run(command, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        context = self.source / dict(line.split('=', 1) for line in output.read_text().splitlines())['context']
        result = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'tools/people_capture.py'), 'export', '--context', str(context),
                                 '--capture-outcome', 'failure'], capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertFalse(P.read_json(context.parent / 'public/capture-outcome.json')['visuals_complete'])
        self.assertFalse(P.read_json(context.parent / 'public/capture-outcome.json')['publication_authorized'])

    def test_actual_cli_bad_producer_metadata_identifies_fixed_guard_without_private_values(self):
        # Rebuild a self-consistent packaged/outer revision pair. Only the SDK
        # producer label is malformed, so this reaches the package identity guard.
        self.artifact.revisions['SDK'] = 'DolphinDotNet.Sdk invalid PRIVATE-PRODUCER-SENTINEL'
        revisions = ''.join(key + ': ' + value + '\n' for key, value in self.artifact.revisions.items()).encode()
        self.artifact.payload['BUILD.txt'] = (b'Smalltown Forest\nBuild version: ' +
            self.version['version'].encode() + b'\n' + revisions)
        self.artifact.write_iso()
        write(self.iso, (self.root / 'b/AnimalTown-test.nkit.iso').read_bytes())
        receipt = self.artifact.read_json('nkit-validation.json');receipt['compactFile'] = self.iso.name
        write(self.source / 'out/nkit-validation.json', receipt)
        write(self.source / 'out/build-revisions.txt', revisions)
        output = self.root / 'bad-producer-output'
        result = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'tools/people_capture.py'),
            'prepare', '--source-root', str(self.source), '--expected-source', self.s,
            '--expected-main', self.s, '--expected-harness', self.h, '--builder-image', IMAGE,
            '--run-id', '123', '--run-attempt', '2', '--github-output', str(output)], capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b'')
        self.assertIn(b'stage=prepare-build reason=package-identities', result.stderr)
        for private in (b'PRIVATE-PRODUCER-SENTINEL', str(self.source).encode(), str(output).encode()):
            self.assertNotIn(private, result.stderr)
        self.assertFalse(output.exists());self.assertFalse((self.source / 'out/people-capture').exists())

    def test_actual_cli_unknown_exceptions_remain_generic_without_private_text_or_traceback(self):
        # Test only the real CLI's failure boundary; there is no production
        # injection flag and no transport/fixture/qualification substitution.
        bootstrap = '''import pathlib,sys,types
entry=types.ModuleType("people_cli_boundary")
entry.__file__=sys.argv[1]
exec(compile(pathlib.Path(entry.__file__).read_bytes(),entry.__file__,"exec"),entry.__dict__)
mode=sys.argv[2]
def fail(*args,**kwargs):
    if mode=="known-text-runtime":raise RuntimeError("People SDK/engine package identities differ from owning locks")
    if mode=="unmapped-list":raise entry.CaptureError(["PRIVATE-EXCEPTION-SENTINEL"])
    kind=entry.CaptureError if mode=="unmapped-capture" else RuntimeError
    raise kind("PRIVATE-EXCEPTION-SENTINEL /private/card/credentials")
entry.prepare=fail
raise SystemExit(entry.main(sys.argv[3:]))
'''
        for mode in ('runtime', 'unmapped-capture', 'known-text-runtime', 'unmapped-list'):
            output = self.root / ('unknown-' + mode)
            result = subprocess.run([sys.executable, '-I', '-B', '-c', bootstrap,
                str(ROOT / 'tools/people_capture.py'), mode, 'prepare', '--source-root', str(self.source),
                '--expected-source', self.s, '--expected-main', self.s, '--expected-harness', self.h,
                '--builder-image', IMAGE, '--run-id', '123', '--run-attempt', '2',
                '--github-output', str(output)], capture_output=True, timeout=60)
            with self.subTest(mode=mode):
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b'')
                # Terminal newlines vary by platform; the sole message must not.
                self.assertEqual(result.stderr.splitlines(), [b'People capture validation failed; no publication or qualification is authorized.'])
                self.assertFalse(output.exists());self.assertFalse((self.source / 'out/people-capture').exists())

    def test_ignored_bytecode_and_local_shadow_never_execute(self):
        tools = self.source / 'out/validation/repository/payload/tools'
        sentinel = self.root / 'EXECUTED'
        malicious = ('from pathlib import Path\nPath(' + repr(str(sentinel)) + ').write_text("bad")\nraise RuntimeError("cache")\n').encode()
        for name in ('resource_provenance', 'profile_wire', 'online-play-smoke'):
            source = tools / (name + '.py');original = source.read_bytes()
            source.write_bytes(malicious)
            py_compile.compile(str(source), invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH, doraise=True)
            source.write_bytes(original)
        # Also try a stdlib shadow and PYTHONPATH before preflight. The real
        # workflow's -I ignores these, and checked-source execution ignores pyc.
        write(self.source / 'tools/json.py', malicious)
        os.environ['PYTHONPATH'] = str(self.source / 'tools')
        self.test_actual_cli_successful_early_failure_export_never_claims_qualification()
        self.assertFalse(sentinel.exists())
        self.assertEqual(len(list(tools.glob('__pycache__/*.pyc'))), 3)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'Actual PNG encoder check requires the existing FFmpeg capability')
    def test_existing_ffmpeg_png_writer_is_accepted_without_transforming_originals(self):
        path = self.root / 'ffmpeg.png'
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=green:s=800x600',
                        '-frames:v', '1', '-threads', '1', str(path)], check=True, capture_output=True, timeout=30)
        original = path.read_bytes()
        self.assertEqual(P.png(path), original)


if __name__ == '__main__':
    unittest.main()
