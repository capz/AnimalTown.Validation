"""Read-only sidecar for unmodified Dolphin runs. See external-observer.md."""
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import time

from resource_provenance import HEX64, json_bytes, require, validate_dol


def boot_hash(disc):
    """Hash just the boot DOL, without FST alignment or compact-disc padding."""
    with Path(disc).open('rb') as image:
        header = image.read(0x42c)
        require(len(header) == 0x42c and header[28:32] == b'\xc2\x33\x9f\x3d', 'Not a GameCube image')
        offset, limit = struct.unpack_from('>II', header, 0x420)
        require(0x2460 <= offset < limit <= os.fstat(image.fileno()).st_size, 'Bad boot DOL range')
        image.seek(offset)
        directory = image.read(256)
        require(len(directory) == 256, 'Missing DOL header')
        sections = struct.unpack_from('>54I', directory)
        length = max([256] + [sections[i]+sections[36+i] for i in range(18) if sections[36+i]])
        require(length <= min(limit-offset, 32*1024*1024), 'DOL overlaps filesystem')
        image.seek(offset)
        dol = image.read(length)
        validate_dol(dol)
        return hashlib.sha256(dol).hexdigest()


def number(value):
    return type(value) in (float, int) and math.isfinite(value)


def check_frame(frame, previous, dol):
    require(type(frame) is dict and frame.get('dol_sha256') == dol and
            type(frame.get('presentation')) is int and frame['presentation'] > 0 and
            type(frame.get('clock_us')) is int and frame['clock_us'] >= 0 and
            type(frame.get('vi')) is int and frame['vi'] >= frame['presentation'] and
            HEX64.fullmatch(frame.get('rgb_sha256','')) and frame.get('complete') is True,
            'Invalid, incomplete or mismatched debugger presentation')
    if previous:
        require(frame['presentation'] == previous['presentation'] + 1 and
                frame['vi'] > previous['vi'] and frame['clock_us'] > previous['clock_us'],
                'Gap or reversal in debugger presentation coverage')
    require(type(frame.get('events')) is list, 'Missing debugger event list')
    last = previous['clock_us'] if previous else 0
    for event in frame['events']:
        require(type(event) is dict and type(event.get('kind')) is str and event['kind'] and
                type(event.get('clock_us')) is int and last <= event['clock_us'] <= frame['clock_us'],
                'Unordered or malformed debugger event')
        last = event['clock_us']


def scene(frame, session):
    world = frame.get('world')
    require(type(world) is dict and type(world.get('room')) is int and
            type(world.get('scene_kind')) is int and number(world.get('player_x')) and
            number(world.get('player_z')), 'Missing debugger world state')
    camera = frame.get('camera')
    if world['scene_kind'] != 4 or camera is not None:
        require(type(camera) is dict and
                all(type(camera.get(k)) is list and len(camera[k]) == 3 and
                    all(number(v) for v in camera[k]) for k in ('eye','target')) and
                all(type(camera.get(k)) is int and camera[k] > 0 for k in ('width','height')),
                'Missing debugger camera state')
    return dict(world, session=session, sequence=frame['presentation']), camera


class Observer:
    """Follow a debugger-owned JSONL file written beside this run's artifacts."""
    def __init__(self, context):
        self.root = Path(context['root'])
        self.dol = boot_hash(context['disc'])
        self.path = self.root / 'debugger.jsonl'
        self.pid = context['p'].pid
        self.offset = 0
        self._frames = []
        self.identity = None

    def frames(self):
        if not self.path.exists():
            return self._frames
        require(not self.path.is_symlink() and self.path.is_file(), 'Invalid observer input')
        with self.path.open('rb') as source:
            stat = os.fstat(source.fileno())
            key = (stat.st_dev, stat.st_ino)
            require(self.identity in (None, key) and stat.st_size >= self.offset, 'Replaced or truncated observer input')
            self.identity = key
            source.seek(self.offset)
            while line := source.readline(1024*1024):
                require(len(line) < 1024*1024, 'Excessive debugger presentation')
                if not line.endswith(b'\n'):
                    break
                frame = json_bytes(line)
                require(frame.get('pid') == self.pid, 'Observer belongs to another Dolphin process')
                check_frame(frame, self._frames[-1] if self._frames else None, self.dol)
                if not self._frames:
                    require(frame['presentation'] == 1, 'Debugger missed boot')
                self._frames.append(frame)
                self.offset = source.tell()
        return self._frames

    def publish(self, row, alive, timeout=30):
        first = row['recording_start']['presentations']
        end = row['recording_end']['presentations']
        require(end > first, 'Empty debugger observation window')
        deadline = time.monotonic() + timeout
        while len(self.frames()) < end:
            alive()
            require(time.monotonic() < deadline, 'Missing debugger presentations')
            time.sleep(.025)
        path = self.root / ('observations-%03d.json' % row['id'])
        data = json.dumps({'schema':1, 'dol_sha256':self.dol, 'id':row['id'], 'name':row['name'],
                           'frames':self._frames[first:end]}, allow_nan=False, separators=(',',':')).encode()
        with path.open('xb') as stream:
            stream.write(data)
        row['observation'] = {'file':path.name, 'sha256':hashlib.sha256(data).hexdigest(), 'bytes':len(data)}


def verify_window(inputs, index, row, dol):
    from resource_join import reference
    require(HEX64.fullmatch(dol), 'Missing exact candidate DOL identity')
    ref = row['observation']
    reference(inputs, ref)
    data = json_bytes(inputs.read(ref['file'], 128*1024*1024))
    require(data.get('schema') == 1 and data.get('dol_sha256') == dol and data.get('id') == row['id'] and
            data.get('name') == row['name'], 'Observation belongs to another scenario or DOL')
    first, end = index.bounds(row['recording_start'], row['recording_end'])
    frames = data.get('frames')
    require(type(frames) is list and len(frames) == end-first > 0, 'Incomplete observer coverage')
    previous = None
    for i, frame in enumerate(frames, first):
        check_frame(frame, previous, dol)
        require(type(frame.get('pid')) is int and frame['pid'] > 0 and frame['pid'] == frames[0]['pid'] and
                frame['presentation'] == i+1 and frame['vi'] == index.vis[i] and
                frame['rgb_sha256'] == index.video['rgb_sha256'][i], 'Debugger/AVI frame mismatch')
        if frame.get('world') is not None:
            frame['world'], frame['camera'] = scene(frame, row['id'])
        previous = frame
    return frames


def verify_ack(index, frames, ack):
    first, end = index.bounds(ack['recording_before'], ack['recording_after'])
    ordinal = ack['world']['sequence']
    require(type(ordinal) is int and frames[0]['presentation'] <= ordinal <= frames[-1]['presentation'] and
            first <= ordinal <= end, 'Waypoint is outside its original input and recording boundaries')
    actual = frames[ordinal-frames[0]['presentation']]
    require(ack['world'] == actual['world'] and ack['camera'] == actual['camera'] and
            actual['camera'] is not None, 'Waypoint differs from the original debugger observation')
    return ordinal


def allocator_interval(samples, start_us, end_us, previous_serial):
    """Fold a complete debugger event interval, including short-lived peaks."""
    require(samples and samples[0]['op']=='begin' and samples[-1]['op']=='end' and
            samples[0]['clock_us']==start_us and samples[-1]['clock_us']==end_us,
            'No allocator boundaries at both presentations')
    last_us = start_us
    for sample in samples:
        require(type(sample.get('serial')) is int and sample['serial']==previous_serial+1 and
                last_us <= sample['clock_us'] <= end_us and sample['allocator']==samples[0]['allocator'] and
                sample['managed_bytes']==samples[0]['managed_bytes'] and
                sample['protected_bytes']==samples[0]['protected_bytes'] and
                all(type(sample.get(key)) is int and sample[key]>=0
                    for key in ('native_free','ordinary_block','protected_block')),
                'Discontinuous allocator trace or a layout change')
        previous_serial = sample['serial']
        last_us = sample['clock_us']
    low = min(samples, key=lambda value:value['native_free'])
    result = {'continuous':True,'min_native_free':low['native_free'],'minimum_us':low['clock_us'],
              'min_ordinary_block':min(v['ordinary_block'] for v in samples),
              'min_protected_block':min(v['protected_block'] for v in samples),
              'allocator':low['allocator'],'managed_bytes':low['managed_bytes'],
              'protected_bytes':low['protected_bytes'],'first_serial':samples[0]['serial'],
              'last_serial':previous_serial}
    if 'probe' in low:
        result['probe'] = low['probe']
    return result, previous_serial


def adapt(trace, images, output, dol, pid):
    """Join Dolphin debugger event order to one lossless frame per presentation."""
    from resource_video import FRAME_BYTES
    previous = None
    samples, events = [], []
    last_us, serial = 0, 0
    for line in trace:
        require(line.endswith(b'\n') and len(line)<1024*1024, 'Incomplete/excessive debugger record')
        item = json_bytes(line)
        require(item.pop('pid')==pid and item.pop('dol_sha256')==dol, 'Debugger process or boot DOL mismatch')
        kind = item.pop('record')
        require(type(item['clock_us']) is int and item['clock_us']>=last_us, 'Debugger clock reversed')
        last_us = item['clock_us']
        if kind=='allocator':
            samples.append(item)
        elif kind=='event':
            events.append(item)
        else:
            require(kind=='present' and not {'memory','rgb_sha256','events'}.intersection(item),
                    'Expected raw presentation, not a pre-computed observation')
            frame = next(images,None)
            require(frame is not None and len(frame)==FRAME_BYTES,'Missing or incomplete presentation pixels')
            item.update(pid=pid,dol_sha256=dol,rgb_sha256=hashlib.sha256(frame).hexdigest(),events=events)
            if samples:
                item['memory'],serial = allocator_interval(samples, previous['clock_us'] if previous else 0,
                                                           item['clock_us'],serial)
            check_frame(item, previous, dol)
            if previous is None:
                require(item['presentation']==1,'Missing boot presentation')
            output.write(json.dumps(item,allow_nan=False,separators=(',',':'))+'\n')
            output.flush()
            previous=item
            samples, events = [], []
    require(previous is not None and not samples and not events and next(images,None) is None,
            'Empty, unpaired or incomplete debugger/recording stream')
    return previous['presentation']


def rgb_stream(source):
    from resource_video import FRAME_BYTES
    while block := source.read(FRAME_BYTES):
        yield block


def main():
    """The live inputs can be owned pipes. Use finalized AVI files for replay."""
    import argparse
    from resource_video import rgb_frames
    parser=argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument('--iso',type=Path,required=True)
    parser.add_argument('--pid',type=int,required=True)
    parser.add_argument('--trace',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--avi',type=Path,nargs='+')
    source.add_argument('--rgb',type=Path)
    args=parser.parse_args()
    require(args.pid>0,'Missing Dolphin process identity')
    dol=boot_hash(args.iso)
    with args.trace.open('rb') as trace, args.output.open('x',encoding='utf-8',newline='\n') as output:
        if args.rgb:
            with args.rgb.open('rb') as stream:
                count=adapt(trace,rgb_stream(stream),output,dol,args.pid)
        else:
            frames=(frame for path in args.avi for frame in rgb_frames(path))
            count=adapt(trace,frames,output,dol,args.pid)
        require(boot_hash(args.iso)==dol,'Boot DOL changed during observation')
        print(count,'presentations for',dol)


if __name__=='__main__':
    main()
