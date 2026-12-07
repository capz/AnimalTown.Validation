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
DOLPHIN_PACKAGE=Path('/usr/local/share/animaltown/dolphin-package.json')
GUEST_POINTS=('outdoor-stage','house-approach','house-inside','house-exit','shop-approach','shop-inside','shop-exit',
              'house-visible-owner','house-visible-console','house-visible-guest',
              'shop-visible-owner','shop-visible-console','shop-visible-guest','shop-aisle-south','shop-aisle-north')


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


def people_capture_option(arguments):
    if '--online-people' not in arguments:return False
    if arguments.count('--online-people')!=1 or '--online-play' not in arguments or online_mode(arguments)!=('owner','A'):
        raise ValueError('People captures require the dedicated owner target')
    return True


def people_observation(status):
    value=status.get('people')
    if type(value) is not dict or value.get('ready') is not True:return None
    keys={'schema','ready','target_name','target_slot','selected_text','selected_cursor','muted','report_exact_selected_message'}
    keys.update(kind+suffix for kind in ('mute','unmute','report') for suffix in ('_success_count','_receipt_sha256'))
    if set(value)!=keys:raise AssertionError('The People capture status contains undeclared fields')
    if (type(value.get('schema')) is not int or value['schema']!=1 or value.get('target_name')!='GuestA' or
            type(value.get('target_slot')) is not int or value['target_slot']!=1 or value.get('selected_text')!='Hello from GuestA' or
            type(value.get('selected_cursor')) is not int or not 0<value['selected_cursor']<2**63 or type(value.get('muted')) is not bool):
        raise AssertionError('The People capture changed its disposable received-message identity')
    for kind in ('mute','unmute','report'):
        count=value.get(kind+'_success_count');digest=value.get(kind+'_receipt_sha256')
        if (type(count) is not int or not 0<=count<=1 or
                (count==0 and digest is not None) or (count==1 and (type(digest) is not str or not re.fullmatch('[a-f0-9]{64}',digest)))):
            raise AssertionError('The People capture lacks an exact bounded successful command receipt')
    if type(value.get('report_exact_selected_message')) is not bool:
        raise AssertionError('The People capture lacks its selected-message report comparison')
    return value


def capture_people(c,clock,press,status,wait,shot):
    """Opt-in ordinary controller capture; originals still need visual review.

    Database observations attest only the exact disposable command effects.
    They never replace the screenshot review, return or independent card gates.
    """
    captures=[];observations={};cursor=None
    def observed():
        value=people_observation(status())
        if value is not None and cursor is not None and value['selected_cursor']!=cursor:
            raise AssertionError('The selected received message changed during People capture')
        return value
    def state(name,mute,counts):
        def acceptable():
            value=observed()
            return (value is not None and value['muted']==mute and
                    tuple(value[k+'_success_count'] for k in ('mute','unmute','report'))==counts and
                    value['report_exact_selected_message']==(counts[2]==1))
        wait(acceptable,'people-'+name)
        observations[name]=dict(observed())
    def presented():
        clock.frames();target=len(clock.presentations)+32;deadline=time.monotonic()+90
        while True:
            c['check_runtime_failure']()
            if c['p'].poll() is not None:raise AssertionError('Dolphin stopped during People capture')
            clock.frames()
            if len(clock.presentations)>=target:return
            if time.monotonic()>=deadline:raise AssertionError('People capture stopped presenting')
            time.sleep(.05)
    def capture(name):
        presented();shot('people-'+name);captures.append('online-play-people-'+name+'.png')
    state('initial',False,(0,0,0));cursor=observed()['selected_cursor']
    press('START');press('D_DOWN');press('D_DOWN');press('A');capture('people')
    # Current People keeps the self row selected and shows view-only feedback.
    press('A');capture('self-view-only')
    press('D_DOWN');press('A');capture('person')
    press('A');state('mute',True,(1,0,0));capture('muted')
    press('D_DOWN');press('A');capture('messages')
    press('A');capture('confirm-cancel-default')
    # Cancel is row 1 and initially selected; Send is row 0. A on the initial
    # Cancel row must not send a report. Return to the same
    # copied message, deliberately choose Send, then require its exact receipt.
    press('A');presented();state('cancelled',True,(1,0,0))
    press('A');press('D_DOWN');press('A')
    state('report',True,(1,0,1));capture('reported')
    press('D_DOWN');press('A')  # Done -> copied People list.
    press('D_DOWN');press('A')  # Same account identity, now known-muted.
    press('A');state('unmute',False,(1,1,1));capture('unmuted')
    press('B');press('B');press('B')  # Settings -> People -> Online -> world.
    return {'schema':1,'kind':'animaltown-people-visual-capture','qualification_decision':'not-evaluated',
            'physical_hardware':False,'visual_review_required':True,'screenshots':captures,'observations':observations}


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


def guest_file(path,root):
    import hashlib
    path,root=Path(path).absolute(),Path(root).resolve()
    if not path.resolve().is_relative_to(root):raise ValueError('Guest evidence escaped its owning run')
    probe=path
    while True:
        if probe.is_symlink():raise ValueError('Guest evidence contains a link')
        if probe.resolve()==root:break
        if probe==probe.parent:raise ValueError('Guest evidence escaped its owning run')
        probe=probe.parent
    path=path.resolve()
    before=path.stat();digest=hashlib.sha256()
    with path.open('rb') as stream:
        while block:=stream.read(1024*1024):digest.update(block)
    after=path.stat()
    if (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):
        raise AssertionError('Guest original evidence changed while hashing')
    return {'file':path.relative_to(root).as_posix(),'bytes':after.st_size,'sha256':digest.hexdigest()}


def guest_original(root,name,data):
    if not re.fullmatch('online-guest-[a-z0-9-]+\\.json',name):raise ValueError('Unknown guest evidence filename')
    path=Path(root)/name
    with path.open('xb') as stream:stream.write(data)
    return guest_file(path,root)


def guest_json(root,name,value):
    return guest_original(root,name,(json.dumps(value,separators=(',',':'))+'\n').encode())


def guest_markers(text):
    # This producer is part of the immutable installed payload. The marker
    # module checks its own bytes against that manifest before deriving data.
    from guest_cases import native_marker_export
    manifest=Path(__file__).resolve().parents[1]/'out/validation/repository/payload.json'
    return native_marker_export(text,json.loads(manifest.read_text()))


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
    if (report.get('online_mode') not in ONLINE_MODES[1:] or type(verification.get('schema')) is not int or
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


def movement_reference(movement):
    return {'before_status':movement['status_before']['reference'],'after_status':movement['status_after']['reference'],
            'recording_before':movement['recording_before'],'recording_after':movement['recording_after'],
            'action_indices':movement['input_actions']}


def guest_reconnected(before,after):
    prior,current=guest_pose(before),guest_pose(after)
    if after.get('reconnected') is not True:return False
    if any(not isinstance(row.get('connection_sha256'),str) or not re.fullmatch('[a-f0-9]{64}',row['connection_sha256']) for row in (prior,current)):
        raise AssertionError('The fenced guest lacks an actual observed connection identity')
    if current['connection_sha256']==prior['connection_sha256']:return False
    if any(current.get(key)!=prior.get(key) for key in ('visit_sha256','reservation_sha256','epoch','slot','selected_profile')):
        raise AssertionError('The fenced guest changed its accepted membership or home profile')
    return True


def guest_observed_pose(status):
    current=guest_pose(status);observed=current.get('observed_pose')
    if (type(observed) is not dict or type(observed.get('acknowledged_input')) is not int or
            not 0<=observed['acknowledged_input']<=0xffffffff or
            current.get('acknowledged_input')!=observed['acknowledged_input'] or observed.get('room')!=current.get('room') or
            any(type(observed.get(axis)) not in (int,float) or not math.isfinite(observed[axis]) or
                abs(observed[axis]-current[axis])>.28 for axis in ('x','z'))):
        return None
    return observed


def guest_stage_ready(status,world):
    observed=guest_observed_pose(status)
    return (observed is not None and observed['room']==world.get('room')==0 and
            world.get('local_slot')==2 and world.get('remote_draw_mask')==3 and world.get('roster_mask')==7 and
            all(type(world.get('player_'+axis)) in (int,float) and math.isfinite(world['player_'+axis]) and
                abs(observed[axis]-world['player_'+axis])<=.28 for axis in ('x','z')))


def guest_warmup_ready(before,after,settled):
    # Input numbering restarts on a new connection. Spatial progress from the
    # already settled old stage disambiguates a cached old observer ACK; it is
    # not the required second, strictly acknowledged movement proof.
    if not guest_stage_ready(before,settled) or not guest_reconnected(before,after):return False
    observed=guest_observed_pose(after)
    return (observed is not None and observed['room']==0 and
            math.hypot(*(observed[axis]-settled['player_'+axis] for axis in ('x','z')))>.3)


class GuestControl:
    """One fixture-owned request at a time; no arbitrary pose/room assignment."""
    def __init__(self,fixture,run,wait,inputs,evidence_root=None):
        self.fixture,self.run,self.wait,self.inputs=fixture,run,wait,inputs
        self.evidence=Path(evidence_root) if evidence_root is not None else fixture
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
        row={'request':request,'recording_before':self.inputs.cursor()};self.receipts.append(row)
        data=(json.dumps(request,separators=(',',':'))+'\n').encode()
        row['request_file']=guest_original(self.evidence,'online-guest-control-'+format(self.sequence,'03d')+'-request.json',data)
        temporary=self.fixture/'control.json.tmp'
        temporary.write_bytes(data);temporary.replace(self.fixture/'control.json')
        def accepted():
            path=self.fixture/'ack.json'
            if not path.exists():return None
            data=path.read_bytes();ack=json.loads(data)
            if self.last is not None and ack==self.last:return None
            if (type(ack.get('schema')) is not int or ack.get('schema')!=1 or ack.get('kind')!='console-guest-control-ack' or ack.get('run_id')!=self.run or
                    type(ack.get('id')) is not int or ack.get('id')!=self.sequence or ack.get('op')!=operation or ack.get('accepted') is not True):
                raise AssertionError('Stale or rejected guest fixture acknowledgement')
            return ack,data
        ack,data=self.wait(accepted,'managed-'+operation,180)
        row.update(ack=ack,ack_file=guest_original(self.evidence,'online-guest-control-'+format(self.sequence,'03d')+'-ack.json',data),recording_after=self.inputs.cursor());self.last=ack
        return ack


class GuestScenes:
    """Use the existing B4 recorder for real source scene and frozen export data."""
    def __init__(self,c,report,inputs,clock,wait,status_snapshot,control,alive):
        import importlib.util
        path=Path(__file__).with_name('resource-target-smoke.py')
        spec=importlib.util.spec_from_file_location('guest_source_observer',path)
        self.module=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.module)
        self.c,self.root,self.report,self.inputs,self.clock=c,c['root'],report,inputs,clock
        self.wait,self.status_snapshot,self.control,self.alive=wait,status_snapshot,control,alive
        self.last={};self.sample_id=0;self.current=None;self.action_at=0
        report['windows']=[]

    def persist(self):write_report(self.root/'online-play-report.json',self.report)
    def prefix(self,button=None,release=False):return self.module.ResourceRun.prefix(self,button,release=release)
    def new_window(self,name):return self.module.ResourceRun.new_window(self,name)
    def adopt_start(self,row,prior):return self.module.ResourceRun.adopt_start(self,row,prior)
    def start(self,name):return self.module.ResourceRun.start_window(self,name)
    def sample(self,room=None,fresh=None,seconds=180):return self.module.ResourceRun.sample(self,room,fresh,seconds=seconds)
    def export_cycle(self,identity):return self.module.ResourceRun.export_cycle(self,identity)
    def finish(self):return self.module.ResourceRun.finish_window(self)

    def observed(self,name,goal,mask,fresh=None):
        def acceptable():
            ack=self.sample(goal['room'],fresh)
            world=ack['world']
            if world['session']!=self.current['start_marker']['session']:raise AssertionError('Guest scene belongs to another capture')
            if world['local_slot']!=2 or world['roster_mask']!=7:raise AssertionError('Guest scene lost its three-human role')
            if world['remote_draw_mask']!=mask:return None
            if math.hypot(world['player_x']-goal['x'],world['player_z']-goal['z'])>.28:return None
            value,observed=self.status_snapshot(None)
            actual=guest_pose(value)
            if actual['room']!=world['room'] or any(abs(actual[axis]-world['player_'+axis])>.28 for axis in ('x','z')):return None
            actors={row['slot']:row for row in value.get('companions',[])}
            for peer in (0,1):
                previous=[row['ack'] for row in self.control.receipts if row['request'].get('companion')==peer]
                if not previous:continue
                expected=next(row for row in previous[-1]['companions'] if row['slot']==peer)
                current=actors.get(peer)
                if current is None or any(current.get(key)!=expected.get(key) for key in ('room','epoch')) or any(abs(current[axis]-expected[axis])>.28 for axis in ('x','z')):return None
            return ack,observed
        ack,observed=self.wait(acceptable,'source-scene-'+name,180)
        _,reference=self.status_snapshot('scene-'+self.current['name']+'-'+name,observed)
        ack.update(name=name,goal=dict(goal),status=reference['reference'],control_ids=[row['request']['id'] for row in self.control.receipts])
        return ack

    def pair(self,name,goal,mask):
        entry=self.observed(name+'-entry',goal,mask)
        self.current.setdefault('observations',[]).append(entry);self.persist()
        first=previous=entry['world']['sequence'];session=entry['world']['session']
        deadline=time.monotonic()+180
        while True:
            if time.monotonic()>=deadline:raise TimeoutError('Guest source scene did not settle')
            ack=self.sample(goal['room'],previous,seconds=max(.01,deadline-time.monotonic()))
            world=ack['world'];delta=self.module.progress(world['sequence'],previous)
            if (world['session']!=session or world['local_slot']!=2 or world['roster_mask']!=7 or
                    world['remote_draw_mask']!=mask or math.hypot(world['player_x']-goal['x'],world['player_z']-goal['z'])>.28):
                raise AssertionError('Guest settled scene changed its actual room, role, mask or pose')
            previous=world['sequence']
            if self.module.progress(previous,first)<100:continue
            _,reference=self.status_snapshot('scene-'+self.current['name']+'-'+name+'-settled')
            ack.update(name=name+'-settled',goal=dict(goal),protocol_status=reference,
                       control_ids=[row['request']['id'] for row in self.control.receipts])
            ack['status']=ack.pop('protocol_status')['reference']
            self.current['observations'].append(ack)
            self.current.setdefault('settles',[]).append({'entry':name+'-entry','exit':name+'-settled','min_scene_delta':100})
            self.persist();return entry

    def walk(self,goal,tolerance=.24):
        previous=None
        for _ in range(400):
            ack=self.sample(goal['room'],previous);world=ack['world'];previous=world['sequence']
            if world['session']!=self.current['start_marker']['session'] or world['local_slot']!=2:
                raise AssertionError('Guest route lost its actual source session or seat')
            dx,dz=goal['x']-world['player_x'],goal['z']-world['player_z'];distance=math.hypot(dx,dz)
            if distance<=tolerance:return ack
            self.inputs.move(.5+dx/distance*.5,.5-dz/distance*.5,max(1,min(3,int(distance/.09/2))))
        raise TimeoutError('Console did not reach its ordinary route waypoint')


class GuestRooms:
    """Ordinary accepted movement and A/portal controls through fixed routes."""
    def __init__(self,scenes,points,control,press,status):
        self.scenes,self.points,self.control,self.press,self.status=scenes,points,control,press,status
        self.peer_buildings={0:None,1:None};self.console_building=None

    @staticmethod
    def label(building):
        if building not in (0,7):raise ValueError('Unknown guest route building')
        return 'house' if building==0 else 'shop'

    def peer_walk(self,peer,name):return self.control.command('walk',companion=peer,point=name)
    def console_walk(self,name):return self.scenes.walk(self.points[name])

    def peer_exit(self,peer):
        building=self.peer_buildings[peer]
        if building is None:return
        label=self.label(building)
        if building==7:
            self.peer_walk(peer,'shop-aisle-north');self.peer_walk(peer,'shop-aisle-south')
        self.peer_walk(peer,label+'-exit');self.control.command('exit-room',companion=peer)
        self.peer_walk(peer,label+'-approach');self.peer_buildings[peer]=None

    def peer_enter(self,peer,building):
        previous=self.peer_buildings[peer]
        if previous==building:return
        self.peer_exit(peer)
        # Every outdoor traversal uses the verified stage<->house<->shop
        # corridor; no unverified direct stage-to-shop shortcut is taken.
        self.peer_walk(peer,'house-approach')
        if building==7:self.peer_walk(peer,'shop-approach')
        self.control.command('enter-room',companion=peer,building=building)
        self.peer_buildings[peer]=building
        if building==7:
            self.peer_walk(peer,'shop-aisle-south');self.peer_walk(peer,'shop-aisle-north')
        self.peer_walk(peer,self.label(building)+'-visible-'+('owner' if peer==0 else 'guest'))

    def console_enter(self,building):
        label=self.label(building);self.console_walk(label+'-approach')
        # Exterior A uses the production facing cone as well as proximity.
        # Present a short ordinary northward input after the final approach.
        self.scenes.inputs.move(.5,1,2);self.press('A')
        self.scenes.sample(1 if building==0 else 24)
        if building==7:
            self.console_walk('shop-aisle-south');self.console_walk('shop-aisle-north')
        self.console_walk(label+'-visible-console');self.console_building=building

    def console_exit(self):
        building=self.console_building;label=self.label(building)
        if building==7:
            self.console_walk('shop-aisle-north');self.console_walk('shop-aisle-south')
        self.console_walk(label+'-exit');self.press('A');self.scenes.sample(0)
        self.console_walk(label+'-approach');self.console_building=None

    def run(self):
        for peer in (0,1):self.peer_walk(peer,'outdoor-stage')
        for building in (0,7):
            label=self.label(building);other=7 if building==0 else 0
            self.scenes.start(label)
            self.console_walk('house-approach')
            if building==7:self.console_walk('shop-approach')
            for peer in (0,1):self.peer_enter(peer,building)
            self.scenes.pair('outside-before',self.points[label+'-approach'],0)
            self.console_enter(building)
            self.scenes.pair('inside-both',self.points[label+'-visible-console'],3)
            self.peer_enter(1,other)
            self.scenes.pair('inside-owner-only',self.points[label+'-visible-console'],1)
            self.peer_enter(0,other);self.peer_enter(1,building)
            self.scenes.pair('inside-other-guest-only',self.points[label+'-visible-console'],2)
            self.peer_enter(0,building)
            self.console_exit()
            self.scenes.pair('outside-after',self.points[label+'-approach'],0)
            for peer in (0,1):
                self.peer_exit(peer)
                self.peer_walk(peer,'house-approach');self.peer_walk(peer,'outdoor-stage')
                self.control.command('stage',companion=peer)
            self.console_walk('house-approach');self.console_walk('outdoor-stage')
            self.scenes.pair('outside-both',self.points['outdoor-stage'],3)
            self.scenes.finish()


def run_guest(c,fixture,mode,slot):
    if mode not in ONLINE_MODES[1:]:raise ValueError('Unknown console guest case')
    from resource_capture import PresentedInputs
    root=c['root'];public=json.loads((fixture/'fixture-public.json').read_text())
    run=guest_run_id(public.get('run_id'))
    guest_identity(public,run,slot)
    profile_steps=guest_profile_steps(public.get('picker_initial_profile'))
    if type(public.get('friend_choice_index')) is not int or public.get('friend_choice_index')!=0:
        raise AssertionError('Guest fixture must have its one ordinary friend choice')
    selected=root/('MemoryCard'+slot+'.USA.raw');other=root/('MemoryCard'+('B' if slot=='A' else 'A')+'.USA.raw')
    clock=guest_clock(c['user'])
    build_path=Path(sys.argv[sys.argv.index('--online-play-build-receipt')+1]).resolve()
    build=json.loads(build_path.read_text())
    if build.get('fixtureRunId')!=run or build.get('onlineMode')!=mode or build.get('selectedCardSlot')!=slot:
        raise AssertionError('The prelaunch build receipt belongs to another guest case')
    build_ref=guest_original(root,'online-guest-build.json',build_path.read_bytes())
    fixture_ref=guest_original(root,'online-guest-fixture.json',(fixture/'fixture-public.json').read_bytes())
    report={'scenario':'online-play','online_mode':mode,'console_role':'guest','fixture_run_id':run,
            'selected_card_slot':slot,'selected_profile':1,'passed':False,'gameplay_passed':False,
            'shutdown_passed':False,'card_exported':False,'card_verification_passed':False,
            'physical_hardware':False,'target':'Dolphin / broadband adapter HLE','screenshots':[],
            'build_receipt':build_ref,'fixture_public':fixture_ref}
    def read_status():
        before=inputs.cursor()
        data=(fixture/'status.json').read_bytes()
        return guest_identity(json.loads(data),run,slot),data,before,inputs.cursor()
    def status():return read_status()[0]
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
    control=GuestControl(fixture,run,wait,inputs,root);report['companion_controls']=control.receipts
    report['status_snapshots']={}
    def status_snapshot(name,observed=None):
        value,data,before,after=observed if observed is not None else read_status()
        if name is None:return value,(value,data,before,after)
        row={'reference':guest_original(root,'online-guest-status-'+name+'.json',data),
             'recording_before':before,'recording_after':after}
        report['status_snapshots'][name]=row
        return value,row
    scenes=GuestScenes(c,report,inputs,clock,wait,status_snapshot,control,alive)
    points={row['name']:row for row in public['route']}
    def accepted_movement(label,baseline_observation=None):
        initial_status,initial_ref=status_snapshot(label+'-before',baseline_observation)
        baseline=json.loads(json.dumps(guest_pose(initial_status)))
        accepted=None;accepted_observation=None;movement_actions=[]
        def moved():
            nonlocal accepted,accepted_observation
            observed=read_status();pose=guest_pose(observed[0])
            if accepted_guest_movement(baseline,pose):accepted=pose;accepted_observation=observed;return True
            return False
        for _ in range(60):
            movement_actions.append(len(inputs.actions));inputs.move(.5,.1,3)
            if moved():break
        wait(moved,'accepted-'+label,45)
        _,accepted_ref=status_snapshot(label+'-after',accepted_observation)
        def movement_scene():
            world=scenes.sample(accepted['room'])['world']
            return all(abs(world['player_'+axis]-accepted['observed_pose'][axis])<=.28 for axis in ('x','z'))
        wait(movement_scene,label+'-source-scene',45)
        return {'before':baseline,'after':accepted,'status_before':initial_ref,'status_after':accepted_ref,
                'recording_before':initial_ref['recording_before'],'recording_after':inputs.cursor(),
                'input_actions':movement_actions}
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
        current,_=status_snapshot('joined');console=guest_pose(current)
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
        scenes.start('outdoor-before' if mode=='guest-reconnect' else 'outdoor')
        scenes.walk(points['outdoor-stage'])
        report['movement']=accepted_movement('movement');report['sdk_movement']=True
        scenes.walk(points['outdoor-stage'])
        scenes.pair('both-visible',points['outdoor-stage'],3)
        scenes.finish()
        if mode=='guest-rooms':GuestRooms(scenes,points,control,press,status).run()
        if mode=='guest-reconnect':
            settled_stage=report['windows'][0]['observations'][-1]['world']
            wait(lambda:guest_stage_ready(status(),settled_stage),'pre-fence-settled-observed-stage',45)
            prior_status,prior_ref=status_snapshot('reconnect-before')
            reconnect_before=inputs.cursor();marker_start=len(guest_markers(c['runtime_log_text']())[0])
            sync_count=c['runtime_log_text']().count('ANIMALTOWN ONLINE WORLD SYNC READY')
            control.command('fence');fence_id=control.sequence
            def reconnected():
                return guest_reconnected(prior_status,status()) and c['runtime_log_text']().count('ANIMALTOWN ONLINE WORLD SYNC READY')>sync_count
            wait(reconnected,'fresh-fenced-guest-world-sync',600)
            _,fresh_ref=status_snapshot('reconnect-after')
            marker_text=guest_markers(c['runtime_log_text']())[0];marker_end=len(marker_text)
            sync_marker=b'ANIMALTOWN ONLINE WORLD SYNC READY\n';sync_at=marker_text.find(sync_marker,marker_start)
            if sync_at<0:raise AssertionError('The fresh guest resnapshot lacks its original native anchor')
            report['reconnect']={'before_status':prior_ref['reference'],'after_status':fresh_ref['reference'],
                'recording_before':reconnect_before,'recording_after':inputs.cursor(),'fence_control_id':fence_id,
                'world_sync_ready':{'line':sync_marker.decode().rstrip('\n'),'marker_stream_byte_offset':sync_at},
                'marker_start':marker_start,'marker_end':marker_end}
            scenes.start('outdoor-after');scenes.walk(points['outdoor-stage'])
            warmup_actions=[];report['reconnect_warmup']={'actions':warmup_actions,'settled_stage':settled_stage}
            warmup_observation=None
            def warm():
                nonlocal warmup_observation
                observed=read_status()
                if guest_warmup_ready(prior_status,observed[0],settled_stage):warmup_observation=observed;return True
                return False
            for _ in range(60):
                warmup_actions.append(len(inputs.actions));inputs.move(.5,.1,3)
                if warm():break
            wait(warm,'fresh-observed-reconnect-movement-readiness',45)
            moved=accepted_movement('reconnect-movement',warmup_observation)
            report['reconnect_warmup']['status']=moved['status_before']
            report['reconnect']['movement']=movement_reference(moved)
            scenes.walk(points['outdoor-stage']);scenes.pair('both-visible',points['outdoor-stage'],3);scenes.finish()
        # Every case must finish through the same selected-home publication,
        # acknowledgement, ordinary home world and independent card oracle.
        returning_at=len(c['runtime_log_text']());returning_before=inputs.cursor()
        report['return_marker_start']=len(guest_markers(c['runtime_log_text']())[0])
        press('START')
        for _ in range(3):press('D_DOWN')
        press('A')
        wait(lambda:status().get('returned') is True,'publication-and-server-ack',600)
        returning,return_ref=status_snapshot('return-ack')
        revision=returning['revision'];report['return_status']=return_ref
        if type(revision) is not int or revision<=0 or not guest_return_order(c['runtime_log_text'](),returning_at,revision):
            raise AssertionError('Guest return lacks Publishing, read-back Published and acknowledged Ready order')
        report['ordered_return_journal']=True
        wait(lambda:ready_journal(c['options_card_files'](selected),revision),'selected-card-ready-after-ack',90)
        report['ready_after_ack']=True
        wait(lambda:c['runtime_log_text']().count('ANIMALTOWN ONLINE MENU READY')>=2,'returned-menu')
        press('B');world(3,'returned-private-home')
        report['return_recording']={'recording_before':returning_before,'recording_after':inputs.cursor()}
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
    people_capture=people_capture_option(sys.argv)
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
        if people_capture:
            report['people_capture']=capture_people(c,clock,press,status,wait,shot)
            write_report(root/'online-people-capture.json',report['people_capture'])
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
        if report.get('console_role')=='guest' and report.get('windows'):
            guest_original_evidence(c,report)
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
            if report.get('windows'):
                records=c['options_card_files'](root/('MemoryCard'+slot+'.USA.raw'))
                for name,key in (('AnimalTown-Debug','dev_config'),('AnimalTown-Video','options')):
                    data=records.get(key)
                    if not isinstance(data,bytes):raise AssertionError('Missing original public guest preference')
                    path=root/name
                    with path.open('xb') as stream:stream.write(data)
                    report['originals']['configurations'][name]=guest_file(path,root)
        report['card_exported']=True
    except Exception as error:
        report.setdefault('failure_stage',stage);report['failure_kind']=type(error).__name__
        raise
    finally:write_report(root/'online-play-report.json',report)


def guest_original_evidence(context,report):
    """Retain an explicit public graph; no private card or blanket log export."""
    c=context;root=Path(c['root']);text,derivation=guest_markers(c['runtime_log_text']())
    path=root/'online-guest-native.log'
    with path.open('xb') as stream:stream.write(text)
    original={'native_markers':guest_file(path,root),'marker_derivation':derivation,
              'recordings':[],'configurations':{}}
    for name in ('Dolphin.ini','GFX.ini','GCPadNew.ini','Logger.ini'):
        original['configurations'][name]=guest_file(Path(c['user'])/'Config'/name,root)
    # These are the exact segmented files opened by the one owning AVI clock.
    # The strict consumer later rejects gaps, duplicate reuse and altered bytes.
    for path in sorted((Path(c['user'])/'Dump/Frames').glob('*.avi')):
        original['recordings'].append(guest_file(path,root))
    if not original['recordings']:raise AssertionError('Missing original guest recording')
    original['dolphin_package']=guest_original(root,'online-guest-dolphin-package.json',DOLPHIN_PACKAGE.read_bytes())
    original['controller_journal']=guest_json(root,'online-guest-controller.json',
        {'schema':1,'kind':'console-guest-controller','run_id':report['fixture_run_id'],'actions':report['controller_actions']})
    original['control_journal']=guest_json(root,'online-guest-controls.json',
        {'schema':1,'run_id':report['fixture_run_id'],'receipts':report['companion_controls']})
    # Keep the final report bounded. The immutable original journals above are
    # referenced directly by the run, rather than duplicated inside a summary.
    report.pop('controller_actions');report.pop('companion_controls')
    report['originals']=original;report['return_marker_end']=len(text)


def guest_capture_references(root,value):
    """Adapt B4 screenshot receipts without changing any original image bytes."""
    if type(value) is list:return [guest_capture_references(root,item) for item in value]
    if type(value) is not dict:return value
    result={}
    for key,item in value.items():
        if key=='screenshot':
            if type(item) is not dict or set(item) not in ({'file','sha256'},{'file','sha256','bytes'}):
                raise ValueError('Malformed original guest screenshot receipt')
            actual=guest_file(Path(root)/item['file'],root)
            if actual['sha256']!=item['sha256'] or 'bytes' in item and item['bytes']!=actual['bytes']:
                raise AssertionError('Original guest screenshot changed before assembly')
            result[key]=actual
        else:result[key]=guest_capture_references(root,item)
    return result


def write_guest_run(root,fixture,build_path):
    """Assemble after C# verification; the final report never hashes this file."""
    root,fixture,build_path=map(lambda value:Path(value).resolve(),(root,fixture,build_path))
    report_path=root/'online-play-report.json';report=json.loads(report_path.read_text())
    proof_path=fixture/'card-verification.json';proof=json.loads(proof_path.read_text())
    guest_receipt(report,proof)
    if not all(report.get(name) is True for name in ('passed','shutdown_passed','card_verification_passed')):
        raise AssertionError('Guest assembly requires the final owning card and clean-exit checks')
    frozen=root/report['build_receipt']['file']
    if guest_file(frozen,root)!=report['build_receipt'] or frozen.read_bytes()!=build_path.read_bytes():
        raise AssertionError('Owning guest build context changed during collection')
    final_status=guest_original(root,'online-guest-status-final.json',(fixture/'status.json').read_bytes())
    final_proof=guest_original(root,'online-guest-card-verification.json',proof_path.read_bytes())
    originals=report['originals'];marker_text=(root/originals['native_markers']['file']).read_text()
    captures=[]
    from profile_wire import qualification_log_packet
    for window in report['windows']:
        if window.get('status')!='collected':raise AssertionError('An unfinished guest capture cannot be omitted')
        start=window['start_marker'];session=start['session']
        pattern='ANIMALTOWN QUALIFICATION START '+format(session,'08x')+' '
        matching=[(sum(len(value.encode()) for value in marker_text.splitlines(keepends=True)[:i]),line.rstrip('\n'))
                  for i,line in enumerate(marker_text.splitlines(keepends=True)) if line.startswith(pattern)]
        if len(matching)!=1:raise AssertionError('Guest capture lacks its unique original source START')
        offset,line=matching[0]
        selected=[line for line in marker_text.splitlines() if (packet:=qualification_log_packet(line)) is not None and
                  packet[2]|packet[3]<<16==session]
        path=root/('online-guest-window-'+str(window['id'])+'-qualification.log')
        with path.open('xb') as stream:stream.write(('\n'.join(selected)+'\n').encode())
        capture={key:window[key] for key in ('recording_start','recording_end','export_cycle_begin',
                 'export_cycle_end','export_cycle_observations','observations','settles')}
        capture.update(label=window['name'],qualification_log=guest_file(path,root),
                       start_marker={**{key:start[key] for key in ('session','sequence','clock_us')},
                                     'line':line,'marker_stream_byte_offset':offset})
        captures.append(guest_capture_references(root,capture))
    movement=report['movement']
    run={'schema':1,'kind':'animaltown-console-guest-run','run_id':report['fixture_run_id'],
         'mode':report['online_mode'],'slot':report['selected_card_slot'],'selected_profile':1,'local_slot':2,
         'build_receipt':report['build_receipt'],'fixture_public':report['fixture_public'],
         'protocol_status':final_status,'report':guest_file(report_path,root),'card_receipt':final_proof,
         'card_verifier_exit_code':0,'shutdown':report['shutdown'],**originals,'captures':captures,
         'movement':movement_reference(movement),
         'return':{'status':final_status,**report['return_recording'],'marker_start':report['return_marker_start'],
                   'marker_end':report['return_marker_end']},'reconnect':report.get('reconnect')}
    guest_json(root,'online-guest-run.json',run)
    return root/'online-guest-run.json'


def write_guest_catalog(build_map,output,runs):
    """Fixed explicit six-case assembly; acceptance belongs to the verifier."""
    output=Path(output).absolute();base=output.parent.resolve()
    probe=output
    while probe!=probe.parent:
        if probe.is_symlink():raise ValueError('Guest catalog output must be unlinked')
        probe=probe.parent
    if output.exists():raise ValueError('Guest catalog output must be new and unlinked')
    if not base.is_dir():raise ValueError('Guest catalog requires an existing owning public root')
    build_map=Path(build_map).resolve();build=json.loads(build_map.read_text())
    keys={'version','iso','nkit_receipt','depot','revisions','depot_build_receipt','package_lock','sdk_package',
          'engine_package','sdk_config','validation_lock','validation_receipt','validation_manifest'}
    if type(build) is not dict or set(build)!=keys:raise ValueError('Guest catalog requires the exact owning thirteen-artifact map')
    def relative(path):
        path=Path(path)
        if not path.is_absolute():path=build_map.parent/path
        path=path.absolute();probe=path
        while True:
            if probe.is_symlink():raise ValueError('Guest catalog contains a link')
            if probe.resolve()==base:break
            if probe==probe.parent:raise ValueError('Guest catalog escaped its public root')
            probe=probe.parent
        if not path.is_file():raise ValueError('Guest catalog is missing an explicit original')
        path=path.resolve()
        if not path.is_relative_to(base):raise ValueError('Guest catalog escaped its public root')
        return path,path.relative_to(base).as_posix()
    bound_build={}
    for key,value in build.items():
        if not isinstance(value,str):raise ValueError('Malformed explicit owning build path')
        _,bound_build[key]=relative(value)
    if len(runs)!=6:raise ValueError('Exactly six explicit console guest runs are required')
    cases=[];identities=set();expected_build=None
    for (mode,slot),value in zip(((mode,slot) for mode in ONLINE_MODES[1:] for slot in ('A','B')),runs):
        path,_=relative(value);run=json.loads(path.read_text());identifier=guest_run_id(run.get('run_id'))
        if run.get('mode')!=mode or run.get('slot')!=slot or identifier in identities:raise ValueError('Guest catalog case order, role or fresh identity differs')
        identities.add(identifier)
        ref=run.get('build_receipt',{});receipt_path=path.parent/ref.get('file','')
        if guest_file(receipt_path,path.parent)!=ref:raise ValueError('Guest catalog frozen receipt bytes differ')
        receipt=json.loads(receipt_path.read_text())
        if (receipt.get('fixtureRunId')!=identifier or receipt.get('onlineMode')!=mode or receipt.get('selectedCardSlot')!=slot or
                type(receipt.get('commit')) is not str):raise ValueError('Guest catalog case and frozen owning receipt differ')
        fields=('commit','mainCommit','harnessCommit','harnessManifestSha256','version','tag','isoName','isoSha256')
        owning={name:receipt[name] for name in fields}
        if expected_build is not None and owning!=expected_build:raise ValueError('Guest cases were produced by different owning builds')
        expected_build=owning
        cases.append({'mode':mode,'slot':slot,'run_id':identifier,'run':guest_file(path,base)})
    # This output adds no editable pass flag and does not change any original.
    with output.open('x') as stream:json.dump({'schema':1,'kind':'animaltown-console-guests','build':bound_build,'cases':cases},stream,indent=2);stream.write('\n')
    return output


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
    operation=parser.add_mutually_exclusive_group(required=True)
    operation.add_argument('--finalize-report',nargs=3,metavar=('REPORT','VERIFICATION','VERIFIER_EXIT_CODE'))
    operation.add_argument('--write-guest-run',nargs=3,metavar=('EMULATOR','FIXTURE','BUILD'))
    operation.add_argument('--write-guest-catalog',nargs=8,metavar=('BUILD_MAP','OUTPUT','RETURN_A','RETURN_B','ROOMS_A','ROOMS_B','RECONNECT_A','RECONNECT_B'))
    args=parser.parse_args()
    if args.finalize_report:finalize_report(args.finalize_report[0],args.finalize_report[1],int(args.finalize_report[2]))
    elif args.write_guest_run:write_guest_run(*args.write_guest_run)
    else:write_guest_catalog(args.write_guest_catalog[0],args.write_guest_catalog[1],args.write_guest_catalog[2:])
