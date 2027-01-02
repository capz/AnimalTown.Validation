"""Bounded host diagnostics for an existing disposable Dolphin child.

Stall context uses the external observer only. Never copy guest RAM, arbitrary
debugger event details, managed data or thread arguments into a report.
"""
from contextlib import contextmanager
import ctypes
from pathlib import Path
import json
import os
import re
import resource
import subprocess
import time


def capture_native_stall(process,disc,report_path):
    from external_observer import Observer
    report={'version':2,'samples':[]}
    try:
        observer=Observer({'p':process,'disc':disc,'root':Path(report_path).parent})
        report['dol_sha256']=observer.dol
        for index in range(2):
            frames=observer.frames()
            if not frames:raise ValueError('Missing external observations')
            report['samples'].append({key:frames[-1][key] for key in ('presentation','clock_us','vi')})
            if index==0:time.sleep(.2)
        report['progressed']=report['samples'][0]['presentation']!=report['samples'][1]['presentation']
    except Exception as error:report['diagnostic_error']=type(error).__name__
    threads=[]
    try:
        for thread in sorted((Path('/proc')/str(process.pid)/'task').iterdir())[:64]:
            try:
                wait=(thread/'wchan').read_text().strip()
                if re.fullmatch(r'[A-Za-z0-9_]+',wait) is None:wait='unavailable'
                threads.append({'id':int(thread.name),'name':(thread/'comm').read_text().strip()[:32],'wait':wait})
            except OSError:pass
    except OSError:pass
    report['host_threads']=threads
    Path(report_path).write_text(json.dumps(report,sort_keys=True,indent=2)+'\n')
    print('Online native stall diagnostic: '+json.dumps(report,sort_keys=True),flush=True)
    return report

def allow_shutdown_debugger():
    """Allow only this child's parent and its descendants to attach on Linux."""
    libc=ctypes.CDLL(None,use_errno=True)
    prctl=libc.prctl
    prctl.argtypes=[ctypes.c_int,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_ulong]
    prctl.restype=ctypes.c_int
    # PR_SET_PTRACER authorizes the harness parent and its debugger child,
    # without changing the runner-wide ptrace policy or permitting other users.
    if prctl(0x59616d61,os.getppid(),0,0,0)!=0:
        raise OSError(ctypes.get_errno(),'Cannot authorize the parent shutdown debugger')
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))

@contextmanager
def trace_host_shutdown(process,report_path):
    """Trace a failing host teardown without accepting an unclean card flush.

    Attach only after the controller scenario ends, to this disposable child.
    The debugger prints bounded symbolic stacks with arguments/locals disabled,
    then passes the original fatal signal. No core file or memory dump is made.
    """
    report_path=Path(report_path);debugger=None
    with report_path.open('w') as output:
        try:
            if process.poll() is None:
                resource.prlimit(process.pid,resource.RLIMIT_CORE,(0,0))
                debugger=subprocess.Popen(
                    ['gdb','--quiet','--batch','--nx','--nh',
                     '--init-eval-command=set debuginfod enabled off',
                     '--init-eval-command=set auto-load off',
                     '--init-eval-command=set print frame-arguments none',
                     '--init-eval-command=set print entry-values no',
                     '--init-eval-command=set print thread-events off',
                     '--pid='+str(process.pid),
                     '--command='+str(Path(__file__).with_name('dolphin-shutdown.gdb'))],
                    env=dict(os.environ,DEBUGINFOD_URLS=''),stdout=output,stderr=subprocess.STDOUT)
                deadline=time.monotonic()+5
                while debugger.poll() is None and time.monotonic()<deadline:
                    if 'ANIMALTOWN HOST SHUTDOWN TRACE READY' in report_path.read_text(errors='replace'):
                        break
                    time.sleep(.025)
                else:
                    print('Online host shutdown debugger did not attach; clean-exit checks remain required.',flush=True)
                    debugger.terminate()
                    try:debugger.wait(timeout=5)
                    except subprocess.TimeoutExpired:debugger.kill();debugger.wait()
                    debugger=None
        except OSError as error:
            print('Online host shutdown diagnostic unavailable: '+type(error).__name__,flush=True)
        try:
            yield
        finally:
            if debugger is not None:
                try:debugger.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    debugger.terminate()
                    try:debugger.wait(timeout=5)
                    except subprocess.TimeoutExpired:debugger.kill();debugger.wait()
    diagnostic=report_path.read_text(errors='replace')
    if len(diagnostic)>16000:diagnostic=diagnostic[:8000]+'\n[bounded shutdown trace]\n'+diagnostic[-8000:]
    print('Online host shutdown trace:\n'+diagnostic,flush=True)
