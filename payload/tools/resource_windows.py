"""Validate original decoded windows before comparing matched resource groups.

This module accepts the owning decoder's records. The outer verifier must also
join build files, native log markers and original video; these predicates alone
never establish target qualification.
"""
import re

from profile_wire import qualification_quantile


PLAN={'id':'dense-winter-fixed-v1','segment_guest_seconds':60,'steady_segments':4,'extended_segments':21}
GROUPS=('steady-dense-1','steady-dense-2','steady-dense-3','extended-dense')
SETUP=('pairing','maximum-sync','wss-setup','reconnect','renewal')
START='ANIMALTOWN QUALIFICATION START'
EVENT='ANIMALTOWN QUALIFICATION EVENT'
HEX8=re.compile(r'[0-9a-fA-F]{8}\Z')


class WindowError(ValueError):
    pass


def require(value,message):
    if not value:raise WindowError(message)


def native_marker(line,marker,count):
    if marker not in line:return None
    fields=line.split(marker,1)[1].split()
    require(len(fields)==count and all(HEX8.fullmatch(word) for word in fields),'Malformed native '+marker)
    return [int(word,16) for word in fields]


def markers(text):
    starts=[];events=[]
    for number,line in enumerate(text.splitlines(),1):
        value=native_marker(line,START,4)
        if value is not None:
            starts.append({'session':value[0],'sequence':value[1],'clock_us':value[2]|value[3]<<32,'line_number':number,'line':line})
        value=native_marker(line,EVENT,6)
        if value is not None:
            events.append({'kind':value[0],'session':value[1],'a':value[2],'b':value[3],
                           'clock_us':value[4]|value[5]<<32,'line_number':number,'line':line})
    return starts,events


def validate_window(qualified,records,name,role,fixture,start,events):
    """Check facts decoded from one original frozen packet log, not JSON metrics."""
    require(role in ('baseline','online'),'Unknown resource role')
    require(name in GROUPS+SETUP+('cold-rooms','positioning'),'Unrecognized resource window')
    require(qualified.get('valid') is True,'Invalid frozen resource counters')
    summary=qualified['summary'];obs=qualified.get('observations')
    require(type(obs) is dict and obs.get('valid') is True,'Missing or invalid scene observation record')
    require(obs['availability']&~4095==0 and obs['invalid']==0,'Unknown or invalid observation flags')
    require(start['session']==qualified['session'] and start['clock_us']==obs['start_anchor_us'],
            'Native start marker belongs to another window')
    require(obs['end_anchor_us']>obs['start_anchor_us'],'Empty or reversed resource window')
    require(summary['availability']&239==239 and summary['availability']&~(255|0x30000)==0 and summary['invalid']==0 and
            qualified['complete_presentation_coverage'] and summary['valid_intervals']>0 and
            summary['managed_capacity_bytes']==6291456 and summary['managed_save_reserve_bytes']==1703936,
            'Incomplete presentation/allocation/memory evidence or changed limits')
    require(summary['maximum_interval_us']>0 and qualified['frame_interval']['p95'] is not None,
            'Frame timing is unavailable or impossible')
    heap,network=records[3],records[8]
    histogram=records[4];maximum_bin=min(511,summary['maximum_interval_us']//250)
    require(histogram[maximum_bin]>0 and not any(histogram[maximum_bin+1:]) and
            sum(histogram)==summary['valid_intervals'] and summary['valid_intervals']<=qualified['last_sequence'] and
            summary['continuous_window_managed_allocations']>=max(summary['online_managed_allocations'],summary['all_service_managed_allocations']),
            'Impossible histogram, maximum or allocation counters')
    require(heap[0]==2 and heap[1]&3==3 and heap[1]&0x700==0 and
            0<heap[2]<=heap[3]<=heap[4]==6291456 and heap[2]+heap[5]<=heap[4] and
            heap[6]<=heap[5] and heap[7]<=min(heap[5],heap[8]) and heap[8]==1703936,
            'Invalid managed heap observations')
    require(heap[2]<=heap[15]<=heap[4] and
            summary['managed_minimum_largest_ordinary_bytes']<=summary['managed_minimum_free_payload_bytes'] and
            summary['managed_minimum_largest_save_bytes']<=min(summary['managed_minimum_free_payload_bytes'],heap[8]),
            'Impossible managed allocation headroom')
    memory=records[5]
    require(memory[0]==1 and memory[1]&1 and memory[2]==24*1024*1024 and heap[9]+heap[10]==memory[2] and
            summary['minimum_mem1_free_bytes']<=heap[9] and summary['mem1_sampled_used_peak_bytes']>=heap[10] and
            summary['minimum_mem1_free_bytes']+summary['mem1_sampled_used_peak_bytes']==memory[2],
            'Impossible or unavailable physical MEM1 accounting')
    require(network[0]==1 and network[3]<=network[4]<=network[5] and
            network[6]<=network[7]<=network[8]<=network[12]==512 and network[9:12]==[0,0,0] and
            (network[3]==0 or network[6]>0) and
            qualified['tls_requested_lifetime_peak_bytes'] is not None,'Incomplete native TLS accounting')
    inside=[event for event in events if event['session']==qualified['session'] and
            obs['start_anchor_us']<=event['clock_us']<=obs['end_anchor_us']]
    if name in SETUP:
        require(qualified['presentation_phase']=='setup','Setup capture contains another presentation phase')
        require(obs['scene_frames']==0,'Setup capture unexpectedly contains game scenes')
        if name=='pairing':
            adapter=obs['adapter_begin']
            require(adapter['count']==1 and obs['start_anchor_us']<=adapter['first_clock_us']<=obs['end_anchor_us'],
                    'Pairing did not capture its first adapter startup')
            deadline=[event for event in inside if event['kind']==1]
            require(len(deadline)==1 and (deadline[0]['a']|deadline[0]['b']<<32)>deadline[0]['clock_us'],
                    'Pairing lacks its actual credential deadline')
        if name=='maximum-sync':
            for kind in (2,3,4):
                proof=[event for event in inside if event['kind']==kind]
                require(len(proof)==1 and (proof[0]['a']==fixture['checkpoint_bytes'] if kind==2 else proof[0]['a']>=fixture['checkpoint_bytes']),
                        'Maximum transfer lacks its verified completion boundary')
            ordered=[next(event['clock_us'] for event in inside if event['kind']==kind) for kind in (2,3,4)]
            require(ordered==sorted(ordered),'Transfer completion stages are out of order')
            require(next(event['b'] for event in inside if event['kind']==3)==5 and
                    next(event['b'] for event in inside if event['kind']==4)==10,
                    'Transfer or publication did not complete verification/readback')
    else:
        require(qualified['presentation_phase']=='gameplay' and obs['complete_scene_coverage'] and
                obs['scene_frames']>0 and obs['last_sequence']-obs['first_sequence']+1==obs['scene_frames'] and
                obs['last_sequence']==qualified['last_sequence'],'Incomplete game scene sequence coverage')
        require(summary['valid_intervals'] in (obs['scene_frames'],obs['scene_frames']-1),
                'Frame intervals do not cover the observed scenes')
        if role=='baseline':
            require(obs['first_epoch']==obs['last_epoch']==obs['first_connection_generation']==
                    obs['last_connection_generation']==obs['roster_any']==obs['remote_draw_any']==0,
                    'Baseline contains an active game connection')
            require(qualified['tls_requested_live_bytes']==qualified['tls_requested_window_peak_bytes']==
                    qualified['tls_requested_lifetime_peak_bytes']==summary['sdk_operation_maximum_us']==0,
                    'Baseline has native TLS/network activity')
        else:
            require(obs['fresh_roster_scenes']==obs['scene_frames'] and obs['missing_roster_scenes']==0 and
                    obs['roster_all']==obs['roster_any']==7 and
                    obs['epoch_changes']==obs['local_slot_changes']==obs['connection_changes']==0 and
                    obs['first_epoch']==obs['last_epoch']>0 and obs['first_local_slot']==obs['last_local_slot']==0 and
                    obs['first_connection_generation']==obs['last_connection_generation']>0,
                    'Online scenes do not retain all three current participants')
            protocol=obs['protocol']
            require(protocol['validated_upgrade_scenes']==protocol['validated_pong_scenes']==obs['scene_frames'] and
                    protocol['wire_version']==1 and protocol['pong_header_words']==[0x501,obs['first_epoch'],0],
                    'Online window lacks complete actual validated protocol observations')
            require(qualified['tls_requested_live_bytes']>0,'Online window lacks its native TLS session')
        if name in GROUPS:
            require(obs['room_mask']==1 and obs['scene_kind_mask']==1 and obs['missing_camera_scenes']==0 and
                    obs['complete_camera_coverage'],'Steady capture includes a modal, room transition or missing camera')
            require(obs['weather_all']&235==235 and obs['weather_any']&~255==0,'Steady scene lacks actual complete winter terrain/model evidence')
            goals=[point for point in fixture['route'] if point['name']=='dense-view']
            require(len(goals)==1,'Fixture does not identify one dense view')
            goal=goals[0]
            position=obs['player_bounds']
            require(all(abs(position[key]-goal[axis])<=.125 for key,axis in
                        (('x_min','x'),('x_max','x'),('z_min','z'),('z_max','z'))),
                    'Steady capture moved outside its declared dense view')
            require(obs['draw_count_bounds']['npc_min']>0,'Dense capture contains no actual NPC submissions')
            require(summary['managed_minimum_largest_save_bytes']>=fixture['largest_record_bytes']+24,
                    'Steady capture lost the existing maximum-save allocation headroom')
            if role=='online':
                require(obs['remote_draw_all']==6 and obs['draw_count_bounds']['remote_min']==2,
                        'Both remote actors were not submitted throughout the dense capture')
                require(qualified['zero_steady_network_managed_allocations_established'] is True,
                        'Steady native window contains managed allocations')
        elif name=='cold-rooms':
            rooms={point['room'] for point in fixture['route'] if point['room']!=0}
            required_mask=1
            for room in rooms:required_mask|=1<<room
            require(obs['room_mask']&required_mask==required_mask,'Cold-room capture omitted a prepared room')
            require(obs['scene_kind_mask']&~19==0,'Cold-room capture includes unrelated menu/review scenes')
            require(obs['missing_camera_scenes']==0 or obs['scene_kind_mask']&16,
                    'Missing cold-room cameras are not explained by actual loading scenes')
        else:
            require(name=='positioning' and obs['room_mask']==1 and obs['scene_kind_mask']&~17==0,
                    'Position preparation includes an unrelated room or modal')
    return {'name':name,'session':qualified['session'],'last_sequence':qualified['last_sequence'],
            'start_us':obs['start_anchor_us'],'end_us':obs['end_anchor_us'],'qualified':qualified,'records':records}


def validate_groups(windows,role,plan):
    require(plan==PLAN,'Development or unrecognized sampling plan cannot pass full qualification')
    groups={}
    for name in GROUPS:
        selected=[window for window in windows if window['name']==name]
        count=PLAN['extended_segments'] if name=='extended-dense' else PLAN['steady_segments']
        require(len(selected)==count and [window['segment'] for window in selected]==list(range(1,count+1)),
                'Missing, repeated or reordered fixed sample segments: '+name)
        histogram=[0]*512;summary=list(selected[0]['records'][2]);summary[1]=0;summary[2]=0
        for window in selected:
            require(58_000_000<=window['end_us']-window['start_us']<=62_000_000,
                    'Sample duration differs from the fixed guest-time plan')
            for index,value in enumerate(window['records'][4]):histogram[index]+=value
            summary[2]+=window['records'][2][2]
            summary[1]|=window['records'][2][1]
            summary[3]=max(summary[3],window['records'][2][3])
        minimum=36000 if name=='extended-dense' else 6000
        require(summary[2]>=minimum and sum(histogram)==summary[2] and summary[1]==0,
                'Fixed sample group is incomplete or invalid: '+name)
        p95=qualification_quantile(summary,histogram,95,100)
        require(p95 is not None,'Fixed group has no finite conservative p95')
        groups[name]={'intervals':summary[2],'segments':count,'p95':p95}
    return groups
