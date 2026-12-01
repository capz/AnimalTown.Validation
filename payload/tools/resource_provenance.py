"""Join frozen resource counters to actual AnimalTown build artifacts.

This verifies file/receipt consistency. It cannot manufacture the missing
session-bound route/roster observations that the resource driver must produce.
Consequently artifact verification alone never passes target qualification.
"""
import base64
import configparser
import hashlib
import json
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET
import zipfile

from profile_wire import (QualificationAssembler, QualificationError,
                          qualification_log_packet, qualification_report,
                          qualification_p95_comparison)

CAPACITY = 1459978240
PREFIX = 'apps/animaltown/'
HEX40 = re.compile(r'[0-9a-f]{40}\Z')
HEX64 = re.compile(r'[0-9a-f]{64}\Z')
CONFIG_NAMES = {'Dolphin.ini', 'GFX.ini', 'GCPadNew.ini', 'Logger.ini',
                'AnimalTown-Debug', 'AnimalTown-Video'}


class EvidenceError(ValueError):
    pass


def require(value, message):
    if not value:
        raise EvidenceError(message)


def schema(data, version):
    return type(data) is dict and type(data.get('schema')) is int and data['schema'] == version


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'Duplicate JSON field: ' + key)
        result[key] = value
    return result


def json_bytes(data):
    try:
        return json.loads(data.decode('utf-8-sig'), object_pairs_hook=unique_object)
    except (UnicodeError, json.JSONDecodeError) as error:
        raise EvidenceError('Invalid JSON evidence') from error


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def identity(data):
    try:
        lines = data.decode('ascii').split('\n')
        require(len(lines) == 6 and lines[0] == 'ANIMALTOWN-CONTENT-1' and lines[5] == '',
                'Malformed content identity')
        require(HEX40.fullmatch(lines[1]) and HEX64.fullmatch(lines[3].lower()),
                'Malformed content source/digest')
        require(lines[2] and lines[4] in tuple(str(value) for value in range(8)),
                'Malformed content version/runtime')
        return {'commit': lines[1], 'version': lines[2], 'sourceDigest': lines[3].lower(),
                'runtimeProfile': int(lines[4])}
    except UnicodeError as error:
        raise EvidenceError('Non-ASCII content identity') from error


def validate_dol(data):
    """Use Program.ValidateDol's MEM1/apploader and executable-entry limits."""
    require(len(data) >= 256, 'DOL header missing')
    number = lambda at: struct.unpack_from('>I', data, at)[0]
    entry, ranges, executable = number(0xe0), [], False
    for index in range(18):
        length = number(0x90 + index * 4)
        if not length:
            continue
        offset, address = number(index * 4), number(0x48 + index * 4)
        require(offset >= 256 and offset + length <= len(data) and
                0x80003100 <= address and address + length <= 0x81200000,
                'Invalid or apploader-overlapping DOL section')
        require(not any(address < end and address + length > begin for begin, end in ranges),
                'Overlapping DOL load sections')
        ranges.append((address, address + length))
        executable |= index < 7 and address <= entry < address + length
    require(executable, 'DOL entry is not executable')
    bss, length = number(0xd8), number(0xdc)
    require(length == 0 or 0x80003100 <= bss and bss + length <= 0x81200000, 'Invalid DOL BSS')


class Inputs:
    """Only explicitly supplied files are read; directories are never scanned."""
    def __init__(self, base):
        self.base = Path(base)
        self.files = {}
        self.snapshots = {}

    def remember(self, path):
        info = path.stat()
        current = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
        require(path not in self.snapshots or self.snapshots[path] == current,
                'Evidence changed during verification: ' + path.name)
        self.snapshots[path] = current
        return info

    def unchanged(self):
        for path in self.snapshots:
            self.remember(path)

    def path(self, value):
        require(type(value) is str and bool(value), 'Missing evidence file path')
        path = (self.base / value).resolve()
        require(path.is_file(), 'Missing evidence file: ' + path.name)
        return path

    def hash(self, value, algorithm='sha256'):
        path = self.path(value)
        before = self.remember(path)
        require(0 < before.st_size <= 2 * 1024**3, 'Empty or oversized evidence file: ' + path.name)
        digest = hashlib.new(algorithm)
        with path.open('rb') as stream:
            while block := stream.read(1024 * 1024):
                digest.update(block)
        after = self.remember(path)
        require((before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns),
                'Evidence changed while hashing: ' + path.name)
        if algorithm == 'sha256':
            self.files[str(path)] = {'bytes': before.st_size, 'sha256': digest.hexdigest()}
        return digest.digest()

    def read(self, value, limit=1024 * 1024):
        path = self.path(value)
        require(self.remember(path).st_size <= limit, 'Oversized evidence record: ' + path.name)
        data = path.read_bytes()
        self.remember(path)
        require(data, 'Empty evidence record: ' + path.name)
        self.files[str(path)] = {'bytes': len(data), 'sha256': sha256(data)}
        return data

    def json(self, value, limit=1024 * 1024):
        result = json_bytes(self.read(value, limit))
        require(type(result) is dict, 'Evidence JSON must contain an object')
        return result

    def receipts(self):
        return [{'file': Path(path).name, **record} for path, record in self.files.items()]


def nkit(inputs, path, receipt):
    """Read the flat compact FST using the owning NKitImages.cs contract."""
    actual_hash = inputs.hash(path).hex()
    image = inputs.path(path)
    proof = inputs.json(receipt)
    size = image.stat().st_size
    require(schema(proof, 1) and proof.get('format') == 'nkit.iso' and
            proof.get('sourceBytes') == CAPACITY and proof.get('compactBytes') == size and
            proof.get('compactFile') == image.name and proof.get('compactSha256') == actual_hash and
            proof.get('roundTripVerified') is True and proof.get('dolAndApploaderUnchanged') is True and
            HEX64.fullmatch(proof.get('sourceSha256', '')) and
            proof.get('roundTripSha256') == proof['sourceSha256'],
            'NKit conversion receipt does not match the actual image')
    require(0x2460 <= size < CAPACITY, 'Invalid compact image length')
    with image.open('rb') as stream:
        def read(at, count):
            require(0 <= at <= size - count, 'NKit range outside image')
            stream.seek(at)
            data = stream.read(count)
            require(len(data) == count, 'Truncated NKit range')
            return data
        def number(data, at):
            return struct.unpack_from('>I', data, at)[0]
        header = read(0, 0x2460)
        require(number(header, 0x1c) == 0xc2339f3d and header[0x200:0x208] == b'NKIT v01' and
                number(header, 0x210) == CAPACITY and number(header, 0x420) == 0x10000,
                'Invalid NKit boot identity')
        fst_at, fst_size = number(header, 0x424), number(header, 0x428)
        require(0x10000 <= fst_at and 12 <= fst_size <= 1024 * 1024, 'Invalid NKit FST range')
        table = read(fst_at, fst_size)
        count = number(table, 8)
        require(number(table, 0) == 0x01000000 and 2 <= count <= 1024 and count * 12 <= fst_size,
                'Invalid flat NKit FST root')
        records, ranges, small = {}, [], {}
        for index in range(1, count):
            name, offset, length = struct.unpack_from('>III', table, index * 12)
            require(name >> 24 == 0 and name < fst_size - count * 12 and offset % 4 == 0 and
                    offset >= fst_at + fst_size and offset <= size - length, 'Invalid compact FST entry')
            end = table.find(b'\0', count * 12 + name)
            require(end >= 0, 'Unterminated compact filename')
            try:
                label = table[count * 12 + name:end].decode('ascii')
            except UnicodeError as error:
                raise EvidenceError('Non-ASCII compact filename') from error
            require(label and not any(char in label for char in '/\\:') and label not in records,
                    'Duplicate or invalid compact filename')
            digest = hashlib.sha256()
            stream.seek(offset)
            remaining = length
            while remaining:
                block = stream.read(min(remaining, 65536))
                require(block, 'Truncated NKit payload')
                digest.update(block)
                remaining -= len(block)
            records[label] = {'file': label, 'bytes': length, 'sha256': digest.hexdigest()}
            ranges.append((offset, offset + length))
            if label in {'content.id', 'runtime.cfg', 'BUILD.txt'}:
                require(length <= 65536, 'Oversized compact identity payload')
                small[label] = read(offset, length)
        previous = fst_at + fst_size
        for begin, end in sorted(ranges):
            require(begin >= previous, 'Overlapping compact files')
            previous = end
        listed = proof.get('files')
        require(type(listed) is list and all(type(row) is dict and
                set(row) == {'file', 'bytes', 'sha256'} and type(row['file']) is str and
                type(row['bytes']) is int and row['bytes'] >= 0 and
                type(row['sha256']) is str and HEX64.fullmatch(row['sha256']) for row in listed),
                'NKit files receipt must contain object records with file/bytes/sha256')
        require(len(listed) == len(records) and len({row['file'] for row in listed}) == len(records) and
                all(records.get(row['file']) == row for row in listed),
                'NKit payload receipt differs from actual bytes')
        require(set(small) == {'content.id', 'runtime.cfg', 'BUILD.txt'}, 'Missing NKit build identity payload')
        dol = read(0x10000, 256)
        dol_size = 256
        for index in range(18):
            offset, length = number(dol, index * 4), number(dol, 0x90 + index * 4)
            if length:
                require(offset >= 256 and offset % 32 == length % 32 == 0, 'Invalid boot DOL alignment')
                dol_size = max(dol_size, offset + length)
        require(dol_size <= 32 * 1024 * 1024 and 0x10000 + dol_size <= fst_at,
                'Oversized boot DOL or overlapping compact FST')
        dol = read(0x10000, dol_size)
        validate_dol(dol)
        dol_hash = sha256(dol)
    return {'sha256': actual_hash, 'files': records, 'small': small, 'dolSha256': dol_hash}


def depot(inputs, path):
    digest = inputs.hash(path).hex()
    records, payload = {}, {}
    with zipfile.ZipFile(inputs.path(path)) as archive:
        entries = archive.infolist()
        require(2 <= len(entries) <= 4096, 'Invalid Depot archive entry count')
        seen, total = set(), 0
        for entry in entries:
            name = entry.filename
            require(name.isascii() and all(ord(char) >= 32 for char in name) and
                    '\\' not in name and ':' not in name and
                    all(part not in {'', '.', '..'} for part in name.split('/')) and
                    name.casefold() not in seen and (entry.external_attr >> 16) & 0xf000 != 0xa000,
                    'Invalid or duplicate Depot archive name')
            seen.add(name.casefold())
            total += entry.file_size
            require(total <= 2 * 1024**3 and not entry.flag_bits & 1, 'Invalid Depot payload size/encryption')
            require(name.startswith(PREFIX) or name.startswith('release/'), 'Unexpected Depot archive root')
            if not name.startswith(PREFIX):
                continue
            leaf = name[len(PREFIX):]
            require(leaf and '/' not in leaf, 'Nested Depot runtime payload')
            require(entry.file_size <= 64 * 1024 * 1024, 'Oversized Depot runtime payload')
            hasher = hashlib.sha256()
            with archive.open(entry) as stream:
                while block := stream.read(65536):
                    hasher.update(block)
            records[leaf] = hasher.hexdigest()
            if leaf == 'default.dol':
                require(entry.file_size <= 32 * 1024 * 1024, 'Oversized Depot DOL')
                validate_dol(archive.read(entry))
            if leaf in {'content.id', 'runtime.cfg', 'BUILD.txt', 'version.json', 'depot-package.json'}:
                require(entry.file_size <= 1024 * 1024, 'Oversized Depot metadata')
                payload[leaf] = archive.read(entry)
    require(set(payload) == {'content.id', 'runtime.cfg', 'BUILD.txt', 'version.json', 'depot-package.json'} and
            'default.dol' in records, 'Missing Depot identity/DOL payload')
    manifest = json_bytes(payload['depot-package.json'])
    require(type(manifest) is dict, 'Depot manifest must contain an object')
    require(type(manifest.get('Schema')) is int and manifest.get('Schema') == 1 and manifest.get('Profile') == 'sd-app' and
            manifest.get('Files') == {name: value for name, value in records.items() if name != 'depot-package.json'},
            'Depot per-file manifest differs from actual archive bytes')
    return {'sha256': digest, 'files': records, 'small': payload, 'manifest': manifest}


def package(inputs, path, expected_id):
    checksum = base64.b64encode(inputs.hash(path, 'sha512')).decode('ascii')
    inputs.hash(path)
    with zipfile.ZipFile(inputs.path(path)) as archive:
        metadata = [entry for entry in archive.infolist() if '/' not in entry.filename and entry.filename.lower().endswith('.nuspec')]
        require(len(metadata) == 1 and metadata[0].file_size <= 65536, 'Missing or ambiguous NuGet metadata')
        try:
            root = ET.fromstring(archive.read(metadata[0]))
        except ET.ParseError as error:
            raise EvidenceError('Invalid NuGet metadata') from error
    metadata = root.find('{*}metadata')
    require(metadata is not None, 'Missing NuGet metadata root')
    name = metadata.findtext('{*}id')
    version = metadata.findtext('{*}version')
    repository = metadata.find('{*}repository')
    commit = None if repository is None else repository.get('commit')
    require(name and name.casefold() == expected_id.casefold() and version and HEX40.fullmatch(commit or ''),
            'NuGet identity/repository mismatch: ' + expected_id)
    return {'id': name, 'version': version, 'commit': commit, 'sha512': checksum}


def revisions(data):
    try:
        text = data.decode('utf-8-sig')
    except UnicodeError as error:
        raise EvidenceError('Invalid build revisions encoding') from error
    result = {}
    for line in text.splitlines():
        if ': ' not in line:
            continue
        key, value = line.split(': ', 1)
        require(key not in result, 'Duplicate build revision field: ' + key)
        result[key] = value
    return result


def verify_build(inputs, build, expected):
    source, main, harness = (expected[name] for name in ('source', 'main', 'harness'))
    require(all(HEX40.fullmatch(value) for value in (source, main, harness)), 'Invalid expected source/main/harness identity')
    version = inputs.json(build['version'])
    require(schema(version, 2) and version.get('commit') == source and version.get('mainCommit') == main and
            version.get('dirty') is False and version.get('tag') == 'v' + version.get('version', ''),
            'Build source/main/version snapshot mismatch')
    iso = nkit(inputs, build['iso'], build['nkit_receipt'])
    app = depot(inputs, build['depot'])
    networking = {'online-roots.pem', 'online-roots.txt', 'mbedTLS-LICENSE.txt', 'Jitterentropy-LICENSE.txt'}
    require(networking <= set(iso['files']) and networking <= set(app['files']),
            'The matched artifact lacks its online-capable runtime payload')
    content = identity(iso['small']['content.id'])
    require(content['commit'] == source and content['version'] == version['version'] and
            app['small']['content.id'] == iso['small']['content.id'] and
            iso['small']['runtime.cfg'] == app['small']['runtime.cfg'] == bytes([content['runtimeProfile']]),
            'ISO/Depot source, content or runtime identity mismatch')
    require(json_bytes(app['small']['version.json']) == version, 'Depot version/main snapshot mismatch')
    manifest = app['manifest']
    require((manifest.get('Commit'), manifest.get('Version'), str(manifest.get('SourceDigest')).lower(), manifest.get('RuntimeProfile')) ==
            (source, content['version'], content['sourceDigest'], content['runtimeProfile']), 'Depot content manifest identity mismatch')
    for name in set(iso['files']) & set(app['files']):
        require(iso['files'][name]['sha256'] == app['files'][name], 'ISO/Depot cooked payload mismatch: ' + name)
    rev = revisions(inputs.read(build['revisions'], 65536))
    for data in (iso['small']['BUILD.txt'], app['small']['BUILD.txt']):
        packaged = revisions(data)
        require(packaged.pop('Build version', None) == content['version'] and packaged == rev,
                'Packaged build revisions differ from build receipt')
    for key, value in {'Game source': source, 'Version': content['version'], 'Dirty': 'False',
                       'Runtime profile': str(content['runtimeProfile'])}.items():
        require(rev.get(key) == value, 'Build revisions mismatch: ' + key)
    require(rev.get('Source digest', '').lower() == content['sourceDigest'], 'Build source digest mismatch')
    receipt = inputs.json(build['depot_build_receipt'])
    require(receipt.get('Profile') == 'sd-app' and receipt.get('ContentIdentity') == app['small']['content.id'].decode('ascii') and
            receipt.get('DolSha256') == app['files']['default.dol'], 'Depot DOL build receipt mismatch')
    lock_bytes = inputs.read(build['package_lock'])
    require(rev.get('Package lock SHA256', '').lower() == sha256(lock_bytes), 'Package-lock build hash mismatch')
    lock = json_bytes(lock_bytes)['dependencies']['net8.0']
    sdk = package(inputs, build['sdk_package'], 'DolphinDotNet.Sdk')
    engine = package(inputs, build['engine_package'], 'Capz.Hypercube.GameCube')
    require(inputs.json(build['sdk_config'])['msbuild-sdks']['DolphinDotNet.Sdk'] == sdk['version'] and
            lock['DolphinDotNet.GameCube']['resolved'] == sdk['version'], 'SDK/compiler/runtime version mismatch')
    require(lock['Capz.Hypercube.GameCube']['resolved'] == engine['version'] and
            lock['Capz.Hypercube.GameCube']['contentHash'] == engine['sha512'], 'Engine package-lock mismatch')
    for label, pkg in (('SDK', sdk), ('Engine', engine)):
        require(rev.get(label) == f"{pkg['id']} {pkg['version']} ({pkg['commit']})" and
                rev.get(label + ' NuGet SHA512') == pkg['sha512'], label + ' archive/build identity mismatch')
    pin = inputs.json(build['validation_lock'])
    restored = inputs.json(build['validation_receipt'])
    payload_bytes = inputs.read(build['validation_manifest'])
    require(HEX64.fullmatch(expected['harness_manifest_sha256']) and
            sha256(payload_bytes) == expected['harness_manifest_sha256'], 'Pinned harness manifest hash mismatch')
    payload = json_bytes(payload_bytes)
    require(schema(pin, 1) and pin == {'schema': 1, 'repository': 'capz/AnimalTown.Validation', 'commit': harness}, 'Harness pin mismatch')
    require(schema(restored, 1) and restored.get('sourceCommit') == source and
            restored.get('validationRepository') == pin['repository'] and restored.get('validationCommit') == harness and
            schema(payload, 1) and payload.get('sourceRepository') == 'capz/AnimalTown' and type(payload.get('files')) is list and
            type(restored.get('files')) is int and restored.get('files') == len(payload['files']) > 0,
            'Restored harness/source receipt mismatch')
    require(all(type(row) is dict and type(row.get('path')) is str and row['path'] and
                not row['path'].startswith(('/', '\\')) and '\\' not in row['path'] and ':' not in row['path'] and
                all(part not in {'', '.', '..'} for part in row['path'].split('/')) and HEX64.fullmatch(row.get('sha256', ''))
                for row in payload['files']) and len({row['path'] for row in payload['files']}) == len(payload['files']),
            'Invalid restored harness manifest')
    return {'source': source, 'main': main, 'harness': harness, 'version': version['version'], 'tag': version['tag'],
            'harnessManifestSha256': expected['harness_manifest_sha256'],
            'isoSha256': iso['sha256'], 'isoName': inputs.path(build['iso']).name,
            'isoDolSha256': iso['dolSha256'], 'depotSha256': app['sha256'], 'depotDolSha256': app['files']['default.dol'],
            'content': content, 'sdk': sdk, 'engine': engine}


def capture(inputs, path):
    # Read the original packet log, not a precomputed report with editable
    # all-zero statistics. Every malformed/conflicting packet remains fatal.
    data = inputs.read(path, 64 * 1024 * 1024)
    assembler = QualificationAssembler()
    try:
        for line in data.decode('utf-8', errors='strict').splitlines():
            packet = qualification_log_packet(line)
            if packet is not None:
                assembler.add(packet)
        return qualification_report(assembler), assembler.records()
    except (QualificationError, UnicodeError) as error:
        raise EvidenceError('Invalid frozen capture: ' + str(error)) from error


def config_identity(inputs, files):
    require(type(files) is dict and CONFIG_NAMES == set(files),
            'Missing or unrecognized matched configuration files')
    result = {}
    for name, path in files.items():
        data = inputs.read(path, 65536)
        if name.endswith('.ini'):
            parser = configparser.ConfigParser(interpolation=None, strict=True)
            parser.optionxform = str
            try:
                parser.read_string(data.decode('utf-8-sig'))
            except (UnicodeError, configparser.Error) as error:
                raise EvidenceError('Invalid configuration: ' + name) from error
            normalized = {section: dict(parser[section]) for section in parser.sections()}
            if name == 'Dolphin.ini':
                # Runs have distinct output directories. Only card pathname
                # prefixes are irrelevant; all device/timing/video flags stay.
                for slot in ('A', 'B'):
                    key = 'Memcard' + slot + 'Path'
                    value = normalized.get('Core', {}).get(key)
                    require(value and Path(value.replace('\\', '/')).name == f'MemoryCard{slot}.USA.raw',
                            'Unexpected emulated storage path')
                    normalized['Core'][key] = f'MemoryCard{slot}.USA.raw'
            data = json.dumps(normalized, sort_keys=True, separators=(',', ':')).encode()
        result[name] = sha256(data)
    return result


def verify_run(inputs, run, build, role):
    receipt = inputs.json(run['build_receipt'])
    require(schema(receipt, 1) and all(receipt.get(key) == build[key] for key in
            ('version', 'tag', 'isoName', 'isoSha256')) and receipt.get('commit') == build['source'],
            role + ' run/image receipt mismatch')
    qualified, records = capture(inputs, run['qualification_log'])
    require(qualified['source_commit'] == build['source'], role + ' embedded source mismatch')
    summary = qualified['summary']
    require(qualified['valid'] and qualified['presentation_phase'] == 'gameplay' and
            qualified['complete_presentation_coverage'] and summary['availability'] & 255 == 255 and
            summary['availability'] & ~(255 | 0x10000) == 0 and
            summary['valid_intervals'] > 0 and summary['heap_samples'] > 0 and summary['valid_retrace_intervals'] > 0 and
            summary['online_scopes'] > 0 and summary['all_service_scopes'] > 0 and
            summary['managed_capacity_bytes'] == 6291456 and summary['managed_save_reserve_bytes'] == 1703936,
            role + ' capture is invalid, incomplete or in the wrong phase')
    require(summary['maximum_interval_us'] > 0 and qualified['frame_interval']['p95'] is not None,
            role + ' impossible all-zero frame capture')
    heap, histogram, network = records[3], records[4], records[8]
    maximum_bin = min(511, summary['maximum_interval_us'] // 250)
    require(histogram[maximum_bin] > 0 and not any(histogram[maximum_bin + 1:]) and
            summary['valid_intervals'] <= qualified['last_sequence'] and
            summary['continuous_window_managed_allocations'] >= max(summary['online_managed_allocations'],
                                                                    summary['all_service_managed_allocations']),
            role + ' impossible histogram/maximum/allocation counters')
    require(heap[1] & 3 == 3 and 0 < heap[2] <= heap[3] <= heap[4] and heap[2] + heap[5] <= heap[4] and
            heap[2] <= heap[15] <= heap[4] and heap[6] <= heap[5] and heap[7] <= min(heap[5], heap[8]) and
            summary['managed_minimum_largest_ordinary_bytes'] <= summary['managed_minimum_free_payload_bytes'] and
            summary['managed_minimum_largest_save_bytes'] <= min(summary['managed_minimum_free_payload_bytes'], heap[8]) and
            (heap[1] & 0x700) == 0, role + ' impossible or invalid heap accounting')
    memory = records[5]
    require(memory[0] == 1 and memory[1] & 1 and memory[2] == 24 * 1024 * 1024 and
            heap[9] + heap[10] == memory[2] and summary['minimum_mem1_free_bytes'] <= heap[9] and
            summary['mem1_sampled_used_peak_bytes'] >= heap[10] and
            summary['minimum_mem1_free_bytes'] + summary['mem1_sampled_used_peak_bytes'] == memory[2],
            role + ' impossible or unavailable physical MEM1 accounting')
    require(network[3] <= network[4] <= network[5] and network[6] <= network[7] <= network[8] <= network[12] == 512 and
            (network[3] == 0 or network[6] > 0) and network[9:12] == [0, 0, 0],
            role + ' impossible or invalid native allocation accounting')
    require(qualified['tls_requested_lifetime_peak_bytes'] is not None,
            role + ' native TLS accounting is unavailable')
    recordings = run['recordings']
    require(type(recordings) is list and recordings, role + ' capture recording is missing')
    recording_hashes = [inputs.hash(path).hex() for path in recordings]
    fixture_hash = inputs.hash(run['fixture']).hex()
    canonical_hash = inputs.hash(run['canonical']).hex()
    configs = config_identity(inputs, run['configurations'])
    if role == 'baseline':
        require(qualified['tls_requested_live_bytes'] == qualified['tls_requested_window_peak_bytes'] ==
                qualified['tls_requested_lifetime_peak_bytes'] == summary['sdk_operation_maximum_us'] == 0,
                'Baseline has native TLS/network activity; it is not the no-session baseline')
    else:
        require(qualified['tls_requested_live_bytes'] > 0 and qualified['tls_requested_window_peak_bytes'] > 0,
                'Online capture lacks native TLS session evidence')
    return {'qualification': qualified, 'recordings': recording_hashes, 'fixtureSha256': fixture_hash,
            'canonicalSha256': canonical_hash, 'configurations': configs}


def verify_protocol(inputs, records):
    """Consume public, sanitized HTTP upgrade and twelve-byte Pong artifacts.

    The existing fixture must be extended to save these actual bytes; declaring
    protocol names in a metadata JSON object is intentionally insufficient.
    """
    def http(path):
        try:
            lines = inputs.read(path, 16384).decode('ascii').split('\r\n')
        except UnicodeError as error:
            raise EvidenceError('Non-ASCII WebSocket upgrade evidence') from error
        require(len(lines) >= 3 and lines[-2:] == ['', ''], 'Incomplete WebSocket upgrade evidence')
        headers = {}
        for line in lines[1:-2]:
            require(': ' in line, 'Malformed WebSocket upgrade header')
            name, value = line.split(': ', 1)
            name = name.lower()
            require(name not in headers and name not in {'authorization', 'cookie', 'set-cookie'},
                    'Duplicate or private WebSocket upgrade header')
            headers[name] = value
        return lines[0], headers
    request, sent = http(records['request'])
    response, received = http(records['response'])
    require(request == 'GET /v1/gameplay HTTP/1.1' and response.startswith('HTTP/1.1 101 ') and
            sent.get('upgrade', '').lower() == received.get('upgrade', '').lower() == 'websocket' and
            'upgrade' in [item.strip().lower() for item in sent.get('connection', '').split(',')] and
            'upgrade' in [item.strip().lower() for item in received.get('connection', '').split(',')] and
            sent.get('sec-websocket-version') == '13' and
            'animaltown.v1' in [item.strip() for item in sent.get('sec-websocket-protocol', '').split(',')] and
            received.get('sec-websocket-protocol') == 'animaltown.v1', 'Observed WebSocket protocol mismatch')
    try:
        key = sent['sec-websocket-key']
        require(len(base64.b64decode(key, validate=True)) == 16, 'Invalid public WebSocket nonce')
    except (KeyError, ValueError) as error:
        raise EvidenceError('Invalid public WebSocket nonce') from error
    accept = base64.b64encode(hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode('ascii')).digest()).decode('ascii')
    require(received.get('sec-websocket-accept') == accept, 'WebSocket upgrade response belongs to another request')
    data = inputs.read(records['pong_header'], 12)
    require(len(data) == 12, 'Invalid public Pong header size')
    version, kind, length, epoch, slot = struct.unpack('<BBHII', data)
    require(version == 1 and kind == 5 and length == 0 and epoch > 0 and slot in (0, 1, 2),
            'Observed AnimalTown wire protocol mismatch')
    return {'wireVersion': version, 'websocketSubprotocol': received['sec-websocket-protocol']}


def verify_pair(specification, base, expected):
    """Return verified joins and an explicitly incomplete target decision.

    Current owning receipts bind an ISO to source/main/version, but do not bind
    a capture session to observed protocol, continuous roster, camera or route.
    Those producer extensions are required before this function may pass the
    performance gate. There is deliberately no command-line bypass for them.
    """
    inputs = Inputs(base)
    try:
        require(schema(specification, 1), 'Unknown resource evidence input schema')
        build = verify_build(inputs, specification['build'], expected)
        baseline = verify_run(inputs, specification['baseline'], build, 'baseline')
        online = verify_run(inputs, specification['online'], build, 'online')
        require(baseline['fixtureSha256'] == online['fixtureSha256'] and
                baseline['canonicalSha256'] == online['canonicalSha256'], 'Initial fixture/canonical digests differ')
        require(baseline['configurations'] == online['configurations'], 'Matched configuration bytes differ')
        require(baseline['qualification']['summary']['declared_retraces_per_presentation'] ==
                online['qualification']['summary']['declared_retraces_per_presentation'],
                'Matched presentation cadence differs')
        require((baseline['qualification']['session'], baseline['qualification']['last_sequence']) !=
                (online['qualification']['session'], online['qualification']['last_sequence']), 'Capture sessions were reused')
        numerical = qualification_p95_comparison(baseline['qualification'], online['qualification'])
        zero = online['qualification']['zero_steady_network_managed_allocations_established']
        protocol = verify_protocol(inputs, specification['online']['protocol']) if 'protocol' in specification['online'] else None
        inputs.unchanged()
        return {'schema': 1, 'artifact_provenance_verified': True, 'qualification_provenance_verified': False, 'build': build,
                'baseline': baseline, 'online': online, 'files': inputs.receipts(),
                'protocol_evidence': protocol,
                'comparison': {'result': 'inconclusive',
                               'reason': 'Session-bound protocol, continuous roster, camera and route receipts are not produced by the current driver'},
                'numerical_p95_bounds_only': numerical,
                'zero_allocations_within_native_window_only': zero,
                'required_producer_extensions': ['capture recording and original packet-log session binding',
                                                 'observed protocol/subprotocol bound to capture session',
                                                 'fixed route/camera and initial scene observations bound to capture session',
                                                 'continuous owner plus two companion coverage during the complete window'],
                'baseline_scope': 'Same online-capable artifact without an active game session; compiled networking and BBA costs remain included',
                'physical_hardware': False}
    except (EvidenceError, KeyError, TypeError, ValueError, OSError, zipfile.BadZipFile, struct.error) as error:
        return {'schema': 1, 'artifact_provenance_verified': False, 'qualification_provenance_verified': False, 'files': inputs.receipts(),
                'comparison': {'result': 'inconclusive', 'reason': str(error)}, 'physical_hardware': False}
