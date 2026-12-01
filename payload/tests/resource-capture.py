"""Controller journals use actual AVI progress, including incomplete writes."""
from pathlib import Path
import os
import struct
import sys
from tempfile import TemporaryDirectory

payload=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(payload/'tools'),str(payload/'docs/performance')]
from avi_guest_clock import AviGuestClock
from resource_capture import BUTTONS,PresentedInputs


def chunk(tag,data):return tag+struct.pack('<I',len(data))+data+(b'\0' if len(data)&1 else b'')


with TemporaryDirectory() as directory:
    root=Path(directory);movie=root/'capture_0.avi'
    movie.write_bytes(b'RIFF'+struct.pack('<I',0xffffffff)+b'AVI '+b'LIST'+struct.pack('<I',0xffffffff)+b'movi')
    read,write=os.pipe();ticks=[0];pending=[False];alive=[True]
    def pause(seconds):
        ticks[0]+=1
        with movie.open('ab') as stream:
            if pending[0]:stream.write(b'xy');pending[0]=False
            else:stream.write(b'00dc'+struct.pack('<I',2));pending[0]=True
    def check():
        if not alive[0]:raise RuntimeError('Emulator stopped')
    clock=AviGuestClock(root,track_locations=True)
    inputs=PresentedInputs(write,clock,check,1,now=lambda:ticks[0]*.02,pause=pause)
    try:
        action=inputs.chord(('L','R','X'),hold=2,release=2)
        assert action['completed'] and action['before']['presentations']==0
        assert action['neutral']['presentations']==action['pressed']['presentations']==2
        assert action['held']['presentations']==action['released']['presentations']==4
        assert action['after']['presentations']==6 and ticks[0]==12
        last=action['after']['last_presentation']
        assert last['file_presentation']==last['file_vi']==6
        data=movie.read_bytes();assert data[last['payload_offset']:last['payload_offset']+last['payload_bytes']]==b'xy'
        sent=os.read(read,4096).decode('ascii').splitlines()
        assert sent==['RELEASE '+button for button in BUTTONS]+['SET MAIN 0.5 0.5','PRESS L','PRESS R','PRESS X','RELEASE L','RELEASE R','RELEASE X']
        movement=inputs.move(.25,.75,2)
        assert movement['completed'] and movement['after']['presentations']==8
        assert os.read(read,4096)==b'SET MAIN 0.25 0.75\nSET MAIN 0.5 0.5\n'
        for action in (lambda:inputs.chord(('X','X')),lambda:inputs.chord(('UNKNOWN',)),
                       lambda:inputs.move(float('nan'),.5,2),lambda:inputs.move(.5,2,2),
                       lambda:inputs.move(.5,.5,0),lambda:inputs.wait(True)):
            try:action()
            except ValueError:pass
            else:raise AssertionError('Invalid controller action was accepted')
        assert len(inputs.actions)==2
        alive[0]=False
        try:inputs.move(.2,.8,2)
        except RuntimeError:pass
        else:raise AssertionError('Stopped emulator was accepted')
        assert not inputs.actions[-1]['completed']
        assert os.read(read,4096)==b'SET MAIN 0.2 0.8\nSET MAIN 0.5 0.5\n'
        alive[0]=True
        inputs.pause=lambda seconds:ticks.__setitem__(0,ticks[0]+1)
        try:inputs.move(.1,.9,2)
        except TimeoutError:pass
        else:raise AssertionError('Stopped presentation clock was accepted')
        assert not inputs.actions[-1]['completed']
        assert os.read(read,4096)==b'SET MAIN 0.1 0.9\nSET MAIN 0.5 0.5\n'
    finally:os.close(read);os.close(write)

print('Resource controller: original AVI positions, incomplete writes, exact chords, neutral cleanup, deadlines and failures passed')
