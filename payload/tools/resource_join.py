"""Join collector claims to explicit original files, AVI positions and debugger observations.

These joins establish relationships, never a resource acceptance decision by
themselves. The owning C# card verifier ran while private records still existed.
Its public receipt is checked by the outer run verifier without retaining them.
"""
import re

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
    """Match the collector's source text to its original logs."""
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


def waypoint(index, ack, window, fixture):
    from external_observer import verify_ack
    verify_ack(index, window['frames'], ack)
    world = ack['world']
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
        require(type(action) is dict and action.get('kind') in ('chord', 'move') and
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
