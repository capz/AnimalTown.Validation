"""Controller journals use actual AVI progress, including incomplete writes."""
from pathlib import Path
import os
import struct
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

payload=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(payload/'tools'),str(payload/'docs/performance')]
from avi_guest_clock import AviGuestClock
from resource_capture import BUTTONS,PresentedInputs


def chunk(tag,data):return tag+struct.pack('<I',len(data))+data+(b'\0' if len(data)&1 else b'')


with TemporaryDirectory() as directory:
    root=Path(directory);movie=root/'capture_0.avi'
    movie.write_bytes(b'RIFF'+struct.pack('<I',0xffffffff)+b'AVI '+b'LIST'+struct.pack('<I',0xffffffff)+b'movi')
    read,write=os.pipe();os.set_blocking(write,False);ticks=[0];pending=[False];alive=[True]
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
        assert sent==['RELEASE '+button for button in BUTTONS]+['SET MAIN 0.5 0.5','PRESS L','PRESS R','PRESS X']+['RELEASE '+button for button in BUTTONS]+['SET MAIN 0.5 0.5']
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
        assert os.read(read,4096)==b'SET MAIN 0.5 0.5\n'
        alive[0]=True
        inputs.pause=lambda seconds:ticks.__setitem__(0,ticks[0]+1)
        try:inputs.move(.1,.9,2)
        except TimeoutError:pass
        else:raise AssertionError('Stopped presentation clock was accepted')
        assert not inputs.actions[-1]['completed']
        assert os.read(read,4096)==b'SET MAIN 0.1 0.9\nSET MAIN 0.5 0.5\n'
        # A partial pipe write must retain every original command byte.
        inputs.pause=pause;original_write=os.write
        with patch('resource_capture.os.write',side_effect=lambda fd,data:original_write(fd,data[:2])):
            inputs.move(.3,.7,1)
        assert os.read(read,4096)==b'SET MAIN 0.3 0.7\nSET MAIN 0.5 0.5\n'
        # Fail after a complete PRESS and a partial next line. Cleanup must
        # terminate that fragment before neutral commands, leaving no held key.
        wrote_prefix=[False]
        def partial_then_fail(fd,data):
            if data.startswith(b'PRESS A\nPRESS X'):
                wrote_prefix[0]=True;return original_write(fd,data[:11])
            if wrote_prefix[0] and not data.startswith(b'\n'):raise OSError('injected mid-line failure')
            return original_write(fd,data)
        with patch('resource_capture.os.write',side_effect=partial_then_fail):
            try:inputs.chord(('A','X'),hold=1,release=1)
            except OSError:pass
            else:raise AssertionError('Mid-line controller failure was lost')
        commands=os.read(read,4096).decode('ascii').splitlines();held=set()
        assert 'PRE' in commands and 'PRERELEASE A' not in commands
        for line in commands:
            fields=line.split()
            if len(fields)==2 and fields[1] in BUTTONS:
                if fields[0]=='PRESS':held.add(fields[1])
                elif fields[0]=='RELEASE':held.discard(fields[1])
        assert not held and commands[-1]=='SET MAIN 0.5 0.5' and not inputs.poisoned
        assert not inputs.actions[-1]['completed']
        # Cleanup failure is recorded separately and cannot replace the original
        # emulator failure, including its type and message.
        checks=[0]
        def stop_after_send():
            checks[0]+=1
            if checks[0]>1:raise RuntimeError('primary emulator failure')
        inputs.check_alive=stop_after_send
        def fail_cleanup(fd,data):
            if data==b'SET MAIN 0.5 0.5\n':raise BrokenPipeError('cleanup pipe closed')
            return original_write(fd,data)
        with patch('resource_capture.os.write',side_effect=fail_cleanup):
            try:inputs.move(.4,.6,1)
            except RuntimeError as error:assert str(error)=='primary emulator failure'
            else:raise AssertionError('Cleanup masked the original failure')
        assert inputs.actions[-1]['failure_kind']=='RuntimeError'
        assert inputs.actions[-1]['cleanup_failure_kind']=='BrokenPipeError' and not inputs.actions[-1]['completed']
        assert os.read(read,4096)==b'SET MAIN 0.4 0.6\n'
        assert inputs.poisoned
        try:inputs.move(.2,.8,1)
        except RuntimeError:pass
        else:raise AssertionError('Controller reuse after failed cleanup was allowed')
    finally:os.close(read);os.close(write)

with TemporaryDirectory() as directory:
    root=Path(directory);clock=AviGuestClock(root,track_locations=True);read,write=os.pipe();ticks=[0]
    try:
        try:PresentedInputs(write,clock,lambda:None)
        except ValueError:pass
        else:raise AssertionError('A blocking pipe could hang the deadline')
        os.set_blocking(write,False)
        while True:
            try:os.write(write,b'x'*4096)
            except BlockingIOError:break
        inputs=PresentedInputs(write,clock,lambda:None,.1,now=lambda:ticks[0]*.02,
                               pause=lambda seconds:ticks.__setitem__(0,ticks[0]+1))
        try:inputs.move(.2,.8,1)
        except TimeoutError:pass
        else:raise AssertionError('A full controller pipe bypassed its deadline')
        assert not inputs.actions[-1]['completed'] and inputs.actions[-1]['failure_kind']=='TimeoutError'
        assert inputs.actions[-1]['cleanup_failure_kind']=='TimeoutError' and ticks[0]<=12
    finally:os.close(read);os.close(write)

print('Resource controller: original AVI positions, partial/full pipes, exact chords, cleanup, deadlines and primary failures passed')
