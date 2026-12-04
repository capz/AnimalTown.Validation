"""Verify original console-guest evidence, not editable success summaries.

Private cards are witnessed by the pinned C# process before cleanup. Native
markers are explicitly derived public records; no execution signature or raw
private-log audit is invented here. A component predicate is not qualification.
"""
import configparser
import hashlib
import math
from pathlib import Path
import re
import subprocess
import uuid

from profile_wire import qualification_log_packet, QualificationError
from resource_join import actions, frozen_window, packet_ack
from resource_provenance import (Inputs, EvidenceError, HEX40, HEX64, CONFIG_NAMES,
                                capture, config_identity, json_bytes, schema,
                                verify_build)
from resource_video import VideoIndex, video_packets
from resource_windows import WindowError, markers, native_marker

MODES = ('guest-return', 'guest-rooms', 'guest-reconnect')
CASES = tuple((mode, slot) for mode in MODES for slot in ('A', 'B'))
MODULE = 'tools/guest_cases.py'
DERIVATION = 'animaltown-guest-public-native-v1'
BUILD_KEYS = {'version', 'iso', 'nkit_receipt', 'depot', 'revisions',
              'depot_build_receipt', 'package_lock', 'sdk_package', 'engine_package',
              'sdk_config', 'validation_lock', 'validation_receipt', 'validation_manifest'}
RUN_KEYS = {'schema', 'kind', 'run_id', 'mode', 'slot', 'selected_profile', 'local_slot',
            'build_receipt', 'dolphin_package', 'fixture_public', 'protocol_status', 'report', 'card_receipt',
            'card_verifier_exit_code', 'shutdown', 'configurations', 'native_markers',
            'marker_derivation', 'recordings', 'controller_journal', 'control_journal',
            'movement', 'return', 'captures', 'reconnect'}
ROOM_STATES = ('outside-before', 'inside-both', 'inside-owner-only',
               'inside-other-guest-only', 'outside-after', 'outside-both')
MASKS = dict(zip(ROOM_STATES, (0, 3, 1, 2, 0, 3)))
SETTLE_SCENES = 100
TOLERANCE = .28  # Existing B5 ordinary waypoint tolerance, not a time budget.
PRIVATE_DIRECTORIES = {'card', 'cards', 'card-a', 'card-b', 'card-records',
                       'records', 'initial-records', 'other-records', 'credentials',
                       'credential', 'secrets', 'tokens', 'oracle', 'oracles'}
PRIVATE_SUFFIXES = {'.raw', '.gci', '.pfx', '.p12', '.key'}


def require(value, message):
    if not value:
        raise EvidenceError(message)


def exact(value, fields, message):
    require(type(value) is dict and set(value) == set(fields), message)


def integer(value, minimum=0):
    return type(value) is int and value >= minimum


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def run_id(value):
    require(type(value) is str and re.fullmatch('[0-9a-f]{32}', value), 'Invalid guest run ID')
    require(uuid.UUID(value).hex == value, 'Invalid guest run ID')
    return value


class GuestInputs(Inputs):
    """Public graph only. Internal absolute paths must first be declared safely."""
    def __init__(self, base):
        super().__init__(Path(base).resolve())
        self.declared = set()

    def path(self, value):
        require(type(value) is str and value, 'Missing guest evidence path')
        raw = Path(value)
        if raw.is_absolute():
            path = raw.resolve()
            require(path in self.declared, 'Undeclared absolute guest evidence path')
            return path
        parts = value.split('/')
        require('\\' not in value and ':' not in value and all(32 <= ord(c) < 127 for c in value) and
                all(part not in ('', '.', '..') for part in parts), 'Nonportable guest evidence path')
        require(not any(part.lower() in PRIVATE_DIRECTORIES or
                        Path(part).suffix.lower() in PRIVATE_SUFFIXES or
                        part.lower().startswith(('private', 'memorycard', '.git', 'at-')) or
                        part.lower().startswith(('animaltown-link', 'animaltown-service', 'animaltown-online'))
                        for part in parts), 'Private data cannot enter a guest evidence graph')
        path = self.base.joinpath(*parts)
        cursor = path
        while cursor != self.base:
            require(not cursor.is_symlink(), 'Linked guest evidence is not an original public file')
            cursor = cursor.parent
        path = path.resolve()
        require(path.is_relative_to(self.base) and path.is_file(), 'Missing or escaping guest evidence file')
        self.declared.add(path)
        return path

    def receipts(self):
        return [{'file': Path(path).relative_to(self.base).as_posix(), **value}
                for path, value in sorted(self.files.items())]


def reference(inputs, row):
    exact(row, ('file', 'bytes', 'sha256'), 'Malformed guest original reference')
    require(type(row['file']) is str and not Path(row['file']).is_absolute() and
            integer(row['bytes'], 1) and type(row['sha256']) is str and HEX64.fullmatch(row['sha256']),
            'Malformed guest original length/hash')
    path = inputs.path(row['file'])
    require(path.stat().st_size == row['bytes'] and inputs.hash(row['file']).hex() == row['sha256'],
            'Guest original bytes differ from their receipt')
    return path


def record(inputs, row, limit=1024 * 1024):
    return inputs.json(str(reference(inputs, row)), limit)


def owning_camera_fov(source_root, source):
    """Trusted caller derives this from owning Git, never from a report field."""
    require(type(source) is str and HEX40.fullmatch(source), 'Invalid owning camera source')
    command = ['git', '-C', str(source_root)]
    head = subprocess.check_output(command + ['rev-parse', 'HEAD'], text=True).strip()
    require(head == source, 'Owning camera checkout differs from the frozen source')
    body = subprocess.check_output(command + ['show', source + ':shared/AnimalTown.Domain/CylinderWorld.cs'], text=True)
    values = re.findall(r'public\s+const\s+float\s+CameraFieldOfView\s*=\s*([0-9]+(?:\.[0-9]+)?)f\s*;', body)
    require(len(values) == 1, 'Unknown owning camera projection expression')
    return float(values[0])


def marker_derivation(manifest):
    rows = [row for row in manifest.get('files', []) if row.get('path') == MODULE]
    require(len(rows) == 1 and HEX64.fullmatch(rows[0].get('sha256', '')),
            'Pinned guest marker producer is missing')
    require(hashlib.sha256(Path(__file__).read_bytes()).hexdigest() == rows[0]['sha256'],
            'Executed guest marker module differs from pinned manifest')
    return {'schema': 1, 'kind': DERIVATION, 'producer': MODULE,
            'producer_sha256': rows[0]['sha256'], 'source': 'source-debug-output',
            'scope': 'derived-allowlisted-markers'}


def native_marker_export(text, manifest):
    """Return canonical allowlisted bytes and an honest pinned derivation label."""
    require(type(text) is str, 'Native marker source must be text')
    result = []
    fixed = re.compile(r'ANIMALTOWN ONLINE (CONNECT BEGIN|RECONNECT BEGIN|WSS BEGIN|WSS READY|WORLD SYNC READY|WORLD EXIT|MENU READY|SYNC BEGIN)\s*$')
    journal = re.compile(r'ANIMALTOWN ONLINE JOURNAL phase ([0-4]) revision ([1-9][0-9]*)\s*$')
    video = re.compile(r'ANIMALTOWN VIDEO ([0-2]) ([01]) output ([1-9][0-9]*)x([1-9][0-9]*)\s*$')
    failure = re.compile(r'ANIMALTOWN ONLINE (LINK|FLOW|RETURN|PUBLICATION|DOWNLOAD) FAILED\b')
    for line in text.splitlines():
        try:
            packet = qualification_log_packet(line)
        except QualificationError as error:
            raise EvidenceError('Malformed source qualification packet') from error
        if packet is not None:
            result.append('ANIMALTOWN QUALIFICATION PACKET ' + ' '.join(f'{word:04x}' for word in packet))
            continue
        found = False
        for marker, count in (('ANIMALTOWN QUALIFICATION START', 4), ('ANIMALTOWN QUALIFICATION EVENT', 6)):
            values = native_marker(line, marker, count)
            if values is not None:
                result.append(marker + ' ' + ' '.join(f'{word:08x}' for word in values)); found = True; break
        if found:
            continue
        match = fixed.search(line) or journal.search(line) or video.search(line)
        if match:
            result.append(match.group(0).strip()); continue
        match = failure.search(line)
        if match:
            result.append(match.group(0)); continue  # Preserve failure, omit any raw detail.
        if re.search(r'ANIMALTOWN READY(?:\s|$)', line):
            result.append('ANIMALTOWN READY')
    return ('\n'.join(result) + ('\n' if result else '')).encode(), marker_derivation(manifest)


def projection(eye, target, point, fov, aspect):
    """Project a source-world actor centre through actual observed camera data."""
    require(all(number(v) for row in (eye, target, point) for v in row) and
            number(fov) and 0 < fov < 180 and number(aspect) and aspect > 0,
            'Unknown camera projection parameters')
    def unit(v):
        length = math.sqrt(sum(x * x for x in v)); require(length > 0, 'Degenerate observed camera'); return [x / length for x in v]
    def cross(a, b):
        return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]
    dot = lambda a, b: sum(x*y for x, y in zip(a, b))
    forward = unit([b-a for a, b in zip(eye, target)])
    right = unit(cross(forward, [0, 1, 0])); up = unit(cross(right, forward))
    delta = [a-b for a, b in zip(point, eye)]; depth = dot(delta, forward)
    require(.1 < depth < 64, 'Overlap actor lies outside owning camera depth')
    scale = depth * math.tan(math.radians(fov) / 2)
    result = (dot(delta, right) / (scale * aspect), dot(delta, up) / scale)
    require(all(abs(value) < 1 for value in result), 'Overlap actor is outside the actual camera view')
    return result


def catalog_cases(specification):
    exact(specification, ('schema', 'kind', 'build', 'cases'), 'Unknown guest catalog schema/fields')
    require(schema(specification, 1) and specification['kind'] == 'animaltown-console-guests', 'Wrong guest catalog kind')
    exact(specification['build'], BUILD_KEYS, 'Guest catalog must use the exact B5 artifact map')
    require(all(type(value) is str and not Path(value).is_absolute() and '\\' not in value and ':' not in value and
                all(part not in ('', '.', '..') for part in value.split('/'))
                for value in specification['build'].values()), 'Build map paths must be portable and catalog-relative')
    rows = specification['cases']; require(type(rows) is list and len(rows) == len(CASES), 'All six guest cases are required')
    keys, runs = set(), set()
    for row in rows:
        exact(row, ('mode', 'slot', 'run_id', 'run'), 'Unknown guest case fields')
        key = row['mode'], row['slot']; identifier = run_id(row['run_id'])
        require(key in CASES and key not in keys and identifier not in runs, 'Repeated, omitted or unknown guest case/run')
        keys.add(key); runs.add(identifier)
    require(keys == set(CASES), 'Required guest case set differs')
    return rows


def identity(value, identifier, slot):
    require(schema(value, 1) and value.get('kind') == 'console-guest' and
            value.get('run_id') == identifier and value.get('selected_card_slot') == slot and
            type(value.get('selected_profile')) is int and value['selected_profile'] == 1 and
            type(value.get('expected_local_slot')) is int and value['expected_local_slot'] == 2 and
            value.get('physical_hardware') is False and value.get('target_qualified') is False and
            value.get('distinct_destination') is True, 'Guest public record belongs to another run/home/role')


def pose(status):
    value = status.get('console')
    require(type(value) is dict and type(value.get('slot')) is int and value['slot'] == 2 and
            type(value.get('selected_profile')) is int and value['selected_profile'] == 1 and
            integer(value.get('epoch'), 1) and value['epoch'] <= 0xffffffff and
            integer(value.get('acknowledged_input')) and value['acknowledged_input'] <= 0xffffffff and
            integer(value.get('room')) and value['room'] < 32 and
            all(number(value.get(axis)) for axis in ('x', 'z')) and
            all(type(value.get(key)) is str and HEX64.fullmatch(value[key]) for key in
                ('connection_sha256', 'visit_sha256', 'reservation_sha256')),
            'Missing actual active console guest pose/membership')
    require(value.get('replay_cursor') is None, 'Unknown console replay cursor cannot become a continuity claim')
    observed = value.get('observed_pose')
    require(type(observed) is dict and type(observed.get('acknowledged_input')) is int and
            observed['acknowledged_input'] == value['acknowledged_input'] and observed.get('room') == value['room'] and
            all(number(observed.get(axis)) for axis in ('x', 'z')), 'Missing actual peer-received console input acknowledgment')
    return value


def peers(status):
    values = status.get('companions')
    require(type(values) is list and len(values) == 2 and
            {value.get('slot') for value in values if type(value) is dict} == {0, 1}, 'Missing actual owner/guest peers')
    result = {}
    for value in values:
        require(type(value['slot']) is int and value.get('connected') is True and
                integer(value.get('epoch'), 1) and integer(value.get('room')) and value['room'] < 32 and
                all(number(value.get(axis)) for axis in ('x', 'z')), 'Invalid actual companion pose')
        result[value['slot']] = value
    return result


def status_record(inputs, row, identifier, slot, active=True):
    value = record(inputs, row, 65536); identity(value, identifier, slot)
    if active:
        require(value.get('joined') is True and value.get('seen_console_active') is True and
                value.get('actors') == 3, 'Guest status does not contain three actual humans')
        pose(value); peers(value)
    return value


def fixture_points(fixture):
    route = fixture.get('route')
    require(type(route) is list and 0 < len(route) <= 64, 'Missing bounded guest route')
    points = {}
    for point in route:
        exact(point, ('name', 'room', 'x', 'z', 'building'), 'Unknown guest route fields')
        require(type(point['name']) is str and point['name'] not in points and integer(point['room']) and
                point['room'] < 32 and type(point['building']) is int and
                all(number(point[axis]) for axis in ('x', 'z')), 'Invalid guest route point')
        points[point['name']] = point
    overlap = {}
    for role in ('owner', 'console', 'guest'):
        pair = [points.get(room + '-visible-' + role) for room in ('house', 'shop')]
        require(all(type(point) is dict for point in pair) and
                [(point['room'], point['building']) for point in pair] == [(1, 0), (24, 7)] and
                pair[0]['x'] == pair[1]['x'] and pair[0]['z'] == pair[1]['z'] and
                all(.22 <= pair[0][axis] < 4 - .22 for axis in ('x', 'z')),
                'Both interiors require the same validated overlap coordinates')
        overlap[role] = pair[0]
    values = list(overlap.values())
    require(all(math.hypot(a['x']-b['x'], a['z']-b['z']) > 2*TOLERANCE
                for i, a in enumerate(values) for b in values[i+1:]), 'Overlap actor offsets are ambiguous')
    return points, overlap


def checked_configurations(inputs, run, text):
    exact(run['configurations'], CONFIG_NAMES, 'Guest capture requires all six original configuration files')
    paths = {name: str(reference(inputs, row)) for name, row in run['configurations'].items()}
    hashes = config_identity(inputs, paths)
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.read(paths['Dolphin.ini'], encoding='utf-8-sig')
    require(parser.get('Core', 'EnableCustomRTC', fallback='False').lower() in ('false', '0'),
            'Guest capture changed the certificate/game clock')
    data = inputs.read(paths['AnimalTown-Video'], 65536)
    require(len(data) == 16 and data[:4] == b'ATO\x03' and data[4] in (0, 1, 2) and
            data[5:8] == b'\x00\x01\x01' and not any(data[8:12]), 'Unknown guest public video settings')
    checksum = 2166136261
    for octet in data[:12]:
        checksum = ((checksum ^ octet) * 16777619) & 0xffffffff
    require(int.from_bytes(data[12:], 'little') == checksum, 'Damaged original guest video settings')
    outputs = re.findall(r'^ANIMALTOWN VIDEO ([0-2]) ([01]) output ([1-9][0-9]*)x([1-9][0-9]*)$', text, re.M)
    require(outputs and all(wide == '0' and width == '640' and height == '480'
                            for _, wide, width, height in outputs), 'Actual source display aspect is unknown or changed')
    return hashes, 4/3  # Actual Widescreen=false source display, not report-selected aspect.


def checked_native(inputs, run, manifest):
    data = inputs.read(str(reference(inputs, run['native_markers'])), 64*1024*1024)
    try:
        text = data.decode('utf-8')
    except UnicodeError as error:
        raise EvidenceError('Invalid public native marker encoding') from error
    exported, derivation = native_marker_export(text, manifest)
    require(data == exported and run['marker_derivation'] == derivation,
            'Public native stream has unknown bytes or an unbound derivation')
    require(not re.search(r'^ANIMALTOWN ONLINE (LINK|FLOW|RETURN|PUBLICATION|DOWNLOAD) FAILED$', text, re.M),
            'A required native online operation failed')
    return text


def checked_actions(inputs, run, index):
    journal = record(inputs, run['controller_journal'], 32*1024*1024)
    exact(journal, ('schema', 'kind', 'run_id', 'actions'), 'Unknown guest controller journal')
    require(schema(journal, 1) and journal['kind'] == 'console-guest-controller' and
            journal['run_id'] == run['run_id'], 'Controller journal belongs to another guest run')
    actions(index, journal['actions'])
    require(journal['actions'], 'Missing original controller actions')
    return journal['actions']


def checked_controls(inputs, run, index, points):
    journal = record(inputs, run['control_journal'], 32*1024*1024)
    exact(journal, ('schema', 'run_id', 'receipts'), 'Unknown guest control journal')
    require(schema(journal, 1) and journal['run_id'] == run['run_id'] and
            type(journal['receipts']) is list and 0 < len(journal['receipts']) <= 10000,
            'Missing bounded original guest control receipts')
    controls, rooms, prior = {}, {0: 0, 1: 0}, 0
    for number_, row in enumerate(journal['receipts'], 1):
        exact(row, ('request', 'ack', 'request_file', 'ack_file', 'recording_before', 'recording_after'),
              'Unknown guest control observation fields')
        request, ack = record(inputs, row['request_file'], 4096), record(inputs, row['ack_file'], 65536)
        require(request == row['request'] and ack == row['ack'], 'Inline controls differ from their original files')
        operation = request.get('op'); fields = {'schema', 'id', 'run_id', 'op'}
        if operation in ('stage', 'walk', 'enter-room', 'exit-room'):
            fields.add('companion')
        if operation == 'walk': fields.add('point')
        if operation == 'enter-room': fields.add('building')
        exact(request, fields, 'Unknown original guest request fields')
        require(schema(request, 1) and type(request['id']) is int and request['id'] == number_ and
                request['run_id'] == run['run_id'] and operation in ('stage', 'walk', 'enter-room', 'exit-room', 'fence', 'stop') and
                schema(ack, 1) and ack.get('kind') == 'console-guest-control-ack' and ack.get('accepted') is True and
                type(ack.get('id')) is int and ack['id'] == number_ and ack.get('run_id') == run['run_id'] and
                ack.get('op') == operation, 'Guest request/ACK identity or outcome differs')
        before, after = index.bounds(row['recording_before'], row['recording_after'])
        require(before >= prior, 'Guest controls were reordered'); prior = after
        observed = peers(ack)
        if 'companion' in request:
            companion = request['companion']; require(type(companion) is int and companion in (0, 1), 'Unknown managed peer')
            if operation == 'enter-room':
                require(rooms[companion] == 0 and request['building'] in (0, 7), 'Invalid ordinary portal entry')
                rooms[companion] = 1 if request['building'] == 0 else 24
            elif operation == 'exit-room':
                require(rooms[companion] in (1, 24), 'Invalid ordinary portal exit'); rooms[companion] = 0
            elif operation == 'stage':
                require(rooms[companion] == 0, 'Managed staging did not occur outdoors')
            elif operation == 'walk':
                goal = points.get(request['point']); require(goal is not None and goal['room'] == rooms[companion], 'Unknown or cross-room managed waypoint')
                require(all(abs(observed[companion][axis]-goal[axis]) <= TOLERANCE for axis in ('x', 'z')),
                        'Managed waypoint lacks its actual accepted pose')
        require(all(observed[slot]['room'] == rooms[slot] for slot in (0, 1)), 'Managed room ACK does not match ordinary portal history')
        controls[number_] = {'request': request, 'ack': ack, 'bounds': (before, after)}
    require(controls[len(controls)]['request']['op'] == 'stop', 'Guest fixture did not acknowledge its final stop')
    return controls


def world_packet(packet, room=None, mask=None, *, camera=True):
    require(type(packet) is dict and packet.get('kind') == 'world' and
            integer(packet.get('session'), 1) and integer(packet.get('sequence'), 1) and
            packet.get('local_slot') == 2 and packet.get('roster_mask') == 7 and
            integer(packet.get('flags')) and packet['flags'] & 7 == 7 and
            (not camera or packet['flags'] & 8) and not packet['flags'] & 64 and
            all(number(packet.get(axis)) for axis in ('player_x', 'player_z')),
            'Original world packet lacks the current guest scene/camera/roster')
    if room is not None: require(packet.get('room') == room, 'Original source is in another room')
    if mask is not None: require(packet.get('remote_draw_mask') == mask, 'Original remote render mask differs')


def original_scenes(video, index, row, qualified):
    obs = qualified['observations']; first, last = obs['first_sequence'], obs['last_sequence']
    entries, chronology = {}, []
    for (session, sequence, _), value in video['live'].items():
        if session != qualified['session']: continue
        locations = [location for location in value['locations'] if index.inside(location, row['video_bounds'])]
        if not locations: continue
        require(first <= sequence <= last and sequence not in entries, 'Original guest scene sequence/kind conflicts')
        entries[sequence] = value['decoded']
        chronology.extend((index.location(location), sequence) for location in locations)
    chronology.sort()
    require(all(a[0] < b[0] and a[1] <= b[1] for a, b in zip(chronology, chronology[1:])), 'Original guest scenes were reordered')
    require(last > first and entries and min(entries) == first and max(entries) in (last-1, last) and
            len(entries) == max(entries)-first+1, 'Original guest video has a source sequence gap')
    schedule = ('world', 'world', 'camera_eye', 'camera_eye', 'world', 'world', 'camera_target', 'camera_target')
    for sequence, packet in entries.items():
        require(packet['kind'] == schedule[(sequence-first) % 8], 'Guest scene packet schedule differs from owning source')
        if packet['kind'] == 'world':
            world_packet(packet, camera=False)
            require(packet['flags'] & 8 or obs.get('missing_camera_scenes', 0) > 0 and
                    obs.get('scene_kind_mask', 0) & 16 and packet['remote_draw_mask'] == 0,
                    'Unexplained missing camera in original guest scene')
            require(obs['room_mask'] & 1 << packet['room'] and
                    obs['player_bounds']['x_min'] <= packet['player_x'] <= obs['player_bounds']['x_max'] and
                    obs['player_bounds']['z_min'] <= packet['player_z'] <= obs['player_bounds']['z_max'] and
                    packet['remote_draw_mask'] & ~obs['remote_draw_any'] == 0,
                    'Original guest scene contradicts frozen source observations')
        else:
            bounds = obs[packet['kind'] + '_bounds']
            require(len(packet['coordinates']) == 3 and all(number(value) for value in packet['coordinates']) and
                    (all(a <= b <= c for a, b, c in zip(bounds['minimum'], packet['coordinates'], bounds['maximum'])) or
                     obs.get('missing_camera_scenes', 0) > 0 and obs.get('scene_kind_mask', 0) & 16),
                    'Original camera contradicts frozen source observations')
    return entries


def camera_coverage(obs, label):
    # Owning source explicitly records loading as scene kind4 without a world
    # camera. This is allowed between room states, never as a settled proof.
    require(integer(obs.get('scene_kind_mask')) and obs['scene_kind_mask'] & ~19 == 0 and
            integer(obs.get('missing_camera_scenes')) and integer(obs.get('scene_frames'), 1),
            'Guest capture contains unrelated scene kinds or unknown camera coverage')
    if obs['missing_camera_scenes']:
        require(label in ('house', 'shop') and obs['scene_kind_mask'] & 16 and
                obs['missing_camera_scenes'] < obs['scene_frames'] and obs.get('complete_camera_coverage') is False,
                'Missing guest cameras are not explained by actual room loading')
    else:
        require(obs.get('complete_camera_coverage') is True, 'Guest camera coverage is incomplete')


def settled_worlds(entries, first, last, goal):
    for sequence, packet in entries.items():
        if first['sequence'] <= sequence <= last['sequence'] and packet['kind'] == 'world':
            world_packet(packet, first['world']['room'], first['world']['remote_draw_mask'])
            require(all(abs(packet['player_'+axis]-goal[axis]) <= TOLERANCE for axis in ('x', 'z')),
                    'Console drifted from its paired state during original settling scenes')


def movement_window(bounds, window):
    require(window['video_bounds'][0] <= bounds[0] < bounds[1] <= window['video_bounds'][1],
            'Accepted guest movement lies outside its owning original capture window')


def observation(inputs, run, row, video, index, window, controls, identifier, slot, room, mask, peer_controls=False):
    fields = {'name', 'world', 'camera_eye', 'camera_target', 'camera_evidence', 'recording_before',
              'recording_after', 'screenshot', 'status', 'control_ids'}
    require(type(row) is dict and set(row) in (fields, fields | {'goal'}), 'Unknown guest scene observation fields')
    world = row['world']; world_packet(world, room, mask)
    require(world['session'] == window['qualified']['session'], 'Guest observation belongs to another capture')
    bounds = packet_ack(inputs, video, index, world, row, window['video_bounds'])
    exact(row['camera_evidence'], ('camera_eye', 'camera_target'), 'Missing original camera packet observations')
    for kind in ('camera_eye', 'camera_target'):
        camera = row[kind]
        require(camera.get('kind') == kind and camera.get('session') == world['session'] and
                integer(camera.get('sequence'), 1) and 0 <= world['sequence']-camera['sequence'] <= 16,
                'Camera packet is stale or belongs to another capture')
        packet_ack(inputs, video, index, camera, row['camera_evidence'][kind], window['video_bounds'])
    status = status_record(inputs, row['status'], identifier, slot)
    actual, actors = pose(status), peers(status)
    require(actual['room'] == room and actual['epoch'] == window['qualified']['observations']['first_epoch'] and
            all(abs(actual[axis]-world['player_'+axis]) <= TOLERANCE for axis in ('x', 'z')),
            'Original scene and owning peer-observed console pose differ')
    ids = row['control_ids']
    require(type(ids) is list and len(set(ids)) == len(ids) and all(type(value) is int and value in controls for value in ids),
            'Scene has missing, duplicated or unknown control acknowledgments')
    require(all(controls[value]['bounds'][1] <= bounds[0] for value in ids), 'Scene predates its claimed accepted control')
    if peer_controls:
        for peer in (0, 1):
            eligible = [(key, value) for key, value in controls.items() if value['bounds'][1] <= bounds[0] and
                        value['request'].get('companion') == peer]
            require(eligible, 'Room scene has no original managed-peer action/ACK')
            key, latest = eligible[-1]; acknowledged = peers(latest['ack'])[peer]
            require(key in ids and acknowledged['room'] == actors[peer]['room'] and
                    acknowledged['epoch'] == actors[peer]['epoch'] and
                    all(abs(acknowledged[axis]-actors[peer][axis]) <= TOLERANCE for axis in ('x', 'z')),
                    'Room scene is not joined to the current managed-peer ACK')
    return {'row': row, 'world': world, 'status': status, 'pose': actual, 'peers': actors,
            'bounds': bounds, 'sequence': world['sequence']}


def checked_capture(inputs, run, row, video, index, text, controls, overlap, expected, aspect):
    exact(row, ('label', 'start_marker', 'qualification_log', 'recording_start', 'recording_end',
                'export_cycle_begin', 'export_cycle_end', 'export_cycle_observations', 'observations', 'settles'),
          'Unknown guest capture fields')
    path = reference(inputs, row['qualification_log']); qualified, records = capture(inputs, str(path))
    require(qualified.get('schema') == 2 and qualified.get('valid') is True and
            qualified.get('source_commit') == expected['source'] and qualified.get('presentation_phase') == 'gameplay' and
            qualified.get('complete_presentation_coverage') is True, 'Guest frozen capture lacks owning native scene records')
    obs = qualified.get('observations')
    require(type(obs) is dict and obs.get('valid') is True and obs.get('invalid') == 0 and
            obs.get('complete_scene_coverage') is True and obs['scene_frames'] > 0 and
            obs['first_epoch'] == obs['last_epoch'] > 0 and obs['epoch_changes'] == 0 and
            obs['first_local_slot'] == obs['last_local_slot'] == 2 and obs['local_slot_changes'] == 0 and
            obs['first_connection_generation'] == obs['last_connection_generation'] > 0 and obs['connection_changes'] == 0 and
            obs['roster_all'] == obs['roster_any'] == 7 and obs['fresh_roster_scenes'] == obs['scene_frames'] and
            obs['missing_roster_scenes'] == 0, 'Guest capture lost camera/slot/connection/current roster coverage')
    camera_coverage(obs, row['label'])
    protocol = obs['protocol']
    require(protocol['validated_upgrade_scenes'] == protocol['validated_pong_scenes'] == obs['scene_frames'] and
            protocol['wire_version'] == 1 and protocol['pong_header_words'] == [0x501, obs['first_epoch'], 2],
            'Guest capture lacks actual validated slot-two protocol observations')
    start = row['start_marker']; exact(start, ('session', 'sequence', 'clock_us', 'line', 'marker_stream_byte_offset'),
                                      'Unknown guest START marker fields')
    starts, _ = markers(text); matches = [value for value in starts if value['session'] == qualified['session']]
    require(len(matches) == 1 and all(start[key] == matches[0][key] for key in ('session', 'sequence', 'clock_us', 'line')) and
            start['clock_us'] == obs['start_anchor_us'], 'Guest START differs from the native source anchor')
    offset = sum(len(line.encode()) for line in text.splitlines(keepends=True)[:matches[0]['line_number']-1])
    require(type(start['marker_stream_byte_offset']) is int and start['marker_stream_byte_offset'] == offset,
            'Guest START offset does not refer to the derived marker stream')
    selected = [line for line in text.splitlines() if (packet := qualification_log_packet(line)) is not None and
                packet[2] | packet[3] << 16 == qualified['session']]
    require(path.read_text(encoding='utf-8').splitlines() == selected, 'Qualification stream differs from the pinned public native derivation')
    window = {'qualified': qualified, 'session': qualified['session'],
              'video_bounds': frozen_window(inputs, video, index, row, qualified, records)}
    entries = original_scenes(video, index, window, qualified)
    label = row['label']; inside = label in ('house', 'shop')
    states = ROOM_STATES if inside else ('both-visible',)
    require(type(row['observations']) is list and len(row['observations']) == 2*len(states), 'Required paired room observations are missing')
    require([value.get('name') for value in row['observations']] ==
            [state+'-'+phase for state in states for phase in ('entry', 'settled')], 'Room observation set/order differs')
    checked = {}
    for state in states:
        room = (1 if label == 'house' else 24) if inside and state.startswith('inside-') else 0
        mask = MASKS[state] if inside else 3
        for phase in ('entry', 'settled'):
            value = row['observations'][len(checked)]
            observed = observation(inputs, run, value, video, index, window, controls, run['run_id'], run['slot'], room, mask, inside)
            if room:
                require(all(abs(observed['world']['player_'+axis]-overlap['console'][axis]) <= TOLERANCE for axis in ('x', 'z')),
                        'Console did not occupy the common visible room point')
                other = 24 if room == 1 else 1
                rooms = {0: room if mask & 1 else other, 1: room if mask & 2 else other}
                for peer, role in ((0, 'owner'), (1, 'guest')):
                    require(observed['peers'][peer]['room'] == rooms[peer] and
                            all(abs(observed['peers'][peer][axis]-overlap[role][axis]) <= TOLERANCE for axis in ('x', 'z')),
                            'Hidden actor is distant instead of at the overlapping in-view coordinate')
                projected = [projection(value['camera_eye']['coordinates'], value['camera_target']['coordinates'],
                                        [overlap[role]['x'], .9, overlap[role]['z']], expected['camera_fov_degrees'], aspect)
                             for role in ('owner', 'console', 'guest')]
                require(all(abs(a[0]-b[0]) > 1/65536 for i, a in enumerate(projected) for b in projected[i+1:]),
                        'Overlapping room actor offsets coincide in the actual camera')
            elif inside:
                required_room = 0 if state == 'outside-both' else (1 if label == 'house' else 24)
                require(all(actor['room'] == required_room for actor in observed['peers'].values()),
                        'Outside visibility state differs from the accepted peer rooms')
            checked[value['name']] = observed
    require(type(row['settles']) is list and len(row['settles']) == len(states), 'Every room state needs its source-scene settling proof')
    previous = -1
    for state, settle in zip(states, row['settles']):
        exact(settle, ('entry', 'exit', 'min_scene_delta'), 'Unknown room settling fields')
        require(settle['entry'] == state+'-entry' and settle['exit'] == state+'-settled' and
                type(settle['min_scene_delta']) is int and settle['min_scene_delta'] == SETTLE_SCENES,
                'Room settling plan changed')
        first, last = checked[settle['entry']], checked[settle['exit']]
        require(first['sequence'] > previous and last['sequence']-first['sequence'] >= SETTLE_SCENES and
                first['bounds'][1] <= last['bounds'][0], 'Room state was not settled in original source scene order')
        previous = last['sequence']
        goal = overlap['console'] if first['world']['room'] else {
            axis: first['world']['player_'+axis] for axis in ('x', 'z')}
        settled_worlds(entries, first, last, goal)
    window.update(label=label, observations=checked, entries=entries)
    return window


def movement(inputs, run, row, video, index, action_rows):
    exact(row, ('before_status', 'after_status', 'recording_before', 'recording_after', 'action_indices'),
          'Unknown accepted-movement evidence fields')
    before = pose(status_record(inputs, row['before_status'], run['run_id'], run['slot']))
    after = pose(status_record(inputs, row['after_status'], run['run_id'], run['slot']))
    require(all(before[key] == after[key] for key in ('slot', 'selected_profile', 'epoch', 'room',
                'connection_sha256', 'visit_sha256', 'reservation_sha256')) and
            0 < ((after['acknowledged_input']-before['acknowledged_input']) & 0xffffffff) < 0x80000000 and
            math.hypot(after['observed_pose']['x']-before['observed_pose']['x'],
                       after['observed_pose']['z']-before['observed_pose']['z']) > .3,
            'Movement lacks a new actual input ACK/displacement under the same membership')
    bounds = index.bounds(row['recording_before'], row['recording_after']); ids = row['action_indices']
    require(type(ids) is list and ids and len(set(ids)) == len(ids) and all(type(value) is int and 0 <= value < len(action_rows) for value in ids),
            'Movement lacks its original controller action indices')
    selected = [action_rows[value] for value in ids]
    require(any(value['kind'] == 'move' and value.get('axes') != [.5, .5] for value in selected), 'Movement has no ordinary stick input')
    require(all(bounds[0] <= index.cursor(value['before']) <= index.cursor(value['after']) <= bounds[1] for value in selected),
            'Movement actions lie outside their original recording range')
    worlds = [value for value in video['live'].values() if value['decoded']['kind'] == 'world' and
              any(index.inside(location, bounds) for location in value['locations'])]
    for status in (before, after):
        require(any(value['decoded'].get('local_slot') == 2 and value['decoded'].get('roster_mask') == 7 and
                    value['decoded'].get('room') == status['room'] and
                    all(abs(value['decoded']['player_'+axis]-status['observed_pose'][axis]) <= TOLERANCE for axis in ('x', 'z'))
                    for value in worlds), 'Peer-observed accepted movement is absent from original source video')
    return before, after, bounds


def marker_slice(text, begin, end):
    data = text.encode(); require(type(begin) is int and type(end) is int and 0 <= begin < end <= len(data),
                                  'Invalid derived native marker range')
    require((begin == 0 or data[begin-1:begin] == b'\n') and (end == len(data) or data[end-1:end] == b'\n'),
            'Native marker range splits an original derived record')
    return data[begin:end].decode()


def checked_return(inputs, run, index, text):
    row = run['return']
    exact(row, ('status', 'recording_before', 'recording_after', 'marker_start', 'marker_end'), 'Unknown return evidence fields')
    status = status_record(inputs, row['status'], run['run_id'], run['slot'], False)
    final = record(inputs, run['protocol_status'], 65536)
    require(status == final and status.get('returned') is True and status.get('seen_console_active') is True and
            integer(status.get('revision'), 1) and integer(status.get('active_revision'), 1) and
            status['revision'] > status['active_revision'], 'Return status is not the final acknowledged publication')
    revision = status['revision']; section = marker_slice(text, row['marker_start'], row['marker_end'])
    phases = [(int(phase), int(value)) for phase, value in re.findall(r'^ANIMALTOWN ONLINE JOURNAL phase ([0-4]) revision ([1-9][0-9]*)$', section, re.M)]
    require(phases[-3:] == [(3, revision), (4, revision), (0, revision)], 'Final source Publishing/Published/Ready order or revision differs')
    last_ready = section.rfind(f'ANIMALTOWN ONLINE JOURNAL phase 0 revision {revision}\n')
    menu = section.find('ANIMALTOWN ONLINE MENU READY\n', last_ready)
    require(menu >= 0 and section.find('ANIMALTOWN READY\n', menu) > menu,
            'Original source did not return from its online menu to home-world readiness')
    require(index.bounds(row['recording_before'], row['recording_after'])[1] >
            index.cursor(row['recording_before']), 'Return has no original presentation range')
    proof = record(inputs, run['card_receipt'], 65536); report = record(inputs, run['report'], 1024*1024)
    require(type(run['card_verifier_exit_code']) is int and run['card_verifier_exit_code'] == 0 and
            schema(proof, 1) and proof.get('kind') == 'console-guest' and proof.get('run_id') == run['run_id'] and
            proof.get('role') == 'guest' and proof.get('local_slot') == 2 and proof.get('selected_profile') == 1 and
            proof.get('selected_card_slot') == run['slot'] and proof.get('physical_hardware') is False and
            proof.get('target_qualified') is False and proof.get('untouched_other_card_scope') == 'logical-records' and
            all(proof.get(key) is True for key in ('passed', 'home_identity', 'private_home_loaded', 'private_wallet',
                'private_inventory', 'selected_card_origin', 'untouched_other_card', 'home_seed', 'resident_ids',
                'ready_journal', 'acknowledged_fingerprint', 'distinct_destination')),
            'Owning pre-cleanup C# card witness lacks its exact home/run/role/scopes')
    require(type(proof.get('checkpoint_sha256')) is str and HEX64.fullmatch(proof['checkpoint_sha256']) and
            proof['checkpoint_sha256'].lower() == str(status.get('fingerprint', '')).lower(),
            'C# card witness and acknowledged server checkpoint differ')
    require(report.get('scenario') == 'online-play' and report.get('online_mode') == run['mode'] and
            report.get('fixture_run_id') == run['run_id'] and report.get('selected_card_slot') == run['slot'] and
            report.get('console_role') == 'guest' and report.get('selected_profile') == 1 and report.get('local_slot') == 2 and
            report.get('physical_hardware') is False and report.get('remote_slots_drawn') == [0, 1] and
            not report.get('failure_stage') and not report.get('failure_kind') and
            all(report.get(key) is True for key in ('passed', 'gameplay_passed', 'shutdown_passed', 'card_exported',
                'card_verification_passed', 'sdk_https', 'sdk_wss', 'three_humans', 'remote_actors_drawn',
                'sdk_movement', 'published_and_acknowledged', 'distinct_destination', 'ordered_return_journal',
                'ready_after_ack', 'returned_home_world', 'other_card_unchanged')),
            'Final guest report is incomplete, failed or belongs to another selected home')
    shutdown = run['shutdown']
    require(type(shutdown) is dict and shutdown == report.get('shutdown') and shutdown.get('clean_exit') is True and
            shutdown.get('forced_kill') is False and type(shutdown.get('returncode')) is int and shutdown['returncode'] == 0,
            'Guest did not complete actual clean exit before the owning card witness')
    return proof, status


def checked_reconnect(inputs, run, row, video, index, controls, action_rows, windows, text):
    exact(row, ('before_status', 'after_status', 'recording_before', 'recording_after', 'fence_control_id',
                'world_sync_ready', 'marker_start', 'marker_end', 'movement'), 'Unknown reconnect evidence fields')
    before = pose(status_record(inputs, row['before_status'], run['run_id'], run['slot']))
    after = pose(status_record(inputs, row['after_status'], run['run_id'], run['slot']))
    require(before['connection_sha256'] != after['connection_sha256'] and
            all(before[key] == after[key] for key in ('visit_sha256', 'reservation_sha256', 'selected_profile', 'slot', 'epoch')),
            'Reconnect changed the reservation/visit/seat or did not obtain a new actual connection')
    fence = row['fence_control_id']; require(type(fence) is int and fence in controls and controls[fence]['request']['op'] == 'fence',
                                          'Reconnect lacks its actual run-bound fence request/ACK')
    bounds = index.bounds(row['recording_before'], row['recording_after'])
    require(bounds[0] <= controls[fence]['bounds'][0] <= controls[fence]['bounds'][1] <= bounds[1], 'Fence occurred outside its original reconnect range')
    section = marker_slice(text, row['marker_start'], row['marker_end'])
    required = ('RECONNECT BEGIN', 'WSS BEGIN', 'WSS READY', 'WORLD SYNC READY')
    offsets = [section.find('ANIMALTOWN ONLINE '+name+'\n') for name in required]
    require(all(value >= 0 for value in offsets) and offsets == sorted(set(offsets)), 'Reconnect lacks ordered actual native WSS/world synchronization')
    exact(row['world_sync_ready'], ('line', 'marker_stream_byte_offset'), 'Unknown world-sync marker fields')
    require(row['world_sync_ready'] == {'line': 'ANIMALTOWN ONLINE WORLD SYNC READY',
            'marker_stream_byte_offset': row['marker_start'] + offsets[-1]}, 'Reconnect world-sync marker was replaced or reindexed')
    first, last = windows['outdoor-before'], windows['outdoor-after']
    require(first['video_bounds'][1] <= bounds[0] < bounds[1] <= last['video_bounds'][0] and
            first['qualified']['observations']['first_connection_generation'] < last['qualified']['observations']['first_connection_generation'],
            'Reconnect scene windows do not bracket a fresh owning console connection')
    moved_before, moved_after, movement_bounds = movement(inputs, run, row['movement'], video, index, action_rows)
    movement_window(movement_bounds, last)
    require(moved_before['connection_sha256'] == moved_after['connection_sha256'] == after['connection_sha256'],
            'Post-reconnect movement belongs to the retired connection')


def checked_package(inputs, row):
    value = record(inputs, row, 65536)
    require(schema(value, 1) and type(value.get('headlessVersion')) is str and value['headlessVersion'] and
            HEX64.fullmatch(value.get('headlessSha256', '')) and HEX40.fullmatch(value.get('upstreamCommit', '')) and
            HEX64.fullmatch(value.get('sourceArchiveSha256', '')) and
            re.fullmatch('[0-9a-f]{16,128}', value.get('headlessBuildId', '')),
            'Guest executable/source package identity is missing')
    identifier = value['headlessBuildId']
    require(value.get('matchingSymbols') == '/usr/lib/debug/.build-id/'+identifier[:2]+'/'+identifier[2:]+'.debug',
            'Guest package symbols differ from its executable build ID')
    packages = value.get('packages', {}); runtime, symbols = packages.get('dolphin-emu', {}), packages.get('dolphin-emu-dbgsym', {})
    require(runtime.get('version') and runtime.get('sourceVersion') and runtime.get('version') == symbols.get('version') and
            runtime.get('sourceVersion') == symbols.get('sourceVersion'), 'Guest executable/symbol packages differ')
    return row['sha256']


def read_guest_run(outer, row):
    path = reference(outer, row['run']); run = outer.json(str(path), 32*1024*1024)
    # Each public run is self-contained; no parent traversal is needed to name
    # its files. The catalog retains one combined immutable inventory.
    inputs = GuestInputs(path.parent); inputs.files = outer.files; inputs.snapshots = outer.snapshots
    exact(run, RUN_KEYS, 'Unknown guest run schema/fields')
    require(schema(run, 1) and run['kind'] == 'animaltown-console-guest-run' and
            all(run[key] == row[key] for key in ('mode', 'slot', 'run_id')) and
            type(run['selected_profile']) is int and run['selected_profile'] == 1 and
            type(run['local_slot']) is int and run['local_slot'] == 2, 'Guest run mode/card/profile differs')
    return inputs, run


def checked_build_receipt(inputs, run, build):
    receipt = record(inputs, run['build_receipt'], 65536)
    require(schema(receipt, 1) and all(receipt.get(key) == value for key, value in {
        'commit': build['source'], 'mainCommit': build['main'], 'harnessCommit': build['harness'],
        'harnessManifestSha256': build['harnessManifestSha256'], 'version': build['version'], 'tag': build['tag'],
        'isoName': build['isoName'], 'isoSha256': build['isoSha256'], 'onlineMode': run['mode'],
        'selectedCardSlot': run['slot'], 'fixtureRunId': run['run_id']}.items()), 'Guest build receipt differs from frozen owning artifacts')


def capture_labels(mode):
    return ('outdoor-before', 'outdoor-after') if mode == 'guest-reconnect' else (
        ('outdoor', 'house', 'shop') if mode == 'guest-rooms' else ('outdoor',))


def verify_run(outer, row, build, expected, manifest, recording_origins):
    inputs, run = read_guest_run(outer, row)
    checked_build_receipt(inputs, run, build)
    fixture = record(inputs, run['fixture_public'], 1024*1024); identity(fixture, run['run_id'], run['slot'])
    require(fixture.get('picker_initial_profile') == 1 and fixture.get('friend_choice_index') == 0, 'Guest picker/friend producer contract differs')
    points, overlap = fixture_points(fixture)
    package_hash = checked_package(inputs, run['dolphin_package'])
    text = checked_native(inputs, run, manifest)
    configs, aspect = checked_configurations(inputs, run, text)
    require(type(run['recordings']) is list and run['recordings'], 'Guest originals are missing')
    for recording in run['recordings']:
        exact(recording, ('file', 'bytes', 'sha256'), 'Unknown original recording receipt')
        require(type(recording['file']) is str and not Path(recording['file']).is_absolute() and
                type(recording['sha256']) is str and HEX64.fullmatch(recording['sha256']) and
                recording['sha256'] not in recording_origins, 'Original guest recording was reused across cases')
        recording_origins.add(recording['sha256'])
    video = video_packets(inputs, run['recordings']); index = VideoIndex(video)
    action_rows = checked_actions(inputs, run, index); controls = checked_controls(inputs, run, index, points)
    labels = capture_labels(run['mode'])
    require(type(run['captures']) is list and [value.get('label') for value in run['captures']] == list(labels),
            'Guest capture plan is missing, repeated or changed')
    windows = {value['label']: checked_capture(inputs, run, value, video, index, text, controls, overlap, expected, aspect)
               for value in run['captures']}
    sessions = [value['qualified']['session'] for value in windows.values()]
    require(len(set(sessions)) == len(sessions), 'Guest capture session was reused')
    ordered = list(windows.values())
    require(all(a['video_bounds'][1] <= b['video_bounds'][0] for a, b in zip(ordered, ordered[1:])),
            'Guest original capture windows overlap or were reordered')
    _, _, initial_movement = movement(inputs, run, run['movement'], video, index, action_rows)
    movement_window(initial_movement, ordered[0])
    if run['mode'] == 'guest-reconnect':
        checked_reconnect(inputs, run, run['reconnect'], video, index, controls, action_rows, windows, text)
    else:
        require(run['reconnect'] is None and not any(value['request']['op'] == 'fence' for value in controls.values()),
                'Another guest case cannot substitute for explicit reconnect acceptance')
    if run['mode'] == 'guest-rooms':
        for label in ('house', 'shop'):
            observations = windows[label]['observations']
            for first, last in (('outside-before-settled', 'inside-both-entry'),
                                ('inside-other-guest-only-settled', 'outside-after-entry')):
                lower, upper = observations[first]['bounds'][1], observations[last]['bounds'][0]
                require(any(action['kind'] == 'chord' and action.get('buttons') == ['A'] and
                            lower <= index.cursor(action['before']) <= index.cursor(action['after']) <= upper
                            for action in action_rows), 'Console room change lacks its ordinary original A-button action')
    proof, status = checked_return(inputs, run, index, text)
    return {'case_id': run['mode']+'-'+run['slot'].lower(), 'run_id': run['run_id'],
            'mode': run['mode'], 'slot': run['slot'], 'captures': list(windows),
            'checkpoint_sha256': proof['checkpoint_sha256'], 'configurations': configs,
            'dolphin_package_sha256': package_hash,
            'reservation_sha256': status['console']['reservation_sha256'],
            'console_replay_cursor': None, 'physical_hardware': False}


def encoded(value):
    import json
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def prepare_guest_summary(specification, base, expected):
    """Hash named original inputs without video decoding or target acceptance.

    `inputs` is an owning in-process handle, not a serializable acceptance token.
    It includes build files for the caller's closed mount/transport selection.
    The serialized original-only inventory deliberately does not include them.
    """
    inputs = GuestInputs(base); rows = catalog_cases(specification)
    require(number(expected.get('camera_fov_degrees')) and 0 < expected['camera_fov_degrees'] < 180,
            'Owning source camera projection is required')
    build = verify_build(inputs, specification['build'], expected)
    manifest = inputs.json(specification['build']['validation_manifest'])
    build_files = {inputs.path(value) for value in specification['build'].values()}
    selected, cases = set(), []
    for row in rows:
        local, run = read_guest_run(inputs, row); checked_build_receipt(local, run, build)
        paths = {reference(inputs, row['run'])}
        def add(value):
            path = reference(local, value)
            require(path not in build_files, 'Original capture selection cannot include packaging/build files')
            paths.add(path)
            return path
        for key in ('build_receipt', 'dolphin_package', 'fixture_public', 'protocol_status', 'report',
                    'card_receipt', 'native_markers', 'controller_journal', 'control_journal'):
            add(run[key])
        fixture = record(local, run['fixture_public']); identity(fixture, run['run_id'], run['slot']); fixture_points(fixture)
        checked_package(local, run['dolphin_package'])
        text = checked_native(local, run, manifest); checked_configurations(local, run, text)
        exact(run['configurations'], CONFIG_NAMES, 'Guest capture requires all six configurations')
        for value in run['configurations'].values(): add(value)
        require(type(run['recordings']) is list and 0 < len(run['recordings']) <= 64, 'Missing bounded original recordings')
        for value in run['recordings']:
            require(Path(value['file']).suffix.lower() == '.avi', 'Guest original recording is not an AVI reference')
            add(value)
        controller = record(local, run['controller_journal'], 32*1024*1024)
        exact(controller, ('schema', 'kind', 'run_id', 'actions'), 'Unknown controller preparation record')
        require(schema(controller, 1) and controller['kind'] == 'console-guest-controller' and controller['run_id'] == run['run_id'],
                'Controller preparation belongs to another run')
        controls = record(local, run['control_journal'], 32*1024*1024)
        exact(controls, ('schema', 'run_id', 'receipts'), 'Unknown control preparation record')
        require(schema(controls, 1) and controls['run_id'] == run['run_id'] and type(controls['receipts']) is list and
                len(controls['receipts']) <= 10000, 'Control preparation belongs to another run or exceeds its record bound')
        for control in controls['receipts']:
            exact(control, ('request', 'ack', 'request_file', 'ack_file', 'recording_before', 'recording_after'), 'Unknown original control fields')
            add(control['request_file']); add(control['ack_file'])
        def movement_refs(value):
            exact(value, ('before_status', 'after_status', 'recording_before', 'recording_after', 'action_indices'), 'Unknown movement preparation fields')
            add(value['before_status']); add(value['after_status'])
        movement_refs(run['movement'])
        exact(run['return'], ('status', 'recording_before', 'recording_after', 'marker_start', 'marker_end'), 'Unknown return preparation fields')
        add(run['return']['status'])
        require(type(run['captures']) is list and [value.get('label') for value in run['captures']] == list(capture_labels(run['mode'])),
                'Missing required capture preparation records')
        for window in run['captures']:
            exact(window, ('label', 'start_marker', 'qualification_log', 'recording_start', 'recording_end', 'export_cycle_begin',
                           'export_cycle_end', 'export_cycle_observations', 'observations', 'settles'), 'Unknown capture preparation fields')
            add(window['qualification_log'])
            require(type(window['observations']) is list and len(window['observations']) == (12 if window['label'] in ('house', 'shop') else 2),
                    'Required capture preparation observations are missing')
            for value in window['observations']:
                add(value['status']); add(value['screenshot'])
                exact(value['camera_evidence'], ('camera_eye', 'camera_target'), 'Missing original camera preparation records')
                for camera in value['camera_evidence'].values(): add(camera['screenshot'])
            require(type(window['export_cycle_observations']) is list and 3 <= len(window['export_cycle_observations']) <= 10000,
                    'Original export preparation observations are missing')
            for value in window['export_cycle_observations']: add(value['screenshot'])
        if run['mode'] == 'guest-reconnect':
            reconnect = run['reconnect']
            exact(reconnect, ('before_status', 'after_status', 'recording_before', 'recording_after', 'fence_control_id',
                              'world_sync_ready', 'marker_start', 'marker_end', 'movement'), 'Unknown reconnect preparation fields')
            add(reconnect['before_status']); add(reconnect['after_status']); movement_refs(reconnect['movement'])
        else: require(run['reconnect'] is None, 'Another case cannot replace the explicit reconnect preparation')
        require(not paths & selected, 'Original guest case files cannot be shared across runs')
        selected.update(paths)
        cases.append({'case_id': run['mode']+'-'+run['slot'].lower(), 'mode': run['mode'], 'slot': run['slot'],
                      'run_id': run['run_id'], 'original_files': len(paths),
                      'original_bytes': sum(inputs.files[str(path)]['bytes'] for path in paths)})
    # Named selection: not inputs.files, which also includes the mutable Depot
    # and other packaging dependencies consumed by verify_build above.
    originals = [{'file': path.relative_to(inputs.base).as_posix(), **inputs.files[str(path)]} for path in sorted(selected)]
    owning = {key: build[key] for key in ('source', 'main', 'harness', 'harnessManifestSha256', 'version', 'tag',
                                         'isoName', 'isoSha256', 'isoDolSha256')}
    inventory = {'schema': 1, 'kind': 'animaltown-console-guest-original-inventory', 'owning': owning,
                 'cases': cases, 'files': originals}
    require(len(encoded(inventory)) <= 32*1024*1024, 'Original guest inventory exceeds the existing record bound')
    summary = {'schema': 1, 'kind': 'animaltown-console-guest-capture-summary',
               'qualification_decision': 'not-evaluated', 'physical_hardware': False,
               'owning': owning, 'cases': cases, 'capture_digest': hashlib.sha256(encoded(inventory)).hexdigest(),
               'original_files': len(originals), 'original_bytes': sum(value['bytes'] for value in originals)}
    require(len(encoded(summary)) <= 65536, 'Compact guest capture summary exceeds the existing small-JSON bound')
    inputs.unchanged()
    return {'summary': summary, 'inventory': inventory, 'inputs': inputs}


def verify_guest_cases(specification, base, expected):
    inputs = GuestInputs(base); artifact_verified = False
    try:
        rows = catalog_cases(specification)
        require(number(expected.get('camera_fov_degrees')) and 0 < expected['camera_fov_degrees'] < 180,
                'Owning source camera projection is required')
        build = verify_build(inputs, specification['build'], expected); artifact_verified = True
        manifest = inputs.json(specification['build']['validation_manifest'])
        recording_origins = set()
        cases = [verify_run(inputs, row, build, expected, manifest, recording_origins) for row in rows]
        require(len({case['dolphin_package_sha256'] for case in cases}) == 1 and
                all(case['configurations'] == cases[0]['configurations'] for case in cases),
                'Guest cases did not use the same identified executable/configuration snapshot')
        inputs.unchanged()
        return {'schema': 1, 'kind': 'animaltown-console-guest-verification', 'artifact_provenance_verified': True,
                'qualification_provenance_verified': True, 'build': build, 'cases': cases, 'files': inputs.receipts(),
                'comparison': {'result': 'pass'}, 'physical_hardware': False,
                'scope': 'Original guest AVI/source packets/actions/ACKs; derived public native markers and pre-cleanup C# private-card CI witness. Console replay cursor remains unknown.'}
    except (EvidenceError, WindowError, QualificationError, OSError, KeyError, TypeError, ValueError,
            UnicodeError, AttributeError, IndexError, configparser.Error) as error:
        return {'schema': 1, 'kind': 'animaltown-console-guest-verification',
                'artifact_provenance_verified': artifact_verified, 'qualification_provenance_verified': False,
                'files': inputs.receipts(), 'comparison': {'result': 'inconclusive', 'reason': str(error)},
                'physical_hardware': False}
