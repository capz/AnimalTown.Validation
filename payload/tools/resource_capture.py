"""Presentation-clock controller actions with original recording cursors.

These are producer observations, not a qualification decision. A final driver
must join them to the frozen session and independently decoded video packets.
"""
import math
import os
import time


BUTTONS=('A','B','X','Y','Z','L','R','START','D_UP','D_DOWN','D_LEFT','D_RIGHT')

# Informational boot observations only; never resource qualification or a
# replacement for the original controller/video records.
STARTUP_STEPS=('before-first-action','profile-wait','second-action','home-wait','home-ready')
STARTUP_MARKERS={
    'title':'ANIMALTOWN TITLE READY','card-selected':'ANIMALTOWN SAVE CARD SELECTED',
    'town-load':'ANIMALTOWN TOWN LOAD BEGIN','town-records':'ANIMALTOWN TOWN LOAD RECORDS READY',
    'town-ready':'ANIMALTOWN TOWN LOAD READY','recovery-begin':'ANIMALTOWN ONLINE RECOVERY BEGIN',
    'recovery-ready':'ANIMALTOWN ONLINE RECOVERY READY','profile-picker':'ANIMALTOWN PROFILE PICKER BEGIN',
    'game-start':'ANIMALTOWN GAME START','construct-begin':'ANIMALTOWN GAME CONSTRUCT BEGIN',
    'construct-ready':'ANIMALTOWN GAME CONSTRUCT READY','world-ready':'ANIMALTOWN READY',
    'terrain-begin':'ANIMALTOWN STARTUP TERRAIN BEGIN','terrain-ready':'ANIMALTOWN STARTUP TERRAIN READY',
    'model-begin':'ANIMALTOWN MODEL LOAD BEGIN','model-ready':'ANIMALTOWN MODEL LOAD READY',
    'buildings-ready':'BUILDINGS READY',
    'asset-failed':'ANIMALTOWN ASSET LOAD FAILED','admission-wait':'ANIMALTOWN STARTUP ADMISSION WAIT',
    'session-failed':'ANIMALTOWN SESSION FAILED','town-failed':'TOWN LOAD ERROR:'}
STARTUP_PHASES=('none','before','neutral','pressed','held','released','completed','failed')


def startup_observation(run_id,role,step,text,actions,sequence):
    counts=dict.fromkeys(STARTUP_MARKERS,0)
    for raw in text.splitlines():
        line=raw.split('N[OSREPORT]: ',1)[-1]
        for key,marker in STARTUP_MARKERS.items():
            if line==marker or line.startswith(marker+' '):counts[key]=min(65535,counts[key]+1)
    recorded=actions[:2]
    last=recorded[-1] if recorded else {}
    phase='none' if not recorded else 'before'
    for key in ('neutral','pressed','held','released'):
        if key in last:phase=key
    if last.get('completed') is True:phase='completed'
    if 'failure_kind' in last:phase='failed'
    return {'schema':1,'kind':'resource-startup-observation','run_id':run_id,'role':role,
            'sequence':sequence,'step':step,'markers':counts,
            'controller':{'started':len(recorded),'completed':sum(a.get('completed') is True for a in recorded),
                          'phase':phase,'cleanup_failed':any('cleanup_failure_kind' in a for a in recorded)}}


def checked_startup(value,run_id,role):
    """Rebuild an exact typed public allowlist; arbitrary report data is rejected."""
    import uuid
    if type(value) is not dict or set(value)!={'schema','kind','run_id','role','sequence','step','markers','controller'}:
        raise ValueError('Malformed startup summary')
    if (type(value['schema']) is not int or value['schema']!=1 or value['kind']!='resource-startup-observation' or
            type(run_id) is not str or str(uuid.UUID(run_id))!=run_id or value['run_id']!=run_id or
            role not in ('baseline','online') or value['role']!=role or
            type(value['sequence']) is not int or not 1<=value['sequence']<=2147483647 or
            value['step'] not in STARTUP_STEPS):raise ValueError('Malformed startup identity')
    markers=value['markers'];control=value['controller']
    if type(markers) is not dict or set(markers)!=set(STARTUP_MARKERS) or any(type(n) is not int or not 0<=n<=65535 for n in markers.values()):
        raise ValueError('Malformed startup counters')
    if (type(control) is not dict or set(control)!={'started','completed','phase','cleanup_failed'} or
            any(type(control[k]) is not int for k in ('started','completed')) or
            not 0<=control['completed']<=control['started']<=2 or control['phase'] not in STARTUP_PHASES or
            type(control['cleanup_failed']) is not bool):raise ValueError('Malformed startup controller progress')
    if (control['started']==0)!=(control['phase']=='none') or control['phase']=='completed' and control['completed']!=control['started']:
        raise ValueError('Inconsistent startup controller progress')
    return {'schema':1,'kind':value['kind'],'run_id':run_id,'role':role,'sequence':value['sequence'],'step':value['step'],
            'markers':{key:markers[key] for key in STARTUP_MARKERS},
            'controller':{key:control[key] for key in ('started','completed','phase','cleanup_failed')}}


class PresentedInputs:
    def __init__(self,controller,clock,check_alive,timeout_seconds=90,*,now=time.monotonic,pause=time.sleep):
        if not clock.track_locations:
            raise ValueError('Original recording locations must be enabled')
        if not math.isfinite(timeout_seconds) or timeout_seconds<=0:
            raise ValueError('A positive controller deadline is required')
        if os.get_blocking(controller):
            raise ValueError('The resource driver must own a nonblocking controller pipe')
        self.controller=controller;self.clock=clock;self.check_alive=check_alive
        self.timeout=timeout_seconds;self.now=now;self.pause=pause;self.actions=[];self.poisoned=False;self._line_open=False

    def cursor(self):
        frames=self.clock.frames()
        return {'vi_frames':frames,'presentations':len(self.clock.presentations),
                'last_presentation':dict(self.clock.presentation_locations[-1]) if self.clock.presentation_locations else None}

    def wait(self,presentations):
        if type(presentations) is not int or not 1<=presentations<=36000:
            raise ValueError('Controller waits require 1..36000 presentations')
        before=self.cursor();target=before['presentations']+presentations;deadline=self.now()+self.timeout
        while True:
            self.check_alive()
            after=self.cursor()
            if after['presentations']>=target:return after
            if self.now()>=deadline:raise TimeoutError('Guest did not present during the recorded controller action')
            self.pause(.02)

    def _send(self,commands,cleanup=False):
        # A failed short write may have left an unfinished controller line.
        data=(('\n' if cleanup and self._line_open else '')+'\n'.join(commands)+'\n').encode('ascii');at=0
        deadline=self.now()+(min(1,self.timeout) if cleanup else self.timeout)
        while at<len(data):
            if not cleanup:self.check_alive()
            if self.now()>=deadline:raise TimeoutError('Controller pipe did not accept the recorded action')
            try:count=os.write(self.controller,data[at:])
            except BlockingIOError:self.pause(.02);continue
            except InterruptedError:continue
            if count<=0:raise OSError('Controller pipe did not accept the command')
            self._line_open=data[at+count-1]!=10
            at+=count

    def _cleanup(self,action,commands):
        try:
            self._send(commands,cleanup=True);action['released']=self.cursor()
        except Exception as error:
            self.poisoned=True
            action['cleanup_failure_kind']=type(error).__name__
            return error
        return None

    def chord(self,buttons,hold=12,release=12):
        if self.poisoned:raise RuntimeError('Controller cleanup failed; a fresh owned pipe is required')
        buttons=tuple(buttons)
        if not buttons or len(set(buttons))!=len(buttons) or any(button not in BUTTONS for button in buttons):
            raise ValueError('Invalid controller chord')
        for value in (hold,release):
            if type(value) is not int or not 1<=value<=36000:raise ValueError('Invalid controller duration')
        action={'kind':'chord','buttons':list(buttons),'before':self.cursor(),'completed':False}
        self.actions.append(action)
        failure=None
        try:
            self._send(['RELEASE '+button for button in BUTTONS]+['SET MAIN 0.5 0.5'])
            action['neutral']=self.wait(release)
            self._send(['PRESS '+button for button in buttons]);action['pressed']=self.cursor()
            action['held']=self.wait(hold)
        except BaseException as error:
            failure=error;action['failure_kind']=type(error).__name__;raise
        finally:
            cleanup=self._cleanup(action,['RELEASE '+button for button in BUTTONS]+['SET MAIN 0.5 0.5'])
            if failure is None and cleanup is not None:raise cleanup
        action['after']=self.wait(release);action['completed']=True
        return action

    def move(self,x,z,presentations):
        if self.poisoned:raise RuntimeError('Controller cleanup failed; a fresh owned pipe is required')
        if any(type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=1 for value in (x,z)):
            raise ValueError('Stick axes must be finite values within 0..1')
        if type(presentations) is not int or not 1<=presentations<=36000:
            raise ValueError('Invalid movement duration')
        action={'kind':'move','axes':[x,z],'before':self.cursor(),'completed':False}
        self.actions.append(action)
        failure=None
        try:
            self._send(['SET MAIN '+format(x,'.9g')+' '+format(z,'.9g')])
            action['after']=self.wait(presentations)
        except BaseException as error:
            failure=error;action['failure_kind']=type(error).__name__;raise
        finally:
            cleanup=self._cleanup(action,['SET MAIN 0.5 0.5'])
            if failure is None and cleanup is not None:raise cleanup
        action['completed']=True
        return action
