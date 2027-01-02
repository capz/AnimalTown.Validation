"""Read-only ISO smoke evidence from a per-process external debugger and AVI."""
import json
from pathlib import Path
import time

from external_observer import Observer, boot_hash
from resource_provenance import Inputs, require
from resource_video import video_frames


class IsoEvidence:
    def __init__(self, context):
        self.context = context
        self.observer = Observer(context)
        self.root = Path(context['root'])
        self.consumed = 0
        self.actions = []
        self.rows = []

    def events(self, kind=None):
        frames = self.observer.frames()
        for frame in frames[self.consumed:]:
            self.rows.extend(dict(value, presentation=frame['presentation']) for value in frame['events'])
        self.consumed = len(frames)
        return self.rows if kind is None else [row for row in self.rows if row['kind'] == kind]

    def wait(self, kind, after=0, seconds=90):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.context['check_runtime_failure']()
            require(self.context['p'].poll() is None, 'Dolphin exited while waiting for ' + kind)
            for row in reversed(self.events()[after:]):
                if row['kind'] == kind:
                    return row
            time.sleep(.1)
        raise AssertionError('Missing external debugger event for ' + kind)

    def input(self, data):
        frames = self.observer.frames()
        self.actions.append({'after_presentation': len(frames), 'controller': data.decode('ascii')})

    def world(self):
        frames = self.observer.frames()
        require(frames and frames[-1].get('world') and frames[-1].get('camera'),
                'Missing rendered world presentation')
        return frames[-1]

    def finish(self, name='iso', restart=False):
        """Check all presentations after Dolphin has flushed the recording."""
        path = self.observer.path
        inputs = Inputs(self.root)
        def original(source):
            ref = source.relative_to(self.root).as_posix()
            return dict(file=ref, sha256=inputs.hash(ref).hex(), bytes=source.stat().st_size)
        frames = self.observer.frames()
        require(frames and path.stat().st_size == self.observer.offset, 'Missing or partial observer input')
        require(boot_hash(self.context['disc']) == self.observer.dol, 'Boot DOL changed during capture')
        directory = Path(self.context['user']) / 'Dump/Frames'
        if restart:
            target = directory.with_name('Frames-' + name)
            directory.rename(target)
            directory = target
            target = path.with_name(name + '-debugger.jsonl')
            path.rename(target)
            path = target
        recordings = [original(item) for item in sorted(directory.glob('*.avi'))]
        video = video_frames(inputs, recordings)
        check_presentations(frames, video, self.observer.dol)
        report = dict(schema=1, dol_sha256=self.observer.dol, debugger=original(path),
                      controller=self.actions, recordings=recordings, presentations=len(frames))
        inputs.unchanged()
        with (self.root / (name + '-evidence.json')).open('x') as output:
            json.dump(report, output, indent=2)


def check_presentations(frames, video, dol):
    require(frames and len(frames) == len(video['rgb_sha256']) == len(video['presentation_vis']),
            'Debugger does not cover every original ISO presentation')
    for index, frame in enumerate(frames):
        require(frame['dol_sha256'] == dol and frame['presentation'] == index+1 and
                frame['vi'] == video['presentation_vis'][index] and
                frame['rgb_sha256'] == video['rgb_sha256'][index], 'Debugger, original video or boot DOL differs')


def startup_order(events):
    """Check scratch release and player admission against debugger call order."""
    starts = [i for i,event in enumerate(events) if event['kind'] == 'game_start']
    require(starts, 'No observed game startup')
    result = []
    for index, start in enumerate(starts):
        end = starts[index+1] if index+1 < len(starts) else len(events)
        session = events[start:end]
        kinds = [event['kind'] for event in session]
        admissions = [(i,event['species']) for i,event in enumerate(session) if event['kind']=='model_load_begin']
        require(len(admissions)==6 and len({species for _,species in admissions})==6,
                'Expected six distinct startup species')
        model, species = admissions[0]
        require(kinds.index('terrain_bake_ready') < kinds.index('startup_terrain_ready') <
                kinds.index('buildings_load_begin') < kinds.index('buildings_load_ready') < model,
                'Species admission preceded terrain scratch retirement and building kit')
        player = kinds.index('player_model_ready')
        first = kinds.index('model_load_ready')
        require(model < player < first < admissions[1][0] and
                session[player]['species'] == session[first]['species'] == species,
                'Player instance was not reserved before the other species')
        result.append(dict(session=index,first_species=species,
                           bake_ready_before_terrain_ready_before_building_kit_before_first_model=True,
                           selected_player_ready_before_other_species=True))
    return result


def measure_scene(iso, name, moving=False, timeout=300):
    """Measure 240 unbroken presentations with debugger observations and AVI."""
    context=iso.context
    row=iso.world()
    first=row['presentation']
    deadline=time.monotonic()+timeout
    if moving:context['send_pad'](b'SET MAIN .9 .5\n')
    try:
        while len(iso.observer.frames())<first+240:
            context['check_runtime_failure']()
            require(context['p'].poll() is None and time.monotonic()<deadline,
                    'Stopped presenting during the '+name+' run')
            time.sleep(.025)
    finally:
        if moving:context['send_pad'](b'SET MAIN .5 .5\n')
    frames=iso.observer.frames()[first:first+240]
    return scene_summary(row,frames,name,moving)


def scene_summary(previous,frames,name,moving):
    require(len(frames)==240,'Incomplete scene run')
    times=[]
    for frame in frames:
        require(frame.get('camera') and frame.get('world') and frame['world']['scene_kind'] in (0,1) and
                frame['presentation']==previous['presentation']+1 and frame['clock_us']>previous['clock_us'],
                'Interrupted gameplay presentation')
        times.append(frame['clock_us']-previous['clock_us'])
        previous=frame
    times=sorted(times[5:])
    return {'name':name,'moving':moving,'hardware':False,'frames':len(frames),
            'first_presentation':frames[0]['presentation'],'last_presentation':frames[-1]['presentation'],
            'guest_fps':len(times)*1e6/sum(times),'frame_ms_p50':times[len(times)//2]/1000,
            'frame_ms_p95':times[(95*len(times)+99)//100-1]/1000}
