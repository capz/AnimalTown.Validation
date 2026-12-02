"""Read original lossless recordings, retaining packet positions for joins."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'docs/performance'))
from avi_guest_clock import AviGuestClock
from profile_wire import QualificationAssembler,QualificationError,resource_live_packet
from resource_windows import WindowError,require

FRAME_BYTES=640*480*3
BAND_TOP=368
BAND_BYTES=640*16*3


def telemetry_band(frame):
    require(len(frame) in (FRAME_BYTES,BAND_BYTES),'Recording is not a complete RGB frame or telemetry band')
    first_row=370 if len(frame)==FRAME_BYTES else 370-BAND_TOP
    words=[0]*16
    for bit in range(256):
        at=((first_row+bit//64*4)*640+bit%64*10+5)*3
        if frame[at]>128:words[bit//16]|=1<<(bit%16)
    return words


def rgb_frames(path,*,timeout_seconds=600,decoder='ffmpeg',telemetry_only=False):
    """Bound the decoder and its pipe reads, including a stalled child."""
    require(timeout_seconds>0,'Video decoder deadline is invalid')
    # Decode every original presentation. Only the pixel band used by the wire
    # crosses the pipe; no frame selection or timing conversion is performed.
    frame_bytes=BAND_BYTES if telemetry_only else FRAME_BYTES
    filters='scale=640:480:flags=neighbor'+(',crop=640:16:0:368' if telemetry_only else '')
    command=[decoder,'-nostdin','-v','error','-threads','1','-i',str(path),'-map','0:v:0',
             '-vf',filters,'-fps_mode','passthrough',
             '-pix_fmt','rgb24','-f','rawvideo','-']
    with tempfile.TemporaryFile() as errors:
        process=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=errors)
        failed=False
        try:
            os.set_blocking(process.stdout.fileno(),False)
            pending=bytearray();deadline=time.monotonic()+timeout_seconds
            while True:
                require(time.monotonic()<deadline,'Original video decoder exceeded its deadline')
                try:block=os.read(process.stdout.fileno(),1024*1024)
                except BlockingIOError:time.sleep(.001);continue
                except InterruptedError:continue
                if not block:break
                pending.extend(block)
                while len(pending)>=frame_bytes:
                    frame=bytes(pending[:frame_bytes]);del pending[:frame_bytes];yield frame
            require(not pending,'Original video ended with a partial decoded frame')
            try:status=process.wait(timeout=min(5,max(.01,deadline-time.monotonic())))
            except subprocess.TimeoutExpired as error:raise WindowError('Video decoder did not finish') from error
            require(status==0,'Video decoder rejected the original recording')
        except BaseException:
            failed=True;raise
        finally:
            process.stdout.close()
            if process.poll() is None:process.kill()
            try:process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                if not failed:raise WindowError('Video decoder did not stop')


def video_packets(inputs,recordings):
    """Index only explicitly supplied files, never a directory of guessed inputs.

    Valid conflicting duplicates remain fatal. Invalid band decodes are retained
    with their original positions; the outer verifier checks claimed ranges.
    """
    require(type(recordings) is list and 0<len(recordings)<=64,'Missing or excessive original recordings')
    paths=[];seen=set();by_name={}
    for row in recordings:
        require(type(row) is dict and type(row.get('file')) is str,'Malformed recording reference')
        path=inputs.path(row['file']);digest=inputs.hash(row['file']).hex()
        require(path not in seen and path.name not in by_name,'Duplicate or ambiguous recording reference')
        require(type(row.get('bytes')) is int and row['bytes']==path.stat().st_size and row.get('sha256')==digest,
                'Original recording changed or has a stale receipt')
        paths.append(path);seen.add(path);by_name[path.name]=path
    clock=AviGuestClock(paths[0].parent,track_locations=True,paths=paths);total_vi=clock.frames()
    locations={path.name:[] for path in paths}
    for location in clock.presentation_locations:locations[location['file']].append(location)
    frozen={};live={};invalid=[];unrecognized=[];decoded_count=0
    for path in paths:
        available=locations[path.name];count=0
        for frame in rgb_frames(path,telemetry_only=True):
            decoded_count+=1;require(decoded_count<=1000000,'Excessive original video frame count')
            require(count<len(available),'Decoder created frames absent from the original AVI chunks')
            location=available[count];count+=1
            words=telemetry_band(frame)
            if words[0] not in (0x4151,0x4152):unrecognized.append(location);continue
            try:
                if words[0]==0x4152:
                    value=resource_live_packet(words)
                    key=(value['session'],value['sequence'],value['kind'])
                    if key in live:
                        require(live[key]['words']==words,'Conflicting original live scene packets')
                        live[key]['locations'].append(location)
                    else:live[key]={'words':words,'decoded':value,'locations':[location]}
                else:
                    key=(words[2]|words[3]<<16,words[4]|words[5]<<16)
                    if key not in frozen:frozen[key]={'assembler':QualificationAssembler(),'locations':[],'packets':[]}
                    frozen[key]['assembler'].add(words);frozen[key]['locations'].append(location)
                    frozen[key]['packets'].append({'words':words,'location':location})
            except QualificationError as error:
                invalid.append({'location':location,'reason':str(error)})
        require(count==len(available),'Some original AVI presentations were not decoded')
        inputs.remember(path)
    return {'frozen':frozen,'live':live,'invalid':invalid,'unrecognized':unrecognized,
            'locations':clock.presentation_locations,'presentation_vis':clock.presentations,'total_vi':total_vi}


def location_key(location):
    require(type(location) is dict and set(location)=={'file','file_presentation','file_vi','chunk_offset','payload_offset','payload_bytes'},
            'Malformed original presentation location')
    require(type(location['file']) is str and all(type(location[key]) is int and location[key]>0 for key in location if key!='file'),
            'Invalid original presentation location values')
    return tuple(location[key] for key in ('file','file_presentation','file_vi','chunk_offset','payload_offset','payload_bytes'))


class VideoIndex:
    """Validate complete collector cursors against the original AVI chunk clock."""
    def __init__(self,video):
        self.video=video;self.locations=video['locations'];self.vis=video['presentation_vis'];self.total_vi=video['total_vi']
        require(len(self.locations)==len(self.vis),'Video presentation clock is inconsistent')
        self.ordinal={location_key(location):index+1 for index,location in enumerate(self.locations)}
        require(len(self.ordinal)==len(self.locations),'Original presentation location is repeated')

    def location(self,location):
        key=location_key(location)
        require(key in self.ordinal,'Reported cursor is absent from the actual original AVI')
        return self.ordinal[key]

    def cursor(self,cursor):
        require(type(cursor) is dict and set(cursor)=={'vi_frames','presentations','last_presentation'},'Malformed recording cursor')
        vi,count=cursor['vi_frames'],cursor['presentations']
        require(type(vi) is int and type(count) is int and 0<=count<=len(self.locations) and 0<=vi<=self.total_vi,
                'Recording cursor lies outside the original AVI clock')
        if count:
            require(self.location(cursor['last_presentation'])==count,'Recording cursor ordinal changed')
            lower=self.vis[count-1]
        else:
            require(cursor['last_presentation'] is None,'Empty recording cursor has a presentation')
            lower=0
        upper=self.vis[count] if count<len(self.vis) else self.total_vi+1
        require(lower<=vi<upper,'Recording cursor does not match repeated/original AVI frames')
        return count

    def bounds(self,before,after):
        first,last=self.cursor(before),self.cursor(after)
        require(first<=last and before['vi_frames']<=after['vi_frames'],'Reversed original recording range')
        return first,last

    def inside(self,location,bounds):
        ordinal=self.location(location)
        return max(1,bounds[0])<=ordinal<=bounds[1]


def same_cursor(location,cursor):
    """Compare a reported cursor to an actual original packet boundary."""
    require(type(cursor) is dict,'Missing recording cursor')
    expected=cursor.get('last_presentation')
    return type(expected) is dict and location==expected
