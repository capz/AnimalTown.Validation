"""Verify an incrementally written AVI, OpenDML continuation and empty repeats."""
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from avi_guest_clock import AviGuestClock

def chunk(tag,data):return tag+struct.pack('<I',len(data))+data+(b'\0' if len(data)&1 else b'')
def movie(frames):return chunk(b'LIST',b'movi'+frames)
def riff(kind,data):return chunk(b'RIFF',kind+data)
with TemporaryDirectory() as directory:
    root=Path(directory);path=root/'capture_0.avi';clock=AviGuestClock(root,track_presentations=True)
    first=riff(b'AVI ',movie(chunk(b'00dc',b'frame1')+chunk(b'00dc',b'')))
    path.write_bytes(first);assert clock.frames()==2 and clock.frames()==2 and clock.presentations==[1]
    # A recording muxer has not finalized its RIFF/LIST sizes yet. Available
    # frame chunks remain countable; a partial chunk must never advance time.
    continuation=b'RIFF'+struct.pack('<I',0xffffffff)+b'AVIX'+b'LIST'+struct.pack('<I',0xffffffff)+b'movi'
    third=chunk(b'00db',b'frame3')
    with path.open('ab') as f:f.write(continuation+third[:10])
    assert clock.frames()==2 and clock.presentations==[1]
    with path.open('ab') as f:f.write(third[10:]+chunk(b'00dc',b''))
    assert clock.frames()==4 and clock.frames()==4 and clock.presentations==[1,3]
    path.write_bytes(first+riff(b'AVIX',movie(third+chunk(b'00dc',b''))))
    assert clock.frames()==4
    second=root/'capture_1.avi';second.write_bytes(b'RIFF')
    assert clock.frames()==4
    second.write_bytes(riff(b'AVI ',movie(chunk(b'00dc',b'frame5'))))
    assert clock.frames()==5 and clock.presentations==[1,3,5]
    fresh=AviGuestClock(root,track_presentations=True);assert fresh.frames()==5 and fresh.presentations==[1,3,5]

with TemporaryDirectory() as directory:
    root=Path(directory);path=root/'capture_0.avi'
    clock=AviGuestClock(root,track_presentations=True)
    first=riff(b'AVI ',movie(chunk(b'00dc',b'frame1')+chunk(b'00dc',b'')))
    path.write_bytes(first)
    assert clock.frames()==2 and clock.presentations==[1]
    # avi_write_idx1 reserves a zero size, then writes entries before seeking
    # back to publish the size. Its entries begin with 00dc too. Reading this
    # valid in-flight prefix must neither count fake frames nor lose the cursor.
    entries=struct.pack('<4sIII',b'00dc',0x10,4,6)*2
    with path.open('ab') as f:f.write(b'idx1'+struct.pack('<I',0)+entries)
    assert clock.frames()==2 and clock.presentations==[1]
    assert clock.state[path][0]==len(first)
    with path.open('r+b') as f:
        f.seek(len(first)+4);f.write(struct.pack('<I',len(entries)))
        f.seek(0,2)
        f.write(b'RIFF'+struct.pack('<I',0xffffffff)+b'AVIX'+
                b'LIST'+struct.pack('<I',0xffffffff)+b'movi'+
                chunk(b'00dc',b'frame3')+chunk(b'00dc',b''))
    assert clock.frames()==4 and clock.presentations==[1,3]
    fresh=AviGuestClock(root,track_presentations=True)
    assert fresh.frames()==4 and fresh.presentations==[1,3]

print('Guest clock: partial writes, unfinished index publication, AVI+AVIX, empty repeats, multiple files and presentation indices passed')

with TemporaryDirectory() as directory:
    root=Path(directory);path=root/'capture_0.avi'
    clock=AviGuestClock(root,track_locations=True)
    frames=chunk(b'00dc',b'first')+chunk(b'00dc',b'')+chunk(b'00db',b'third')
    first=riff(b'AVI ',movie(frames));path.write_bytes(first)
    assert clock.frames()==3 and clock.frames()==3 and clock.presentations==[1,3]
    locations=clock.presentation_locations
    assert len(locations)==2
    assert [(row['file_vi'],row['file_presentation']) for row in locations]==[(1,1),(3,2)]
    for row,expected in zip(locations,(b'first',b'third')):
        data=(root/row['file']).read_bytes()
        assert row['payload_offset']==row['chunk_offset']+8
        assert data[row['payload_offset']:row['payload_offset']+row['payload_bytes']]==expected
    # A partial append does not publish a location. The completed packet keeps
    # its actual position even across an OpenDML continuation and a new file.
    continuation=b'RIFF'+struct.pack('<I',0xffffffff)+b'AVIX'+b'LIST'+struct.pack('<I',0xffffffff)+b'movi'
    fourth=chunk(b'00dc',b'fourth')
    with path.open('ab') as stream:stream.write(continuation+fourth[:10])
    assert clock.frames()==3 and len(locations)==2
    with path.open('ab') as stream:stream.write(fourth[10:])
    assert clock.frames()==4 and len(locations)==3
    second=root/'capture_1.avi';second.write_bytes(riff(b'AVI ',movie(chunk(b'00dc',b'fifth'))))
    assert clock.frames()==5 and len(locations)==4
    assert [row['file_presentation'] for row in locations]==[1,2,3,1]
    fresh=AviGuestClock(root,track_locations=True);assert fresh.frames()==5
    assert fresh.presentation_locations==locations
    for row,expected in zip(locations,(b'first',b'third',b'fourth',b'fifth')):
        with (root/row['file']).open('rb') as stream:
            stream.seek(row['payload_offset']);assert stream.read(row['payload_bytes'])==expected
    untracked=AviGuestClock(root);assert untracked.frames()==5
    assert not untracked.presentations and not untracked.presentation_locations

print('Guest clock: original packet locations, split-file presentation ordinals and incomplete-append coverage passed')

with TemporaryDirectory() as directory:
    root=Path(directory);first=root/'declared_z.avi';second=root/'declared_a.avi';extra=root/'undeclared.avi'
    first.write_bytes(riff(b'AVI ',movie(chunk(b'00dc',b'first')+chunk(b'00dc',b''))))
    second.write_bytes(riff(b'AVI ',movie(chunk(b'00db',b'second'))))
    extra.write_bytes(riff(b'AVI ',movie(chunk(b'00dc',b'not selected'))))
    # Explicit original inputs retain their caller's declared order and never
    # absorb another recording just because it appears beside those inputs.
    clock=AviGuestClock(root,track_locations=True,paths=[first,second])
    assert clock.frames()==3 and clock.frames()==3 and clock.presentations==[1,3]
    assert [row['file'] for row in clock.presentation_locations]==[first.name,second.name]
    for row,expected in zip(clock.presentation_locations,(b'first',b'second')):
        data=(root/row['file']).read_bytes()
        assert data[row['payload_offset']:row['payload_offset']+row['payload_bytes']]==expected
    assert AviGuestClock(root).frames()==4  # The original default still scans all AVI files.
    try:
        AviGuestClock(root,track_locations=True,paths=[root/'missing.avi']).frames()
        raise AssertionError('A missing explicit original must not fall back to another recording')
    except FileNotFoundError:pass

print('Guest clock: explicit original order, undeclared recording exclusion and missing-file failure passed')
