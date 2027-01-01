"""Collect debugger observations and controller journals against lossless AVI."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import time
import uuid

from resource_capture import BUTTONS, PresentedInputs, startup_observation

from external_observer import Observer, scene

PROFILES = {'development': (600, 3600), 'full': (6000, 36000)}
PORTAL_SETTLE_SCENES = 100
MAXIMUM_PREPARES = 127


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def save(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')
    temporary.replace(path)


def progress(current, previous):
    delta = (current - previous) & 0xffffffff
    if not 0 < delta < 0x80000000:
        raise ValueError('Live observer sequence did not advance')
    return delta


class ResourceRun:
    def __init__(self, context, fixture, prepared, role, profile='development'):
        if role not in ('baseline', 'online') or profile not in PROFILES:
            raise ValueError('Unknown resource role/profile')
        self.c = context
        self.root, self.fixture, self.prepared = [Path(value).resolve() for value in (context['root'], fixture, prepared)]
        self.role, self.profile = role, profile
        import sys
        sys.path.insert(0, str(Path(context['__file__']).resolve().parents[1] / 'docs/performance'))
        from avi_guest_clock import AviGuestClock
        self.clock = AviGuestClock(context['user'] / 'Dump/Frames', track_locations=True)
        if os.get_blocking(context['controller']):
            raise ValueError('Resource collection requires its owned nonblocking controller')
        self.inputs = PresentedInputs(context['controller'], self.clock, self.alive, 180)
        self.observer = Observer(context)
        self.current = None
        self.request_id = 0
        self.sample_id = 0
        self.handled_world_exits = 0
        self.position_ready = False
        self.startup_step='before-first-action';self.startup_sequence=0
        self.startup_active=True;self.startup_sample_at=0
        self.fixture_data = json.loads((self.prepared / 'fixture.json').read_text())
        self.report = {'schema': 1, 'producer': 'animaltown-resource-target', 'run_id': str(uuid.uuid4()),
                       'role': role, 'profile': profile, 'physical_hardware': False,
                       'qualification_decision': 'not-evaluated', 'windows': [], 'dol_sha256': self.observer.dol,
                       'actions': self.inputs.actions, 'recordings': [], 'configurations': {},
                       'stages': {'scenario_complete': False, 'card_exported': False},
                       'artifacts': {'iso': {'file': str(context['disc']), 'sha256': sha256(context['disc'])}},
                       'fixture': {'receipt': {'file': str(self.prepared / 'fixture.json'), 'sha256': sha256(self.prepared / 'fixture.json')},
                                   'canonical': {'file': str(self.prepared / role / 'canonical.bin'), 'sha256': sha256(self.prepared / role / 'canonical.bin')},
                                   'initial_records': self.fixture_data['records']}}
        self.persist()

    def persist(self):
        if self.startup_active:
            events = (event for frame in self.observer.frames() for event in frame['events'])
            self.startup_sequence+=1
            self.report['startup']=startup_observation(self.report['run_id'],self.role,self.startup_step,
                                                       events,self.inputs.actions,self.startup_sequence)
            self.startup_sample_at=time.monotonic()
        save(self.root / 'resource-run.json', self.report)

    def alive(self):
        self.c['check_runtime_failure']()
        if self.c['p'].poll() is not None:
            raise AssertionError('Dolphin stopped during resource collection')
        text = self.c['runtime_log_text']()
        # Boot only: do not add sampling writes to measured gameplay windows.
        if self.startup_active and time.monotonic()-self.startup_sample_at>=.5:self.persist()
        if re.search(r'ANIMALTOWN ONLINE (LINK|FLOW|RETURN|PUBLICATION) FAILED', text):
            raise AssertionError('Native online operation failed during resource collection')

    def wait(self, predicate, name, seconds=240):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.alive()
            result = predicate()
            if result:
                return result
            time.sleep(.02)
        raise TimeoutError('Resource target did not acknowledge ' + name)

    def press(self, button):
        return self.inputs.chord((button,), hold=4, release=4)

    def command(self, operation, **fields):
        self.request_id += 1
        request = {'schema': 1, 'id': self.request_id, 'operation': operation, **fields}
        record = {'request': request, 'recording_before': self.inputs.cursor(), 'status': 'pending'}
        self.report.setdefault('companion_commands', []).append(record)
        self.persist()
        if operation == 'prepare' and sum(row['request']['operation'] == 'prepare' for row in self.report['companion_commands']) > MAXIMUM_PREPARES:
            record.update(status='rejected', failure_kind='ResourcePreparationLimit')
            self.persist()
            raise AssertionError('Resource preparation limit reached; complete history is retained')
        save(self.fixture / 'request.json', request)
        def accepted():
            path = self.fixture / 'ack.json'
            if not path.exists(): return None
            ack = json.loads(path.read_text())
            return ack if ack.get('id') == self.request_id else None
        ack = self.wait(accepted, 'companion ' + operation, 180)
        record.update(ack=ack, recording_after=self.inputs.cursor(), status=ack.get('status', 'invalid'))
        self.persist()
        if ack.get('status') != 'complete':
            raise AssertionError('Resource companion action rejected: ' + str(ack.get('error', 'unknown')))
        if self.current is not None:
            self.current.setdefault('companion_acks', []).append({'request': request, 'ack': ack, 'recording': self.inputs.cursor()})
        return ack

    def prepare_companions(self):
        if self.role != 'online': return
        ack = self.command('prepare', seconds=300)
        if len(ack.get('prepared_access_seconds', [])) != 2 or min(ack['prepared_access_seconds']) < 300:
            raise AssertionError('Companion preparation lacks actual five-minute lease headroom')
        for index, goal in enumerate(self.fixture_data['companions'], 1):
            observed = next((actor for actor in ack['companions'] if actor['slot'] == index), None)
            if observed is None or observed['room'] != 0 or math.hypot(observed['x'] - goal['prepared_target_x'], observed['z'] - goal['prepared_target_z']) > .28:
                self.command('stage', companion=index)

    def sample(self, room=None, fresh=None, *, seconds=180):
        before = self.inputs.cursor()
        def observed():
            frames = self.observer.frames()
            if not frames: return None
            end = self.inputs.cursor()
            ordinal = min(len(frames), end['presentations'])
            if ordinal <= max(fresh or 0, self.current['recording_start']['presentations']) or ordinal < before['presentations']:
                return None
            frame = frames[ordinal-1]
            if not frame.get('world') or frame['world']['scene_kind'] == 4: return None
            world, camera = scene(frame, self.current['id'])
            if room is not None and world['room'] != room: return None
            return {'world': world, 'camera': camera, 'recording_before': before, 'recording_after': end}
        return self.wait(observed, 'debugger scene and synchronized original frame', seconds)

    def start_window(self, name, **metadata):
        row = self.new_window(name)
        row.update(metadata)
        row['attempt'] = 1 + sum(item is not row and item['name'] == name and item.get('segment') == row.get('segment') for item in self.report['windows'])
        return row

    def new_window(self, name):
        if self.current is not None: raise RuntimeError('A resource capture is already active')
        row = {'id': len(self.report['windows']) + 1, 'name': name,
               'attempt': 1 + sum(item['name'] == name for item in self.report['windows']),
               'status': 'collecting', 'recording_start': self.inputs.cursor(),
               'actions': [], 'waypoint_acks': []}
        self.report['windows'].append(row)
        self.current, self.action_at = row, len(self.inputs.actions)
        self.persist()
        return row

    def fixture_status(self):
        return json.loads((self.fixture / 'status.json').read_text())

    def pairing_entry(self):
        self.start_window('pairing')
        self.press('Z')

    def finish_window(self):
        row = self.current
        if row is None: raise RuntimeError('No resource window is active')
        row['recording_end'] = self.inputs.cursor()
        self.observer.publish(row, self.alive)
        row['actions'] = list(range(self.action_at, len(self.inputs.actions)))
        row['status'] = 'collected'
        self.persist()
        self.current = None

    def setup(self, name, *, trigger=None):
        self.start_window(name)
        if trigger is not None: trigger()
        self.wait(lambda: self.c['runtime_log_text']().count('ANIMALTOWN ONLINE WORLD SYNC READY') >
                  self.handled_world_exits, 'verified world synchronization', 1200)
        self.wait(lambda: self.observer.frames() and (self.observer.frames()[-1].get('world') or {}).get('online'),
                  'online world presentation')
        self.finish_window()
        self.position_ready = False
        self.handled_world_exits = self.c['runtime_log_text']().count('ANIMALTOWN ONLINE WORLD SYNC READY')

    def credential_remaining(self):
        frames = self.observer.frames()
        deadlines = [e['deadline_us'] for frame in frames for e in frame['events']
                     if e['kind'] == 'credential']
        if not deadlines: raise AssertionError('Missing actual credential deadline event')
        return (deadlines[-1] - frames[-1]['clock_us']) / 1000000 - 5

    def renewal_if_due(self, required=90):
        if self.role != 'online' or self.credential_remaining() >= required: return
        generation = self.fixture_status()['generation']
        next_preparation = time.monotonic() + 120
        def reached_setup():
            nonlocal next_preparation
            if self.c['runtime_log_text']().count('ANIMALTOWN ONLINE WORLD EXIT') >= self.handled_world_exits: return True
            if time.monotonic() >= next_preparation:
                # This wait is outside every capture. Server-wall-clock guest
                # leases may need normal renewal before a slow guest-clock
                # owner reaches expiry; never replace them inside a window.
                self.command('prepare', seconds=300);next_preparation = time.monotonic() + 120
            return False
        self.wait(reached_setup, 'legitimate credential expiry at the held setup boundary', 1200)
        self.setup('renewal')
        self.wait(lambda: self.fixture_status()['generation'] > generation, 'actual renewed credential generation')
        self.prepare_companions()

    def wait_sync(self):
        first = self.current['recording_start']['presentations']
        def complete():
            stages = [event['kind'] for frame in self.observer.frames()[first:] for event in frame['events']
                      if event['kind'] in ('upload', 'download', 'publication')]
            return stages == ['upload','download','publication'] and re.search(
                r'ANIMALTOWN ONLINE JOURNAL phase 0 revision [1-9]', self.c['runtime_log_text']())
        self.wait(complete, 'actual maximum upload, verified download, publication and Ready journal', 1800)

    def walk(self, goal, tolerance=.28):
        before = None
        for _ in range(400):
            ack = self.sample(goal['room'], before)
            world = ack['world']; before = world['sequence']
            if self.current and world['session'] != self.current['id']:
                raise AssertionError('Route acknowledgement belongs to another capture')
            dx, dz = goal['x'] - world['player_x'], goal['z'] - world['player_z']
            distance = math.hypot(dx, dz)
            if distance <= tolerance:
                ack['goal'] = dict(goal)
                self.current['waypoint_acks'].append(ack)
                self.persist()
                return ack
            self.inputs.move(.5 + dx / distance * .5, .5 - dz / distance * .5,
                             max(1, min(3, int(distance / .09 / 2))))
        raise TimeoutError('Actual player did not reach route waypoint ' + goal['name'])

    def cold_rooms(self):
        self.start_window('cold-rooms')
        last_room = 0
        for goal in self.fixture_data['route']:
            if goal['room'] != last_room:
                # Ordinary A opens the real doorway; admission and the observed
                # destination decide success, not the prepared room label.
                self.press('A')
                ack = self.sample(goal['room'])
                ack['goal'] = dict(goal); ack['portal_only'] = True
                self.current['waypoint_acks'].append(ack)
                self.persist()
                self.settle_portal(ack)
                last_room = goal['room']
            else:
                self.walk(goal, .10 if goal['name'] == 'return-dense-view' else .28)
        self.settle_dense()
        self.finish_window()
        self.position_ready = True

    def settle_portal(self, entry):
        # At commit, the offline door has 36-18 transition ticks and a 30-tick
        # cooldown left. Simulation is 30 Hz; ordinary retraced scenes are at
        # most 60 Hz. This conservative progress is not portal-ready telemetry:
        # the next ordinary A must still produce its actual destination ACK.
        session = self.current['id']
        world = entry['world'];previous = first = world['sequence']
        if world['session'] != session:
            raise AssertionError('Portal entry belongs to another capture')
        deadline = time.monotonic() + 180
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0: raise TimeoutError('Portal did not settle through actual source scenes')
            settled = self.sample(fresh=previous, seconds=remaining)
            observed = settled['world']
            if observed['session'] != session or observed['room'] != world['room']:
                raise AssertionError('Portal settling changed its capture or destination room')
            progress(observed['sequence'], previous);previous = observed['sequence']
            if progress(previous, first) < PORTAL_SETTLE_SCENES: continue
            settled.update(goal=dict(entry['goal']), portal_only=True, min_scene_delta=PORTAL_SETTLE_SCENES)
            entry['settled'] = settled
            self.persist()
            return settled

    def settle_dense(self):
        goal = next(point for point in self.fixture_data['route'] if point['name'] == 'dense-view')
        for _ in range(8):
            ack = self.walk(goal, .10)
            self.inputs.wait(10)
            settled = self.sample(0, ack['world']['sequence'])
            world = settled['world']
            if math.hypot(world['player_x'] - goal['x'], world['player_z'] - goal['z']) <= .10:
                settled['goal'] = dict(goal);self.current['waypoint_acks'].append(settled);self.persist();return
        raise AssertionError('Actual dense-view pose did not settle before sampling')

    def position_dense(self):
        self.start_window('positioning')
        self.settle_dense()
        self.finish_window()
        self.position_ready = True

    def dense(self, name, intervals=None, *, segment=None, seconds=None):
        if not self.position_ready: self.position_dense()
        self.start_window(name, **({'segment': segment, 'segment_guest_seconds': seconds} if segment is not None else {}))
        goal = next(point for point in self.fixture_data['route'] if point['name'] == 'dense-view')
        first = self.sample(0)
        if math.hypot(first['world']['player_x'] - goal['x'], first['world']['player_z'] - goal['z']) > .125:
            raise AssertionError('Actual player pose drifted before the static dense sample')
        first['goal'] = dict(goal);self.current['waypoint_acks'].append(first)
        beginning, previous = first['world']['sequence'], first['world']['sequence']
        # The window starts at the last observed presentation. Using
        # its deadline avoids adding the entire entry/ack delay to every fixed
        # segment; B5 still checks exact source anchors and original video.
        vi_begin = self.current['recording_start']['vi_frames']
        vi_target = vi_begin + math.ceil(seconds * 60000 / 1001) if seconds is not None else None
        # Guest scene progress drives duration. Wall time is only a bounded
        # failure deadline; it never becomes the frame/timing measurement.
        deadline = time.monotonic() + max(600, (intervals or int(seconds * 30)) * 2)
        while True:
            if time.monotonic() >= deadline: raise TimeoutError('Dense resource window exhausted its bounded deadline')
            if vi_target is not None and vi_target - self.inputs.cursor()['vi_frames'] <= 120:
                self.wait(lambda: self.inputs.cursor()['vi_frames'] >= vi_target, 'fixed segment VI deadline')
                break
            self.inputs.wait(30)
            ack = self.sample(0, previous); world = ack['world']; previous = world['sequence']
            if world['session'] != self.current['id']: raise AssertionError('Dense capture session changed')
            if world['weather'] & 235 != 235:
                raise AssertionError('Dense scene lacks actual scene, camera, winter or complete visible terrain')
            if self.role == 'online':
                slot = world['local_slot']
                if slot is None or not world['roster_fresh'] or world['roster_mask'] != 7 or world['remote_draw_mask'] != 7 ^ (1 << slot):
                    raise AssertionError('Dense resource scene lost its actual three-player roster/draw coverage')
            elif world['local_slot'] is not None or world['online'] or world['roster_mask']:
                raise AssertionError('Baseline has an active online scene')
            self.current['waypoint_acks'].append({'goal': {'name': name}, **ack})
            self.persist()
            if seconds is None and progress(previous, beginning) >= intervals + 2: break
        self.finish_window()

    def fail(self, error):
        if self.current is not None:
            self.current['status'] = 'failed';self.current['failure_kind'] = type(error).__name__
            self.current['failure_reason'] = str(error)[:512]
            self.current['actions'] = list(range(self.action_at, len(self.inputs.actions)))
            self.current['recording_end'] = self.inputs.cursor()
        self.report['failure_kind'] = type(error).__name__;self.report['failure_reason'] = str(error)[:512]
        self.persist()


def argument(name, default=None):
    import sys
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def run(context):
    role = argument('--resource-role')
    profile = argument('--resource-profile', 'development')
    driver = ResourceRun(context, argument('--resource-fixture'), argument('--resource-prepared'), role, profile)
    context['resource_driver'] = driver
    if argument('--resource-build-receipt'):
        driver.report['artifacts']['build_receipt'] = str(Path(argument('--resource-build-receipt')).resolve())
    steady, extended = PROFILES[profile]
    driver.report['plan'] = {'id': 'dense-winter-fixed-v1' if profile == 'full' else 'dense-winter-development-v1',
                             'segment_guest_seconds': 60 if profile == 'full' else None,
                             'steady_segments': 4 if profile == 'full' else 1, 'extended_segments': 21 if profile == 'full' else 1,
                             'steady_windows': 3, 'steady_intervals': steady, 'extended_intervals': extended,
                             'full_qualification_steady_intervals': 6000, 'full_qualification_extended_intervals': 36000,
                             'custom_rtc': False, 'ai_frozen': False}
    try:
        driver.press('A');driver.startup_step='profile-wait';driver.persist()
        context['wait_profiles']();driver.startup_step='second-action';driver.persist();driver.press('A')
        driver.startup_step='home-wait';driver.persist()
        driver.wait(lambda: driver.observer.frames() and driver.observer.frames()[-1].get('world'), 'home world')
        driver.startup_step='home-ready';driver.persist();driver.startup_active=False
        if role == 'online':
            driver.press('A')  # Ordinary helipad interaction, then its Online action.
            driver.pairing_entry()
            driver.wait(lambda: driver.fixture_status().get('renewed') is True, 'actual SDK credential renewal', 300)
            driver.wait(lambda: 'ANIMALTOWN ONLINE LINK SAVED' in context['runtime_log_text'](), 'actual saved pairing approval', 300)
            driver.finish_window()
            driver.start_window('maximum-sync')
            menu_count = context['runtime_log_text']().count('ANIMALTOWN ONLINE MENU READY')
            driver.press('A')
            driver.wait(lambda: context['runtime_log_text']().count('ANIMALTOWN ONLINE MENU READY') > menu_count, 'online menu')
            # Explicit Sync performs the real first checkpoint import if setup
            # merely reached its menu. Native byte/publication records and the
            # independent verifier, not this label, decide transfer coverage.
            driver.press('D_DOWN');driver.press('D_DOWN');driver.press('A')
            driver.wait_sync()
            driver.finish_window()
            driver.press('A')  # Dismiss the existing synchronized/review result.
            driver.wait(lambda: context['runtime_log_text']().count('ANIMALTOWN ONLINE MENU READY') > menu_count + 1, 'post-sync menu')
            driver.setup('wss-setup', trigger=lambda: driver.press('A'))
            driver.wait(lambda: driver.fixture_status().get('joined') is True and driver.fixture_status().get('actors') == 3, 'actual three-human session')
            for companion in (1, 2): driver.command('stage', companion=companion)
        driver.prepare_companions()
        driver.cold_rooms()
        if role == 'online':
            # Fence through the existing disposable fixture, then arm on its
            # ordinary reconnect setup panel. Native ordering is checked later.
            driver.command('fence')
            driver.wait(lambda: context['runtime_log_text']().count('ANIMALTOWN ONLINE WORLD EXIT') >= driver.handled_world_exits, 'held reconnect setup')
            driver.setup('reconnect')
            driver.wait(lambda: driver.fixture_status().get('reconnected') is True, 'actual replacement connection')
            for companion in (1, 2): driver.command('stage', companion=companion)
        for name in ['steady-dense-' + str(index) for index in range(1, 4)] + ['extended-dense']:
            segments = (21 if name == 'extended-dense' else 4) if profile == 'full' else 1
            for segment in range(1, segments + 1):
                driver.renewal_if_due(90 if profile == 'full' else (extended if name == 'extended-dense' else steady) / 30 + 90)
                driver.prepare_companions()
                if profile == 'full': driver.dense(name, segment=segment, seconds=60)
                else: driver.dense(name, extended if name == 'extended-dense' else steady)
        if role == 'online':
            menu_count = context['runtime_log_text']().count('ANIMALTOWN ONLINE MENU READY')
            driver.press('Z')
            for _ in range(3): driver.press('D_DOWN')
            driver.press('A')
            driver.wait(lambda: driver.fixture_status().get('returned') is True, 'published and acknowledged returned card', 1200)
            driver.wait(lambda: context['runtime_log_text']().count('ANIMALTOWN ONLINE MENU READY') > menu_count, 'returned online menu')
            ready = len(driver.observer.frames())
            driver.press('B')
            driver.wait(lambda: len(driver.observer.frames()) > ready and (driver.observer.frames()[-1].get('world') or {}).get('online') is False, 'returned home world')
        driver.report['stages']['scenario_complete'] = True
    except BaseException as error:
        driver.fail(error)
        raise
    finally:
        driver.persist()


def finish(context, shutdown):
    root = Path(context['root']);path = root / 'resource-run.json'
    report = json.loads(path.read_text());report['stages']['shutdown'] = shutdown
    report['stages']['card_exported'] = False;save(path, report)
    for name in ('Dolphin.ini', 'GFX.ini', 'GCPadNew.ini', 'Logger.ini'):
        file = Path(context['user']) / 'Config' / name
        report['configurations'][name] = {'file': str(file), 'sha256': sha256(file)}
    report['recordings'] = [{'file': str(file), 'bytes': file.stat().st_size, 'sha256': sha256(file)}
                            for file in sorted((Path(context['user']) / 'Dump/Frames').glob('*.avi'))]
    runtime = root / 'resource-native.log';runtime.write_text(context['runtime_log_text']())
    report['native_log'] = {'file': str(runtime), 'sha256': sha256(runtime)}
    report['native_logs'] = [{'file': str(file), 'sha256': sha256(file)} for file in
                             [root / 'emulator.log'] + sorted((Path(context['user']) / 'Logs').glob('*.log')) if file.is_file()]
    status_path = Path(context['resource_driver'].fixture) / 'status.json'
    if status_path.is_file():
        status = root / 'resource-fixture-status.json';status.write_bytes(status_path.read_bytes())
        report['fixture']['protocol_status'] = {'file': str(status), 'sha256': sha256(status)}
    save(path, report)
    if shutdown.get('forced_kill') is not False or shutdown.get('clean_exit') is not True or shutdown.get('returncode') != 0:
        raise AssertionError('Resource card verification requires a clean emulator exit')
    from jobs_smoke import write_records
    records = context['options_card_files'](root / 'MemoryCardA.USA.raw')
    normalized = {('AnimalTown-Video' if key == 'options' else 'AnimalTown-Debug' if key == 'dev_config' else key): value for key, value in records.items()}
    write_records(root / 'private-records', normalized)
    report['stages']['card_exported'] = True
    for name, key in (('AnimalTown-Debug', 'dev_config'), ('AnimalTown-Video', 'options')):
        if key in records:
            file = root / name;file.write_bytes(records[key])
            report['configurations'][name] = {'file': str(file), 'sha256': sha256(file)}
    save(path, report)


def finalize(path, proof, verifier_exit_code):
    path, proof = Path(path), Path(proof)
    report = json.loads(path.read_text())
    report['stages'].pop('card_verification', None);save(path, report)
    if verifier_exit_code != 0 or report['stages'].get('scenario_complete') is not True or report.get('failure_kind'):
        raise AssertionError('Resource collection or independent card verification failed')
    evidence = json.loads(proof.read_text())
    if evidence.get('passed') is not True or evidence.get('physical_hardware') is not False:
        raise AssertionError('Invalid independent resource card proof')
    shutdown = report['stages'].get('shutdown', {})
    if shutdown.get('clean_exit') is not True or shutdown.get('forced_kill') is not False or shutdown.get('returncode') != 0 or report['stages'].get('card_exported') is not True:
        raise AssertionError('Resource collection lacks a clean verified shutdown/export')
    report['stages']['card_verification'] = {'receipt': str(proof.resolve()), 'sha256': sha256(proof), 'verifier_exit_code': verifier_exit_code}
    save(path, report)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--finalize', nargs=3, metavar=('RUN', 'PROOF', 'VERIFIER_EXIT_CODE'), required=True)
    args = parser.parse_args()
    finalize(args.finalize[0], args.finalize[1], int(args.finalize[2]))
