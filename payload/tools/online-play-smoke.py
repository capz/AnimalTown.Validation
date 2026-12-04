"""Real GameCube SDK HTTPS/WSS on Dolphin's broadband adapter, through CI's tunnel."""
import json
import os
import re
import shutil
from pathlib import Path
import sys
import time
import struct
import zlib
import uuid
import math

ONLINE_MODES=('owner','guest-return','guest-rooms','guest-reconnect')
GUEST_POINTS=('outdoor-stage','house-approach','house-inside','house-exit','shop-approach','shop-inside','shop-exit')


def online_mode(arguments):
    def option(name,default):
        if name not in arguments:return default
        at=arguments.index(name)
        if at+1>=len(arguments) or arguments.count(name)!=1:raise ValueError('Invalid online target option')
        return arguments[at+1]
    mode=option('--online-play-mode','owner');slot=option('--online-play-card-slot','A')
    if mode not in ONLINE_MODES or slot not in ('A','B') or mode=='owner' and slot!='A':
        raise ValueError('Invalid online target role or selected card')
    return mode,slot


def ready_journal(records,revision):
    banks=[]
    for name in ('AnimalTown-Online0','AnimalTown-Online1'):
        data=records.get(name,b'')
        if len(data)==512 and struct.unpack_from('<I',data)[0]==0x31564e4f and zlib.crc32(data[:-4])==struct.unpack_from('<I',data,508)[0]:
            banks.append((struct.unpack_from('<I',data,4)[0],struct.unpack_from('<I',data,8)[0],struct.unpack_from('<q',data,12)[0]))
    return bool(banks) and max(banks)[1:]==(0,revision)


def guest_identity(value,run,slot):
    if (type(value) is not dict or type(value.get('schema')) is not int or value.get('schema')!=1 or value.get('kind')!='console-guest' or
            value.get('run_id')!=run or value.get('selected_card_slot')!=slot or
            type(value.get('selected_profile')) is not int or value.get('selected_profile')!=1 or value.get('expected_local_slot')!=2 or
            value.get('physical_hardware') is not False):
        raise AssertionError('Console guest fixture identity changed')
    return value


def guest_profile_steps(initial):
    if type(initial) is not int or not 0<=initial<4:raise ValueError('Malformed stored picker selection')
    return ['D_RIGHT']*((1-initial)%4)


def guest_run_id(value):
    if type(value) is not str or uuid.UUID(value).hex!=value:raise ValueError('Malformed console guest run identity')
    return value


def guest_clock(user):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'docs/performance'))
    from avi_guest_clock import AviGuestClock
    return AviGuestClock(Path(user)/'Dump/Frames',track_locations=True)


def prepare_guest_cards(root,slot):
    """Freeze the prepared image before any emulator process can mount it."""
    import hashlib
    if slot not in ('A','B'):raise ValueError('Invalid selected guest card')
    root=Path(root);other=root/('MemoryCard'+('B' if slot=='A' else 'A')+'.USA.raw')
    if not (root/('MemoryCard'+slot+'.USA.raw')).is_file():raise ValueError('Missing prepared guest home card')
    private=root/'private-inputs';private.mkdir(exist_ok=True)
    with (private/'other-card.sha256').open('x') as stream:stream.write(hashlib.sha256(other.read_bytes()).hexdigest())
    (private/'other-card.sha256').chmod(0o600)


def original_other_card(root,slot):
    import hashlib
    root=Path(root);original=(root/'private-inputs/other-card.sha256').read_text()
    if not re.fullmatch('[0-9a-f]{64}',original):raise AssertionError('Invalid prepared other-card fingerprint')
    other=root/('MemoryCard'+('B' if slot=='A' else 'A')+'.USA.raw')
    return hashlib.sha256(other.read_bytes()).hexdigest()==original


def guest_return_order(text,start,revision):
    """Use actual durable journal transitions, after the return was requested."""
    phases=[]
    for phase,current in re.findall(r'ANIMALTOWN ONLINE JOURNAL phase (\d+) revision (\d+)',text[start:]):
        if int(current)==revision:phases.append(int(phase))
    at=0
    for phase in phases:
        if phase==(3,4,0)[at]:at+=1
        if at==3:return True
    return False


def guest_receipt(report,verification):
    guest_run_id(report.get('fixture_run_id'))
    if (report.get('online_mode')!='guest-return' or type(verification.get('schema')) is not int or
            verification.get('schema')!=1 or verification.get('kind')!='console-guest' or
            verification.get('role')!='guest' or verification.get('local_slot')!=2 or
            verification.get('run_id')!=report.get('fixture_run_id') or
            verification.get('selected_card_slot')!=report.get('selected_card_slot') or
            verification.get('selected_profile')!=1):
        raise AssertionError('Guest card verification belongs to another selected home')
    for name in ('selected_card_origin','untouched_other_card','private_inventory','home_seed','resident_ids','distinct_destination'):
        if verification.get(name) is not True:raise AssertionError('Guest home oracle did not verify: '+name)
    if verification.get('untouched_other_card_scope')!='logical-records':raise AssertionError('Unselected-card oracle scope is missing')
    for name in ('sdk_https','sdk_wss','three_humans','remote_actors_drawn','sdk_movement','published_and_acknowledged'):
        if report.get(name) is not True:raise AssertionError('Guest gameplay observation is missing: '+name)
    movement=report.get('movement',{})
    if not accepted_guest_movement(movement.get('before'),movement.get('after')):
        raise AssertionError('Guest movement lacks a fresh authoritative input acknowledgement')
    if (report.get('local_slot')!=2 or report.get('selected_profile')!=1 or
            report.get('remote_slots_drawn')!=[0,1] or report.get('distinct_destination') is not True or
            report.get('ordered_return_journal') is not True or report.get('ready_after_ack') is not True or
            report.get('returned_home_world') is not True or report.get('other_card_unchanged') is not True):
        raise AssertionError('Guest visit or return observations are incomplete')


def guest_pose(status):
    pose=status.get('console',{})
    if pose.get('slot')!=2 or pose.get('selected_profile')!=1 or any(type(pose.get(axis)) not in (int,float) or not math.isfinite(pose[axis]) for axis in ('x','z')):
        raise AssertionError('Missing actual console guest pose')
    return pose


def accepted_guest_movement(before,after):
    if type(before) is not dict or type(after) is not dict:return False
    for row in (before,after):
        if row.get('slot')!=2 or row.get('selected_profile')!=1:return False
        if type(row.get('epoch')) is not int or not 1<=row['epoch']<=0xffffffff or type(row.get('room')) is not int or not 0<=row['room']<32:return False
        if any(not isinstance(row.get(name),str) or not re.fullmatch('[0-9a-f]{64}',row[name]) for name in ('connection_sha256','visit_sha256','reservation_sha256')):return False
        pose=row.get('observed_pose')
        if (type(pose) is not dict or type(pose.get('acknowledged_input')) is not int or
                not 0<=pose['acknowledged_input']<=0xffffffff or pose.get('room')!=row.get('room') or
                type(row.get('acknowledged_input')) is not int or row.get('acknowledged_input')!=pose['acknowledged_input'] or
                any(type(pose.get(axis)) not in (int,float) or not math.isfinite(pose[axis]) for axis in ('x','z'))):return False
    if any(before.get(key)!=after.get(key) for key in ('epoch','connection_sha256','visit_sha256','reservation_sha256','slot','selected_profile','room')):return False
    first,last=before['observed_pose'],after['observed_pose']
    advance=(last['acknowledged_input']-first['acknowledged_input'])&0xffffffff
    return 0<advance<0x80000000 and math.hypot(last['x']-first['x'],last['z']-first['z'])>.3


class GuestControl:
    """One fixture-owned request at a time; no arbitrary pose/room assignment."""
    def __init__(self,fixture,run,wait,inputs):
        self.fixture,self.run,self.wait,self.inputs=fixture,run,wait,inputs
        self.sequence=0;self.receipts=[];self.last=None

    def command(self,operation,**fields):
        allowed={'stage':{'companion'},'walk':{'companion','point'},'enter-room':{'companion','building'},
                 'exit-room':{'companion'},'fence':set(),'stop':set()}
        if operation not in allowed or set(fields)!=allowed[operation]:raise ValueError('Unknown guest fixture control')
        if 'companion' in fields and (type(fields['companion']) is not int or fields['companion'] not in (0,1)):
            raise ValueError('Invalid managed companion slot')
        if 'building' in fields and (type(fields['building']) is not int or fields['building'] not in (0,7)):
            raise ValueError('Invalid guest fixture portal')
        if 'point' in fields and fields['point'] not in GUEST_POINTS:raise ValueError('Unknown guest fixture waypoint')
        self.sequence+=1
        request=dict(schema=1,id=self.sequence,run_id=self.run,op=operation,**fields)
        row={'request':request,'before':self.inputs.cursor()};self.receipts.append(row)
        temporary=self.fixture/'control.json.tmp'
        temporary.write_text(json.dumps(request)+'\n');temporary.replace(self.fixture/'control.json')
        def accepted():
            path=self.fixture/'ack.json'
            if not path.exists():return None
            ack=json.loads(path.read_text())
            if self.last is not None and ack==self.last:return None
            if (type(ack.get('schema')) is not int or ack.get('schema')!=1 or ack.get('kind')!='console-guest-control-ack' or ack.get('run_id')!=self.run or
                    type(ack.get('id')) is not int or ack.get('id')!=self.sequence or ack.get('op')!=operation or ack.get('accepted') is not True):
                raise AssertionError('Stale or rejected guest fixture acknowledgement')
            return ack
        ack=self.wait(accepted,'managed-'+operation,180)
        row.update(ack=ack,after=self.inputs.cursor());self.last=ack
        return ack


def run_guest(c,fixture,mode,slot):
    if mode!='guest-return':raise ValueError('Guest room and reconnect acceptance are not installed yet')
    from resource_capture import PresentedInputs
    root=c['root'];public=json.loads((fixture/'fixture-public.json').read_text())
    run=guest_run_id(public.get('run_id'))
    guest_identity(public,run,slot)
    profile_steps=guest_profile_steps(public.get('picker_initial_profile'))
    if type(public.get('friend_choice_index')) is not int or public.get('friend_choice_index')!=0:
        raise AssertionError('Guest fixture must have its one ordinary friend choice')
    selected=root/('MemoryCard'+slot+'.USA.raw');other=root/('MemoryCard'+('B' if slot=='A' else 'A')+'.USA.raw')
    clock=guest_clock(c['user'])
    report={'scenario':'online-play','online_mode':mode,'console_role':'guest','fixture_run_id':run,
            'selected_card_slot':slot,'selected_profile':1,'passed':False,'gameplay_passed':False,
            'shutdown_passed':False,'card_exported':False,'card_verification_passed':False,
            'physical_hardware':False,'target':'Dolphin / broadband adapter HLE','screenshots':[]}
    def status():return guest_identity(json.loads((fixture/'status.json').read_text()),run,slot)
    def alive():
        c['check_runtime_failure']()
        if c['p'].poll() is not None:raise AssertionError('Dolphin stopped during the console guest visit')
        if re.search(r'ANIMALTOWN ONLINE (LINK|FLOW|RETURN|PUBLICATION) FAILED',c['runtime_log_text']()):
            raise AssertionError('The actual console guest operation failed')
    inputs=PresentedInputs(c['controller'],clock,alive,180)
    report['controller_actions']=inputs.actions
    def press(button):inputs.chord((button,),hold=4,release=4)
    def shot(name):
        name='online-play-guest-'+name+'.png';c['screenshot'](name);report['screenshots'].append(name)
    def wait(predicate,label,seconds=240,activate=False):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            alive()
            value=predicate()
            if value:return value
            if activate and 'ANIMALTOWN ONLINE WORLD SYNC READY' not in c['runtime_log_text']():press('A')
            else:time.sleep(.25)
        shot('failure-'+label)
        raise TimeoutError('Console guest did not reach '+label)
    def world(count,label):
        wait(lambda:c['runtime_log_text']().count('ANIMALTOWN READY ')>=count,label)
        def loaded():
            c['screenshot']('online-play-guest-loading.png')
            return c['onboarding_signature'](c['rgb']('online-play-guest-loading.png'),'world')
        wait(loaded,label+'-rendered',180);shot(label)
    control=GuestControl(fixture,run,wait,inputs);report['companion_controls']=control.receipts
    try:
        if not original_other_card(root,slot):raise AssertionError('The unselected prepared card changed during boot')
        before=c['committed_card_sequence'](selected,details=True)
        if not before or before.get('active')!=public['picker_initial_profile']:
            raise AssertionError('Stored card and advertised picker selection differ')
        report['card_sequence_before']=before['sequence']
        press('A')
        wait(lambda:'ANIMALTOWN SAVE CARD CHOOSER' in c['runtime_log_text'](),'two-card-choice')
        if slot=='B':press('D_DOWN')
        press('A');c['wait_profiles']()
        if 'ANIMALTOWN SAVE CARD SELECTED '+str(4 if slot=='A' else 5) not in c['runtime_log_text']():
            raise AssertionError('The ordinary picker did not select the guest home card')
        for button in profile_steps:press(button)
        press('A');world(1,'private-home')
        press('A');press('Z')
        wait(lambda:'ANIMALTOWN ONLINE LINK SAVED' in c['runtime_log_text'](),'sdk-renewal',600)
        press('A');wait(lambda:'ANIMALTOWN ONLINE MENU READY' in c['runtime_log_text'](),'online-menu')
        press('D_DOWN');press('A')  # The approved Visit a friend row, never Open gate.
        wait(lambda:status().get('joined') is True and status().get('actors')==3,'three-humans',900,True)
        current=status();console=guest_pose(current)
        if console.get('slot')!=2 or current.get('distinct_destination') is not True:
            raise AssertionError('The console did not join a different town as guest slot 2')
        world(2,'guest-town')
        wait(lambda:all(re.search(r'ANIMALTOWN ONLINE ACTOR DRAW slot '+str(remote)+r' species ',c['runtime_log_text']()) for remote in (0,1)),
             'owner-and-other-guest-rendered')
        report.update(local_slot=2,remote_slots_drawn=[0,1],remote_actors_drawn=True,distinct_destination=True,
                      sdk_https=True,sdk_wss=True,three_humans=True)
        shot('remote-owner-and-guest')
        # Observe the current participant only after world/render readiness;
        # boot/spawn progress cannot stand in for the intended movement input.
        console=guest_pose(status())
        wait(lambda:type(guest_pose(status()).get('observed_pose')) is dict,'initial-authoritative-pose',45)
        console=guest_pose(status());baseline=json.loads(json.dumps(console))
        accepted=None
        def moved():
            nonlocal accepted
            pose=guest_pose(status())
            if accepted_guest_movement(baseline,pose):accepted=pose;return True
            return False
        for _ in range(60):
            inputs.move(.5,.1,3)
            if moved():break
        wait(moved,'accepted-guest-movement',45)
        report['movement']={'before':baseline,'after':accepted};report['sdk_movement']=True
        # A first normal return isolates the selected-home oracle before portal
        # and reconnect extensions are allowed to add further expectations.
        returning_at=len(c['runtime_log_text']())
        press('START')
        for _ in range(3):press('D_DOWN')
        press('A')
        wait(lambda:status().get('returned') is True,'publication-and-server-ack',600)
        revision=status()['revision']
        if type(revision) is not int or revision<=0 or not guest_return_order(c['runtime_log_text'](),returning_at,revision):
            raise AssertionError('Guest return lacks Publishing, read-back Published and acknowledged Ready order')
        report['ordered_return_journal']=True
        wait(lambda:ready_journal(c['options_card_files'](selected),revision),'selected-card-ready-after-ack',90)
        report['ready_after_ack']=True
        wait(lambda:c['runtime_log_text']().count('ANIMALTOWN ONLINE MENU READY')>=2,'returned-menu')
        press('B');world(3,'returned-private-home')
        report['card_sequence_after']=c['committed_card_sequence'](selected)
        if report['card_sequence_after']<=report['card_sequence_before']:
            raise AssertionError('Guest return did not publish its selected home')
        if not original_other_card(root,slot):raise AssertionError('The unselected prepared card changed during the guest visit')
        control.command('stop')
        report.update(returned_home_world=True,published_and_acknowledged=True,gameplay_passed=True)
    except Exception as error:
        report.update(failure_stage='gameplay',failure_kind=type(error).__name__)
        raise
    finally:
        write_report(root/'online-play-report.json',report)


def frame_clock_context(clock):
    """Numeric capture progress only; never include private card/fixture data."""
    try:
        frames=clock.frames()
        captures=[]
        for path,(offset,count) in sorted(clock.state.items()):
            info={'file':path.name,'bytes':path.stat().st_size,
                  'parsed_bytes':offset,'vi_chunks':count}
            if offset is not None:
                with path.open('rb') as capture:
                    capture.seek(offset);header=capture.read(8)
                if len(header)==8:
                    info['next_chunk_tag']=header[:4].decode('ascii','backslashreplace')
                    info['next_chunk_bytes']=struct.unpack_from('<I',header,4)[0]
            captures.append(info)
        usage=shutil.disk_usage(clock.root)
        return {'vi_chunks':frames,'presentations':len(clock.presentations),'captures':captures,
                'host_free_bytes':usage.free,'host_capacity_bytes':usage.total}
    except Exception as error:
        return {'unavailable':type(error).__name__}


def run(context):
    c=context;root=c['root'];fixture=Path(sys.argv[sys.argv.index('--online-play-fixture')+1]).resolve()
    mode,slot=online_mode(sys.argv)
    if mode!='owner':return run_guest(c,fixture,mode,slot)
    sys.path.insert(0,str(Path(c['__file__']).resolve().parents[1]/'docs/performance'))
    from avi_guest_clock import AviGuestClock
    clock=AviGuestClock(c['user']/'Dump/Frames',track_presentations=True)
    report={'scenario':'online-play','passed':False,'gameplay_passed':False,
            'shutdown_passed':False,'card_exported':False,'card_verification_passed':False,
            'target':'Dolphin / broadband adapter HLE',
            'physical_hardware':False,'screenshots':[],'return_retries':0}
    seen_return_failures=0
    def alive():
        nonlocal seen_return_failures
        c['check_runtime_failure']()
        if c['p'].poll() is not None:raise AssertionError('Dolphin stopped during online qualification')
        log=c['runtime_log_text']()
        for phase in ('LINK','FLOW'):
            if 'ANIMALTOWN ONLINE '+phase+' FAILED' in log:
                shot(phase.lower()+'-failure');setup_context()
                raise AssertionError('Native online operation failed; see the redacted setup checkpoints')
        failures=log.count('ANIMALTOWN ONLINE RETURN FAILED')
        if failures>seen_return_failures:
            seen_return_failures=failures
            setup_context()
            if failures>2:
                shot('return-failure')
                raise AssertionError('Native online operation failed after two return retries')
            # Exercise the approved Retry saving action on the same journal.
            # The final hash, Ready journal and readback checks remain required.
            report['return_retries']=failures
            shot('return-retry-'+str(failures))
            print('Online target return recovery attempt '+str(failures),flush=True)
            press('A')
    def status():
        return json.loads((fixture/'status.json').read_text())
    def shot(name):
        name='online-play-'+name+'.png';c['screenshot'](name);report['screenshots'].append(name)
    def setup_context():
        lines=c['runtime_log_text']().splitlines()
        checkpoints=[line for line in lines if 'ANIMALTOWN ONLINE ' in line or 'ANIMALTOWN SAVE TOTAL:' in line or 'SAVE ERROR:' in line]
        print('Online setup checkpoints:\n'+'\n'.join(checkpoints[-80:]),flush=True)
    def press(button):c['press_presented'](button,clock)
    def wait(predicate,label,seconds=240,activate=False):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            alive()
            if predicate():
                print('Online target checkpoint: '+label,flush=True)
                print('Online frame clock: '+json.dumps(frame_clock_context(clock),sort_keys=True),flush=True)
                return
            if activate:press('A')
            else:time.sleep(.25)
        shot('failure-'+label)
        setup_context()
        print('Online runtime context:\n'+'\n'.join(line for line in c['runtime_log_text']().splitlines() if 'ANIMALTOWN' in line)[-6000:],flush=True)
        raise AssertionError('Online target did not reach '+label)
    def world(count,label):
        wait(lambda:c['runtime_log_text']().count('ANIMALTOWN READY ')>=count,label)
        # Required world assets and terrain can complete on separate frames.
        deadline=time.monotonic()+180
        while time.monotonic()<deadline:
            alive();c['screenshot']('online-play-loading.png');pixels=c['rgb']('online-play-loading.png')
            if c['onboarding_signature'](pixels,'world'):
                shot(label);return
            time.sleep(1)
        raise AssertionError('Online world remained behind a loading panel')
    try:
        report['card_sequence_before']=c['committed_card_sequence'](root/'MemoryCardA.USA.raw')
        press('A');c['wait_profiles']();press('A');world(1,'home')
        # The disposable home is at the real helipad. Z keeps the existing
        # card-travel controls and enters the approved online flow.
        press('A');press('Z')
        wait(lambda:status().get('renewed',False),'sdk-https-renewal',activate=True)
        # Initial card sync uploads and downloads bounded pages through real
        # console TLS handshakes. Keep each request's 20-second deadline, but
        # allow the full setup ten minutes; fail immediately on native errors.
        wait(lambda:status().get('gate',False),'gate-open',seconds=600,activate=True)
        wait(lambda:status().get('joined',False) and status().get('actors',0)==3,'three-humans')
        world(2,'three-humans')
        wait(lambda:all(re.search(r'ANIMALTOWN ONLINE ACTOR DRAW slot '+str(slot)+r' species ',c['runtime_log_text']()) for slot in (1,2)),'both-remote-actors-drawn')
        report['remote_actors_drawn']=True
        report['remote_actor_samples']=[dict(slot=int(slot),species=int(species),instance_bytes=int(size),sampled_mem1_free_bytes=int(free))
            for slot,species,size,free in re.findall(r'ANIMALTOWN ONLINE ACTOR READY slot (\d+) species (\d+) instance bytes (\d+) sampled free (\d+)',c['runtime_log_text']())]
        shot('remote-actors-drawn')
        report['sdk_https']=True;report['sdk_wss']=True;report['three_humans']=True
        os.write(c['controller'],b'SET MAIN 0.5 0.1\n')
        try:wait(lambda:status().get('moved',False),'sdk-movement',seconds=45)
        finally:os.write(c['controller'],b'SET MAIN 0.5 0.5\n')
        shot('movement');report['sdk_movement']=True
        # The shared QWERTY keyboard starts on q; a is one row below it.
        press('R');press('D_DOWN');press('A');shot('chat-draft');press('START')
        wait(lambda:status().get('chatReceived',False),'chat-received-by-both-guests')
        shot('chat');report['chat_both_guests']=True
        (fixture/'disconnect').write_text('Fence only the disposable console connection.\n')
        wait(lambda:status().get('fenced',False),'connection-fenced')
        wait(lambda:status().get('reconnected',False),'same-endpoint-reconnect',activate=True)
        world(3,'reconnected');report['same_endpoint_reconnect']=True
        press('START')
        for _ in range(3):press('D_DOWN')
        press('A')
        wait(lambda:status().get('returned',False),'card-published-and-acknowledged',seconds=300)
        def ready_journal():
            try:
                records=c['options_card_files'](root/'MemoryCardA.USA.raw');banks=[]
                for name in ('AnimalTown-Online0','AnimalTown-Online1'):
                    data=records.get(name,b'')
                    if len(data)==512 and struct.unpack_from('<I',data)[0]==0x31564e4f and zlib.crc32(data[:-4])==struct.unpack_from('<I',data,508)[0]:
                        banks.append((struct.unpack_from('<I',data,4)[0],struct.unpack_from('<I',data,8)[0],struct.unpack_from('<q',data,12)[0]))
                return bool(banks) and max(banks)[1:]==(0,status()['revision'])
            except (ValueError,OSError):return False
        wait(ready_journal,'ready-journal-after-acknowledgment',seconds=90)
        # Leave the online hub only after its final gate query completes.
        # Returning to actual home play also disposes the API/flow before the
        # emulator is stopped; the acknowledged raw-card hash is still checked.
        wait(lambda:c['runtime_log_text']().count('ANIMALTOWN ONLINE MENU READY')>=2,'returned-online-menu')
        press('B');world(4,'returned-home-world');report['returned_home_world']=True
        report['card_sequence_after']=c['committed_card_sequence'](root/'MemoryCardA.USA.raw')
        if report['card_sequence_after']<=report['card_sequence_before']:raise AssertionError('Online return did not publish a newer home card')
        shot('returned');report['published_and_acknowledged']=True;report['gameplay_passed']=True
    except Exception as error:
        report['failure_stage']='gameplay'
        report['failure_kind']=type(error).__name__
        report['frame_clock']=frame_clock_context(clock)
        setup_context()
        print('Online frame clock at failure: '+json.dumps(report['frame_clock'],sort_keys=True),flush=True)
        print('Online runtime context at failure:\n'+'\n'.join(line for line in c['runtime_log_text']().splitlines() if 'ANIMALTOWN' in line)[-6000:],flush=True)
        print('Online capture context at failure:\n'+'\n'.join(line for line in c['runtime_log_text']().splitlines() if 'FRAMEDUMP' in line)[-2000:],flush=True)
        raise
    finally:
        os.write(c['controller'],b'SET MAIN 0.5 0.5\n')
        (root/'online-play-report.json').write_text(json.dumps(report,indent=2)+'\n')


def finish(context,shutdown):
    # Reuse the production card extractor after Dolphin closes its file. Keep
    # the exported credential/travel records private and out of artifacts.
    c=context;root=c['root'];report=json.loads((root/'online-play-report.json').read_text())
    report['passed']=False;report['shutdown']=shutdown
    report['shutdown_passed']=False;report['card_exported']=False;report['card_verification_passed']=False
    write_report(root/'online-play-report.json',report)
    print('Online emulator shutdown: '+json.dumps(shutdown,sort_keys=True),flush=True)
    if report.get('gameplay_passed') is not True:return
    stage='shutdown'
    try:
        if report.get('failure_stage'):raise AssertionError('A failed online qualification cannot be resumed as successful')
        if shutdown['forced_kill'] or not shutdown['clean_exit'] or shutdown['returncode']!=0:
            log=root/'emulator.log'
            if log.exists():
                lines=log.read_text(errors='replace').splitlines()
                details=[line for line in lines if re.search(r'signal|shutdown|stopp|terminat|error|fault|abort|corrupt|free|card',line,re.I)]
                print('Online emulator shutdown context:\n'+'\n'.join(details)[-4000:],flush=True)
            raise AssertionError('Online card verification requires a clean emulator shutdown')
        report['shutdown_passed']=True;stage='card_export'
        from jobs_smoke import write_records
        slot=report.get('selected_card_slot','A')
        if slot not in ('A','B'):raise AssertionError('Invalid selected online card')
        if report.get('console_role')=='guest':
            report['other_card_unchanged']=False
            other='B' if slot=='A' else 'A'
            if not original_other_card(root,slot):
                raise AssertionError('The unselected raw card changed before clean shutdown completed')
            report['other_card_unchanged']=True
        write_records(root/'private-records',c['options_card_files'](root/('MemoryCard'+slot+'.USA.raw')))
        if report.get('console_role')=='guest':
            other='B' if slot=='A' else 'A'
            write_records(root/'private-other-records',c['options_card_files'](root/('MemoryCard'+other+'.USA.raw')))
        report['card_exported']=True
    except Exception as error:
        report.setdefault('failure_stage',stage);report['failure_kind']=type(error).__name__
        raise
    finally:write_report(root/'online-play-report.json',report)


def write_report(path,report):
    path.write_text(json.dumps(report,indent=2)+'\n')


def finalize_report(report_path,verification_path,verification_exit_code):
    """Consume the C# verifier's receipt; never substitute exported card bytes for it."""
    report_path=Path(report_path);report=json.loads(report_path.read_text())
    report['passed']=False;report['card_verification_passed']=False
    write_report(report_path,report)
    try:
        if report.get('failure_stage'):raise AssertionError('A failed online qualification cannot be finalized')
        if report.get('scenario')!='online-play' or report.get('physical_hardware') is not False:
            raise AssertionError('Online qualification report identity is invalid')
        for stage in ('gameplay_passed','shutdown_passed','card_exported'):
            if report.get(stage) is not True:raise AssertionError('Online qualification stage did not pass: '+stage)
        shutdown=report.get('shutdown',{})
        if shutdown.get('forced_kill') is not False or shutdown.get('clean_exit') is not True or shutdown.get('returncode')!=0:
            raise AssertionError('Online qualification requires a clean emulator shutdown')
        if verification_exit_code!=0:raise AssertionError('The canonical home-card verifier failed')
        verification=json.loads(Path(verification_path).read_text())
        for field in ('passed','home_identity','private_wallet','ready_journal','acknowledged_fingerprint'):
            if verification.get(field) is not True:raise AssertionError('Canonical home-card receipt did not verify: '+field)
        if verification.get('physical_hardware') is not False:raise AssertionError('Dolphin card verification cannot claim physical qualification')
        mode=report.get('online_mode','owner')
        if mode not in ONLINE_MODES:raise AssertionError('Unknown online qualification mode')
        if mode!='owner' or report.get('console_role')=='guest' or verification.get('kind')=='console-guest':
            if mode=='owner' or report.get('console_role')!='guest':raise AssertionError('Guest proof cannot be finalized as an owner scenario')
            guest_receipt(report,verification)
        report['card_verification_passed']=True;report['passed']=True
    except Exception as error:
        report.setdefault('failure_stage','card_verification');report['failure_kind']=type(error).__name__
        raise
    finally:write_report(report_path,report)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='Finalize the online report after canonical C# home-card verification.')
    parser.add_argument('--finalize-report',nargs=3,metavar=('REPORT','VERIFICATION','VERIFIER_EXIT_CODE'),required=True)
    args=parser.parse_args()
    finalize_report(args.finalize_report[0],args.finalize_report[1],int(args.finalize_report[2]))
