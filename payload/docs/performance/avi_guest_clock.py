"""Incremental clock for the NTSC Dolphin AVI travel capture.

Count 00dc/00db chunks, including zero-size repeated VI frames. Packet decoders
omit those empty chunks; nb_read_packets is therefore not a guest-time clock.
The reader follows only complete chunks and retains its offset while recording.
Optional locations retain original chunk offsets and per-file presentation
ordinals so a resource window can be checked against its actual recording.
"""
from pathlib import Path
import struct
class AviGuestClock:
    def __init__(self,root,track_presentations=False,track_locations=False,paths=None):
        self.root=Path(root);self.state={};self.track_presentations=track_presentations or track_locations;self.presentations=[]
        self.track_locations=track_locations;self.presentation_locations=[];self.file_presentations={}
        self.paths=None if paths is None else tuple(Path(path) for path in paths)
    def frames(self):
        total=0
        for path in sorted(self.root.glob('*.avi')) if self.paths is None else self.paths:
            offset,count=self.state.get(path,(None,0));size=path.stat().st_size
            with path.open('rb') as f:
                if offset is None:
                    offset=12
                    while offset+12<=size:
                        f.seek(offset);tag,length,kind=struct.unpack('<4sI4s',f.read(12))
                        if tag==b'LIST' and kind==b'movi':offset+=12;break
                        offset+=8+length+(length&1)
                    else:continue
                while offset+8<=size:
                    f.seek(offset);tag,length=struct.unpack('<4sI',f.read(8));end=offset+8+length+(length&1)
                    # OpenDML starts another RIFF/AVIX + LIST/movi near 1 GiB.
                    # Its container length is incomplete while recording; enter
                    # known containers before requiring their complete payload.
                    if tag in (b'RIFF',b'LIST'):
                        if offset+12>size:break
                        kind=f.read(4)
                        if tag==b'RIFF' and kind in (b'AVI ',b'AVIX') or tag==b'LIST' and kind in (b'movi',b'rec '):
                            offset+=12;continue
                    # FFmpeg backfills idx1's size after writing its entries.
                    # A zero-sized index is unfinished; entering its payload
                    # can mistake index entries for real video frames.
                    if tag==b'idx1' and length==0:break
                    if end>size:break
                    if tag in (b'00dc',b'00db'):
                        count+=1
                        if length and self.track_presentations:
                            self.presentations.append(total+count)
                            if self.track_locations:
                                ordinal=self.file_presentations.get(path,0)+1
                                self.file_presentations[path]=ordinal
                                self.presentation_locations.append({'file':path.name,'file_presentation':ordinal,
                                    'file_vi':count,'chunk_offset':offset,'payload_offset':offset+8,'payload_bytes':length})
                    offset=end
                self.state[path]=(offset,count);total+=count
        return total
if __name__=='__main__':
 import sys
 print(AviGuestClock(sys.argv[1]).frames())
