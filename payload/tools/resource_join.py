"""Join collector claims to explicit original files, AVI positions and packets.

These joins establish relationships, never a resource acceptance decision by
themselves. The owning C# card verifier ran while private records still existed.
Its public receipt is checked by the outer run verifier without retaining them.
"""
import re

from profile_wire import QualificationAssembler, QualificationError
from resource_video import VideoIndex
from resource_windows import WindowError, require

HEX64 = re.compile(r'[0-9a-f]{64}\Z')


def reference(inputs, row, *, allow_empty=False):
    require(type(row) is dict and type(row.get('file')) is str and type(row.get('sha256')) is str and HEX64.fullmatch(row['sha256']),
            'Missing or malformed original file/hash reference')
    path = inputs.path(row['file'])
    if allow_empty and path.stat().st_size == 0:
        inputs.remember(path)
        import hashlib
        digest = hashlib.sha256(b'').hexdigest()
        inputs.files[str(path)] = {'bytes': 0, 'sha256': digest}
    else:
        digest = inputs.hash(row['file']).hex()
    require(row['sha256'] == digest, 'Original evidence file changed: ' + path.name)
    if 'bytes' in row:
        require(type(row['bytes']) is int and row['bytes'] == path.stat().st_size,
                'Original evidence length changed: ' + path.name)
    return path


def native_text(inputs, run):
    """The START byte offsets refer to this exact collector text, not raw logs."""
    observed = reference(inputs, run['native_log'])
    rows = run['native_logs']
    require(type(rows) is list and 0 < len(rows) <= 8, 'Missing original native logs')
    paths = [reference(inputs, row, allow_empty=True) for row in rows]
    require(len(set(paths)) == len(paths), 'Repeated original native log')
    standard = [path for path in paths if path.name == 'emulator.log']
    require(len(standard) == 1, 'Missing or ambiguous original emulator log')
    native = sorted(path for path in paths if path.name != 'emulator.log')
    chosen = native or standard
    require(all(path.stat().st_size <= 64 * 1024 * 1024 for path in paths), 'Oversized native log')
    require(observed.stat().st_size <= 64 * 1024 * 1024 and sum(path.stat().st_size for path in chosen) <= 64 * 1024 * 1024,
            'Oversized combined native evidence text')
    # Match the owning collector's universal-newline UTF-8 reads. Original raw
    # bytes remain separately hashed; replacement characters are not proof.
    try:
        text = '\n'.join(path.read_text(encoding='utf-8', errors='strict') for path in chosen)
        require(observed.read_text(encoding='utf-8', errors='strict') == text,
                'Collector native text differs from original logs')
    except UnicodeError as error:
        raise WindowError('Native evidence has invalid UTF-8') from error
    return text


def screenshot(inputs, evidence):
    path = reference(inputs, evidence['screenshot'])
    require(path.stat().st_size <= 16 * 1024 * 1024, 'Oversized observation image')
    with path.open('rb') as stream:
        require(stream.read(8) == b'\x89PNG\r\n\x1a\n', 'Observation image is not the original PNG')


def packet_ack(inputs, video, index, packet, evidence, window_bounds):
    require(type(packet) is dict and packet.get('kind') in ('world', 'camera_eye', 'camera_target') and
            type(packet.get('session')) is int and type(packet.get('sequence')) is int,
            'Malformed live packet acknowledgement')
    bounds = index.bounds(evidence['recording_before'], evidence['recording_after'])
    require(window_bounds[0] <= bounds[0] <= bounds[1] <= window_bounds[1],
            'Live acknowledgement lies outside its capture range')
    screenshot(inputs, evidence)
    key = packet['session'], packet['sequence'], packet['kind']
    actual = video['live'].get(key)
    require(actual is not None and actual['decoded'] == packet and
            any(index.inside(location, bounds) for location in actual['locations']),
            'Live acknowledgement is absent from its original recording range')
    return bounds


def waypoint(inputs, video, index, ack, window, fixture):
    bounds = window['video_bounds']
    world = ack['world']
    require(world['session'] == window['session'], 'Waypoint belongs to another capture')
    packet_ack(inputs, video, index, world, ack, bounds)
    cameras = ack.get('camera_evidence')
    require(type(cameras) is dict and set(cameras) == {'camera_eye', 'camera_target'},
            'Cached cameras lack individual original recording ranges')
    for kind in ('camera_eye', 'camera_target'):
        camera = ack[kind]
        require(camera['session'] == world['session'] and 0 <= world['sequence'] - camera['sequence'] <= 16,
                'Camera acknowledgement is stale or belongs to another capture')
        packet_ack(inputs, video, index, camera, cameras[kind], bounds)
    goal = ack.get('goal')
    require(type(goal) is dict and type(goal.get('name')) is str, 'Missing observed route goal')
    prepared = [point for point in fixture['route'] if point['name'] == goal['name']]
    if prepared:
        require(len(prepared) == 1 and goal == prepared[0], 'Route goal was edited after input preparation')
        require(world['room'] == goal['room'], 'Waypoint did not enter the actual prepared room')
        if ack.get('portal_only') is True:
            require(goal.get('building') in (3,7) and goal['name'] in ('inside-3','exit-3','inside-7','exit-7'),
                    'Only an actual prepared room transition can use a portal acknowledgement')
        else:
            require('portal_only' not in ack or ack['portal_only'] is False, 'Malformed portal acknowledgement')
            require(abs(world['player_x'] - goal['x']) <= .28 and abs(world['player_z'] - goal['z']) <= .28,
                    'Waypoint did not reach its actual prepared position')
    else:
        require(goal == {'name': window['name']} and window['name'].startswith(('steady-dense-', 'extended-dense')),
                'Unrecognized observed waypoint')
    return world['sequence']


def actions(index, rows):
    require(type(rows) is list and len(rows) <= 20000, 'Missing or excessive original controller journal')
    cursor_fields = {'before', 'after', 'neutral', 'pressed', 'held', 'released', 'entry_pressed',
                     'entry_presented', 'capture_pressed', 'capture_held'}
    prior = 0
    for action in rows:
        require(type(action) is dict and action.get('kind') in ('chord', 'move', 'pairing-entry', 'profiling-prefix') and
                action.get('completed') is True and not any('failure' in key for key in action),
                'An original controller action failed or is incomplete')
        first, last = index.bounds(action['before'], action['after'])
        if action['kind'] == 'move':
            # Movement's after cursor is taken before the guaranteed neutral
            # cleanup; retain that later release boundary as part of the action.
            last = max(last, index.cursor(action['released']))
        require(first >= prior, 'Original controller actions overlap or were reordered')
        for key in cursor_fields & set(action):
            value = index.cursor(action[key])
            require(first <= value <= last, 'Controller action contains an unrelated recording cursor')
        prior = last


def frozen_window(inputs, video, index, row, qualified, records):
    bounds = index.bounds(row['recording_start'], row['recording_end'])
    require(bounds[1] > bounds[0], 'Empty original capture recording range')
    require(not any(index.inside(value['location'], bounds) for value in video['invalid']),
            'A claimed original range contains an invalid telemetry packet')
    identity = qualified['session'], qualified['last_sequence']
    actual = video['frozen'].get(identity)
    require(actual is not None, 'Original video lacks this frozen session')
    require(actual['assembler'].records() == records, 'Original video and native frozen canonical records differ')
    assembler = QualificationAssembler()
    for packet in actual['packets']:
        if index.inside(packet['location'], bounds): assembler.add(packet['words'])
    require(assembler.records() == records and len(assembler.parts) == 242,
            'Capture range lacks its complete original 242-packet frozen export')
    begin, end = index.bounds(row['export_cycle_begin'], row['export_cycle_end'])
    require(bounds[0] <= begin < end <= bounds[1] and end - begin >= 500,
            'Original frozen export has insufficient presentation coverage')
    canonical_ordinals = {index.location(packet['location']) for packet in actual['packets']}
    require(all(ordinal in canonical_ordinals for ordinal in range(begin+1,end+1)),
            'Export cycle contains a presentation without this exact canonical frozen identity')
    require(not any(begin < index.location(location) <= end for entry in video['live'].values() for location in entry['locations']) and
            not any(begin < index.location(packet['location']) <= end for key,entry in video['frozen'].items() if key != identity for packet in entry['packets']),
            'Export cycle contains a live packet or another frozen capture identity')
    require(not any(index.inside(location, (begin, end)) for location in video['unrecognized']),
            'Claimed export cycle contains frames without the frozen pixel band')
    observations = row['export_cycle_observations']
    require(type(observations) is list and 3 <= len(observations) <= 10000,
            'Missing actual frozen pixel cycle observations')
    wraps = 0;last = None;prior_end = begin;prior_vi = row['export_cycle_begin']['vi_frames']
    for observation in observations:
        observed_bounds = index.bounds(observation['recording_before'], observation['recording_after'])
        require(begin <= observed_bounds[0] <= observed_bounds[1] <= end, 'Frozen pixel observation lies outside export')
        require(observed_bounds[0] >= prior_end and observation['recording_before']['vi_frames'] >= prior_vi,
                'Original frozen pixel observations were reordered or overlap')
        prior_end = observed_bounds[1];prior_vi = observation['recording_after']['vi_frames']
        screenshot(inputs, observation)
        words = observation['words'];single = QualificationAssembler();single.add(words)
        require(single.identity == identity, 'Frozen pixel observation belongs to another capture')
        require(any(packet['words'] == words and index.inside(packet['location'], observed_bounds) for packet in actual['packets']),
                'Frozen pixel observation is absent from its original AVI range')
        kind, offset = words[6:8]
        lengths = {key: len(value) for key, value in records.items()}
        expected = 0 if kind == 1 else 241 if kind == 255 else 1 + sum((length + 2) // 3 for key, length in lengths.items() if key < kind) + offset // 3
        require(observation['packet_index'] == expected, 'Frozen pixel index differs from canonical packet order')
        if last is not None and expected < last: wraps += 1
        require(observation['observed_wraps'] == wraps, 'Frozen pixel wrap count was edited')
        last = expected
    require(wraps >= 2, 'Original frozen pixels do not establish a complete actual export cycle')
    return bounds


def scene_video(video, index, window, role):
    """Verify every displayed scene sequence; only the precise terminal lag is allowed.

    Scene() records sequence+1. Complete() prepares that packet after Draw().
    The next Draw displays it. A manual freeze before the next Draw can replace
    exactly the last completed live packet with the frozen export. OBS64 still
    includes that final scene, and all its canonical words must match video.
    """
    obs = window['qualified']['observations'];first,last = obs['first_sequence'],obs['last_sequence']
    entries = {}
    chronology = []
    for (session, sequence, kind), value in video['live'].items():
        if session != window['session']: continue
        locations = [location for location in value['locations'] if index.inside(location, window['video_bounds'])]
        if not locations: continue
        require(first <= sequence <= last, 'Original live scene lies outside frozen source coverage')
        require(sequence not in entries, 'Original scene sequence has conflicting packet kinds')
        entries[sequence] = value
        chronology.extend((index.location(location),sequence) for location in locations)
    chronology.sort()
    require(all(before[0] < after[0] and before[1] <= after[1] for before,after in zip(chronology,chronology[1:])),
            'Original live scene presentations were reordered or replayed')
    if not obs['scene_frames']:
        require(not entries, 'Setup video unexpectedly contains game scene packets')
        return {'displayed_scenes': 0, 'terminal_scene_in_frozen_only': False}
    require(last > first and entries and min(entries) == first and max(entries) in (last-1,last) and
            len(entries) == max(entries)-first+1,
            'Original video has an interior gap or an unsupported source-sequence boundary')
    schedule = ('world','world','camera_eye','camera_eye','world','world','camera_target','camera_target')
    steady = window['name'].startswith(('steady-dense-', 'extended-dense'))
    for sequence, value in entries.items():
        packet = value['decoded'];kind = packet['kind']
        require(kind == schedule[(sequence-first)%8], 'Original live packet scheduling differs from the owning producer')
        if kind == 'world':
            require(packet['flags'] & 1 and obs['room_mask'] & 1 << packet['room'],
                    'Live world room/scene contradicts frozen observations')
            require(obs['player_bounds']['x_min'] <= packet['player_x'] <= obs['player_bounds']['x_max'] and
                    obs['player_bounds']['z_min'] <= packet['player_z'] <= obs['player_bounds']['z_max'],
                    'Live player position contradicts frozen source bounds')
            if role == 'baseline':
                require(packet['local_slot'] is None and not packet['flags'] & (2|4|64) and
                        packet['roster_mask'] == packet['remote_draw_mask'] == 0, 'Baseline video contains an active participant')
            else:
                require(packet['local_slot'] == 0 and packet['flags'] & 6 == 6 and not packet['flags'] & 64 and
                        packet['roster_mask'] == 7, 'Original online video lost the current validated three-player roster')
            if steady:
                require(packet['room'] == 0 and packet['flags'] & 153 == 153 and
                        packet['remote_draw_mask'] == (6 if role == 'online' else 0),
                        'Steady live video lacks actual winter/camera/visible terrain or remote submissions')
        elif steady:
            bounds = obs[kind+'_bounds']
            require(all(lower <= coordinate <= upper for lower,coordinate,upper in
                        zip(bounds['minimum'],packet['coordinates'],bounds['maximum'])),
                    'Live camera contradicts frozen source bounds')
    return {'displayed_scenes': len(entries), 'first_sequence': first,
            'last_displayed_sequence': max(entries), 'terminal_scene_in_frozen_only': last not in entries,
            'scope': 'Every source sequence before the terminal scene is independently decoded; '
                     'a manual freeze may retain only the last completed scene in exact frozen OBS64.'}
