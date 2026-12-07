"""Bounded DEV People originals. This never authorizes publication or qualifies play.

Only the named controller-produced JSON and eight PNGs cross the public boundary.
The private context/ISO/fixture/card/log trees are deliberately not copied.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import types
import uuid
import zlib

KIND = 'animaltown-development-people-capture'
BUILDER = re.compile(r'ghcr\.io/capz/animaltown-build@sha256:[a-f0-9]{64}\Z')
HEX40 = re.compile(r'[a-f0-9]{40}\Z')
HEX64 = re.compile(r'[a-f0-9]{64}\Z')
SCREENS = tuple('online-play-people-' + name + '.png' for name in (
    'people', 'self-view-only', 'person', 'muted', 'messages',
    'confirm-cancel-default', 'reported', 'unmuted'))
CAPTURE = 'online-people-capture.json'
MAX_PNG = 8 * 1024 * 1024
BUILD_FILES = {'version', 'revisions', 'nkit_receipt', 'iso', 'package_lock', 'sdk_config',
               'validation_lock', 'validation_receipt', 'validation_manifest'}

# Only fixed internal guards can select a public code. Exception contents and
# artifact values never become diagnostics; unrecognized errors stay generic.
PREPARE_FAILURE_CODES = {
    'Malformed People owning identity': ('prepare-owning', 'identity-format'),
    'People requires full Git identities': ('prepare-owning', 'expected-identities'),
    'People owning Git identity is unavailable': ('prepare-owning', 'git-identity'),
    'People source/main checkout changed or is dirty': ('prepare-owning', 'source-checkout'),
    'People source pin differs from its committed bytes': ('prepare-owning', 'committed-pin'),
    'People requires its source-committed harness': ('prepare-owning', 'harness-pin'),
    'People harness checkout changed or is dirty': ('prepare-owning', 'harness-checkout'),
    'People manifest differs from its immutable Git blob': ('prepare-owning', 'manifest'),
    'People manifest hash changed': ('prepare-owning', 'manifest-hash'),
    'Malformed People payload manifest': ('prepare-owning', 'manifest-format'),
    'Malformed People payload record': ('prepare-owning', 'payload-record'),
    'Malformed or duplicate People payload record': ('prepare-owning', 'payload-record-identity'),
    'Pinned or installed People validation bytes changed': ('prepare-owning', 'installed-payload'),
    'People verifier dependencies are missing from the pin': ('prepare-owning', 'verifier-dependencies'),
    'People installed source/harness receipt differs': ('prepare-owning', 'installed-receipt'),
    'People executed helper manifest differs from the frozen Git identity': ('prepare-owning', 'helper-manifest'),
    'People executed helper bytes differ from the pin': ('prepare-owning', 'helper-source'),
    'People requires an immutable owning builder image': ('prepare-build', 'builder-identity'),
    'People build version differs from owning source/main': ('prepare-build', 'version-identity'),
    'People packaged build revisions differ from owning build': ('prepare-build', 'packaged-revisions'),
    'People actual ISO content identity or networking payload differs': ('prepare-build', 'iso-content'),
    'People actual build revisions or builder identity differs': ('prepare-build', 'revision-identity'),
    'People SDK/engine package identities differ from owning locks': ('prepare-build', 'package-identities'),
    'People actual packaged build verification failed': ('prepare-build', 'packaged-input'),
    'People build inputs changed during verification': ('prepare-build', 'input-changed'),
    'People run/attempt must be positive bounded integers': ('prepare-context', 'run-identity'),
    'People workflow/run identity differs': ('prepare-context', 'automation-identity'),
    'People owning checkout changed during preparation': ('prepare-context', 'owning-recheck'),
    'People output channel contains a symbolic link': ('prepare-output', 'output-channel'),
    'People paths must be explicit portable relative paths': ('prepare-input', 'path-format'),
    'People input contains a symbolic link': ('prepare-input', 'path-link'),
    'People input escaped its owning directory': ('prepare-input', 'path-ownership'),
    'Missing or oversized People input': ('prepare-input', 'input-size'),
    'Malformed People JSON': ('prepare-input', 'json-format'),
    'People JSON must contain an object': ('prepare-input', 'json-object'),
    'Duplicate People JSON field': ('prepare-input', 'json-duplicate'),
    'Nonfinite People JSON value': ('prepare-input', 'json-number'),
    'People input changed while hashing': ('prepare-input', 'hash-changed'),
    'People input changed while reading': ('prepare-input', 'read-changed'),
}


class CaptureError(ValueError):
    pass


def preparation_failure_code(error):
    if type(error) is CaptureError and len(error.args) == 1 and type(error.args[0]) is str:
        return PREPARE_FAILURE_CODES.get(error.args[0])
    return None


def require(value, message):
    if not value:
        raise CaptureError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'Duplicate People JSON field')
        result[key] = value
    return result


def read_json(path, limit=1024 * 1024):
    return decoded(read(path, limit))


def decoded(data):
    try:
        value = json.loads(data.decode('utf-8-sig'), object_pairs_hook=unique,
                           parse_constant=lambda _: require(False, 'Nonfinite People JSON value'))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise CaptureError('Malformed People JSON') from error
    require(type(value) is dict, 'People JSON must contain an object')
    return value


def encoded(value):
    return (json.dumps(value, indent=2, allow_nan=False) + '\n').encode('utf-8')


def sha(path):
    result = hashlib.sha256()
    before = path.stat()
    with path.open('rb') as stream:
        while block := stream.read(1024 * 1024):
            result.update(block)
    require(snapshot(before) == snapshot(path.stat()), 'People input changed while hashing')
    return result.hexdigest()


def snapshot(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def read(path, limit):
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= limit,
            'Missing or oversized People input')
    before = path.stat()
    data = path.read_bytes()
    require(snapshot(before) == snapshot(path.stat()) and len(data) == before.st_size,
            'People input changed while reading')
    return data


def path_under(root, value):
    require(type(value) is str and value and '\\' not in value and ':' not in value and
            all(part not in ('', '.', '..') for part in value.split('/')),
            'People paths must be explicit portable relative paths')
    root = Path(root).resolve()
    path = root / value
    cursor = root
    for part in value.split('/'):
        cursor /= part
        require(not cursor.is_symlink(), 'People input contains a symbolic link')
    require(path.resolve().is_relative_to(root), 'People input escaped its owning directory')
    return path


def git(root, *args):
    try:
        return subprocess.check_output(['git', '-c', 'safe.directory=' + str(root), '-C', str(root),
                                        *args], stderr=subprocess.PIPE, timeout=30)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise CaptureError('People owning Git identity is unavailable') from error


def exact(value, keys, message):
    require(type(value) is dict and set(value) == set(keys), message)


def owning(source, expected):
    """Verify installed bytes BEFORE importing any ignored validation Python."""
    exact(expected, ('source', 'main', 'harness', 'manifest_sha256'), 'Malformed People owning identity')
    require(all(type(expected[key]) is str and HEX40.fullmatch(expected[key])
                for key in ('source', 'main', 'harness')), 'People requires full Git identities')
    require(Path(git(source, 'rev-parse', '--show-toplevel').decode().strip()).resolve() == source and
            git(source, 'rev-parse', 'HEAD').decode().strip() == expected['source'] and
            git(source, 'rev-parse', expected['main'] + '^{commit}').decode().strip() == expected['main'] and
            not git(source, 'status', '--porcelain', '--untracked-files=normal').strip(),
            'People source/main checkout changed or is dirty')
    lock = path_under(source, 'validation.lock.json')
    require(lock.read_bytes() == git(source, 'show', expected['source'] + ':validation.lock.json'),
            'People source pin differs from its committed bytes')
    pin = read_json(lock)
    require(type(pin.get('schema')) is int and pin == {'schema': 1, 'repository': 'capz/AnimalTown.Validation',
                                                     'commit': expected['harness']},
            'People requires its source-committed harness')
    harness = path_under(source, 'out/validation/repository')
    require(git(harness, 'rev-parse', 'HEAD').decode().strip() == expected['harness'] and
            not git(harness, 'status', '--porcelain', '--untracked-files=normal').strip(),
            'People harness checkout changed or is dirty')
    manifest_path = path_under(harness, 'payload.json')
    manifest_bytes = read(manifest_path, 1024 * 1024)
    require(manifest_bytes == git(harness, 'show', expected['harness'] + ':payload.json'),
            'People manifest differs from its immutable Git blob')
    actual = hashlib.sha256(manifest_bytes).hexdigest()
    require(expected['manifest_sha256'] is None or expected['manifest_sha256'] == actual,
            'People manifest hash changed')
    manifest = read_json(manifest_path)
    require(type(manifest.get('schema')) is int and manifest['schema'] == 1 and
            manifest.get('sourceRepository') == 'capz/AnimalTown' and type(manifest.get('files')) is list and
            0 < len(manifest['files']) <= 4096, 'Malformed People payload manifest')
    seen = set()
    for row in manifest['files']:
        exact(row, ('path', 'sha256'), 'Malformed People payload record')
        require(type(row['path']) is str and type(row['sha256']) is str and HEX64.fullmatch(row['sha256']) and row['path'] not in seen,
                'Malformed or duplicate People payload record')
        original = path_under(harness, 'payload/' + row['path'])
        installed = path_under(source, row['path'])
        require(original.is_file() and installed.is_file() and sha(original) == row['sha256'] == sha(installed),
                'Pinned or installed People validation bytes changed')
        seen.add(row['path'])
    require({'tools/resource_provenance.py', 'tools/profile_wire.py', 'tools/online-play-smoke.py',
             'tools/people_capture.py'} <= seen, 'People verifier dependencies are missing from the pin')
    receipt = read_json(path_under(source, 'out/validation/validation-harness.json'))
    require(receipt == {'schema': 1, 'sourceCommit': expected['source'],
                       'validationRepository': 'capz/AnimalTown.Validation',
                       'validationCommit': expected['harness'], 'files': len(seen)} and
            type(receipt['schema']) is int and type(receipt['files']) is int,
            'People installed source/harness receipt differs')
    return dict(expected, manifest_sha256=actual), harness


def verified_module(harness, filename, expected):
    """Execute manifest-bound source, never ignored bytecode or local shadows.

    These pinned modules have exactly one local dependency: profile_wire. Load
    that dependency from its checked bytes too; leave no search-path/cache edit.
    The workflow uses isolated Python for the preceding stdlib-only preflight.
    """
    tools = harness / 'payload/tools'
    immutable = git(harness, 'show', expected['harness'] + ':payload.json')
    require(hashlib.sha256(immutable).hexdigest() == expected['manifest_sha256'] and
            read(path_under(harness, 'payload.json'), 1024 * 1024) == immutable,
            'People executed helper manifest differs from the frozen Git identity')
    manifest = json.loads(immutable.decode('utf-8-sig'), object_pairs_hook=unique)
    hashes = {row['path']: row['sha256'] for row in manifest['files']}
    def compiled(name):
        path = path_under(tools, name + '.py')
        data = read(path, 4 * 1024 * 1024)
        require(hashlib.sha256(data).hexdigest() == hashes.get('tools/' + name + '.py'),
                'People executed helper bytes differ from the pin')
        module = types.ModuleType('_people_' + name.replace('-', '_'))
        module.__file__ = str(path)
        exec(compile(data, str(path), 'exec'), module.__dict__)
        return module
    original = sys.modules.get('profile_wire')
    try:
        sys.modules['profile_wire'] = compiled('profile_wire')
        return compiled(filename)
    finally:
        if original is None:
            sys.modules.pop('profile_wire', None)
        else:
            sys.modules['profile_wire'] = original


def build(source, harness, expected, builder):
    require(type(builder) is str and BUILDER.fullmatch(builder), 'People requires an immutable owning builder image')
    version = read_json(path_under(source, 'out/version.json'))
    name = version.get('version')
    require(type(version.get('schema')) is int and version['schema'] == 2 and
            version.get('commit') == expected['source'] and version.get('mainCommit') == expected['main'] and
            version.get('dirty') is False and type(name) is str and
            re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:\+[a-f0-9]{12})?', name) and version.get('tag') == 'v' + name,
            'People build version differs from owning source/main')
    files = {'version': 'out/version.json', 'revisions': 'out/build-revisions.txt',
             'nkit_receipt': 'out/nkit-validation.json', 'iso': 'out/AnimalTown-' + name + '.nkit.iso',
             'package_lock': 'game/AnimalTown.GameCube/packages.lock.json', 'sdk_config': 'global.json',
             'validation_lock': 'validation.lock.json', 'validation_receipt': 'out/validation/validation-harness.json',
             'validation_manifest': 'out/validation/repository/payload.json'}
    paths = {key: path_under(source, value) for key, value in files.items()}
    frozen = {key: {'file': files[key], 'bytes': path.stat().st_size, 'sha256': sha(path)}
              for key, path in paths.items()}
    provenance = verified_module(harness, 'resource_provenance', expected)
    inputs = provenance.Inputs(source)
    try:
        iso = provenance.nkit(inputs, files['iso'], files['nkit_receipt'])
        content = provenance.identity(iso['small']['content.id'])
        rev = provenance.revisions(read(paths['revisions'], 65536))
        packaged = provenance.revisions(iso['small']['BUILD.txt'])
        require(packaged.pop('Build version', None) == name and packaged == rev,
                'People packaged build revisions differ from owning build')
        require(content['commit'] == expected['source'] and content['version'] == name and
                iso['small']['runtime.cfg'] == bytes([content['runtimeProfile']]) and
                {'online-roots.pem', 'online-roots.txt', 'mbedTLS-LICENSE.txt', 'Jitterentropy-LICENSE.txt'} <= set(iso['files']),
                'People actual ISO content identity or networking payload differs')
        required = {'Version': name, 'Game source': expected['source'], 'Dirty': 'False',
                    'Build image': builder, 'Runtime profile': str(content['runtimeProfile'])}
        require(all(rev.get(key) == value for key, value in required.items()) and
                rev.get('Source digest', '').lower() == content['sourceDigest'] and
                rev.get('Package lock SHA256', '').lower() == frozen['package_lock']['sha256'],
                'People actual build revisions or builder identity differs')
        lock = read_json(paths['package_lock'])['dependencies']['net8.0']
        sdk = read_json(paths['sdk_config'])['msbuild-sdks']['DolphinDotNet.Sdk']
        engine = lock['Capz.Hypercube.GameCube']['resolved']
        require(lock['DolphinDotNet.GameCube']['resolved'] == sdk and
                all(type(value) is str and re.fullmatch(r'[0-9A-Za-z.-]+', value) for value in (sdk, engine)) and
                re.fullmatch(re.escape('DolphinDotNet.Sdk ' + sdk) + r' \([a-f0-9]{40}\)', rev.get('SDK', '')) and
                re.fullmatch(re.escape('Capz.Hypercube.GameCube ' + engine) + r' \([a-f0-9]{40}\)', rev.get('Engine', '')) and
                rev.get('Engine NuGet SHA512') == lock['Capz.Hypercube.GameCube']['contentHash'] and
                re.fullmatch(r'[A-Za-z0-9+/]{86}==', rev.get('SDK NuGet SHA512', '')),
                'People SDK/engine package identities differ from owning locks')
        inputs.unchanged()
    except (provenance.EvidenceError, KeyError, TypeError) as error:
        raise CaptureError('People actual packaged build verification failed') from error
    for record in frozen.values():
        path = path_under(source, record['file'])
        require(path.stat().st_size == record['bytes'] and sha(path) == record['sha256'],
                'People build inputs changed during verification')
    return {'version': name, 'tag': version['tag'], 'iso_sha256': iso['sha256'],
            'iso_dol_sha256': iso['dolSha256'], 'source_digest': content['sourceDigest'],
            'sdk': sdk, 'engine': engine, 'builder_image': builder}, frozen


def automation(run_id, attempt):
    require(all(type(value) is int and 0 < value < 2**63 for value in (run_id, attempt)),
            'People run/attempt must be positive bounded integers')
    workflow = None
    if os.environ.get('GITHUB_ACTIONS') == 'true':
        workflow = os.environ.get('GITHUB_WORKFLOW_SHA', '')
        require(os.environ.get('GITHUB_REPOSITORY') == 'capz/AnimalTown.Validation' and
                os.environ.get('GITHUB_RUN_ID') == str(run_id) and os.environ.get('GITHUB_RUN_ATTEMPT') == str(attempt) and
                HEX40.fullmatch(workflow), 'People workflow/run identity differs')
    return {'run_id': run_id, 'run_attempt': attempt, 'workflow_sha': workflow}


def prepare(source, expected_source, expected_main, expected_harness, builder, run_id, attempt, github_output=None):
    source = Path(source).resolve()
    expected, harness = owning(source, {'source': expected_source, 'main': expected_main,
                                        'harness': expected_harness, 'manifest_sha256': None})
    identity, inputs = build(source, harness, expected, builder)
    owner = automation(run_id, attempt)
    require(owning(source, expected)[0] == expected, 'People owning checkout changed during preparation')
    parent = path_under(source, 'out/people-capture')
    parent.mkdir(parents=True, exist_ok=True)
    pair = parent / uuid.uuid4().hex
    pair.mkdir()  # Exclusive attempt creation; never select, resume or replace an old target.
    (pair / 'public').mkdir()
    context = {'schema': 1, 'kind': KIND, 'capture_id': pair.name, 'source_relative': '../../..',
               'qualification_decision': 'not-evaluated', 'physical_hardware': False,
               'visual_review_required': True, 'expected': expected, 'automation': owner,
               'build': identity, 'inputs': inputs, 'target': 'target', 'public': 'public'}
    path = pair / 'context.json'
    path.write_bytes(encoded(context))
    (pair / 'context.sha256').write_bytes((sha(path) + '\n').encode('ascii'))
    if github_output:
        output = Path(github_output).absolute()
        require(not output.is_symlink() and all(not parent.is_symlink() for parent in output.parents),
                'People output channel contains a symbolic link')
        with output.open('a', encoding='utf-8', newline='\n') as stream:
            for key, value in {'context': path, 'public': pair / 'public', 'iso': source / inputs['iso']['file'],
                               'target': pair / 'target'}.items():
                stream.write(key + '=' + value.relative_to(source).as_posix() + '\n')
    return path


def load_context(path):
    path = Path(path).absolute()
    pair = path.parent
    require(path.name == 'context.json' and re.fullmatch('[a-f0-9]{32}', pair.name) and
            pair.parent.name == 'people-capture' and pair.parent.parent.name == 'out',
            'People context is outside its owning fresh attempt')
    source = pair.parents[2].resolve()
    path = path_under(source, path.relative_to(source).as_posix())
    require(read(path_under(pair, 'context.sha256'), 65) == (sha(path) + '\n').encode('ascii'),
            'People frozen context changed')
    context = read_json(path)
    exact(context, ('schema', 'kind', 'capture_id', 'source_relative', 'qualification_decision', 'physical_hardware',
                    'visual_review_required', 'expected', 'automation', 'build', 'inputs', 'target', 'public'),
          'Undeclared People context fields')
    require(type(context['schema']) is int and context['schema'] == 1 and context['kind'] == KIND and
            context['capture_id'] == pair.name and context['source_relative'] == '../../..' and
            context['qualification_decision'] == 'not-evaluated' and context['physical_hardware'] is False and
            context['visual_review_required'] is True and context['target'] == 'target' and context['public'] == 'public',
            'Wrong People development context')
    require(type(context['expected'].get('manifest_sha256')) is str and
            HEX64.fullmatch(context['expected']['manifest_sha256']), 'People frozen manifest hash is missing')
    exact(context['automation'], ('run_id', 'run_attempt', 'workflow_sha'), 'Wrong People automation fields')
    require(context['automation'] == automation(context['automation']['run_id'], context['automation']['run_attempt']),
            'People owning workflow changed after preparation')
    expected, harness = owning(source, context['expected'])
    identity, inputs = build(source, harness, expected, context['build'].get('builder_image'))
    require(identity == context['build'] and inputs == context['inputs'] and set(inputs) == BUILD_FILES,
            'People frozen build inputs changed')
    return context, pair, source, harness


def capture_json(path, harness, expected):
    original = read(path, 32768)
    value = decoded(original)
    exact(value, ('schema', 'kind', 'qualification_decision', 'physical_hardware', 'visual_review_required',
                  'screenshots', 'observations'), 'Undeclared or private People capture fields')
    require(type(value['schema']) is int and value['schema'] == 1 and
            value['kind'] == 'animaltown-people-visual-capture' and
            value['qualification_decision'] == 'not-evaluated' and value['physical_hardware'] is False and
            value['visual_review_required'] is True and value['screenshots'] == list(SCREENS),
            'Wrong People visual evidence scope or screenshots')
    exact(value['observations'], ('initial', 'mute', 'cancelled', 'report', 'unmute'),
          'Missing or private People observations')
    driver = verified_module(harness, 'online-play-smoke', expected)
    cursor, receipts = None, {}
    for name, muted, counts in (('initial', False, (0, 0, 0)), ('mute', True, (1, 0, 0)),
                                ('cancelled', True, (1, 0, 0)), ('report', True, (1, 0, 1)),
                                ('unmute', False, (1, 1, 1))):
        observation = value['observations'][name]
        try:
            require(driver.people_observation({'people': observation}) is not None, 'Unready People observation')
        except AssertionError as error:
            raise CaptureError('Malformed or private People observation') from error
        require(observation['muted'] is muted and
                tuple(observation[kind + '_success_count'] for kind in ('mute', 'unmute', 'report')) == counts and
                observation['report_exact_selected_message'] is (counts[2] == 1),
                'People observation lacks the exact mute/cancel/report/unmute effects')
        cursor = observation['selected_cursor'] if cursor is None else cursor
        require(cursor == observation['selected_cursor'], 'People selected received cursor changed')
        for kind in ('mute', 'unmute', 'report'):
            if observation[kind + '_success_count']:
                digest = observation[kind + '_receipt_sha256']
                require(kind not in receipts or receipts[kind] == digest, 'People successful receipt changed')
                receipts[kind] = digest
    require(len(set(receipts.values())) == 3, 'People operations cannot share a receipt')
    return original


def png(path):
    """Validate the existing fixed 800x600 FFmpeg screenshot without changing bytes."""
    data = read(path, MAX_PNG)
    require(data[:8] == b'\x89PNG\r\n\x1a\n', 'People screenshot is not an original PNG')
    at, image, header, ended, auxiliary = 8, bytearray(), None, False, set()
    while at < len(data):
        require(at + 12 <= len(data), 'Truncated People PNG')
        size = struct.unpack_from('>I', data, at)[0]
        kind = data[at + 4:at + 8]
        require(size <= MAX_PNG and at + size + 12 <= len(data), 'Oversized People PNG chunk')
        body = data[at + 8:at + 8 + size]
        require(zlib.crc32(kind + body) & 0xffffffff == struct.unpack_from('>I', data, at + size + 8)[0],
                'People PNG checksum differs')
        require(kind in (b'IHDR', b'IDAT', b'IEND', b'pHYs', b'sRGB', b'gAMA', b'cHRM', b'sBIT'),
                'People screenshot contains undeclared metadata')
        if header is None:
            require(kind == b'IHDR' and size == 13, 'People PNG header is missing')
            header = struct.unpack('>IIBBBBB', body)
            require(header[:3] == (800, 600, 8) and header[3] in (2, 6) and header[4:] == (0, 0, 0),
                    'People screenshot differs from the existing capture dimensions/encoding')
        elif kind == b'IDAT':
            image.extend(body)
        elif kind == b'IEND':
            require(size == 0 and at + 12 == len(data), 'People PNG has trailing data')
            ended = True
        else:
            require(kind != b'IHDR', 'Duplicate People PNG header')
            require(not image and kind not in auxiliary, 'Misordered or duplicate People PNG metadata')
            valid = False
            if kind == b'pHYs' and size == 9:
                x, y, unit = struct.unpack('>IIB', body)
                valid = 0 < x < 2**31 and 0 < y < 2**31 and unit in (0, 1)
            elif kind == b'sRGB':
                valid = size == 1 and body[0] <= 3
            elif kind == b'gAMA' and size == 4:
                valid = 0 < struct.unpack('>I', body)[0] <= 1000000
            elif kind == b'cHRM' and size == 32:
                valid = all(value <= 100000 for value in struct.unpack('>8I', body))
            elif kind == b'sBIT':
                valid = size == (3 if header[3] == 2 else 4) and all(0 < value <= 8 for value in body)
            require(valid, 'Malformed fixed People PNG metadata')
            auxiliary.add(kind)
        at += size + 12
    require(ended and image, 'People PNG is incomplete')
    stride = 800 * (3 if header[3] == 2 else 4) + 1
    decoder = zlib.decompressobj()
    try:
        pixels = decoder.decompress(image, stride * 600 + 1)
    except zlib.error as error:
        raise CaptureError('Malformed People PNG pixels') from error
    require(len(pixels) == stride * 600 and decoder.eof and not decoder.unused_data and
            all(pixels[row * stride] <= 4 for row in range(600)), 'Malformed or oversized People PNG pixels')
    return data


def export(context_path, outcome):
    require(outcome in ('success', 'failure', 'cancelled', 'skipped'), 'Unknown People capture outcome')
    context, pair, source, harness = load_context(context_path)
    public = path_under(pair, 'public')
    require(public.is_dir() and not any(public.iterdir()), 'People public export cannot be reused')
    target = path_under(pair, 'target/emulator')
    capture = path_under(target, CAPTURE)
    originals = {}
    if capture.exists():
        originals[CAPTURE] = capture_json(capture, harness, context['expected'])
        for name in SCREENS:
            originals[name] = png(path_under(target, name))
    else:
        require(outcome != 'success', 'Successful People capture is missing its complete visual evidence')
    # Validate the whole allowlist before copying anything. Other target content
    # (including raw cards, logs and fixture status) is never traversed/exported.
    records = [{'file': name, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
               for name, data in originals.items()]
    summary = {'schema': 1, 'kind': KIND, 'capture_id': context['capture_id'],
               'qualification_decision': 'not-evaluated', 'physical_hardware': False,
               'visual_review_required': True, 'publication_authorized': False,
               'capture_outcome': outcome, 'visuals_complete': bool(originals),
               'expected': context['expected'], 'automation': context['automation'],
               'build': context['build'], 'originals': records}
    # Revalidate owning inputs after reading screenshots, before exposing output.
    load_context(context_path)
    for name, data in originals.items():
        require(read(path_under(target, name), MAX_PNG) == data, 'People originals changed before export')
    for name, data in {**originals, 'capture-outcome.json': encoded(summary)}.items():
        with (public / name).open('xb') as stream:
            stream.write(data)
    return public


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    prepare_cli = commands.add_parser('prepare')
    for name in ('source-root', 'expected-source', 'expected-main', 'expected-harness', 'builder-image', 'github-output'):
        prepare_cli.add_argument('--' + name, required=True)
    prepare_cli.add_argument('--run-id', required=True, type=int)
    prepare_cli.add_argument('--run-attempt', required=True, type=int)
    export_cli = commands.add_parser('export')
    export_cli.add_argument('--context', required=True)
    export_cli.add_argument('--capture-outcome', required=True, choices=('success', 'failure', 'cancelled', 'skipped'))
    args = parser.parse_args(argv)
    try:
        if args.command == 'prepare':
            result = prepare(args.source_root, args.expected_source, args.expected_main, args.expected_harness,
                             args.builder_image, args.run_id, args.run_attempt, args.github_output)
        else:
            result = export(args.context, args.capture_outcome)
        print(result)
        return 0
    except Exception as error:
        # Never copy a raw exception containing private target/source contents.
        print('People capture validation failed; no publication or qualification is authorized.', file=sys.stderr)
        code = preparation_failure_code(error) if args.command == 'prepare' else None
        if code is not None:
            stage, reason = code
            print('People capture failure code: stage=' + stage + ' reason=' + reason, file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
