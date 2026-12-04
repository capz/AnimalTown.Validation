"""Bind full original resource evidence to the final prepared release.

The capture summary is deliberately not qualification. Only a fresh invocation
of the pinned strict verifier may authorize the exact prepared bytes. Neither
the external proof nor its hash belongs to the Depot or its prepared asset set.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import uuid
import urllib.request
import zipfile

from resource_pilot import owning_expected
from resource_pilot_audit import AuditInputs, BUILD_FIELDS
from resource_provenance import EvidenceError, HEX40, HEX64, json_bytes, verify_build
from resource_windows import PLAN, require
from resource_sessions import fixture
from resource_join import reference

SUMMARY = 'release/scenarios/online/resource-capture-summary.json'
GUEST_SUMMARY = 'release/scenarios/online/guest-capture-summary.json'
KIND = 'animaltown-full-resource-release'
PRIVATE = {'private-records', 'card'}
PRIVATE_RECORDS = {'AnimalTown-Link0', 'AnimalTown-Link1', 'AnimalTown-Online0', 'AnimalTown-Online1'}


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + '\n').encode()


def sha(path, check=None):
    with Path(path).open('rb') as stream:
        value = hashlib.sha256()
        while block := stream.read(1024 * 1024):
            if check:
                check()
            value.update(block)
        return value.hexdigest()


def object_file(path, limit=1024 * 1024):
    path = Path(path)
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= limit,
            'Missing or oversized release resource record')
    return json_bytes(path.read_bytes())


def owning_path(source, value):
    value = Path(value)
    return (value if value.is_absolute() else source / value).resolve()


def portable(inputs, value):
    require(type(value) is str and value and not Path(value).is_absolute() and
            '\\' not in value and ':' not in value, 'Resource release graph must use portable relative paths')
    path = inputs.path(value)
    require(not any(part.casefold() in PRIVATE for part in path.relative_to(inputs.root).parts) and
            path.suffix.casefold() not in ('.raw', '.gci') and path.name not in PRIVATE_RECORDS,
            'Private card material is not public release evidence')
    return path


def installation(source, harness, expected):
    manifest = json_bytes(subprocess.check_output(['git', '-C', str(harness), 'show', expected['harness'] + ':payload.json']))
    rows = manifest['files']
    for row in rows:
        value = row['path']
        require(type(value) is str and value and '\\' not in value and ':' not in value and
                not Path(value).is_absolute() and all(part not in ('', '.', '..') for part in value.split('/')),
                'Unsafe installed validation path')
        original, installed = harness / 'payload' / value, source / value
        require(not original.is_symlink() and not installed.is_symlink() and
                original.resolve().is_relative_to(harness / 'payload') and installed.resolve().is_relative_to(source) and
                sha(original) == row['sha256'] == sha(installed), 'Pinned or installed validation bytes changed')
    return rows


def graph(source, harness, main, specification):
    source, harness = Path(source).resolve(), Path(harness).resolve()
    specification = owning_path(source, specification)
    expected = owning_expected(source, harness,
                               subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip(), main)
    installation(source, harness, expected)
    version = object_file(source / 'out/version.json')
    require(version.get('schema') == 2 and version.get('commit') == expected['source'] and
            version.get('mainCommit') == main and version.get('dirty') is False,
            'Frozen release version differs from owning source/main')
    require(type(version.get('version')) is str and
            re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:\+[0-9a-f]{12})?', version['version']) and
            version.get('tag') == 'v' + version['version'], 'Unsafe owning release version')
    spec = object_file(specification)
    require(type(spec) is dict and set(spec) == {'schema', 'build', 'baseline_report', 'online_report'} and
            spec['schema'] == 2 and type(spec['schema']) is int and type(spec['build']) is dict and
            set(spec['build']) == BUILD_FIELDS, 'Full resource release requires an explicit schema2 graph')
    inputs = AuditInputs(specification.parent, specification.parent)
    inputs.read(specification.name)
    for path in spec['build'].values():
        portable(inputs, path)
    build = verify_build(inputs, spec['build'], expected)
    require(all(build[key] == version[key] for key in ('version', 'tag')),
            'Resource graph differs from owning built version')
    require(build['isoName'] == 'AnimalTown-' + version['version'] + '.nkit.iso',
            'Resource graph does not name the actual prepared release ISO')
    reports = {}
    captures = {}
    def references(value, local, trail=()):
        if trail == ('fixture', 'initial_records'):
            return  # The strict owning prepared-record decoder resolves these names.
        if isinstance(value, dict):
            if 'file' in value and 'sha256' in value:
                path = portable(local, value['file'])
                reference(local, dict(value, file=str(path)), allow_empty=True)
                digest = inputs.files[str(path)]['sha256']
                if 'sha256' in value:
                    require(HEX64.fullmatch(value['sha256']) and value['sha256'] == digest,
                            'Public resource reference fingerprint changed')
                if 'bytes' in value:
                    require(type(value['bytes']) is int and value['bytes'] == path.stat().st_size,
                            'Public resource reference length changed')
                captures[path.relative_to(inputs.root).as_posix()] = digest
            for key, item in value.items():
                if key in ('receipt', 'build_receipt') and isinstance(item, str):
                    path = portable(local, item)
                    captures[path.relative_to(inputs.root).as_posix()] = inputs.hash(str(path)).hex()
                references(item, local, trail + (key,))
        elif isinstance(value, list):
            for item in value:
                references(item, local, trail)
    for role in ('baseline', 'online'):
        path = portable(inputs, spec[role + '_report'])
        run = object_file(path, 32 * 1024 * 1024)
        require(run.get('schema') == 1 and run.get('producer') == 'animaltown-resource-target' and
                run.get('role') == role and run.get('profile') == 'full' and
                run.get('physical_hardware') is False and run.get('qualification_decision') == 'not-evaluated' and
                'passed' not in run and not run.get('failure_kind') and
                type(run.get('plan')) is dict and all(run['plan'].get(key) == value for key, value in PLAN.items()),
                'Development, failed or unknown capture cannot prepare a resource-qualified release')
        require(type(run.get('run_id')) is str and str(uuid.UUID(run['run_id'])) == run['run_id'],
                'Malformed original resource run identity')
        local = AuditInputs(path.parent, inputs.root, inputs)
        references(run, local)
        fixture(local, run, role)
        captures[path.relative_to(inputs.root).as_posix()] = inputs.hash(str(path)).hex()
        reports[role] = (path, run)
    require(reports['baseline'][1]['run_id'] != reports['online'][1]['run_id'], 'Resource role identity was reused')
    # No final packaging input participates in this digest: embedding a digest
    # containing the final Depot/receipt/proof would introduce a self-hash cycle.
    capture_set = {'runs': {role: run['run_id'] for role, (_, run) in reports.items()},
                   'files': dict(sorted(captures.items()))}
    summary = {'schema': 1, 'kind': KIND, 'qualification_decision': 'not-evaluated',
               'physical_hardware': False, 'expected': expected,
               'isoName': build['isoName'], 'isoSha256': build['isoSha256'],
               'capture_files': len(captures),
               'capture_sha256': hashlib.sha256(encoded(capture_set)).hexdigest(),
               'scope': 'Original capture inventory only; final package qualification is external'}
    inputs.unchanged()
    return source, expected, version, spec, inputs, summary


def summarize(source, harness, main, specification, destination):
    *_, summary = graph(source, harness, main, specification)
    destination = Path(destination)
    require(not destination.is_symlink(), 'Resource summary destination is a link')
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(encoded(summary))
    return summary


def guest_graph(source, expected, version, specification):
    # This is preparation, never target qualification. Keep its explicit
    # original-only digest independent of the final Depot and external proof.
    from guest_cases import prepare_guest_summary, owning_camera_fov
    require(specification, 'An explicit six-case console guest catalog is required')
    original = Path(specification)
    original = original if original.is_absolute() else source / original
    for path in (original, *original.parents):
        require(not path.is_symlink(), 'Guest catalog contains a link')
        if path == source:
            break
    path = original.resolve()
    require(path.is_relative_to(source / 'out'), 'Guest catalog must belong to public owning output')
    spec = object_file(path)
    fov = owning_camera_fov(source, expected['source'])
    result = prepare_guest_summary(spec, path.parent, dict(expected, camera_fov_degrees=fov))
    summary, inputs = result['summary'], result['inputs']
    owning = summary.get('owning', {})
    require(all(owning.get(key) == value for key, value in expected.items() if key != 'harness_manifest_sha256') and
            owning.get('harnessManifestSha256') == expected['harness_manifest_sha256'] and
            owning.get('version') == version['version'] and owning.get('tag') == version['tag'] and
            owning.get('isoName') == 'AnimalTown-' + version['version'] + '.nkit.iso',
            'Guest catalog differs from the owning resource build')
    inputs.read(path.name)
    return {'path': path, 'spec': spec, 'summary': summary, 'inputs': inputs, 'camera_fov': fov}


def guest_preview_plan(guest):
    """Select fixed originals; this metadata/image inventory cannot qualify play."""
    from guest_cases import (ROOM_STATES, capture_labels, catalog_cases, exact,
                             read_guest_run, record, reference as original, status_record)
    plan, seen_files, seen_images = {}, set(), set()
    for row in catalog_cases(guest['spec']):
        local, run = read_guest_run(guest['inputs'], row)
        prefix = run['mode'] + '-' + run['slot'].lower()
        def add(name, ref, limit, image=False):
            path = original(local, ref)
            require(path.stat().st_size <= limit and path not in seen_files,
                    'Guest preview source is oversized, duplicated or shared across cases')
            require(name not in plan and re.fullmatch(r'guest-(return|rooms|reconnect)-[ab]-[a-z0-9-]+\.(json|png)', name),
                    'Unknown or duplicate guest preview filename')
            if image:
                require(path.suffix.lower() == '.png' and ref['sha256'] not in seen_images,
                        'Guest preview screenshot was reused or is not public PNG evidence')
                with path.open('rb') as stream:
                    require(stream.read(8) == b'\x89PNG\r\n\x1a\n', 'Guest preview screenshot is not an original PNG')
                seen_images.add(ref['sha256'])
            else:
                require(path.suffix.lower() == '.json', 'Guest preview metadata is not an original JSON file')
            seen_files.add(path)
            plan[name] = (path, dict(ref))
        report = record(local, run['report'], 1024 * 1024)
        require(report.get('scenario') == 'online-play' and report.get('online_mode') == run['mode'] and
                report.get('fixture_run_id') == run['run_id'] and report.get('selected_card_slot') == run['slot'] and
                report.get('console_role') == 'guest' and type(report.get('selected_profile')) is int and report['selected_profile'] == 1 and
                type(report.get('local_slot')) is int and report['local_slot'] == 2 and report.get('physical_hardware') is False,
                'Guest preview report belongs to another case or role')
        witness = record(local, run['card_receipt'], 65536)
        final = status_record(local, run['protocol_status'], run['run_id'], run['slot'], False)
        require(type(witness.get('schema')) is int and witness['schema'] == 1 and witness.get('kind') == 'console-guest' and
                witness.get('run_id') == run['run_id'] and witness.get('role') == 'guest' and
                witness.get('selected_card_slot') == run['slot'] and type(witness.get('selected_profile')) is int and witness['selected_profile'] == 1 and
                type(witness.get('local_slot')) is int and witness['local_slot'] == 2 and witness.get('physical_hardware') is False and
                witness.get('target_qualified') is False and witness.get('untouched_other_card_scope') == 'logical-records' and
                type(witness.get('checkpoint_sha256')) is str and HEX64.fullmatch(witness['checkpoint_sha256']) and
                witness['checkpoint_sha256'] == str(final.get('fingerprint', '')).lower(),
                'Guest preview card witness belongs to another run, checkpoint or scope')
        add(prefix + '-report.json', run['report'], 1024 * 1024)
        add(prefix + '-card-verification.json', run['card_receipt'], 65536)
        add(prefix + '-build.json', run['build_receipt'], 65536)
        require([value.get('label') for value in run['captures']] == list(capture_labels(run['mode'])),
                'Guest preview capture set/order differs')
        for capture in run['captures']:
            label = capture['label']; states = ROOM_STATES if label in ('house', 'shop') else ('both-visible',)
            expected = [state + '-' + phase for state in states for phase in ('entry', 'settled')]
            require([value.get('name') for value in capture['observations']] == expected,
                    'Guest preview observations are missing, duplicated or reordered')
            require(type(capture['settles']) is list and len(capture['settles']) == len(states),
                    'Guest preview settling records are missing')
            for state, settle in zip(states, capture['settles']):
                exact(settle, ('entry', 'exit', 'min_scene_delta'), 'Unknown guest preview settling fields')
                require(settle == dict(entry=state+'-entry', exit=state+'-settled', min_scene_delta=100),
                        'Guest preview settling labels differ')
                observation = capture['observations'][expected.index(state+'-settled')]
                status_record(local, observation['status'], run['run_id'], run['slot'])
                add(prefix + '-' + label + '-' + state + '.png', observation['screenshot'], 16 * 1024 * 1024, True)
    guest['inputs'].unchanged()
    return plan


def public_preview_preflight(plan, directory, protected):
    directory = Path(directory)
    for cursor in (directory, *directory.parents):
        require(not cursor.is_symlink(), 'Guest preview directory contains a link')
    require(not directory.exists() or directory.is_dir(), 'Guest preview destination is not a directory')
    entries = list(directory.iterdir()) if directory.exists() else []
    existing = {path.name.casefold(): path for path in entries}
    require(len(existing) == len(entries), 'Guest preview directory has case-aliased existing files')
    for name, (original, ref) in plan.items():
        target = directory / name
        require(target.resolve() not in protected and not target.is_symlink(), 'Guest preview cannot replace original inputs')
        if name.casefold() in existing:
            require(existing[name.casefold()].name == name and target.is_file() and
                    target.stat().st_size == ref['bytes'] and sha(target) == ref['sha256'],
                    'Guest preview would replace unrelated or changed existing bytes')


def write_public_previews(plan, directory):
    """Write new exact originals after whole-plan preflight, without overwrites."""
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    for name, (original, ref) in plan.items():
        target = directory / name
        if target.exists():
            require(not target.is_symlink() and target.is_file() and target.stat().st_size == ref['bytes'] and
                    sha(target) == ref['sha256'], 'Existing guest preview changed after preflight')
            continue  # Identical owned preview is a byte-for-byte no-op.
        with original.open('rb') as incoming, target.open('xb') as outgoing:
            shutil.copyfileobj(incoming, outgoing, 65536)
        require(target.stat().st_size == ref['bytes'] and sha(target) == ref['sha256'],
                'Guest preview original changed during copying')


def summarize_guests(source, harness, main, specification, guest_specification, destination, preview_directory=None):
    source, expected, version, _, inputs, resource_summary = graph(source, harness, main, specification)
    guest = guest_graph(source, expected, version, guest_specification)
    require(guest['summary']['owning']['isoSha256'] == resource_summary['isoSha256'],
            'Guest and resource captures used different console images')
    destination = Path(destination)
    require(not destination.is_symlink(), 'Guest summary destination is a link')
    require(destination.resolve() not in set(inputs.snapshots) | set(guest['inputs'].snapshots),
            'Guest summary cannot replace original capture inputs')
    if preview_directory is not None:
        preview = Path(preview_directory)
        if not preview.is_absolute():
            preview = source / preview
        expected_preview = source / 'out/releases' / version['tag'] / 'release-files/scenarios/online'
        require(preview == expected_preview and destination.resolve() == expected_preview / 'guest-capture-summary.json',
                'Guest previews belong only in the owning flat release scenarios/online directory')
        plan = guest_preview_plan(guest)
        protected = set(inputs.snapshots) | set(guest['inputs'].snapshots)
        public_preview_preflight(plan, preview, protected)
        require(not destination.exists() or destination.is_file() and destination.read_bytes() == encoded(guest['summary']),
                'Guest summary would replace unrelated existing bytes')
        inputs.unchanged(); guest['inputs'].unchanged()
        write_public_previews(plan, preview)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if preview_directory is None:
        destination.write_bytes(encoded(guest['summary']))
    elif not destination.exists():
        with destination.open('xb') as stream:
            stream.write(encoded(guest['summary']))
    inputs.unchanged()
    guest['inputs'].unchanged()
    return guest['summary']


def prepared(source, version, receipt_path):
    source = Path(source).resolve()
    receipt_path = owning_path(source, receipt_path)
    name, tag = version['version'], version['tag']
    package = source / 'out/releases' / tag
    require(receipt_path == package / 'prepared-release.json', 'Prepared receipt has the wrong owning path')
    paths = [source / 'out' / ('AnimalTown-' + name + '.nkit.iso'),
             source / 'out' / ('AnimalTown-' + name + '-depot.zip'),
             package / ('AnimalTown-server-' + name + '.zip'),
             package / ('AnimalTown-tools-' + name + '.zip'),
             package / 'release-files/update.json', package / 'release-files/release-notes.md']
    require(all(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(source) for path in paths),
            'Prepared release has missing or linked assets')
    actual = {'commit': version['commit'], 'version': name, 'tag': tag,
              'sha256': {path.name: sha(path) for path in paths}}
    require(object_file(receipt_path) == actual, 'Prepared release asset set or bytes changed')
    compiled_tools(source / 'out/tools-published-binaries', paths[3])
    return paths, actual


def compiled_tools(directory, archive_path):
    directory = Path(directory)
    require(directory.is_dir() and not directory.is_symlink(), 'Prepared compiled tools are unavailable')
    expected = {}
    with zipfile.ZipFile(archive_path) as archive:
        require(len(archive.infolist()) <= 4096 and sum(row.file_size for row in archive.infolist()) <= 2 * 1024**3,
                'Prepared compiled tools exceed existing archive bounds')
        for row in archive.infolist():
            name = row.filename
            if row.is_dir():
                continue
            require(name and '\\' not in name and ':' not in name and not name.startswith('/') and
                    all(part not in ('', '.', '..') for part in name.split('/')) and
                    name not in expected and (row.external_attr >> 16) & 0xf000 != 0xa000,
                    'Unsafe compiled tools archive path')
            with archive.open(row) as stream:
                expected[name] = hashlib.file_digest(stream, 'sha256').hexdigest()
    actual = {}
    for path in directory.rglob('*'):
        require(not path.is_symlink(), 'Compiled tools contain a link')
        if path.is_file():
            actual[path.relative_to(directory).as_posix()] = sha(path)
    require('AnimalTown.Tools.dll' in expected and actual == expected,
            'Compiled verification tools differ from the prepared tools archive')


def qualified(proof):
    require(type(proof) is dict and proof.get('schema') == 2 and
            proof.get('artifact_provenance_verified') is True and
            proof.get('qualification_provenance_verified') is True and
            proof.get('physical_hardware') is False and
            proof.get('comparison', {}).get('result') == 'pass',
            'Strict original resource verification did not qualify the final package')


def qualified_guests(proof):
    from guest_cases import CASES
    require(type(proof) is dict and proof.get('schema') == 1 and
            proof.get('kind') == 'animaltown-console-guest-verification' and
            proof.get('artifact_provenance_verified') is True and
            proof.get('qualification_provenance_verified') is True and
            proof.get('physical_hardware') is False and proof.get('comparison', {}).get('result') == 'pass',
            'Strict original guest verification did not qualify the final package')
    cases = proof.get('cases')
    require(type(cases) is list and all(type(row) is dict for row in cases) and
            [(row.get('mode'), row.get('slot')) for row in cases] == list(CASES) and
            len({row.get('run_id') for row in cases}) == len(CASES),
            'Strict guest proof omits, repeats or changes a required case')


def verifier_image(image, timeout):
    # Resolve once and run by immutable local identity. Merely declaring that
    # FFmpeg/Docker exists is never an authorization path.
    value = subprocess.check_output(['docker', 'image', 'inspect', '--format', '{{.Id}}', image], text=True, timeout=timeout).strip()
    require(re.fullmatch(r'sha256:[0-9a-f]{64}', value), 'Existing Dolphin verifier image is unavailable')
    return value


def run_strict(command, container_name, remaining):
    try:
        return subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=remaining())
    except BaseException:
        # Both sequential verifiers use this single owned name; cancellation
        # can stop whichever one is active without touching another process.
        stopped = False
        try:
            stopped = subprocess.run(['docker', 'stop', '--time', '5', container_name],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
            stopped = stopped.returncode == 0
        except (OSError, subprocess.SubprocessError):
            pass
        if not stopped:
            try:
                subprocess.run(['docker', 'rm', '--force', container_name],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
            except (OSError, subprocess.SubprocessError):
                pass
        raise


def verify(source, harness, main, specification, receipt_path, image='animaltown-dolphin-test', seconds=None, binding=None, owned_container=None, guest_specification=None):
    require(type(seconds) is int and seconds > 0, 'Supply an explicit measured total verifier budget')
    require(binding, 'Restore a verified immutable producer artifact before public package finalization')
    began = time.monotonic()
    def remaining():
        value = seconds - (time.monotonic() - began)
        require(value > 0, 'Total resource verifier budget elapsed')
        return value
    source, expected, version, spec, inputs, summary = graph(source, harness, main, specification)
    harness = Path(harness).resolve()
    paths, asset_set = prepared(source, version, receipt_path)
    require(asset_set['sha256'][paths[0].name] == summary['isoSha256'],
            'Prepared ISO differs from the original captured ISO')
    origin, original_files = verify_origin(source, expected, version, specification, receipt_path, binding, remaining, guest_specification)
    guest = guest_graph(source, expected, version, guest_specification)
    require(guest['summary']['owning']['isoSha256'] == summary['isoSha256'], 'Guest and resource captures used different console images')
    depot = paths[1]
    with zipfile.ZipFile(depot) as archive:
        matches = [entry for entry in archive.infolist() if entry.filename == SUMMARY]
        require(len(matches) == 1 and matches[0].file_size <= 1024 * 1024 and
                archive.read(matches[0]) == encoded(summary), 'Final Depot lacks its unchanged capture-only summary')
        matches = [entry for entry in archive.infolist() if entry.filename == GUEST_SUMMARY]
        require(len(matches) == 1 and matches[0].file_size <= 1024 * 1024 and
                archive.read(matches[0]) == encoded(guest['summary']), 'Final Depot lacks its unchanged six-case guest summary')
    package = source / 'out/releases' / version['tag']
    attempt = package / 'resource-proof' / uuid.uuid4().hex
    attempt.mkdir(parents=True)
    public = attempt / 'evidence'
    public.mkdir()
    # Link only the explicitly read public graph. The original source checkout,
    # unrelated out/ files, credentials and cards never enter the verifier mount.
    # Same-filesystem links avoid an unmeasured second copy of full video. A
    # different-filesystem input fails closed rather than silently copying it.
    mounted = set(inputs.files) | set(guest['inputs'].files)
    guest_depot = guest['inputs'].path(guest['spec']['build']['depot'])
    for filename in sorted(mounted):
        original = Path(filename)
        relative = original.relative_to(source)
        require(not any(part.casefold() in PRIVATE for part in relative.parts) and
                original.suffix.casefold() not in ('.raw', '.gci') and original.name not in PRIVATE_RECORDS,
                'Private evidence cannot be mounted')
        destination = public / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        # The unchanged portable guest catalog reads the final prepared Depot
        # at its declared location, without gaining an absolute-path escape.
        os.link(depot if original == guest_depot else original, destination)
    verifier = attempt / 'verifier'
    for row in installation(source, harness, expected):
        if row['path'].startswith(('tools/', 'docs/performance/')):
            original = harness / 'payload' / row['path']
            destination = verifier / row['path']
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original, destination)
            require(sha(destination) == row['sha256'], 'Verifier snapshot differs from its immutable manifest')
    def mapped(value):
        return '/proof-inputs/evidence/' + portable(inputs, value).relative_to(source).as_posix()
    final_spec = {'schema': 2, 'build': {key: mapped(value) for key, value in spec['build'].items()},
                  'baseline_report': mapped(spec['baseline_report']), 'online_report': mapped(spec['online_report'])}
    final_spec['build']['depot'] = '/final/' + depot.name
    declaration = attempt / 'final-inputs.json'
    declaration.write_bytes(encoded(final_spec))
    immutable_image = verifier_image(image, remaining())
    require(immutable_image == origin['verifier_image_id'], 'Loaded verifier image differs from the immutable producer')
    container_name = owned_container or 'animaltown-resource-verify-' + uuid.uuid4().hex
    require(re.fullmatch(r'animaltown-resource-verify-[0-9a-f]{32}', container_name), 'Invalid owned verifier container')
    bootstrap = 'import runpy,sys;sys.path.insert(0,sys.argv.pop(1));runpy.run_path(sys.argv.pop(1),run_name="__main__")'
    command = ['docker', 'run', '--rm', '--init', '--name', container_name, '--network', 'none',
               '--mount', 'type=bind,src=' + str(attempt) + ',dst=/proof-inputs,readonly',
               '--mount', 'type=bind,src=' + str(depot) + ',dst=/final/' + depot.name + ',readonly',
               immutable_image, 'python3', '-I', '-B', '-c', bootstrap, '/proof-inputs/verifier/tools',
               '/proof-inputs/verifier/tools/verify-online-resources.py',
               '/proof-inputs/final-inputs.json']
    for key, value in expected.items():
        command += ['--expected-' + key.replace('_', '-'), value]
    result = run_strict(command, container_name, remaining)
    (attempt / 'strict-result.json').write_bytes(result.stdout)
    # Retain only the fixed failure category; arbitrary decoder stderr is not
    # promoted into the public summary or a trusted qualification decision.
    require(result.returncode == 0, 'Actual strict resource verifier failed or is unavailable')
    proof = json_bytes(result.stdout)
    qualified(proof)
    require(all(proof.get('build', {}).get(key) == value for key, value in expected.items()
                if key != 'harness_manifest_sha256') and
            proof['build'].get('harnessManifestSha256') == expected['harness_manifest_sha256'],
            'Strict proof differs from owning source/main/harness')
    require(proof.get('build', {}).get('depotSha256') == asset_set['sha256'][depot.name],
            'Strict proof is not for the final prepared Depot')
    guest_command = list(command)
    at = guest_command.index('/proof-inputs/verifier/tools/verify-online-resources.py')
    guest_command[at] = '/proof-inputs/verifier/tools/verify-online-guests.py'
    guest_command[at + 1] = '/proof-inputs/evidence/' + guest['path'].relative_to(source).as_posix()
    guest_command += ['--expected-camera-fov', str(guest['camera_fov'])]
    guest_result = run_strict(guest_command, container_name, remaining)
    (attempt / 'strict-guest-result.json').write_bytes(guest_result.stdout)
    require(guest_result.returncode == 0, 'Actual strict guest verifier failed or is unavailable')
    guest_proof = json_bytes(guest_result.stdout)
    qualified_guests(guest_proof)
    require(guest_proof.get('build') == proof['build'], 'Strict guest and resource proofs differ from the final prepared build')
    keys = ('case_id', 'mode', 'slot', 'run_id')
    require([{key: row.get(key) for key in keys} for row in guest_proof['cases']] ==
            [{key: row[key] for key in keys} for row in guest['summary']['cases']],
            'Strict guest proof reused or replaced an original case attempt')
    inputs.unchanged()
    guest['inputs'].unchanged()
    require(owning_expected(source, harness, expected['source'], main) == expected and
            object_file(source / 'out/version.json') == version, 'Owning identities changed during strict verification')
    installation(source, harness, expected)
    prepared(source, version, receipt_path)
    for row in original_files:
        require(file_identity(source / row['path'], source) == row, 'Original producer artifact changed during verification')
    remaining()
    external = {'schema': 1, 'kind': KIND, 'expected': expected,
                'prepared_receipt_sha256': sha(receipt_path),
                'prepared_asset_set_sha256': hashlib.sha256(encoded(asset_set)).hexdigest(),
                'capture_sha256': summary['capture_sha256'], 'verifier_image': immutable_image,
                'guest_capture_sha256': guest['summary']['capture_digest'],
                'strict_guest_proof_sha256': sha(attempt / 'strict-guest-result.json'),
                'strict_proof_sha256': sha(attempt / 'strict-result.json'),
                'final_inputs_sha256': sha(declaration), 'physical_hardware': False,
                'producer_artifact': origin, 'original_files': original_files}
    (attempt / 'release-proof.json').write_bytes(encoded(external))
    return attempt / 'release-proof.json'


def recheck(source, receipt_path, proof_path, expected_proof_sha256):
    """Rehash before each release operation after the caller's fresh verify.

    This does not grant acceptance by itself. The publisher obtains this path
    and digest only from its own preceding actual strict-verifier invocation.
    """
    source, proof_path = Path(source).resolve(), Path(proof_path).resolve()
    require(HEX64.fullmatch(expected_proof_sha256 or '') and sha(proof_path) == expected_proof_sha256,
            'Fresh resource proof changed before publication')
    proof = object_file(proof_path)
    require(proof.get('schema') == 1 and proof.get('kind') == KIND and
            proof_path.parent.parent == source / 'out/releases' / object_file(source / 'out/version.json')['tag'] / 'resource-proof' and
            re.fullmatch(r'[0-9a-f]{32}', proof_path.parent.name), 'Resource proof has an invalid owning path')
    require(subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip() == proof['expected']['source'],
            'Owning source changed after resource verification')
    version = object_file(source / 'out/version.json')
    harness = source / 'out/validation/repository'
    require(owning_expected(source, harness, proof['expected']['source'], proof['expected']['main']) == proof['expected'],
            'Owning identities changed after strict verification')
    installation(source, harness, proof['expected'])
    for row in proof['original_files']:
        require(file_identity(source / publication_path(row['path']), source) == row,
                'Original artifact file identity changed after verification')
    _, asset_set = prepared(source, version, receipt_path)
    require(proof['prepared_receipt_sha256'] == sha(receipt_path) and
            proof['prepared_asset_set_sha256'] == hashlib.sha256(encoded(asset_set)).hexdigest() and
            proof['strict_proof_sha256'] == sha(proof_path.with_name('strict-result.json')) and
            proof['strict_guest_proof_sha256'] == sha(proof_path.with_name('strict-guest-result.json')) and
            proof['final_inputs_sha256'] == sha(proof_path.with_name('final-inputs.json')),
            'Prepared bytes or strict evidence changed after verification')
    return asset_set


def publication_path(value):
    require(type(value) is str and value.isascii() and all(32 <= ord(char) < 127 for char in value) and
            value.startswith('out/') and '\\' not in value and ':' not in value and
            all(part not in ('', '.', '..') for part in value.split('/')) and
            not value.startswith('out/validation/repository/') and
            not any(part.casefold() in PRIVATE or part == '.git' for part in value.split('/')) and
            Path(value).suffix.casefold() not in ('.raw', '.gci') and Path(value).name not in PRIVATE_RECORDS,
            'Publication transport may contain only explicit public out files')
    return value


def archive_inventory(archive):
    entries = archive.infolist()
    names = {}
    for row in entries:
        name = row.filename.rstrip('/') if row.is_dir() else row.filename
        require(name and name.isascii() and all(32 <= ord(char) < 127 for char in name) and
                '\\' not in name and ':' not in name and not name.startswith('/') and
                all(part not in ('', '.', '..') for part in name.split('/')) and
                name.casefold() not in names and (row.external_attr >> 16) & 0xf000 != 0xa000 and not row.flag_bits & 1,
                'Unsafe, duplicate, linked or encrypted publication archive entry')
        names[name.casefold()] = row
    metadata = names.get('publication-context.json')
    require(metadata is not None and not metadata.is_dir() and metadata.file_size <= 1024 * 1024,
            'Missing bounded publication transport context')
    metadata_bytes = archive.read(metadata)
    context = json_bytes(metadata_bytes)
    require(type(context) is dict and type(context.get('schema')) is int and context.get('schema') == 2 and context.get('kind') == KIND and
            set(context) == {'schema', 'kind', 'qualification_decision', 'expected', 'version', 'tag',
                             'resource_inputs', 'guest_inputs', 'prepared_receipt', 'verifier_image', 'files'} and
            context.get('qualification_decision') == 'not-evaluated' and
            type(context.get('files')) is list and context['files'], 'Unknown publication transport context')
    image = context['verifier_image']
    require(type(image) is dict and image.get('file') == 'verifier/dolphin-image.tar' and
            type(image.get('bytes')) is int and image['bytes'] > 0 and HEX64.fullmatch(image.get('sha256', '')),
            'Malformed verifier transport record')
    wanted = {'publication-context.json': (metadata.file_size, hashlib.sha256(metadata_bytes).hexdigest()),
              image['file']: (image['bytes'], image['sha256'])}
    folded = {name.casefold() for name in wanted}
    for row in context['files']:
        require(type(row) is dict and set(row) == {'path', 'bytes', 'sha256'} and
                type(row['bytes']) is int and row['bytes'] >= 0 and HEX64.fullmatch(row['sha256']),
                'Malformed publication archive inventory')
        name = 'files/' + publication_path(row['path'])
        require(name.casefold() not in folded, 'Duplicate publication archive inventory')
        folded.add(name.casefold())
        wanted[name] = (row['bytes'], row['sha256'])
    require({row.filename for row in entries if not row.is_dir()} == set(wanted),
            'Publication archive contains undeclared or missing files')
    require(all(any(name.startswith(row.filename) for name in wanted) for row in entries if row.is_dir()),
            'Publication archive contains an undeclared directory')
    for name, (size, _) in wanted.items():
        require(archive.getinfo(name).file_size == size, 'Publication archive declared length differs')
    for key in ('resource_inputs', 'guest_inputs', 'prepared_receipt'):
        require('files/' + publication_path(context[key]) in wanted,
                'Publication context names an undeclared graph or receipt')
    return context, wanted, sum(row.file_size for row in entries if not row.is_dir())


def file_identity(path, source):
    path = Path(path)
    require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(source),
            'Original artifact file is missing or linked')
    info = path.stat()
    return {'path': path.relative_to(source).as_posix(), 'device': info.st_dev, 'inode': info.st_ino,
            'bytes': info.st_size, 'mtime_ns': info.st_mtime_ns}


class NoArtifactRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, target):
        return None  # The host token never follows an artifact metadata redirect.


def artifact_metadata(artifact_id, timeout):
    require(re.fullmatch(r'[1-9][0-9]*', str(artifact_id)), 'Malformed producer artifact identity')
    began = time.monotonic()
    def left():
        value = timeout - (time.monotonic() - began)
        require(value > 0, 'Artifact provenance request exceeded its remaining budget')
        return value
    token = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    if not token:
        try:
            token = subprocess.check_output(['gh', 'auth', 'token', '--hostname', 'github.com'], text=True, stderr=subprocess.DEVNULL, timeout=left()).strip()
        except (OSError, subprocess.SubprocessError):
            token = None
    headers = {'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28',
               'User-Agent': 'AnimalTown-resource-publication'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    request = urllib.request.Request('https://api.github.com/repos/capz/AnimalTown/actions/artifacts/' + str(artifact_id), headers=headers)
    with urllib.request.build_opener(NoArtifactRedirect()).open(request, timeout=left()) as response:
        require(response.status == 200, 'Producer artifact metadata is unavailable')
        data = response.read(1024 * 1024 + 1)
    left()
    require(len(data) <= 1024 * 1024, 'Oversized producer artifact metadata')
    return json_bytes(data)


def retain_origin(source, archive_path, artifact_id, artifact_sha256, producer_run_id, context):
    require(re.fullmatch(r'[1-9][0-9]*', str(artifact_id)) and re.fullmatch(r'[1-9][0-9]*', str(producer_run_id)) and
            HEX64.fullmatch(artifact_sha256 or ''), 'Explicit producer artifact ID/digest/run are required')
    archive_path = Path(archive_path).resolve()
    require(sha(archive_path) == artifact_sha256, 'Original producer artifact archive changed')
    with zipfile.ZipFile(archive_path) as archive:
        original, _, _ = archive_inventory(archive)
        require(original == context, 'Quarantine differs from the original producer archive')
    parent = source / 'out/resource-publication' / (str(artifact_id) + '-' + artifact_sha256[:12])
    require(parent.resolve().is_relative_to(source) and not any(path.is_symlink() for path in (parent, *parent.parents) if path != source),
            'Producer archive retention contains an escaped or linked directory')
    parent.mkdir(parents=True, exist_ok=True)
    retained = parent / 'producer.zip'
    if retained.exists():
        require(not retained.is_symlink() and sha(retained) == artifact_sha256, 'Existing original artifact bytes differ')
    else:
        os.link(archive_path, retained)
    record = {'schema': 1, 'kind': KIND, 'artifact_id': int(artifact_id), 'artifact_sha256': artifact_sha256,
              'producer_run_id': int(producer_run_id), 'archive': retained.relative_to(source).as_posix(),
              'context_sha256': hashlib.sha256(encoded(context)).hexdigest()}
    locator = parent / 'origin.json'
    require(not locator.is_symlink(), 'Producer artifact locator is a link')
    if locator.exists():
        require(locator.read_bytes() == encoded(record), 'Existing producer artifact locator differs')
    else:
        locator.write_bytes(encoded(record))
    return locator.relative_to(source).as_posix()


def verify_origin(source, expected, version, specification, receipt, binding, remaining, guest_specification=None):
    binding = Path(binding)
    if not binding.is_absolute():
        binding = source / binding
    require(binding.resolve().is_relative_to(source / 'out/resource-publication'),
            'Restore the explicit immutable producer artifact before publication')
    record = object_file(binding)
    require(type(record) is dict and set(record) == {'schema', 'kind', 'artifact_id', 'artifact_sha256', 'producer_run_id',
                                                    'archive', 'context_sha256'} and
            record['schema'] == 1 and record['kind'] == KIND and type(record['artifact_id']) is int and
            record['artifact_id'] > 0 and type(record['producer_run_id']) is int and record['producer_run_id'] > 0 and
            HEX64.fullmatch(record['artifact_sha256']) and HEX64.fullmatch(record['context_sha256']),
            'Unknown producer artifact locator')
    archive_path = source / publication_path(record['archive'])
    require(archive_path == binding.parent / 'producer.zip' and
            binding.parent.name == str(record['artifact_id']) + '-' + record['artifact_sha256'][:12],
            'Producer artifact locator has the wrong owning path')
    require(sha(archive_path, remaining) == record['artifact_sha256'], 'Retained producer archive changed')
    metadata = artifact_metadata(record['artifact_id'], remaining())
    require(type(metadata) is dict and type(metadata.get('workflow_run')) is dict,
            'Unknown producer artifact metadata')
    run = metadata.get('workflow_run', {})
    require(type(metadata.get('id')) is int and type(run.get('id')) is int and
            metadata.get('id') == record['artifact_id'] and metadata.get('expired') is False and
            metadata.get('digest') == 'sha256:' + record['artifact_sha256'] and
            metadata.get('size_in_bytes') == archive_path.stat().st_size and run.get('id') == record['producer_run_id'] and
            run.get('head_sha') == expected['source'],
            'Producer artifact is expired or differs from owning source/run/archive')
    identities = [file_identity(archive_path, source), file_identity(binding, source)]
    with zipfile.ZipFile(archive_path) as archive:
        context, inventory, _ = archive_inventory(archive)
        require(hashlib.sha256(encoded(context)).hexdigest() == record['context_sha256'] and context['expected'] == expected and
                context['version'] == version['version'] and context['tag'] == version['tag'] and
                source / context['resource_inputs'] == owning_path(source, specification) and
                guest_specification and source / context['guest_inputs'] == owning_path(source, guest_specification) and
                source / context['prepared_receipt'] == owning_path(source, receipt),
                'Producer artifact does not own this exact graph and final prepared set')
        for name, (size, fingerprint) in inventory.items():
            value = hashlib.sha256()
            count = 0
            with archive.open(name) as stream:
                while block := stream.read(1024 * 1024):
                    remaining()
                    count += len(block)
                    value.update(block)
            require(count == size and value.hexdigest() == fingerprint, 'Original artifact inventory changed')
            if name.startswith('files/'):
                path = source / publication_path(name[6:])
                require(path.stat().st_size == size and sha(path, remaining) == fingerprint,
                        'Restored public graph differs from its immutable producer artifact')
                identities.append(file_identity(path, source))
    return {'id': record['artifact_id'], 'sha256': record['artifact_sha256'], 'run_id': record['producer_run_id'],
            'context_sha256': record['context_sha256'], 'inventory_sha256': hashlib.sha256(encoded(context['files'])).hexdigest(),
            'verifier_image_id': context['verifier_image']['id']}, identities


def unpack_publication(archive_path, expected_sha256, bundle, maximum_bytes):
    archive_path, bundle = Path(archive_path).resolve(), Path(bundle).resolve()
    require(HEX64.fullmatch(expected_sha256 or '') and sha(archive_path) == expected_sha256,
            'Downloaded artifact differs from immutable producer archive digest')
    require(type(maximum_bytes) is int and maximum_bytes > 0 and not bundle.exists(),
            'Supply a measured transport byte budget and a fresh quarantine')
    with zipfile.ZipFile(archive_path) as archive:
        _, wanted, total = archive_inventory(archive)
        require(total <= maximum_bytes and bundle.parent.is_dir() and shutil.disk_usage(bundle.parent).free >= total,
                'Publication transport exceeds its caller-owned disk budget or available space')
        bundle.mkdir()
        for name, (size, fingerprint) in wanted.items():
            target = bundle / name
            target.parent.mkdir(parents=True, exist_ok=True)
            hasher = hashlib.sha256()
            count = 0
            with archive.open(name) as incoming, target.open('xb') as outgoing:
                while block := incoming.read(65536):
                    count += len(block)
                    require(count <= size, 'Publication extraction exceeded declared length')
                    hasher.update(block)
                    outgoing.write(block)
            require(count == size and hasher.hexdigest() == fingerprint, 'Publication archive file changed')
    return bundle


def export_publication(source, harness, main, specification, receipt_path, image_archive, image_id, output, guest_specification=None):
    source, expected, version, spec, inputs, summary = graph(source, harness, main, specification)
    paths, _ = prepared(source, version, receipt_path)
    guest = guest_graph(source, expected, version, guest_specification)
    require(guest['summary']['owning']['isoSha256'] == summary['isoSha256'], 'Guest and resource captures used different console images')
    require(re.fullmatch(r'sha256:[0-9a-f]{64}', image_id), 'Malformed frozen verifier image identity')
    image_archive, output = Path(image_archive).resolve(), Path(output).resolve()
    require(image_archive.is_file() and not image_archive.is_symlink() and image_archive.stat().st_size > 0,
            'Missing owned verifier image archive')
    require(not output.exists(), 'Publication transport attempts cannot be reused')
    # This is a closed transport declaration, not a qualification result. The
    # consumer recomputes strict proof after restoring the exact final assets.
    selected = set(paths + [owning_path(source, receipt_path), owning_path(source, specification)])
    selected.update(Path(path) for path in inputs.files)
    selected.add(guest['path'])
    selected.update(Path(path) for path in guest['inputs'].files)
    selected.update(source / path for path in ('out/version.json', 'out/version-context.json',
                    'out/validation-plan.json', 'out/build-revisions.txt', 'out/server/BUILD.txt'))
    selected.update(path for path in (source / 'out/tools-published-binaries').rglob('*') if path.is_file())
    output.mkdir(parents=True)
    rows = []
    for path in sorted(selected):
        require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(source),
                'Transport file is missing, linked or outside its owning source')
        relative = publication_path(path.relative_to(source).as_posix())
        destination = output / 'files' / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.link(path, destination)
        rows.append({'path': relative, 'bytes': path.stat().st_size, 'sha256': sha(path)})
    verifier = output / 'verifier/dolphin-image.tar'
    verifier.parent.mkdir()
    os.link(image_archive, verifier)
    context = {'schema': 2, 'kind': KIND, 'qualification_decision': 'not-evaluated',
               'expected': expected, 'version': version['version'], 'tag': version['tag'],
               'resource_inputs': publication_path(owning_path(source, specification).relative_to(source).as_posix()),
               'guest_inputs': publication_path(guest['path'].relative_to(source).as_posix()),
               'prepared_receipt': publication_path(owning_path(source, receipt_path).relative_to(source).as_posix()),
               'verifier_image': {'file': 'verifier/dolphin-image.tar', 'id': image_id,
                                  'bytes': image_archive.stat().st_size, 'sha256': sha(image_archive)},
               'files': rows}
    (output / 'publication-context.json').write_bytes(encoded(context))
    require(owning_expected(source, Path(harness).resolve(), expected['source'], main) == expected and
            object_file(source / 'out/version.json') == version, 'Owning identities changed during transport export')
    installation(source, Path(harness).resolve(), expected)
    inputs.unchanged()
    guest['inputs'].unchanged()
    prepared(source, version, receipt_path)
    return output / 'publication-context.json'


def restore_publication(source, harness, main, bundle, expected_source, expected_tag, expected_image_id,
                        artifact_archive, artifact_id, artifact_sha256, producer_run_id, github_output=None):
    source, harness, bundle = Path(source).resolve(), Path(harness).resolve(), Path(bundle).resolve()
    expected = owning_expected(source, harness, expected_source, main)
    context = object_file(bundle / 'publication-context.json')
    require(type(context) is dict and set(context) == {'schema', 'kind', 'qualification_decision', 'expected', 'version',
                'tag', 'resource_inputs', 'guest_inputs', 'prepared_receipt', 'verifier_image', 'files'} and
            context['schema'] == 2 and type(context['schema']) is int and context['kind'] == KIND and
            context['qualification_decision'] == 'not-evaluated' and context['expected'] == expected and
            context['tag'] == expected_tag and type(context['version']) is str and
            expected_tag == 'v' + context['version'], 'Publication transport differs from trusted owning identities')
    image = context['verifier_image']
    require(type(image) is dict and set(image) == {'file', 'id', 'bytes', 'sha256'} and
            image['file'] == 'verifier/dolphin-image.tar' and image['id'] == expected_image_id and
            re.fullmatch(r'sha256:[0-9a-f]{64}', expected_image_id), 'Publication verifier image differs from producer identity')
    allowed = {'publication-context.json', image['file']}
    rows = context['files']
    require(type(rows) is list and rows, 'Publication transport has no explicit inventory')
    names = set()
    for row in rows:
        require(type(row) is dict and set(row) == {'path', 'bytes', 'sha256'} and
                type(row['bytes']) is int and row['bytes'] >= 0 and HEX64.fullmatch(row['sha256']),
                'Malformed publication file inventory')
        relative = publication_path(row['path'])
        require(relative.casefold() not in names, 'Duplicate publication transport path')
        names.add(relative.casefold())
        allowed.add('files/' + relative)
    for key in ('resource_inputs', 'guest_inputs', 'prepared_receipt'):
        require('files/' + publication_path(context[key]) in allowed, 'Publication context names an undeclared file')
    actual = set()
    for path in bundle.rglob('*'):
        require(not path.is_symlink(), 'Publication transport contains a link')
        if path.is_file():
            actual.add(path.relative_to(bundle).as_posix())
    require(actual == allowed, 'Publication transport has missing or undeclared payload')
    image_path = bundle / image['file']
    require(type(image['bytes']) is int and image['bytes'] > 0 and HEX64.fullmatch(image['sha256']) and
            image_path.stat().st_size == image['bytes'] and sha(image_path) == image['sha256'],
            'Publication verifier archive changed')
    archived_version = object_file(bundle / 'files/out/version.json')
    require(archived_version.get('commit') == expected_source and archived_version.get('mainCommit') == main and
            archived_version.get('version') == context['version'] and archived_version.get('tag') == expected_tag,
            'Transported build version differs from owning context')
    # Validate all bytes/destinations before the first installation. Existing
    # files may be identical; no artifact can replace a different local file.
    operations = []
    for row in rows:
        original, destination = bundle / 'files' / row['path'], source / row['path']
        require(original.stat().st_size == row['bytes'] and sha(original) == row['sha256'],
                'Publication transport file changed')
        for parent in (destination, *destination.parents):
            require(not parent.is_symlink(), 'Publication restoration contains a link')
            if parent == source:
                break
        require(destination.resolve().is_relative_to(source), 'Publication restoration escapes its owning source')
        require(not destination.exists() or destination.is_file() and sha(destination) == row['sha256'],
                'Publication restoration would overwrite different local bytes')
        operations.append((original, destination))
    prepared(bundle / 'files', archived_version, bundle / 'files' / context['prepared_receipt'])
    publication_binding = retain_origin(source, artifact_archive, artifact_id, artifact_sha256, producer_run_id, context)
    for original, destination in operations:
        if not destination.exists():
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.link(original, destination)
    version = object_file(source / 'out/version.json')
    require(version.get('commit') == expected_source and version.get('mainCommit') == main and
            version.get('version') == context['version'] and version.get('tag') == expected_tag,
            'Restored build version differs from owning context')
    prepared(source, version, source / context['prepared_receipt'])
    installation(source, harness, expected)
    result = {'resource_inputs': context['resource_inputs'], 'guest_inputs': context['guest_inputs'], 'prepared_receipt': context['prepared_receipt'],
              'verifier_image_archive': str(image_path), 'verifier_image_id': expected_image_id,
              'publication_binding': publication_binding}
    if github_output:
        with Path(github_output).open('a', encoding='utf-8', newline='\n') as stream:
            for key, value in result.items():
                require('\n' not in value and '\r' not in value, 'Invalid publication workflow output')
                stream.write(key + '=' + value + '\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    for operation in ('summary', 'guest-summary', 'verify'):
        command = sub.add_parser(operation)
        for name in ('source-root', 'harness-root', 'main-commit', 'inputs'):
            command.add_argument('--' + name, required=True)
        if operation != 'summary':
            command.add_argument('--guest-inputs', required=True)
        if operation in ('summary', 'guest-summary'):
            command.add_argument('--output', type=Path, required=True)
            if operation == 'guest-summary':
                command.add_argument('--public-preview-directory', type=Path,
                                     help='Copy fixed original guest JSON/settled PNG previews before final packaging; NONQUALIFYING')
        else:
            command.add_argument('--prepared-receipt', type=Path, required=True)
            command.add_argument('--verifier-image', default='animaltown-dolphin-test')
            command.add_argument('--maximum-verification-seconds', type=int, required=True)
            command.add_argument('--publication-binding', required=True)
            command.add_argument('--owned-container-name')
    command = sub.add_parser('assert')
    for name in ('source-root', 'prepared-receipt', 'proof', 'expected-proof-sha256'):
        command.add_argument('--' + name, required=True)
    command = sub.add_parser('export')
    for name in ('source-root', 'harness-root', 'main-commit', 'inputs', 'guest-inputs', 'prepared-receipt',
                 'verifier-image-archive', 'verifier-image-id', 'output-root'):
        command.add_argument('--' + name, required=True)
    command = sub.add_parser('unpack')
    for name in ('archive', 'expected-archive-sha256', 'bundle-root'):
        command.add_argument('--' + name, required=True)
    command.add_argument('--maximum-extracted-bytes', required=True, type=int)
    command = sub.add_parser('restore')
    for name in ('source-root', 'harness-root', 'main-commit', 'bundle-root', 'expected-source', 'expected-tag',
                 'expected-verifier-image-id', 'artifact-archive', 'artifact-id', 'artifact-sha256', 'producer-run-id'):
        command.add_argument('--' + name, required=True)
    command.add_argument('--github-output')
    args = parser.parse_args()
    try:
        if args.operation == 'assert':
            recheck(args.source_root, args.prepared_receipt, args.proof, args.expected_proof_sha256)
        elif args.operation == 'export':
            print(export_publication(args.source_root, args.harness_root, args.main_commit, args.inputs,
                                     args.prepared_receipt, args.verifier_image_archive, args.verifier_image_id, args.output_root, args.guest_inputs))
        elif args.operation == 'unpack':
            print(unpack_publication(args.archive, args.expected_archive_sha256, args.bundle_root, args.maximum_extracted_bytes))
        elif args.operation == 'restore':
            print(json.dumps(restore_publication(args.source_root, args.harness_root, args.main_commit, args.bundle_root,
                                                args.expected_source, args.expected_tag, args.expected_verifier_image_id,
                                                args.artifact_archive, args.artifact_id, args.artifact_sha256, args.producer_run_id,
                                                args.github_output), sort_keys=True))
        elif args.operation == 'summary':
            common = (args.source_root, args.harness_root, args.main_commit, args.inputs)
            summarize(*common, args.output)
        elif args.operation == 'guest-summary':
            summarize_guests(args.source_root, args.harness_root, args.main_commit, args.inputs, args.guest_inputs,
                             args.output, args.public_preview_directory)
        else:
            common = (args.source_root, args.harness_root, args.main_commit, args.inputs)
            print(verify(*common, args.prepared_receipt, args.verifier_image, args.maximum_verification_seconds, args.publication_binding, args.owned_container_name, args.guest_inputs))
        return 0
    except (EvidenceError, ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
        print('Resource release refused: ' + type(error).__name__, file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
