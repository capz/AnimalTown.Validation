"""Schema-2 run relationships, using original files and the existing CI trust.

Private final cards are verified by the owning C# process before cleanup. This
module cross-joins that public proof; it does not invent an execution signature
or independently reload secrets which the collector deliberately removed.
"""
import configparser
import re
import uuid
import struct
import zipfile
import math

from resource_join import reference,native_text,waypoint,actions
from resource_provenance import Inputs,config_identity,schema,HEX64,CONFIG_NAMES,verify_build,EvidenceError
from resource_video import VideoIndex,video_frames
from resource_windows import PLAN,GROUPS,SETUP,require,validate_window,validate_groups
from external_observer import verify_window

MAXIMUM_PREPARES=127
MAXIMUM_UPGRADES=2+2*MAXIMUM_PREPARES

def scope(inputs,base):
    result=Inputs(base);result.files=inputs.files;result.snapshots=inputs.snapshots
    return result


def prepared_records(inputs,root,role,rows):
    require(type(rows) is list and 0<len(rows)<=64,'Missing bounded prepared public records')
    names=set();total=0
    for row in rows:
        require(type(row) is dict and set(row)=={'file','bytes','sha256'} and type(row['file']) is str and
                row['file'].startswith('AT-') and row['file'].isascii() and
                not any(char in row['file'] for char in '/\\:') and row['file'] not in names and
                type(row['bytes']) is int and 0<row['bytes']<=4*1024*1024,'Malformed prepared public record')
        names.add(row['file']);total+=row['bytes']
        require(total<=32*1024*1024,'Oversized prepared public record set')
        reference(inputs,dict(row,file=str(root/role/'records'/row['file'])))


def fixture(inputs,run,role):
    receipt=reference(inputs,run['fixture']['receipt']);data=inputs.json(str(receipt),1024*1024)
    require(schema(data,1) and data.get('kind')=='animaltown-dense-winter-inputs' and
            data.get('target_qualified') is False and data.get('physical_hardware') is False and
            data.get('clock_mutation') is False and data.get('ai_frozen') is False and data.get('render_overrides') is False,
            'Prepared fixture has the wrong owning schema or changes clock/AI/rendering')
    require(data['season']==3 and data['traffic_winter'] is True and data['ground_count']==512 and
            data['resident_count']==6 and data['snow_bytes']==7680 and data['mailboxes']==[128]*4 and
            data['jobs']==86 and data['offers']==48 and data['rewards']==128 and data['outbox']==64,
            'Fixture is not the prepared dense winter/maximum-economic input')
    require(run['fixture']['initial_records']==data['records'],'Run initial records differ from the owning prepared fixture')
    prepared_records(inputs,receipt.parent,role,data['records'])
    require(data['largest_record_bytes']==max(row['bytes'] for row in data['records']) and
            type(data['checkpoint_bytes']) is int and data['checkpoint_bytes']>data['largest_record_bytes']>1024*1024,
            'Maximum-save/checkpoint sizing differs from the actual prepared record set')
    canonical=reference(inputs,run['fixture']['canonical'])
    require(inputs.hash(str(canonical)).hex()==data['canonical_sha256'],'Initial canonical projection differs from prepared records')
    require(type(data['companions']) is list and len(data['companions'])==2,'Prepared companion pair is missing')
    for index,companion in enumerate(data['companions'],1):
        require(companion['role']=='companion-'+str(index) and companion['species']==index,'Companion identities are not distinct')
        prepared_records(inputs,receipt.parent,companion['role'],companion['records'])
    return data


def card(inputs,run,fixture_data,text,role):
    stages=run['stages'];shutdown=stages['shutdown']
    require(type(stages) is dict and type(shutdown) is dict and stages.get('scenario_complete') is True and stages.get('card_exported') is True and
            shutdown.get('returncode')==0 and type(shutdown.get('returncode')) is int and
            shutdown.get('clean_exit') is True and shutdown.get('forced_kill') is False,
            'Run lacks the actual collector clean-exit/export stages')
    completed=stages['card_verification']
    require(type(completed) is dict and type(completed.get('verifier_exit_code')) is int and completed['verifier_exit_code']==0,
            'Owning independent card verifier did not exit successfully')
    proof_path=reference(inputs,{'file':completed['receipt'],'sha256':completed['sha256']})
    proof=inputs.json(str(proof_path))
    require(schema(proof,1) and proof.get('passed') is True and proof.get('physical_hardware') is False and
            type(proof.get('checkpoint_sha256')) is str and HEX64.fullmatch(proof['checkpoint_sha256']),
            'Owning C# card proof is missing its checkpoint identity')
    if role=='baseline':
        require(proof.get('original_records_unchanged') is True and proof['checkpoint_sha256']==fixture_data['checkpoint_sha256'],
                'Baseline card verifier did not preserve the actual prepared checkpoint')
        status_path=reference(inputs,run['fixture']['protocol_status']);status=inputs.json(str(status_path))
        require(schema(status,1) and status.get('kind')=='resource-target' and status.get('seen_owner_active') is False and
                status.get('fixture_sha256')==run['fixture']['receipt']['sha256'] and
                status.get('canonical_sha256')==fixture_data['canonical_sha256'] and
                status.get('checkpoint_sha256')==fixture_data['checkpoint_sha256'],
                'Baseline fixture status contains another input or active owner')
        return {'checkpoint_sha256':proof['checkpoint_sha256'],'owning_verifier':'C# baseline record/canonical verifier'}
    status_path=reference(inputs,run['fixture']['protocol_status']);status=inputs.json(str(status_path))
    require(schema(status,1) and status.get('kind')=='resource-target' and status.get('physical_hardware') is False and
            status.get('returned') is True and status.get('seen_owner_active') is True and
            status.get('fixture_sha256')==run['fixture']['receipt']['sha256'] and
            status.get('canonical_sha256')==fixture_data['canonical_sha256'] and
            status.get('checkpoint_sha256')==fixture_data['checkpoint_sha256'],
            'Final fixture/card proof belongs to different prepared inputs')
    require(all(proof.get(key) is True for key in ('home_identity','private_home_loaded','ready_journal','acknowledged_fingerprint')) and
            proof['checkpoint_sha256']==status.get('fingerprint') and type(status.get('revision')) is int and status['revision']>0,
            'Returned card lacks the owning canonical/Ready-journal proof')
    ready=[int(value) for value in re.findall(r'ANIMALTOWN ONLINE JOURNAL phase 0 revision ([0-9]+)',text)]
    require(ready and ready[-1]==status['revision'],'Final source journal and acknowledged card revision differ')
    upgrades=status['upgrades'];require(type(upgrades) is list and 2<=len(upgrades)<=MAXIMUM_UPGRADES,'Missing actual bounded companion protocol history')
    by_slot={1:[],2:[]}
    for row in upgrades:
        require(type(row) is dict and type(row.get('slot')) is int and row['slot'] in by_slot and
                type(row.get('http_status')) is int and row['http_status']==101 and row.get('subprotocol')=='animaltown.v1' and
                type(row.get('wire_version')) is int and row['wire_version']==1 and row.get('type')=='Pong' and type(row.get('epoch')) is int and row['epoch']>0 and
                type(row.get('device_generation')) is int and row['device_generation']>0 and
                type(row.get('membership_sha256')) is str and HEX64.fullmatch(row['membership_sha256']),
                'Companion protocol/generation evidence is incomplete')
        by_slot[row['slot']].append(row)
    for slot,rows in by_slot.items():
        require(rows and len({row['membership_sha256'] for row in rows})==1 and
                [row['device_generation'] for row in rows]==sorted({row['device_generation'] for row in rows}),
                'Companion renewal reused a generation or changed the actual visit')
    return {'checkpoint_sha256':proof['checkpoint_sha256'],'revision':status['revision'],
            'owning_verifier':'C# returned home/canonical/Ready-journal verifier','protocol_status':status}


def configurations(inputs,run):
    require(type(run.get('configurations')) is dict and set(run['configurations'])==CONFIG_NAMES,
            'Missing matched configuration files')
    paths={name:str(reference(inputs,row)) for name,row in run['configurations'].items()}
    identities=config_identity(inputs,paths)
    parser=configparser.ConfigParser(interpolation=None);parser.optionxform=str
    parser.read(paths['Dolphin.ini'],encoding='utf-8-sig')
    require(parser.get('Core','EnableCustomRTC',fallback='False').lower() in ('false','0'),
            'Matched target changed the certificate/game clock')
    return identities


def run_header(inputs,path,role,build):
    report_path=inputs.path(path);run=inputs.json(path,32*1024*1024);local=scope(inputs,report_path.parent)
    require(schema(run,1) and run.get('producer')=='animaltown-resource-target' and run.get('role')==role and
            run.get('physical_hardware') is False and run.get('qualification_decision')=='not-evaluated' and
            not run.get('failure_kind') and 'passed' not in run,'Wrong or failed collector report')
    require(type(run.get('run_id')) is str and str(uuid.UUID(run['run_id']))==run['run_id'],'Malformed collector run identity')
    require(run.get('profile')=='full' and type(run.get('plan')) is dict and {key:run['plan'].get(key) for key in PLAN}==PLAN and
            run['plan'].get('custom_rtc') is False and run['plan'].get('ai_frozen') is False,
            'Development or incomplete sample plan cannot pass full resource qualification')
    image=reference(local,run['artifacts']['iso'])
    require(local.hash(str(image)).hex()==build['isoSha256'],'Collector did not run the exact packaged ISO')
    receipt=local.json(run['artifacts']['build_receipt'])
    require(schema(receipt,1) and receipt.get('commit')==build['source'] and
            all(receipt.get(key)==build[key] for key in ('version','tag','isoName','isoSha256')),
            'Collector build identity differs from the packaged source/main context')
    data=fixture(local,run,role);configs=configurations(local,run);text=native_text(local,run)
    require(not re.search(r'ANIMALTOWN ONLINE (LINK|FLOW|RETURN|PUBLICATION|DOWNLOAD) FAILED',text),
            'Original console log contains a failed required online operation')
    proof=card(local,run,data,text,role)
    return local,run,data,configs,text,proof


def companion_journal(run,index,windows,proof):
    rows=run.get('companion_commands',[])
    require(type(rows) is list and len(rows)<=10000,'Excessive companion command journal')
    if run['role']=='baseline':
        require(not rows,'Baseline issued online companion commands');return
    require(rows,'Online run lacks actual companion control acknowledgements')
    status=proof['protocol_status'];history=status['upgrades'];prior=0;fenced=False
    prepares=sum(type(row) is dict and type(row.get('request')) is dict and row['request'].get('operation')=='prepare' for row in rows)
    require(prepares<=MAXIMUM_PREPARES and status.get('prepare_count')==prepares and
            type(status.get('prepare_count')) is int and status.get('maximum_prepares')==MAXIMUM_PREPARES and
            status.get('maximum_upgrades')==MAXIMUM_UPGRADES and status.get('last_command_id')==len(rows),
            'Companion control history differs from its owning bounded fixture')
    for number,row in enumerate(rows,1):
        request,ack=row['request'],row['ack'];operation=request['operation']
        require(schema(request,1) and type(request.get('id')) is int and request['id']==number and
                operation in ('stage','walk','enter-room','exit-room','prepare','fence','stop') and
                schema(ack,1) and type(ack.get('id')) is int and ack['id']==number and ack.get('operation')==operation and
                ack.get('status')==row.get('status')=='complete' and ack.get('error')=='',
                'Companion request/acknowledgement was omitted, reordered or failed')
        bounds=index.bounds(row['recording_before'],row['recording_after'])
        require(bounds[0]>=prior,'Companion control observations were reordered');prior=bounds[1]
        require(not any(bounds[0]<window['video_bounds'][1] and bounds[1]>window['video_bounds'][0]
                        for window in windows if window['name'] in GROUPS),
                'Companion replacement/control occurred inside a static sample')
        companions=ack['companions']
        require(type(companions) is list and len(companions)==2 and {actor['slot'] for actor in companions}=={1,2},
                'Companion acknowledgement lacks both actual humans')
        for actor in companions:
            require(actor.get('connected') is True and type(actor.get('epoch')) is int and actor['epoch']>0 and
                    type(actor.get('room')) is int and 0<=actor['room']<32 and
                    all(type(actor.get(axis)) in (int,float) and math.isfinite(actor[axis]) for axis in ('x','z')) and
                    any(value['slot']==actor['slot'] and value['epoch']==actor['epoch'] and
                        value['membership_sha256']==actor.get('membership_sha256') for value in history),
                    'Companion pose/session acknowledgement differs from actual protocol history')
        if operation=='prepare':
            required=request['seconds'];remaining=ack['prepared_access_seconds']
            require(type(required) is int and 90<=required<=540 and type(remaining) is list and len(remaining)==2 and
                    all(type(value) is int and required<=value<=600 for value in remaining),
                    'Between-window preparation lacks actual unchanged-lifetime credential headroom')
        if operation=='fence':fenced=True
    require(fenced and proof['protocol_status'].get('fenced') is True and proof['protocol_status'].get('reconnected') is True,
            'Actual fenced reconnect acknowledgement is missing')


def verify_report(inputs,path,role,build):
    local,run,fixture_data,configs,text,proof=run_header(inputs,path,role,build)
    index=VideoIndex(video_frames(local,run['recordings']))
    windows=verify_observations(local,run,index,role,build,fixture_data,text,proof)
    groups=validate_groups(windows,role,{key:run['plan'][key] for key in PLAN})
    return {'run_id':run['run_id'],'fixture':fixture_data,'fixtureSha256':run['fixture']['receipt']['sha256'],
            'canonicalSha256':run['fixture']['canonical']['sha256'],'configurations':configs,'groups':groups,
            'windows':windows,'card':proof,'recording_count':len(run['recordings'])}


def verify_observations(local,run,index,role,build,fixture_data,text,proof,development=False):
    require(run.get('dol_sha256')==build['isoDolSha256'],'Missing/mismatched boot DOL hash')
    actions(index,run['actions'])
    require(len(run['actions'])>=2 and all(a.get('kind')=='chord' and a.get('buttons')==['A']
            for a in run['actions'][:2]),'Missing title and resident-selection input journal')
    pid=None
    deadline=0
    rows=run['windows'];require(type(rows) is list and 0<len(rows)<=128,'Missing or excessive original target windows')
    windows=[];prior_clock=0;prior_video=0;counts={}
    for number,row in enumerate(rows,1):
        name=row['name'];counts[name]=counts.get(name,0)+1
        require(row.get('id')==number and type(row.get('id')) is int and row.get('status')=='collected' and
                not any('failure' in key for key in row),'Failed, incomplete or reordered capture attempt')
        expected_attempt=1 if name in GROUPS else counts[name]
        require(type(row.get('attempt')) is int and row['attempt']==expected_attempt,'Capture attempts were selected or omitted')
        frames=verify_window(local,index,row,build['isoDolSha256'])
        if pid is None:pid=frames[0]['pid']
        require(pid==frames[0]['pid'],'Scenario windows originate from different Dolphin processes')
        window=validate_window(frames,row,role,fixture_data,deadline)
        for frame in frames:
            for event in frame['events']:
                if event['kind']=='credential':
                    require(name in ('pairing','renewal') and event['deadline_us']>event['clock_us'],
                            'Unexpected or expired credential')
                    deadline=event['deadline_us']
        window['video_bounds']=index.bounds(row['recording_start'],row['recording_end'])
        window['session']=run['run_id']+'/'+str(number)
        require(window['start_us']>prior_clock and window['video_bounds'][0]>=prior_video,
                'Capture anchors overlap or were reordered')
        prior_clock=window['end_us'];prior_video=window['video_bounds'][1]
        listed=row['actions']
        require(type(listed) is list and all(type(value) is int and 0<=value<len(run['actions']) for value in listed) and
                listed==sorted(set(listed)),'Malformed capture controller-action references')
        expected_actions=[]
        for action_number,action in enumerate(run['actions']):
            first,last=index.bounds(action['before'],action['after'])
            if action['kind']=='move':last=max(last,index.cursor(action['released']))
            if window['video_bounds'][0]<=first and last<=window['video_bounds'][1]:expected_actions.append(action_number)
        require(listed==expected_actions,'Capture controller journal is missing or contains unrelated actions')
        if name=='pairing':
            require([run['actions'][i].get('buttons') for i in listed]==[['Z']],
                    'Pairing must include the first real online menu action')
        if name=='cold-rooms':
            doors=sum(a.get('portal_only') is True for a in row['waypoint_acks'])
            require(doors>0 and sum(run['actions'][i].get('buttons')==['A'] for i in listed)>=doors,
                    'Room transitions lack corresponding controller input')
        sequences=[];goals=[]
        require(type(row['waypoint_acks']) is list and len(row['waypoint_acks'])<=20000,'Missing bounded waypoint observations')
        for ack in row['waypoint_acks']:
            sequence=waypoint(index,ack,window,fixture_data);goals.append(ack['goal']['name'])
            if ack.get('portal_only') is True:
                settled=ack.get('settled')
                require(type(settled) is dict and settled.get('min_scene_delta')==100 and
                        type(settled.get('min_scene_delta')) is int and settled.get('portal_only') is True and
                        settled.get('goal')==ack['goal'],'Portal lacks its retained source-scene settling acknowledgement')
                later=waypoint(index,settled,window,fixture_data)
                require(later-sequence>=100 and settled['world']['room']==ack['world']['room'] and
                        index.cursor(settled['recording_before'])>=index.cursor(ack['recording_after']),
                        'Portal settling did not retain actual same-room source progress')
                sequence=later
            sequences.append(sequence)
        require(sequences==sorted(sequences),'Observed route/camera acknowledgements were reordered')
        if name=='cold-rooms':
            required=[point['name'] for point in fixture_data['route']]
            require(goals[:len(required)]==required,'Cold-room route omitted or substituted prepared waypoints')
        elif name in GROUPS or name=='positioning':
            require('dense-view' in goals,'Dense/positioning window lacks its actual camera/position acknowledgement')
            if name=='positioning':
                last=row['waypoint_acks'][-1]['world'];goal=next(point for point in fixture_data['route'] if point['name']=='dense-view')
                require(abs(last['player_x']-goal['x'])<=.10 and abs(last['player_z']-goal['z'])<=.10,
                        'Positioning did not settle the actual dense pose')
        if name in GROUPS:
            if development:
                require(len(window['intervals'])>=(3600 if name=='extended-dense' else 600),
                        'Insufficient development gameplay observations')
            else:
                require(type(row.get('segment')) is int,'Missing fixed sample segment index')
                window['segment']=row['segment']
                duration=(frames[-1]['vi']-frames[0]['vi'])*1001/60000
                require(56<=duration<=64,'Original AVI does not cover the fixed guest-time segment')
        del window['frames']
        windows.append(window)
    if role=='baseline':
        require(not re.search(r'ANIMALTOWN ONLINE (ADAPTER|WSS) BEGIN',text),'Baseline initialized an online session')
    else:
        require(all(counts.get(name)==1 for name in ('pairing','maximum-sync','wss-setup','cold-rooms','reconnect')),
                'A required setup/reconnect/cold window is missing or was retried')
        generation=0
        for window in windows:
            if window['name'] in ('wss-setup','reconnect','renewal'):generation+=1
            elif window['name'] not in SETUP:
                obs=window['qualified']['observations']
                require(obs['first_connection_generation']==generation and
                        all(any(row['slot']==slot and row['epoch']==obs['first_epoch'] for row in proof['protocol_status']['upgrades'])
                            for slot in (1,2)),
                        'Gameplay reused a pre-reconnect connection or another companion epoch')
        require(text.count('ANIMALTOWN ONLINE WSS BEGIN')==generation,
                'An actual WSS setup was omitted from the original capture sequence')
    require(counts.get('cold-rooms')==1,'Cold-room capture is missing or repeated')
    companion_journal(run,index,windows,proof)
    return windows


def plan_order(windows,role):
    fixed=[]
    for name in GROUPS:fixed += [name]*(21 if name=='extended-dense' else 4)
    prefix=['cold-rooms'] if role=='baseline' else ['pairing','maximum-sync','wss-setup','cold-rooms','reconnect']
    require([window['name'] for window in windows if window['name'] not in ('positioning','renewal')]==prefix+fixed,
            'The predeclared fixed sample sequence was changed or selected')
    for index,window in enumerate(windows):
        if window['name']=='positioning':
            require(index>0 and index+1<len(windows) and windows[index-1]['name'] in ('reconnect','renewal') and
                    windows[index+1]['name'] in GROUPS,'Positioning was inserted as a replacement static sample')
        if window['name']=='renewal':
            require(role=='online' and index>0 and windows[index-1]['name'] in GROUPS+('reconnect',) and
                    index+1<len(windows) and windows[index+1]['name']=='positioning',
                    'Renewal lacks its measured preparation/static-sample relationship')


def group_conditions(windows,name):
    selected=[window['qualified']['observations'] for window in windows if window['name']==name]
    result={'weather_all':255,'weather_any':0}
    for item in selected:
        result['weather_all'] &= item['weather_all'];result['weather_any'] |= item['weather_any']
    for field in ('camera_eye_bounds','camera_target_bounds'):
        result[field]={'minimum':[min(value[field]['minimum'][axis] for value in selected) for axis in range(3)],
                       'maximum':[max(value[field]['maximum'][axis] for value in selected) for axis in range(3)]}
    result['player_bounds']={key:(min if key.endswith('_min') else max)(value['player_bounds'][key] for value in selected)
                             for key in ('x_min','x_max','z_min','z_max')}
    return result


def compare_group(baseline,online,name):
    before,after=baseline['groups'][name],online['groups'][name]
    conditions=[group_conditions(run['windows'],name) for run in (baseline,online)]
    selected=[[window for window in run['windows'] if window['name']==name] for run in (baseline,online)]
    require(len(selected[0])==len(selected[1]) and
            [window['segment'] for window in selected[0]]==[window['segment'] for window in selected[1]],
            'Matched sample segments differ: '+name)
    per_segment=[]
    for left,right in zip(*selected):
        observations=[window['qualified']['observations'] for window in (left,right)]
        require(all(item['weather_all']&20==item['weather_any']&20 for item in observations),
                'Particle conditions change inside a segment without measured distribution: '+name)
        require(all(observations[0][field]==observations[1][field] for field in ('weather_all','weather_any')),
                'Matched segments have different actual weather/particle conditions: '+name)
        for field in ('camera_eye_bounds','camera_target_bounds'):
            require(all(abs(a-b)<=.25 for edge in ('minimum','maximum') for a,b in
                        zip(observations[0][field][edge],observations[1][field][edge])),
                    'Matched segment camera bounds differ: '+name)
        require(all(abs(observations[0]['player_bounds'][key]-observations[1]['player_bounds'][key])<=.25
                    for key in observations[0]['player_bounds']),'Matched segment player bounds differ: '+name)
        per_segment.append({'segment':left['segment'],'weather_all':observations[0]['weather_all'],
                            'weather_any':observations[0]['weather_any']})
    # Each source pose is already constrained within 0.125 of the same prepared
    # point. The largest possible matched delta is therefore 0.25 units.
    require(all(abs(conditions[0]['player_bounds'][key]-conditions[1]['player_bounds'][key])<=.25
                for key in conditions[0]['player_bounds']),'Matched player bounds differ: '+name)
    for field in ('camera_eye_bounds','camera_target_bounds'):
        require(all(abs(a-b)<=.25 for edge in ('minimum','maximum') for a,b in
                    zip(conditions[0][field][edge],conditions[1][field][edge])),
                'Matched camera bounds differ: '+name)
    p,q=before['p95'],after['p95']
    if p['maximum_us'] is None or q['maximum_us'] is None:
        decision={'result':'inconclusive','reason':'A pooled percentile reaches histogram overflow'}
    else:
        lower=q['minimum_us']-p['maximum_us'];upper=q['maximum_us']-p['minimum_us']
        decision={'result':'pass' if upper<=1000 else 'fail' if lower>1000 else 'inconclusive',
                  'minimum_added_p95_us':lower,'maximum_added_p95_us':upper,'target_us':1000}
    return {'baseline':before,'online':after,'conditions':conditions,'segment_conditions':per_segment,'comparison':decision}


def verify_reports(inputs,specification,build):
    baseline=verify_report(inputs,specification['baseline_report'],'baseline',build)
    online=verify_report(inputs,specification['online_report'],'online',build)
    require(baseline['run_id']!=online['run_id'] and baseline['fixtureSha256']==online['fixtureSha256'] and
            baseline['canonicalSha256']==online['canonicalSha256'] and baseline['configurations']==online['configurations'],
            'Runs do not share the exact prepared inputs/configuration or reused an identity')
    all_windows=baseline['windows']+online['windows']
    require(len({window['session'] for window in all_windows})==len(all_windows),'Capture session identity was reused between roles')
    require(len({window['qualified']['summary']['declared_retraces_per_presentation'] for window in all_windows})==1,
            'Matched declared presentation/retrace cadence differs')
    for role,run in (('baseline',baseline),('online',online)):plan_order(run['windows'],role)
    groups={name:compare_group(baseline,online,name) for name in GROUPS}
    decisions=[value['comparison']['result'] for value in groups.values()]
    result='pass' if all(value=='pass' for value in decisions) else 'fail' if 'fail' in decisions else 'inconclusive'
    def public(run):
        return {'run_id':run['run_id'],'fixtureSha256':run['fixtureSha256'],'canonicalSha256':run['canonicalSha256'],
                'configurations':run['configurations'],'card':{key:value for key,value in run['card'].items() if key!='protocol_status'},
                'recording_count':run['recording_count'],
                'windows':[{key:value for key,value in window.items() if key!='intervals'} for window in run['windows']]}
    return {'baseline':public(baseline),'online':public(online),'groups':groups,
            'comparison':{'result':result,'target_us':1000,'scope':'Every fixed segment pooled in each of four matched groups'},
            'qualification_provenance_verified':True,'physical_hardware':False,
            'baseline_scope':'Same exact online-capable packaged ISO without an active game/TLS session',
            'unknown_measurements':{'whole_network_native_peak_bytes':None,'mem1_largest_free_bytes':None,
                                    'physical_hardware_qualification':None}}


def verify_session_pair(specification,base,expected):
    inputs=Inputs(base);artifact_verified=False;build=None
    errors=(EvidenceError,KeyError,IndexError,AttributeError,OverflowError,TypeError,ValueError,OSError,zipfile.BadZipFile,struct.error)
    try:
        require(schema(specification,2) and set(specification)=={'schema','build','baseline_report','online_report'},
                'Unknown or malformed session-bound resource evidence specification')
        build=verify_build(inputs,specification['build'],expected);artifact_verified=True
        result=verify_reports(inputs,specification,build)
        inputs.unchanged()
        return {'schema':2,'artifact_provenance_verified':True,'build':build,'files':inputs.receipts(),**result,
                'qualification_scope':'Original Dolphin build/session/video evidence; physical DOL-015 remains unqualified'}
    except errors as error:
        reason=str(error)
        try:inputs.unchanged()
        except (EvidenceError,OSError) as changed:artifact_verified=False;reason=str(changed)
        return {'schema':2,'artifact_provenance_verified':artifact_verified,'qualification_provenance_verified':False,
                'build':build,'files':inputs.receipts(),'comparison':{'result':'inconclusive','reason':reason},
                'physical_hardware':False,'qualification_scope':'No complete original build/session/video qualification'}
