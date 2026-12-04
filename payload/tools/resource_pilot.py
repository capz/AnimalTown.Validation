"""Bounded development collection and public evidence export, never qualification.

Expected identities come from the owning checkout/build before collection. The
full schema2 verifier remains authoritative and cannot pass this short profile.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import signal
import subprocess
import sys
import time
import uuid

from resource_provenance import HEX40, HEX64, json_bytes
from resource_capture import checked_startup, STARTUP_STEPS


KIND = 'animaltown-resource-development-pilot'
MAXIMUM_PAIR_BYTES = 8 * 1024**3
MINIMUM_FREE_BYTES = 2 * 1024**3
# Leave 120 seconds before the workflow's 45-minute step limit for the
# owning collector's bounded signal cleanup and final measurement writes.
COLLECTION_SECONDS = 43 * 60  # Development pilot bound, not a full-case budget.
BUILD_KEYS = {'iso', 'nkit_receipt', 'depot', 'depot_build_receipt', 'version',
              'revisions', 'package_lock', 'sdk_config', 'sdk_package',
              'engine_package', 'validation_lock', 'validation_receipt',
              'validation_manifest'}
PRIVATE_PARTS = {'private-records', 'card'}


class PilotError(ValueError):
    pass


def require(value, message):
    if not value:
        raise PilotError(message)


def digest(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while block := stream.read(1024 * 1024):
            result.update(block)
    return result.hexdigest()


def read_json(path, limit=32 * 1024 * 1024):
    path = Path(path)
    require(path.is_file() and 0 < path.stat().st_size <= limit, 'Missing or oversized pilot JSON')
    return json_bytes(path.read_bytes())


def write_json(path, value, *, exclusive=False):
    path = Path(path)
    with path.open('x' if exclusive else 'w', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write('\n')


def git(root, *arguments):
    return subprocess.check_output(['git', '-c', 'safe.directory=' + str(root), '-C', str(root),
                                    *arguments], stderr=subprocess.PIPE)


def contained(root, path):
    root, path = Path(root).resolve(), Path(path)
    resolved = path.resolve()
    require(resolved.is_relative_to(root), 'Evidence escaped its owning pilot directory')
    cursor = path.absolute()
    while cursor != root and cursor.is_relative_to(root):
        require(not cursor.is_symlink(), 'Pilot evidence contains a symbolic link')
        cursor = cursor.parent
    return resolved


def relative_file(root, value):
    require(type(value) is str and value and not PurePosixPath(value).is_absolute() and
            '\\' not in value and ':' not in value and
            all(part not in ('', '.', '..') for part in value.split('/')),
            'Malformed explicit pilot file path')
    return contained(root, Path(root) / value)


def safe_space(root, extra=0):
    require(shutil.disk_usage(root).free - extra >= MINIMUM_FREE_BYTES,
            'Pilot reached its reserved free-disk bound')


def copy_checked(source, destination, *, expected=None):
    source, destination = Path(source), Path(destination)
    require(source.is_file() and 0 <= source.stat().st_size <= 2 * 1024**3,
            'Missing or oversized explicit pilot evidence')
    before = source.stat()
    actual = digest(source)
    require(expected is None or actual == expected, 'Original evidence checksum changed')
    if destination.exists():
        require(destination.is_file() and digest(destination) == actual,
                'Ambiguous public evidence filename')
        return actual
    probe = destination.parent
    while not probe.exists():
        probe = probe.parent
    safe_space(probe, before.st_size)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with source.open('rb') as incoming, destination.open('xb') as outgoing:
        shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
    after = source.stat()
    require((before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns) and
            digest(destination) == actual, 'Original evidence changed while copying')
    return actual


def owning_expected(source, harness, expected_source, expected_main):
    source, harness = Path(source).resolve(), Path(harness).resolve()
    require(HEX40.fullmatch(expected_source) and HEX40.fullmatch(expected_main), 'Expected full source/main IDs')
    require(git(source, 'rev-parse', 'HEAD').decode().strip() == expected_source,
            'Owning source checkout differs from the requested commit')
    require(git(source, 'rev-parse', expected_main + '^{commit}').decode().strip() == expected_main,
            'Owning main snapshot is unavailable')
    require(not git(source, 'status', '--porcelain', '--untracked-files=normal').strip(),
            'Pilot requires a clean source checkout')
    pin = json_bytes(git(source, 'show', expected_source + ':validation.lock.json'))
    require(pin.get('schema') == 1 and pin.get('repository') == 'capz/AnimalTown.Validation' and
            type(pin.get('commit')) is str and HEX40.fullmatch(pin['commit']), 'Invalid committed validation pin')
    require(git(harness, 'rev-parse', 'HEAD').decode().strip() == pin['commit'] and
            not git(harness, 'status', '--porcelain', '--untracked-files=no').strip(),
            'Installed harness differs from the committed immutable pin')
    manifest = git(harness, 'show', pin['commit'] + ':payload.json')
    require((harness / 'payload.json').read_bytes() == manifest,
            'Installed manifest differs from its immutable Git blob')
    return {'source': expected_source, 'main': expected_main, 'harness': pin['commit'],
            'harness_manifest_sha256': hashlib.sha256(manifest).hexdigest()}


def prepare(source, harness, expected_source, expected_main, package_cache, github_output=None):
    source, harness, package_cache = map(lambda value: Path(value).resolve(), (source, harness, package_cache))
    expected = owning_expected(source, harness, expected_source, expected_main)
    version = read_json(source / 'out/version.json')
    require(version.get('schema') == 2 and version.get('commit') == expected_source and
            version.get('mainCommit') == expected_main and version.get('dirty') is False,
            'Owning build version differs from the frozen source/main context')
    name = version['version']
    require(type(name) is str and name and '/' not in name and '\\' not in name and ':' not in name,
            'Unsafe owning build version')
    sdk = read_json(source / 'global.json')['msbuild-sdks']['DolphinDotNet.Sdk']
    engine = read_json(source / 'game/AnimalTown.GameCube/packages.lock.json')['dependencies']['net8.0']['Capz.Hypercube.GameCube']['resolved']
    require(all(type(value) is str and value and all(char.isalnum() or char in '.-' for char in value)
                for value in (sdk, engine)), 'Malformed pinned package version')
    iso = source / ('out/AnimalTown-' + name + '.nkit.iso')
    files = {
        'iso': iso, 'nkit_receipt': source / 'out/nkit-validation.json',
        'depot': source / ('out/AnimalTown-' + name + '-depot.zip'),
        'depot_build_receipt': source / 'out/depot-build.json', 'version': source / 'out/version.json',
        'revisions': source / 'out/build-revisions.txt',
        'package_lock': source / 'game/AnimalTown.GameCube/packages.lock.json',
        'sdk_config': source / 'global.json',
        'sdk_package': package_cache / ('dolphindotnet.sdk/' + sdk + '/dolphindotnet.sdk.' + sdk + '.nupkg'),
        'engine_package': package_cache / ('capz.hypercube.gamecube/' + engine + '/capz.hypercube.gamecube.' + engine + '.nupkg'),
        'validation_lock': source / 'validation.lock.json',
        'validation_receipt': source / 'out/validation/validation-harness.json',
        'validation_manifest': harness / 'payload.json'}
    require(all(path.is_file() for path in files.values()), 'Actual packaged build inputs are incomplete')
    parent = source / 'out/resource-dolphin'
    parent.mkdir(parents=True, exist_ok=True)
    build_bytes = sum(path.stat().st_size for path in files.values())
    require(build_bytes <= MAXIMUM_PAIR_BYTES // 2, 'Pilot build staging exceeds its bounded copy budget')
    safe_space(parent, build_bytes)
    pair = parent / uuid.uuid4().hex
    pair.mkdir()  # Never reuse, delete, or choose among old attempts.
    build, hashes = {}, {}
    for key, original in files.items():
        relative = 'build-inputs/' + key + '/' + original.name
        destination = pair / relative
        hashes[key] = copy_checked(original, destination)
        build[key] = relative
    context = {'schema': 1, 'kind': KIND, 'profile': 'development', 'pair_id': pair.name,
               'qualification_decision': 'not-evaluated', 'physical_hardware': False,
               'expected': expected, 'build': build, 'build_sha256': hashes,
               'original_iso': {'file': str(iso.relative_to(source)).replace('\\', '/'), 'sha256': hashes['iso']},
               'source_relative': '../../..',
               'bounds': {'collection_seconds': COLLECTION_SECONDS, 'pair_bytes': MAXIMUM_PAIR_BYTES,
                          'minimum_free_bytes': MINIMUM_FREE_BYTES},
               'full_case_bounds': 'not-decided; measure this development pair first'}
    write_json(pair / 'context.json', context, exclusive=True)
    write_json(pair / 'index.json', {'schema': 1, 'kind': KIND, 'pair_id': pair.name,
               'profile': 'development', 'qualification_decision': 'not-evaluated',
               'context': 'context.json', 'baseline': 'baseline/resource-run.json',
               'online': 'online/resource-run.json', 'public': 'public'}, exclusive=True)
    failure = pair / 'failure-public'
    failure.mkdir()
    write_json(failure / 'context.json', context, exclusive=True)
    write_json(failure / 'status.json', {'schema': 1, 'kind': KIND, 'profile': 'development',
               'qualification_decision': 'not-evaluated', 'stage': 'prepared'}, exclusive=True)
    if github_output:
        with Path(github_output).open('a', encoding='utf-8') as stream:
            stream.write('context=' + (pair / 'context.json').relative_to(source).as_posix() + '\n')
            stream.write('public=' + (pair / 'public').relative_to(source).as_posix() + '\n')
            stream.write('failure_public=' + failure.relative_to(source).as_posix() + '\n')
    return pair / 'context.json'


def load_context(path, *, validate_source=False):
    path = Path(path).resolve()
    context = read_json(path, 1024 * 1024)
    require(context.get('schema') == 1 and context.get('kind') == KIND and context.get('profile') == 'development' and
            context.get('qualification_decision') == 'not-evaluated' and context.get('physical_hardware') is False and
            context.get('pair_id') == path.parent.name and len(path.parent.name) == 32 and
            all(char in '0123456789abcdef' for char in path.parent.name), 'Wrong development pilot context')
    require(set(context['build']) == set(context['build_sha256']) == BUILD_KEYS,
            'Incomplete explicit build input set')
    for key, relative in context['build'].items():
        original = relative_file(path.parent, relative)
        require(HEX64.fullmatch(context['build_sha256'][key]) and digest(original) == context['build_sha256'][key],
                'Frozen pilot build input changed')
    require(context.get('source_relative') == '../../..', 'Unexpected pilot source layout')
    source = path.parent.parents[2]
    require(path.parent.parent == source / 'out/resource-dolphin', 'Pilot context is outside its owning source layout')
    if validate_source:
        expected = context['expected']
        current = owning_expected(source, source / 'out/validation/repository', expected['source'], expected['main'])
        require(current == expected, 'Owning build context changed before collection')
        original = relative_file(source, context['original_iso']['file'])
        require(digest(original) == context['original_iso']['sha256'] == context['build_sha256']['iso'],
                'Owning console candidate changed before collection')
    return context, path.parent, source


def require_ci(environment):
    require(environment.get('GITHUB_ACTIONS') == 'true' and
            environment.get('RUNNER_ENVIRONMENT') == 'github-hosted' and
            environment.get('GITHUB_REPOSITORY') == 'capz/AnimalTown.Validation' and
            environment.get('GITHUB_RUN_ID', '').isdigit() and environment.get('GITHUB_RUN_ATTEMPT', '').isdigit(),
            'Actual pilot collection requires the genuine hosted CI workflow')


def failure_status(pair, stage, error_kind=None):
    value = {'schema': 1, 'kind': KIND, 'profile': 'development',
             'qualification_decision': 'not-evaluated', 'stage': stage}
    if error_kind:
        value['failure_kind'] = error_kind
    write_json(Path(pair) / 'failure-public/status.json', value)


def directory_bytes(root):
    total = 0
    for folder, directories, files in os.walk(root, followlinks=False):
        require(not any((Path(folder) / name).is_symlink() for name in directories + files),
                'Pilot directory contains a symbolic link')
        for name in files:
            try:
                total += (Path(folder) / name).stat().st_size
            except FileNotFoundError:
                pass  # The owning collector may be removing a named private card.
    return total


def sample_role_reports(pair,measurements,identities,elapsed):
    """Keep only current, typed startup observations; never retain a stale copy."""
    for role in ('baseline','online'):
        if not (pair/role).exists():
            if role in measurements['roles']:
                measurements['roles'][role].pop('startup',None)
                measurements['roles'][role]['startup_unavailable']='report-unavailable'
            continue
        row=measurements['roles'].setdefault(role,{'first_observed_seconds':elapsed})
        row.pop('startup',None);row.pop('startup_unavailable',None)
        state=identities.setdefault(role,{})
        if state.get('invalidated'):
            row['startup_unavailable']='identity-or-progress-changed';continue
        try:
            path=pair/role/'resource-run.json';before=path.stat();report=read_json(path);after=path.stat()
            if (before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns):
                row['startup_unavailable']='report-race';continue
        except (OSError,ValueError):
            row['startup_unavailable']='report-unavailable';continue
        if (type(report) is not dict or type(report.get('schema')) is not int or report['schema']!=1 or
                report.get('producer')!='animaltown-resource-target' or report.get('role')!=role or
                report.get('profile')!='development' or report.get('qualification_decision')!='not-evaluated'):
            state['invalidated']=True;row['startup_unavailable']='identity-or-progress-changed';continue
        run_id=report.get('run_id')
        if 'run_id' in state and run_id!=state['run_id']:
            state['invalidated']=True;row['startup_unavailable']='identity-or-progress-changed';continue
        try:
            valid_id=type(run_id) is str and str(uuid.UUID(run_id))==run_id
        except ValueError:valid_id=False
        if not valid_id:
            row['startup_unavailable']='summary-unavailable';continue
        state['run_id']=run_id
        # This is the existing observed card-proof claim, not a startup result.
        stages=report.get('stages',{})
        if type(stages) is dict and stages.get('card_verification'):
            row.setdefault('completion_observed_seconds',elapsed)
        try:summary=checked_startup(report.get('startup'),run_id,role)
        except (ValueError,TypeError,KeyError):
            row['startup_unavailable']='summary-unavailable';continue
        old=state.get('summary')
        if old is not None and (summary['sequence']<old['sequence'] or
                summary['sequence']==old['sequence'] and summary!=old or
                STARTUP_STEPS.index(summary['step'])<STARTUP_STEPS.index(old['step']) or
                any(summary['markers'][key]<old['markers'][key] for key in old['markers']) or
                any(summary['controller'][key]<old['controller'][key] for key in ('started','completed'))):
            state['invalidated']=True;row['startup_unavailable']='identity-or-progress-changed';continue
        state['summary']=summary;row['startup']=copy.deepcopy(summary)


def collect(path):
    require_ci(os.environ)
    context, pair, source = load_context(path, validate_source=True)
    measurement_path = pair / 'collection-measurements.json'
    measurements = {'schema': 1, 'kind': KIND, 'profile': 'development', 'qualification_decision': 'not-evaluated',
                    'ci': {key: os.environ[key] for key in ('GITHUB_REPOSITORY', 'GITHUB_RUN_ID', 'GITHUB_RUN_ATTEMPT')},
                    'completed': False, 'peak_pair_bytes': directory_bytes(pair),
                    'peak_pair_bytes_is_sampled': True, 'sampling_interval_seconds': .5,
                    'minimum_free_bytes': shutil.disk_usage(pair).free, 'roles': {}}
    write_json(measurement_path, measurements, exclusive=True)
    failure_status(pair, 'collecting')
    command = ['pwsh', '-NoProfile', '-File', str(source / 'tests/server-integration.ps1'), '-PublicTunnel',
               '-DolphinIso', str((pair / context['build']['iso']).relative_to(source)), '-DolphinResources',
               '-ResourceProfile', 'development', '-ResourceOutputRoot', str(pair.relative_to(source))]
    began = time.monotonic()
    process = None
    role_identities={}
    try:
        process = subprocess.Popen(command, cwd=source, start_new_session=True)
        while process.poll() is None:
            elapsed = time.monotonic() - began
            measurements['wall_seconds'] = elapsed
            measurements['peak_pair_bytes'] = max(measurements['peak_pair_bytes'], directory_bytes(pair))
            measurements['minimum_free_bytes'] = min(measurements['minimum_free_bytes'], shutil.disk_usage(pair).free)
            sample_role_reports(pair,measurements,role_identities,elapsed)
            write_json(measurement_path, measurements)
            write_json(pair / 'failure-public/collection-measurements.json', measurements)
            require(elapsed < COLLECTION_SECONDS, 'Development collection exceeded its pilot deadline')
            require(measurements['peak_pair_bytes'] <= MAXIMUM_PAIR_BYTES, 'Development collection exceeded its disk bound')
            require(measurements['minimum_free_bytes'] >= MINIMUM_FREE_BYTES, 'Development collection reached reserved disk space')
            time.sleep(.5)
        measurements['exit_code'] = process.returncode
        require(process.returncode == 0, 'Owning resource collection failed')
        pair_report = read_json(pair / 'resource-pair.json')
        require(pair_report.get('profile') == 'development' and pair_report.get('qualification_decision') == 'not-evaluated',
                'Collector changed the development profile or claimed qualification')
        measurements['completed'] = True
        failure_status(pair, 'collected-development-only')
    except BaseException as error:
        measurements['failure_kind'] = type(error).__name__
        raise
    finally:
        primary_failure = sys.exc_info()[0] is not None
        try:
            if process is not None and process.poll() is None:
                # Give the owning finally blocks time to clean their own
                # fixture/tunnel/cards. Forced stopping never creates evidence.
                try:
                    os.killpg(process.pid, signal.SIGINT)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=60)
                except subprocess.TimeoutExpired:
                    measurements['forced_stop'] = True
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait(timeout=10)
            measurements['wall_seconds'] = time.monotonic() - began
            measurements['peak_pair_bytes'] = max(measurements['peak_pair_bytes'], directory_bytes(pair))
            measurements['minimum_free_bytes'] = min(measurements['minimum_free_bytes'], shutil.disk_usage(pair).free)
            sample_role_reports(pair,measurements,role_identities,measurements['wall_seconds'])
            write_json(measurement_path, measurements)
            write_json(pair / 'failure-public/collection-measurements.json', measurements)
        except Exception as error:
            if not primary_failure:
                raise
            print('Pilot cleanup/measurement incomplete: ' + type(error).__name__, file=sys.stderr)
    return measurements


def public_source(pair, report_root, value):
    require(type(value) is str and value, 'Missing explicit public reference')
    path = contained(pair, Path(report_root) / value)
    relative = path.relative_to(pair)
    require(not any(part in PRIVATE_PARTS for part in relative.parts) and
            path.suffix.lower() not in ('.raw', '.gci'), 'Private card material cannot enter public evidence')
    return path


def export_graph(context, pair):
    """Copy only the explicit public graph; never scan a collector tree to upload it."""
    pair = Path(pair)
    public = pair / 'public'
    public.mkdir()  # Partial/older export attempts are never silently reused.
    reserved = directory_bytes(pair)
    def copy_public(original, destination, *, expected=None):
        nonlocal reserved
        if not Path(destination).exists():
            reserved += Path(original).stat().st_size
            require(reserved <= MAXIMUM_PAIR_BYTES - 256 * 1024**2,
                    'Public export exceeds its bounded copy/JSON headroom')
        return copy_checked(original, destination, expected=expected)
    mappings = []
    for key, relative in context['build'].items():
        copy_public(relative_file(pair, relative), relative_file(public, relative), expected=context['build_sha256'][key])
    reports = {}
    for role in ('baseline', 'online'):
        original_root = pair / role
        original_path = original_root / 'resource-run.json'
        run = read_json(original_path)
        require(run.get('role') == role and run.get('profile') == 'development' and
                run.get('qualification_decision') == 'not-evaluated', 'Wrong public development report')
        exported = copy.deepcopy(run)
        target_root = public / role
        target_root.mkdir()
        copy_public(original_path, target_root / 'original-resource-run.json')

        def file_ref(reference, category):
            require(type(reference) is dict and type(reference.get('sha256')) is str and
                    HEX64.fullmatch(reference['sha256']), 'Malformed original file/hash reference')
            original = public_source(pair, original_root, reference['file'])
            destination = target_root / category / original.name
            copy_public(original, destination, expected=reference['sha256'])
            mappings.append({'original': str(original.relative_to(pair)),
                             'public': str(destination.relative_to(public)), 'sha256': reference['sha256']})
            reference['file'] = os.path.relpath(destination, target_root).replace('\\', '/')

        for key in ('recordings', 'native_logs'):
            require(type(exported.get(key)) is list, 'Missing explicit public file inventory')
            for row in exported[key]:
                file_ref(row, 'recordings' if key == 'recordings' else 'native')
        file_ref(exported['native_log'], 'native-text')
        for row in exported['configurations'].values():
            file_ref(row, 'configurations')
        # Both references use the exact staged ISO already copied into build-inputs.
        iso = exported['artifacts']['iso']
        require(digest(public_source(pair, original_root, iso['file'])) == iso['sha256'] == context['build_sha256']['iso'],
                'Run used another ISO')
        iso['file'] = os.path.relpath(public / context['build']['iso'], target_root).replace('\\', '/')
        receipt = public_source(pair, original_root, exported['artifacts']['build_receipt'])
        copy_public(receipt, target_root / 'build-receipt' / receipt.name)
        exported['artifacts']['build_receipt'] = 'build-receipt/' + receipt.name
        proof = exported['stages']['card_verification']
        proof_path = public_source(pair, original_root, proof['receipt'])
        copy_public(proof_path, target_root / 'card-proof' / proof_path.name, expected=proof['sha256'])
        proof['receipt'] = 'card-proof/' + proof_path.name
        file_ref(exported['fixture']['protocol_status'], 'fixture-status')
        # The prepared fixture is public BEFORE linking. Linked fixture/*/card
        # directories are never copied. Keep its exact record layout and bytes.
        fixture_ref = exported['fixture']['receipt']
        fixture_path = public_source(pair, original_root, fixture_ref['file'])
        fixture = read_json(fixture_path, 1024 * 1024)
        prepared = public / 'prepared'
        copy_public(fixture_path, prepared / 'fixture.json', expected=fixture_ref['sha256'])
        fixture_ref['file'] = '../prepared/fixture.json'
        groups = [(name, fixture['records']) for name in ('baseline', 'online')]
        groups += [(row['role'], row['records']) for row in fixture['companions']]
        for name, rows in groups:
            require(name in ('baseline', 'online', 'companion-1', 'companion-2') and type(rows) is list and len(rows) <= 64,
                    'Malformed public prepared record group')
            for row in rows:
                filename = row['file']
                require(type(filename) is str and filename.startswith('AT-') and filename.isascii() and
                        not any(char in filename for char in '/\\:'), 'Malformed public prepared record filename')
                original = public_source(pair, fixture_path.parent, name + '/records/' + filename)
                copy_public(original, prepared / name / 'records' / filename, expected=row['sha256'])
        canonical = exported['fixture']['canonical']
        canonical_path = public_source(pair, original_root, canonical['file'])
        copy_public(canonical_path, prepared / role / 'canonical.bin', expected=canonical['sha256'])
        canonical['file'] = '../prepared/' + role + '/canonical.bin'

        def screenshots(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key == 'screenshot':
                        file_ref(item, 'screenshots')
                    else:
                        screenshots(item)
            elif isinstance(value, list):
                for item in value:
                    screenshots(item)
        for window in exported['windows']:
            file_ref(window['qualification_log'], 'captures')
            screenshots(window.get('waypoint_acks', []))
            screenshots(window.get('export_cycle_observations', []))
        report_path = target_root / 'resource-run.json'
        write_json(report_path, exported, exclusive=True)
        reports[role] = report_path
    inputs = {'schema': 2, 'build': context['build'], 'baseline_report': 'baseline/resource-run.json',
              'online_report': 'online/resource-run.json'}
    write_json(public / 'inputs.json', inputs, exclusive=True)
    write_json(public / 'relocation.json', {'schema': 1, 'qualification_decision': 'not-evaluated',
               'original_reports_preserved': True, 'files': mappings}, exclusive=True)
    return public, reports


def validate_exported_references(public, reports):
    # Reject any newly introduced explicit reference which the export did not
    # handle. Prepared record names are resolved by the owning fixture component.
    def references(value, report_root, trail=()):
        if trail == ('fixture', 'initial_records'):
            return
        if isinstance(value, dict):
            if 'file' in value and 'sha256' in value:
                original = public_source(public, report_root, value['file'])
                require(digest(original) == value['sha256'], 'Exported explicit reference changed')
                if 'bytes' in value:
                    require(type(value['bytes']) is int and value['bytes'] == original.stat().st_size,
                            'Exported explicit reference length changed')
            for key, item in value.items():
                references(item, report_root, trail + (key,))
        elif isinstance(value, list):
            for item in value:
                references(item, report_root, trail)
    for report in reports.values():
        references(read_json(report), report.parent)


def audit_export(path):
    from resource_pilot_audit import audit_pair
    context, pair, _ = load_context(path)
    collection = read_json(pair / 'collection-measurements.json')
    require(collection.get('completed') is True and collection.get('exit_code') == 0 and not collection.get('forced_stop'),
            'Public export requires completed collection and private cleanup')
    failure_status(pair, 'auditing')
    began = time.monotonic()
    original = audit_pair(context, pair, {role: pair / role / 'resource-run.json' for role in ('baseline', 'online')})
    public, reports = export_graph(context, pair)
    validate_exported_references(public, reports)
    exported = audit_pair(context, public, reports)
    require(original['semantic_digest'] == exported['semantic_digest'], 'Export changed the original evidence semantics')
    expected = context['expected']
    command = [sys.executable, str(Path(__file__).with_name('verify-online-resources.py')), str(public / 'inputs.json'),
               '--expected-source', expected['source'], '--expected-main', expected['main'],
               '--expected-harness', expected['harness'], '--expected-harness-manifest-sha256',
               expected['harness_manifest_sha256'], '--output', str(public / 'qualification-inconclusive.json')]
    result = subprocess.run(command, check=False)
    require(result.returncode == 2, 'A development pilot must remain nonqualifying')
    nonqualifying = read_json(public / 'qualification-inconclusive.json')
    require(nonqualifying.get('schema') == 2 and nonqualifying.get('artifact_provenance_verified') is True and
            nonqualifying.get('qualification_provenance_verified') is False and
            nonqualifying.get('comparison') == {'result': 'inconclusive',
                'reason': 'Development or incomplete sample plan cannot pass full resource qualification'},
            'Full verifier did not retain the expected development rejection')
    final = {'schema': 1, 'kind': KIND, 'profile': 'development', 'audit_complete': True,
             'qualification_decision': 'not-evaluated', 'qualification_provenance_verified': False,
             'physical_hardware': False, 'expected': expected, 'collection': collection,
             'original_audit': original, 'exported_audit': exported, 'full_cli_exit_code': result.returncode,
             'audit_export_wall_seconds': time.monotonic() - began,
             'post_export_pair_bytes': directory_bytes(pair), 'post_export_free_bytes': shutil.disk_usage(pair).free,
             'full_case_bounds': 'not-decided; use these measurements before selecting runtime/storage limits'}
    require(final['post_export_pair_bytes'] <= MAXIMUM_PAIR_BYTES and final['post_export_free_bytes'] >= MINIMUM_FREE_BYTES,
            'Public export exceeded pilot storage bounds')
    write_json(public / 'pilot-measurements.json', final, exclusive=True)
    write_json(public / 'context.json', context, exclusive=True)
    failure_status(pair, 'audited-development-only')
    return final


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    create = modes.add_parser('prepare')
    for name in ('source-root', 'harness-root', 'expected-source', 'expected-main', 'package-cache'):
        create.add_argument('--' + name, required=True)
    create.add_argument('--github-output')
    for name in ('collect', 'audit-export'):
        mode = modes.add_parser(name)
        mode.add_argument('--context', required=True)
    args = parser.parse_args()
    try:
        if args.mode == 'prepare':
            print(prepare(args.source_root, args.harness_root, args.expected_source, args.expected_main,
                          args.package_cache, args.github_output))
        elif args.mode == 'collect':
            collect(args.context)
        else:
            audit_export(args.context)
    except (PilotError, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        if args.mode in ('collect', 'audit-export'):
            try:
                _, pair, _ = load_context(args.context)
                failure_status(pair, 'incomplete', type(error).__name__)
            except Exception:
                pass  # Failure retention must not replace the owning failure.
        print('Development pilot incomplete: ' + type(error).__name__ + ': ' + str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
