"""Audit a development collector/export graph without qualifying resources.

This deliberately does not call the full-plan comparator, pool percentiles or
promote development samples. Successful auditing proves only that the supplied
files retain their original build, source, recording and public card relations.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid

import resource_sessions as S
from resource_provenance import Inputs, schema, verify_build
from resource_video import VideoIndex, video_frames
from resource_join import native_text, reference
from resource_windows import GROUPS, SETUP, require, validate_window

KIND = 'animaltown-resource-development-pilot'
BUILD_FIELDS = {'version', 'iso', 'nkit_receipt', 'depot', 'revisions',
                'depot_build_receipt', 'package_lock', 'sdk_package',
                'engine_package', 'sdk_config', 'validation_lock',
                'validation_receipt', 'validation_manifest'}
DEVELOPMENT_PLAN = {
    'id': 'dense-winter-development-v1', 'segment_guest_seconds': None,
    'steady_segments': 1, 'extended_segments': 1, 'steady_windows': 3,
    'steady_intervals': 600, 'extended_intervals': 3600,
    'full_qualification_steady_intervals': 6000,
    'full_qualification_extended_intervals': 36000,
    'custom_rtc': False, 'ai_frozen': False,
}


class AuditInputs(Inputs):
    """Existing readers may compute absolute paths, but never leave this pair."""
    def __init__(self, base, root, shared=None):
        super().__init__(base)
        self.root = root
        if shared is not None:
            self.files, self.snapshots = shared.files, shared.snapshots

    def path(self, value):
        require(type(value) is str and value, 'Malformed pilot evidence path')
        candidate = self.base / value
        # Inspect raw components before abspath collapses `link/..`. Opening
        # that spelling follows the link first; lexical normalization must not
        # silently reinterpret the producer's path as another file.
        cursor = Path(candidate.anchor)
        for component in candidate.parts[1:]:
            if component == '..':
                require(cursor.is_dir(), 'Pilot evidence has an invalid parent component')
                cursor = cursor.parent
            else:
                cursor = cursor / component
            require(not cursor.is_symlink(), 'Pilot evidence contains a symlink')
        lexical = Path(os.path.abspath(candidate))
        require(lexical.is_relative_to(self.root), 'Pilot evidence path escapes its pair')
        for part in (lexical, *lexical.parents):
            require(not part.is_symlink(), 'Pilot evidence contains a symlink')
            if part == self.root:
                break
        path = lexical.resolve()
        require(path.is_relative_to(self.root) and path.is_file(),
                'Missing or escaped pilot evidence file: ' + lexical.name)
        return path


def _digest(value):
    digest = hashlib.sha256()
    encoder = json.JSONEncoder(sort_keys=True, separators=(',', ':'), allow_nan=False)
    for part in encoder.iterencode(value):
        digest.update(part.encode('utf-8'))
    return digest.hexdigest()


def _semantic(value, recordings):
    """Retain file content identities and original cursors, not relocation text."""
    if isinstance(value, list):
        return [_semantic(item, recordings) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if key in ('receipt', 'build_receipt') and isinstance(item, str):
            continue
        if key == 'file':
            if 'sha256' in value:
                continue
            name = Path(item.replace('\\', '/')).name
            require(name in recordings, 'Original video cursor has an unknown recording')
            result['recording_sha256'] = recordings[name]
        else:
            result[key] = _semantic(item, recordings)
    return result


def _embedded(inputs, value, index, trail=()):
    """Check every explicit reference/cursor, including unused extra claims."""
    if isinstance(value, list):
        for at, item in enumerate(value):
            _embedded(inputs, item, index, trail + (at,))
    elif isinstance(value, dict):
        # Only the owning fixture's prepared filenames use its separate
        # role/records resolution. A similarly named extra field is ordinary
        # explicit evidence and cannot hide an unchecked reference.
        if trail[:2] != ('fixture', 'initial_records') and 'file' in value and 'sha256' in value:
            reference(inputs, value, allow_empty=True)
        if set(value) == {'vi_frames', 'presentations', 'last_presentation'}:
            index.cursor(value)
        if isinstance(value.get('receipt'), str):
            reference(inputs, {'file': value['receipt'], 'sha256': value['sha256']})
        for key, item in value.items():
            if key == 'build_receipt' and isinstance(item, str):
                inputs.json(item)
            _embedded(inputs, item, index, trail + (key,))


def _rss_bytes():
    try:
        import resource
        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(value if sys.platform == 'darwin' else value * 1024)
    except (ImportError, AttributeError):
        return None


def _order(windows, role):
    prefix = ['cold-rooms'] if role == 'baseline' else [
        'pairing', 'maximum-sync', 'wss-setup', 'cold-rooms', 'reconnect']
    require([row['name'] for row in windows if row['name'] not in ('positioning', 'renewal')]
            == prefix + list(GROUPS), 'Development capture plan was omitted, repeated or reordered')
    for at, row in enumerate(windows):
        if row['name'] == 'positioning':
            require(at > 0 and at + 1 < len(windows) and
                    windows[at-1]['name'] in ('reconnect', 'renewal') and
                    windows[at+1]['name'] in GROUPS, 'Unrelated development positioning capture')
        if row['name'] == 'renewal':
            require(role == 'online' and at > 0 and windows[at-1]['name'] in GROUPS + ('reconnect',) and
                    at + 1 < len(windows) and windows[at+1]['name'] == 'positioning',
                    'Development renewal lacks its ordinary preparation relationship')


def _run(inputs, path, role, build):
    report_path = inputs.path(str(path))
    local = AuditInputs(report_path.parent, inputs.root, inputs)
    run = local.json(str(report_path), 32 * 1024 * 1024)
    require(schema(run, 1) and run.get('producer') == 'animaltown-resource-target' and
            run.get('role') == role and run.get('physical_hardware') is False and
            run.get('qualification_decision') == 'not-evaluated' and 'passed' not in run and
            not run.get('failure_kind') and run.get('profile') == 'development' and
            run.get('plan') == DEVELOPMENT_PLAN, 'Not an intact nonqualifying development collector report')
    require(type(run.get('run_id')) is str and str(uuid.UUID(run['run_id'])) == run['run_id'],
            'Malformed development run identity')
    image = reference(local, run['artifacts']['iso'])
    require(local.hash(str(image)).hex() == build['isoSha256'], 'Pilot ran a different packaged ISO')
    receipt = local.json(run['artifacts']['build_receipt'])
    require(schema(receipt, 1) and receipt.get('commit') == build['source'] and
            all(receipt.get(key) == build[key] for key in ('version', 'tag', 'isoName', 'isoSha256')),
            'Pilot build receipt differs from the original build')
    prepared = S.fixture(local, run, role)
    configs = S.configurations(local, run)
    text = native_text(local, run)
    require(not re.search(r'ANIMALTOWN ONLINE (LINK|FLOW|RETURN|PUBLICATION|DOWNLOAD) FAILED', text),
            'Original source reported a failed required operation')
    proof = S.card(local, run, prepared, text, role)
    for row in run['recordings']:
        reference(local, row)
    beginning = time.monotonic()
    video = video_frames(local, run['recordings'])
    decode_seconds = time.monotonic() - beginning
    index = VideoIndex(video)
    _embedded(local, run, index)
    rows=run['windows']
    windows=S.verify_observations(local,run,index,role,build,prepared,text,proof,development=True)
    _order(windows,role)
    recording_ids = {Path(row['file']).name: row['sha256'] for row in run['recordings']}
    video_identity = video
    semantic = {'run_id': run['run_id'], 'profile': run['profile'], 'plan': run['plan'], 'configurations': configs,
                'fixture_sha256': run['fixture']['receipt']['sha256'],
                'canonical_sha256': run['fixture']['canonical']['sha256'], 'card': proof,
                'native_text_sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
                'windows': [{'summary':value['qualified'], 'collector':row} for value, row in zip(windows, rows)],
                'actions': run['actions'],
                'companion_commands': run.get('companion_commands', []),
                'recordings': run['recordings'], 'video_digest': _digest(_semantic(video_identity, recording_ids))}
    stats = {'windows': len(windows), 'source_scene_frames': sum(value['qualified']['observations']['scene_frames'] for value in windows),
             'source_elapsed_us': sum(value['end_us'] - value['start_us'] for value in windows),
             'vi_frames': video['total_vi'], 'presentations': len(video['locations']),
             'avi_bytes': sum(row['bytes'] for row in run['recordings']),
             'decode_wall_seconds': decode_seconds, 'max_rss_bytes': _rss_bytes(),
             'rss_scope': 'Audit Python process high water; decoder child not measured',
             'window_measurements': [
                 {'name': value['name'], 'source_elapsed_us': value['end_us'] - value['start_us'],
                  'scene_frames': value['qualified']['observations']['scene_frames'],
                  'valid_intervals': value['qualified']['summary']['valid_intervals'],
                  'recording_presentations': value['video_bounds'][1] - value['video_bounds'][0],
                  'recording_vi_frames': row['recording_end']['vi_frames'] - row['recording_start']['vi_frames'],
                  'observer_presentations': len(value['intervals'])+1}
                 for value, row in zip(windows, rows)]}
    return _semantic(semantic, recording_ids), stats, windows


def audit_pair(context, evidence_root, report_paths):
    """Raise on an incomplete graph; return a NONQUALIFYING semantic receipt."""
    root = Path(evidence_root).resolve()
    require(root.is_dir() and schema(context, 1) and context.get('kind') == KIND and
            context.get('profile') == 'development', 'Wrong development audit context')
    require(type(context.get('build')) is dict and set(context['build']) == BUILD_FIELDS and
            type(context.get('expected')) is dict and set(context['expected']) ==
            {'source', 'main', 'harness', 'harness_manifest_sha256'}, 'Incomplete development build context')
    require(type(report_paths) is dict and set(report_paths) == {'baseline', 'online'},
            'Both explicit development reports are required')
    inputs = AuditInputs(root, root)
    for value in context['build'].values():
        require(type(value) is str and not Path(value).is_absolute(), 'Build context paths must remain relative')
        inputs.path(value)
    build = verify_build(inputs, context['build'], context['expected'])
    semantic, stats, windows = {}, {}, {}
    for role in ('baseline', 'online'):
        semantic[role], stats[role], windows[role] = _run(inputs, report_paths[role], role, build)
    baseline, online = semantic['baseline'], semantic['online']
    require(baseline['run_id'] != online['run_id'] and baseline['fixture_sha256'] == online['fixture_sha256'] and
            baseline['canonical_sha256'] == online['canonical_sha256'] and baseline['configurations'] == online['configurations'],
            'Development roles reused an identity or changed the matched inputs/configurations')
    all_windows = windows['baseline'] + windows['online']
    require(len({value['session'] for value in all_windows}) == len(all_windows), 'Development capture identity was reused')
    require(len({value['qualified']['summary']['declared_retraces_per_presentation'] for value in all_windows}) == 1,
            'Development roles changed the declared presentation cadence')
    inputs.unchanged()
    return {'schema': 1, 'kind': KIND, 'profile': 'development', 'audit_complete': True,
            'qualification_decision': 'not-evaluated', 'qualification_provenance_verified': False,
            'physical_hardware': False, 'scope': 'Development evidence integrity only; no full-plan or performance qualification',
            'semantic_digest': _digest({'build': build, 'roles': semantic}), 'roles': stats}
