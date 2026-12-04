"""Artifact joins reject stale evidence; absent observations never turn green."""
import base64
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile

sys.dont_write_bytecode = True
TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))
from resource_provenance import CAPACITY, PREFIX, verify_pair
from profile_wire import crc

spec = importlib.util.spec_from_file_location('qualification_fixture', Path(__file__).with_name('profile-qualification.py'))
QUAL = importlib.util.module_from_spec(spec)
spec.loader.exec_module(QUAL)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, separators=(',', ':'), sort_keys=True).encode()


def make_dol(marker):
    data = bytearray(288)
    for at, value in ((0, 256), (0x48, 0x80010000), (0x90, 32), (0xe0, 0x80010000)):
        struct.pack_into('>I', data, at, value)
    data[256:288] = bytes([marker]) * 32
    return bytes(data)


class EvidenceFixture:
    def __init__(self, root, *, expected=None, version=None, manifest=None):
        self.root = root
        self.expected = dict(expected or {'source': 'a' * 40, 'main': 'b' * 40, 'harness': 'c' * 40})
        self.version = version or {'schema': 2, 'commit': self.expected['source'], 'mainCommit': self.expected['main'],
                        'version': '0.118.0+aaaaaaaaaaaa', 'tag': 'v0.118.0+aaaaaaaaaaaa', 'dirty': False}
        sdk_version, engine_version = '0.1.0-preview.392.1', '0.1.0-preview.55.1'
        sdk_hash = self.nuget('sdk.nupkg', 'DolphinDotNet.Sdk', sdk_version, 'd' * 40)
        engine_hash = self.nuget('engine.nupkg', 'Capz.Hypercube.GameCube', engine_version, 'e' * 40)
        self.package_lock = {'dependencies': {'net8.0': {
            'Capz.Hypercube.GameCube': {'resolved': engine_version, 'contentHash': engine_hash},
            'DolphinDotNet.GameCube': {'resolved': sdk_version}}}}
        self.write_json('packages.lock.json', self.package_lock)
        self.write_json('global.json', {'msbuild-sdks': {'DolphinDotNet.Sdk': sdk_version}})
        self.revisions = {
            'Version': self.version['version'], 'Game source': self.expected['source'],
            'SDK': f'DolphinDotNet.Sdk {sdk_version} ({"d" * 40})',
            'Engine': f'Capz.Hypercube.GameCube {engine_version} ({"e" * 40})',
            'Package lock SHA256': digest((root / 'packages.lock.json').read_bytes()).upper(),
            'SDK NuGet SHA512': sdk_hash, 'Engine NuGet SHA512': engine_hash,
            'Runtime profile': '4', 'Dirty': 'False', 'Source digest': 'f' * 64}
        revisions = ''.join(key + ': ' + value + '\n' for key, value in self.revisions.items()).encode()
        self.write('build-revisions.txt', revisions)
        self.content = ('ANIMALTOWN-CONTENT-1\n' + self.expected['source'] + '\n' + self.version['version'] +
                        '\n' + 'f' * 64 + '\n4\n').encode()
        self.payload = {'content.id': self.content, 'runtime.cfg': b'\x04',
                        'BUILD.txt': b'Smalltown Forest\nBuild version: ' + self.version['version'].encode() + b'\n' + revisions,
                        'floor-winter.bin': b'controlled cooked asset bytes'}
        for name in ('online-roots.pem', 'online-roots.txt', 'mbedTLS-LICENSE.txt', 'Jitterentropy-LICENSE.txt'):
            self.payload[name] = ('controlled network runtime fixture ' + name).encode()
        self.write_json('version.json', self.version)
        self.write_iso()
        self.app_payload = {**self.payload, 'default.dol': make_dol(2), 'version.json': canonical(self.version)}
        self.write_depot()
        self.write_json('depot-build.json', {'Profile': 'sd-app', 'ContentIdentity': self.content.decode(),
                                           'DolSha256': digest(self.app_payload['default.dol'])})
        self.write_json('validation.lock.json', {'schema': 1, 'repository': 'capz/AnimalTown.Validation',
                                                'commit': self.expected['harness']})
        self.write_json('validation-harness.json', {'schema': 1, 'sourceCommit': self.expected['source'],
                                                   'validationRepository': 'capz/AnimalTown.Validation',
                                                   'validationCommit': self.expected['harness'], 'files': len(manifest['files']) if manifest else 1})
        self.write_json('payload.json', manifest or {'schema': 1, 'sourceRepository': 'capz/AnimalTown',
                                        'sourceCommit': '0' * 40,
                                        'files': [{'path': 'tests/existing.py', 'sha256': '1' * 64}]})
        self.expected['harness_manifest_sha256'] = digest((root / 'payload.json').read_bytes())
        self.inputs = {'schema': 1, 'build': {
            'iso': 'AnimalTown-test.nkit.iso', 'nkit_receipt': 'nkit-validation.json',
            'depot': 'AnimalTown-test-depot.zip', 'depot_build_receipt': 'depot-build.json',
            'version': 'version.json', 'revisions': 'build-revisions.txt', 'package_lock': 'packages.lock.json',
            'sdk_config': 'global.json', 'sdk_package': 'sdk.nupkg', 'engine_package': 'engine.nupkg',
            'validation_lock': 'validation.lock.json', 'validation_receipt': 'validation-harness.json',
            'validation_manifest': 'payload.json'}}
        for role in ('baseline', 'online'):
            build = {'schema': 1, **{key: self.version[key] for key in ('commit', 'version', 'tag')},
                     'isoName': 'AnimalTown-test.nkit.iso', 'isoSha256': digest((root / 'AnimalTown-test.nkit.iso').read_bytes())}
            self.write_json(role + '/online-play-build.json', build)
            self.write(role + '/fixture.json', b'{"seed":1838,"scene":"controlled test fixture"}')
            self.write(role + '/canonical.bin', b'disposable opaque canonical fixture; no credentials')
            self.write(role + '/capture.avi', b'RIFF controlled recording artifact fixture')
            self.write_capture(role)
            self.inputs[role] = {
                'build_receipt': role + '/online-play-build.json', 'qualification_log': role + '/emulator.log',
                'fixture': role + '/fixture.json', 'canonical': role + '/canonical.bin',
                'recordings': [role + '/capture.avi'], 'configurations': {}}
            configurations = {
                'Dolphin.ini': '[Core]\nCPUThread = False\nDSPHLE = True\nMemcardAPath = /' + role + '/MemoryCardA.USA.raw\nMemcardBPath = /' + role + '/MemoryCardB.USA.raw\n',
                'GFX.ini': '[Settings]\nInternalResolution = 1\nDumpCodec = ffv1\n',
                'GCPadNew.ini': '[GCPad1]\nDevice = Pipe/0/dnd0\n',
                'Logger.ini': '[Options]\nVerbosity = 4\n'}
            for name in ('AnimalTown-Debug', 'AnimalTown-Video'):
                configurations[name] = 'controlled settings record'
            for name, value in configurations.items():
                path = role + '/' + name
                self.write(path, value.encode())
                self.inputs[role]['configurations'][name] = path

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def write_json(self, name, data):
        self.write(name, canonical(data))

    def read_json(self, name):
        return json.loads((self.root / name).read_bytes())

    def change_json(self, name, change):
        data = self.read_json(name)
        change(data)
        self.write_json(name, data)

    def nuget(self, name, package_id, version, commit):
        with zipfile.ZipFile(self.root / name, 'w') as archive:
            archive.writestr(package_id.lower() + '.nuspec', '<package><metadata><id>' + package_id +
                             '</id><version>' + version + '</version><repository type="git" commit="' + commit + '"/></metadata></package>')
        return base64.b64encode(hashlib.sha512((self.root / name).read_bytes()).digest()).decode()

    def write_iso(self):
        fst_at = 0x11000
        names = b''
        entries = []
        for name, data in self.payload.items():
            entries.append((len(names), name, data))
            names += name.encode() + b'\0'
        count = len(entries) + 1
        table_size = count * 12 + len(names)
        cursor = (fst_at + table_size + 3) & ~3
        offsets = []
        for _, name, data in entries:
            offsets.append(cursor)
            cursor = (cursor + len(data) + 3) & ~3
        image = bytearray(cursor)
        struct.pack_into('>I', image, 0x1c, 0xc2339f3d)
        image[0x200:0x208] = b'NKIT v01'
        for at, value in ((0x210, CAPACITY), (0x420, 0x10000), (0x424, fst_at), (0x428, table_size)):
            struct.pack_into('>I', image, at, value)
        image[0x10000:0x10120] = make_dol(1)
        struct.pack_into('>III', image, fst_at, 0x01000000, 0, count)
        for index, ((name_at, _, data), offset) in enumerate(zip(entries, offsets), 1):
            struct.pack_into('>III', image, fst_at + index * 12, name_at, offset, len(data))
            image[offset:offset + len(data)] = data
        image[fst_at + count * 12:fst_at + table_size] = names
        self.write('AnimalTown-test.nkit.iso', image)
        self.write_json('nkit-validation.json', {
            'schema': 1, 'format': 'nkit.iso', 'sourceBytes': CAPACITY, 'compactBytes': len(image),
            'compactFile': 'AnimalTown-test.nkit.iso', 'compactSha256': digest(image),
            'sourceSha256': '2' * 64, 'roundTripSha256': '2' * 64,
            'roundTripVerified': True, 'dolAndApploaderUnchanged': True,
            'files': [{'file': name, 'bytes': len(data), 'sha256': digest(data)} for name, data in self.payload.items()]})

    def write_depot(self):
        manifest = {'Schema': 1, 'Profile': 'sd-app', 'Commit': self.expected['source'],
                    'Version': self.version['version'], 'SourceDigest': 'f' * 64, 'RuntimeProfile': 4,
                    'Files': {name: digest(data) for name, data in self.app_payload.items()}}
        with zipfile.ZipFile(self.root / 'AnimalTown-test-depot.zip', 'w') as archive:
            for name, data in {**self.app_payload, 'depot-package.json': canonical(manifest)}.items():
                archive.writestr(PREFIX + name, data)

    def replace_depot_manifest(self, value):
        with zipfile.ZipFile(self.root / 'AnimalTown-test-depot.zip', 'w') as archive:
            for name, data in {**self.app_payload, 'depot-package.json': canonical(value)}.items():
                archive.writestr(PREFIX + name, data)

    def capture_records(self, role, bucket=133):
        records = QUAL.data(bucket)
        records[2][4] = records[2][10] = records[2][14] = records[2][28] = 100
        records[2][7] = 0 if role == 'baseline' else 23
        records[7] = [0xaaaaaaaa] * 5
        records[5][1:6] = [1, 24 * 1024 * 1024, 16 * 1024 * 1024, 0, 8 * 1024 * 1024]
        records[8][13] = 4208
        if role == 'baseline':
            records[8][3:12] = [0] * 9
        return records

    def write_capture(self, role, records=None):
        records = self.capture_records(role) if records is None else records
        values = QUAL.packets(records)
        if role == 'online':
            for packet in values:
                packet[2] += 1
                packet[15] = crc(packet[:15])
        text = '\n'.join('ANIMALTOWN QUALIFICATION PACKET ' + ' '.join(f'{word:04x}' for word in packet) for packet in values)
        self.write(role + '/emulator.log', text.encode())

    def protocol(self):
        key = base64.b64encode(bytes(range(16))).decode()
        accept = base64.b64encode(hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()
        self.write('online/request.txt', ('GET /v1/gameplay HTTP/1.1\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: animaltown.v1\r\nSec-WebSocket-Key: ' + key + '\r\n\r\n').encode())
        self.write('online/response.txt', ('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Protocol: animaltown.v1\r\nSec-WebSocket-Accept: ' + accept + '\r\n\r\n').encode())
        self.write('online/pong.bin', struct.pack('<BBHII', 1, 5, 0, 17, 1))
        self.inputs['online']['protocol'] = {'request': 'online/request.txt', 'response': 'online/response.txt', 'pong_header': 'online/pong.bin'}

    def verify(self):
        return verify_pair(self.inputs, self.root, self.expected)


class ProvenanceChecks(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.fixture = EvidenceFixture(Path(self.temporary.name))

    def rejected(self, reason):
        result = self.fixture.verify()
        self.assertFalse(result['artifact_provenance_verified'], result)
        self.assertEqual(result['comparison']['result'], 'inconclusive')
        self.assertIn(reason, result['comparison']['reason'])

    def run_cli(self, write_inputs=True):
        if write_inputs:
            self.fixture.write_json('inputs.json', self.fixture.inputs)
        return subprocess.run([sys.executable, '-B', str(TOOLS / 'verify-online-resources.py'),
                               str(self.fixture.root / 'inputs.json'), '--expected-source', self.fixture.expected['source'],
                               '--expected-main', self.fixture.expected['main'], '--expected-harness', self.fixture.expected['harness'],
                               '--expected-harness-manifest-sha256', self.fixture.expected['harness_manifest_sha256']],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)

    def test_matched_actual_artifact_receipts_remain_incomplete_without_driver_observations(self):
        self.fixture.protocol()
        result = self.fixture.verify()
        self.assertTrue(result['artifact_provenance_verified'], result)
        self.assertEqual(result['protocol_evidence'], {'wireVersion': 1, 'websocketSubprotocol': 'animaltown.v1'})
        self.assertEqual(result['build']['source'], self.fixture.expected['source'])
        self.assertEqual(result['build']['main'], self.fixture.expected['main'])
        self.assertEqual(result['build']['harness'], self.fixture.expected['harness'])
        self.assertTrue(result['zero_allocations_within_native_window_only'])
        self.assertEqual(result['numerical_p95_bounds_only']['result'], 'pass')
        self.assertEqual(result['comparison']['result'], 'inconclusive')
        self.assertTrue(result['required_producer_extensions'])
        self.assertNotIn(str(self.fixture.root), json.dumps(result))

    def test_missing_required_artifact(self):
        del self.fixture.inputs['build']['depot']
        self.rejected('depot')

    def test_source_main_snapshot(self):
        self.fixture.change_json('version.json', lambda value: value.update(mainCommit='3' * 40))
        self.rejected('source/main')

    def test_dirty_source(self):
        self.fixture.change_json('version.json', lambda value: value.update(dirty=True))
        self.rejected('source/main')

    def test_stale_embedded_source(self):
        values = self.fixture.capture_records('online')
        values[7] = [0x33333333] * 5
        self.fixture.write_capture('online', values)
        self.rejected('embedded source')

    def test_changed_iso(self):
        path = self.fixture.root / 'AnimalTown-test.nkit.iso'
        data = bytearray(path.read_bytes());data[-1] ^= 1;path.write_bytes(data)
        self.rejected('conversion receipt')

    def test_bad_dol_cannot_be_authorized_by_updating_hashes(self):
        path = self.fixture.root / 'AnimalTown-test.nkit.iso'
        data = bytearray(path.read_bytes());struct.pack_into('>I', data, 0x10048, 0x81200000);path.write_bytes(data)
        self.fixture.change_json('nkit-validation.json', lambda value: value.update(compactSha256=digest(data)))
        for role in ('baseline', 'online'):
            self.fixture.change_json(role + '/online-play-build.json', lambda value: value.update(isoSha256=digest(data)))
        self.rejected('DOL section')

    def test_bad_depot_dol_cannot_be_authorized_by_its_manifest(self):
        self.fixture.app_payload['default.dol'] = b'not a console executable';self.fixture.write_depot()
        self.fixture.change_json('depot-build.json', lambda value: value.update(DolSha256=digest(self.fixture.app_payload['default.dol'])))
        self.rejected('DOL header')

    def test_depot_manifest_must_be_an_object(self):
        for value in (None, [], ['not-an-object'], 'text', 1, True):
            with self.subTest(value=value):
                self.fixture.replace_depot_manifest(value)
                self.rejected('Depot manifest must contain an object')

    def test_nkit_file_records_must_be_objects_with_typed_fields(self):
        original = self.fixture.read_json('nkit-validation.json')
        for value in (None, [], ['not-an-object'], 'text', 1, True,
                      {'file': [], 'bytes': 1, 'sha256': '0' * 64},
                      {'file': 'runtime.cfg', 'bytes': True, 'sha256': '0' * 64}):
            with self.subTest(value=value):
                changed = copy.deepcopy(original);changed['files'][0] = value
                self.fixture.write_json('nkit-validation.json', changed)
                self.rejected('NKit files receipt must contain object records')

    def test_nkit_files_must_be_a_list(self):
        original = self.fixture.read_json('nkit-validation.json')
        for value in (None, {}, 'text', 1, True):
            with self.subTest(value=value):
                changed = copy.deepcopy(original);changed['files'] = value
                self.fixture.write_json('nkit-validation.json', changed)
                self.rejected('NKit files receipt must contain object records')

    def test_stale_run_artifact(self):
        self.fixture.change_json('online/online-play-build.json', lambda value: value.update(isoSha256='3' * 64))
        self.rejected('run/image')

    def test_depot_main_snapshot(self):
        changed = copy.deepcopy(self.fixture.version);changed['mainCommit'] = '3' * 40
        self.fixture.app_payload['version.json'] = canonical(changed);self.fixture.write_depot()
        self.rejected('Depot version/main')

    def test_depot_asset_mismatch(self):
        self.fixture.app_payload['floor-winter.bin'] = b'other cooked asset';self.fixture.write_depot()
        self.rejected('cooked payload')

    def test_artifact_must_retain_online_runtime_payload(self):
        del self.fixture.payload['online-roots.pem'];self.fixture.write_iso()
        self.rejected('online-capable runtime')

    def test_stale_sdk_archive(self):
        self.fixture.nuget('sdk.nupkg', 'DolphinDotNet.Sdk', '0.1.0-preview.392.1', '3' * 40)
        self.rejected('SDK archive/build')

    def test_wrong_runtime_version(self):
        self.fixture.change_json('global.json', lambda value: value['msbuild-sdks'].update({'DolphinDotNet.Sdk': '0.1.0-preview.1.1'}))
        self.rejected('SDK/compiler/runtime')

    def test_changed_engine_archive(self):
        self.fixture.nuget('engine.nupkg', 'Capz.Hypercube.GameCube', '0.1.0-preview.55.1', '3' * 40)
        self.rejected('Engine package-lock')

    def test_stale_harness_source(self):
        self.fixture.change_json('validation-harness.json', lambda value: value.update(sourceCommit='3' * 40))
        self.rejected('harness/source')

    def test_stale_harness_pin(self):
        self.fixture.change_json('validation.lock.json', lambda value: value.update(commit='3' * 40))
        self.rejected('Harness pin')

    def test_stale_harness_manifest_with_same_count(self):
        self.fixture.change_json('payload.json', lambda value: value['files'][0].update(sha256='3' * 64))
        self.rejected('harness manifest hash')

    def test_initial_fixture_mismatch(self):
        self.fixture.write('online/fixture.json', b'different scene')
        self.rejected('Initial fixture/canonical')

    def test_initial_canonical_mismatch(self):
        self.fixture.write('online/canonical.bin', b'different canonical input')
        self.rejected('Initial fixture/canonical')

    def test_missing_recording(self):
        self.fixture.inputs['online']['recordings'] = []
        self.rejected('recording is missing')

    def test_configuration_mismatch(self):
        self.fixture.write('online/GFX.ini', b'[Settings]\nInternalResolution = 2\n')
        self.rejected('configuration bytes')

    def test_private_configuration_input_is_not_read(self):
        self.fixture.inputs['online']['configurations']['credentials.json'] = 'unread-private-input'
        self.rejected('configuration files')

    def test_mixed_capture(self):
        path = self.fixture.root / 'online/emulator.log'
        path.write_bytes(path.read_bytes() + b'\n' + (self.fixture.root / 'baseline/emulator.log').read_bytes())
        self.rejected('Mixed capture')

    def test_reused_capture(self):
        # Preserve a valid baseline counter set while reusing its identity.
        source = (self.fixture.root / 'online/emulator.log').read_bytes()
        self.fixture.write_capture('baseline')
        path = self.fixture.root / 'online/emulator.log'
        lines = []
        for line in source.decode().splitlines():
            values = [int(value, 16) for value in line.split('PACKET ', 1)[1].split()]
            values[2] -= 1;values[15] = crc(values[:15])
            lines.append('ANIMALTOWN QUALIFICATION PACKET ' + ' '.join(f'{value:04x}' for value in values))
        path.write_text('\n'.join(lines))
        self.rejected('sessions were reused')

    def test_baseline_counters_cannot_be_relabelled_as_an_online_run(self):
        self.fixture.write_capture('online', self.fixture.capture_records('baseline'))
        self.rejected('lacks native TLS')

    def test_setup_capture(self):
        values = self.fixture.capture_records('online');values[2][0] = 255 | 0x20000
        self.fixture.write_capture('online', values)
        self.rejected('wrong phase')

    def test_incomplete_presentations(self):
        values = self.fixture.capture_records('online');values[2][0] &= ~128
        self.fixture.write_capture('online', values)
        self.rejected('incomplete')

    def test_counter_overflow(self):
        values = self.fixture.capture_records('online');values[2][1] = 1
        self.fixture.write_capture('online', values)
        self.rejected('invalid')

    def test_zero_counter_forgery(self):
        values = self.fixture.capture_records('online');values[2][3] = 0
        self.fixture.write_capture('online', values)
        self.rejected('all-zero')

    def test_inconsistent_exact_maximum(self):
        values = self.fixture.capture_records('online');values[2][3] = 1
        self.fixture.write_capture('online', values)
        self.rejected('impossible histogram')

    def test_fake_zero_physical_memory(self):
        values = self.fixture.capture_records('online')
        values[3][9:11] = [0, 0];values[5][2:6] = [0] * 4;values[2][20:22] = [0, 0]
        self.fixture.write_capture('online', values)
        self.rejected('physical MEM1')

    def test_fake_zero_managed_memory(self):
        values = self.fixture.capture_records('online')
        values[3][2] = values[3][15] = values[2][15] = 0
        self.fixture.write_capture('online', values)
        self.rejected('heap accounting')

    def test_unavailable_physical_memory_flag(self):
        values = self.fixture.capture_records('online');values[3][1] &= ~2
        self.fixture.write_capture('online', values)
        self.rejected('heap accounting')

    def test_mismatched_cadence(self):
        values = self.fixture.capture_records('online');values[2][23] = 2
        self.fixture.write_capture('online', values)
        self.rejected('presentation cadence')

    def test_inconsistent_zero_window(self):
        values = self.fixture.capture_records('online');values[2][8] = 1
        self.fixture.write_capture('online', values)
        self.rejected('allocation counters')

    def test_editable_zero_report_is_ignored(self):
        values = self.fixture.capture_records('online');values[2][31] = 4
        self.fixture.write_capture('online', values)
        self.fixture.write_json('online/fake-report.json', {'zero_steady_network_managed_allocations_established': True})
        self.fixture.inputs['online']['precomputed_report'] = 'online/fake-report.json'
        result = self.fixture.verify()
        self.assertTrue(result['artifact_provenance_verified'], result)
        self.assertIsNone(result['zero_allocations_within_native_window_only'])
        self.assertEqual(result['comparison']['result'], 'inconclusive')

    def test_native_accounting_invalid(self):
        values = self.fixture.capture_records('online');values[8][1] = 73
        self.fixture.write_capture('online', values)
        self.rejected('native TLS')

    def test_baseline_active_tls(self):
        self.fixture.write_capture('baseline', self.fixture.capture_records('online'))
        self.rejected('Baseline has native TLS')

    def test_overflow_quantile_cannot_pass(self):
        values = self.fixture.capture_records('online', 511)
        self.fixture.write_capture('online', values)
        result = self.fixture.verify()
        self.assertTrue(result['artifact_provenance_verified'], result)
        self.assertEqual(result['numerical_p95_bounds_only']['result'], 'inconclusive')
        self.assertEqual(result['comparison']['result'], 'inconclusive')

    def test_observed_protocol_version_mismatch(self):
        self.fixture.protocol();self.fixture.write('online/pong.bin', struct.pack('<BBHII', 2, 5, 0, 17, 1))
        self.rejected('wire protocol')

    def test_observed_subprotocol_mismatch(self):
        self.fixture.protocol()
        path = self.fixture.root / 'online/response.txt';path.write_bytes(path.read_bytes().replace(b'animaltown.v1', b'animaltown.v2'))
        self.rejected('WebSocket protocol')

    def test_stale_upgrade_response(self):
        self.fixture.protocol()
        path = self.fixture.root / 'online/request.txt'
        path.write_bytes(path.read_bytes().replace(base64.b64encode(bytes(range(16))), base64.b64encode(bytes(range(1, 17)))))
        self.rejected('another request')

    def test_private_headers_are_not_accepted(self):
        self.fixture.protocol()
        path = self.fixture.root / 'online/request.txt';path.write_bytes(path.read_bytes().replace(b'\r\n\r\n', b'\r\nAuthorization: private-value\r\n\r\n'))
        self.rejected('private WebSocket')

    def test_cli_never_exits_success_for_missing_observations(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 2, result.stderr.decode())
        self.assertTrue(json.loads(result.stdout)['artifact_provenance_verified'])

    def test_cli_returns_structured_inconclusive_for_malformed_depot_manifest(self):
        self.fixture.replace_depot_manifest([])
        result = self.run_cli()
        self.assertEqual(result.returncode, 2, result.stderr.decode())
        report = json.loads(result.stdout)
        self.assertFalse(report['artifact_provenance_verified'])
        self.assertEqual(report['comparison']['result'], 'inconclusive')
        self.assertIn('Depot manifest must contain an object', report['comparison']['reason'])

    def test_cli_returns_structured_inconclusive_for_malformed_nkit_rows(self):
        self.fixture.change_json('nkit-validation.json', lambda value: value['files'].__setitem__(0, []))
        result = self.run_cli()
        self.assertEqual(result.returncode, 2, result.stderr.decode())
        report = json.loads(result.stdout)
        self.assertFalse(report['artifact_provenance_verified'])
        self.assertEqual(report['comparison']['result'], 'inconclusive')
        self.assertIn('NKit files receipt must contain object records', report['comparison']['reason'])

    def test_cli_returns_structured_inconclusive_for_missing_input_specification(self):
        result = self.run_cli(write_inputs=False)
        self.assertEqual(result.returncode, 2, result.stderr.decode())
        self.assertEqual(json.loads(result.stdout)['comparison']['result'], 'inconclusive')

    def test_cli_returns_structured_inconclusive_for_malformed_input_specification(self):
        self.fixture.write('inputs.json', b'not-json')
        result = self.run_cli(write_inputs=False)
        self.assertEqual(result.returncode, 2, result.stderr.decode())
        self.assertIn('Invalid JSON evidence', json.loads(result.stdout)['comparison']['reason'])

    def test_cli_returns_structured_inconclusive_for_duplicate_input_fields(self):
        self.fixture.write('inputs.json', b'{"schema":1,"schema":1}')
        result = self.run_cli(write_inputs=False)
        self.assertEqual(result.returncode, 2, result.stderr.decode())
        self.assertIn('Duplicate JSON field', json.loads(result.stdout)['comparison']['reason'])


if __name__ == '__main__':
    unittest.main()
