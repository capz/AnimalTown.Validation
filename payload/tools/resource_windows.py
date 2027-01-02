"""Recompute resource gates from the exact boot DOL's external observations."""
import math
from functools import reduce
from operator import and_, or_

PLAN={'id':'dense-winter-fixed-v1','segment_guest_seconds':60,'steady_segments':4,'extended_segments':21}
GROUPS=('steady-dense-1','steady-dense-2','steady-dense-3','extended-dense')
SETUP=('pairing','maximum-sync','wss-setup','reconnect','renewal')
RESERVE=800*1024
HEAP=5248*1024
PROTECTED=512*1024


class WindowError(ValueError):
    pass


def require(value,message):
    if not value:raise WindowError(message)


def memory_check(frames):
    """The observer records the allocator low point between every pair of presents."""
    rows=[f['memory'] for f in frames]
    for at,row in enumerate(rows):
        require(type(row.get('first_serial')) is int and type(row.get('last_serial')) is int and
                0 < row['first_serial'] < row['last_serial'] and
                (at==0 or rows[at-1]['last_serial']+1==row['first_serial'] and
                 frames[at-1]['clock_us'] <= row['minimum_us']) and row['minimum_us']<=frames[at]['clock_us'],
                'Gap in allocator event sequence')
        require(row.get('continuous') is True and row['managed_bytes']==HEAP and row['protected_bytes']==PROTECTED and
                all(type(row.get(k)) is int for k in ('min_native_free','min_ordinary_block','min_protected_block')) and
                RESERVE<=row['min_native_free']<=24*1024*1024 and
                0<=row['min_ordinary_block']<=HEAP-PROTECTED and 0<=row['min_protected_block']<=PROTECTED,
                'MEM1 trace incomplete, reserve breached or managed layout differs')
    minimum=min(row['min_native_free'] for row in rows)
    # A total-free counter alone cannot prove a contiguous allocation.
    for frame,row in zip(frames,rows):
        if row['min_native_free']!=minimum:continue
        probe=row['probe']
        require(probe['bytes']==RESERVE and probe['at_us']==row['minimum_us']<=frame['clock_us'] and
                probe['allocator']==row['allocator'] and type(probe['allocator']) is str and probe['allocator'] and
                type(probe['address']) is int and probe['address']%32==0 and
                0x80000000<=probe['address']<=0x81800000-RESERVE and
                (probe['method']=='fork' and probe.get('discarded') is True or
                 probe['method']=='replay' and type(probe.get('matched_requests')) is int and probe['matched_requests']>0 and
                 probe['matched_requests']==probe['requests']),
                'Unverified contiguous 800 KiB allocation at native minimum')
    return {'native_minimum_bytes':minimum,
            'ordinary_minimum_bytes':min(r['min_ordinary_block'] for r in rows),
            'protected_minimum_bytes':min(r['min_protected_block'] for r in rows)}


def validate_window(frames,row,role,fixture,deadline):
    name=row['name']
    require(role in ('baseline','online') and name in GROUPS+SETUP+('cold-rooms','positioning') and
            len(frames)>=2, 'Unknown or empty observation window')
    events=[e for f in frames for e in f['events']]
    intervals=[b['clock_us']-a['clock_us'] for a,b in zip(frames,frames[1:])]
    cadence=frames[0]['retraces']
    require(type(cadence) is int and cadence in (1,2) and all(f['retraces']==cadence and
            f['paused'] is False for f in frames), 'Pacing evidence includes pauses or mixed presentation modes')
    summary={'declared_retraces_per_presentation':cadence,'valid_intervals':len(intervals),**memory_check(frames)}
    obs={'scene_frames':sum(f.get('world') is not None for f in frames)}
    result={'name':name,'session':row['id'],'start_us':frames[0]['clock_us'],'end_us':frames[-1]['clock_us'],
            'qualified':{'summary':summary,'observations':obs},'frames':frames,'intervals':intervals}
    if name in SETUP:
        require(role=='online','Baseline contains an online setup')
        kinds=[e['kind'] for e in events]
        if name=='pairing':
            require(kinds.count('adapter')==1 and kinds.count('credential')==1 and
                    kinds.index('adapter')<kinds.index('credential'), 'Missing first adapter or actual credential assignment')
        if name=='maximum-sync':
            stages=[e for e in events if e['kind'] in ('upload','download','publication')]
            require([e['kind'] for e in stages]==['upload','download','publication'] and
                    stages[0]['bytes']==fixture['checkpoint_bytes'] and
                    all(e['verified'] is True and e['bytes']>=fixture['checkpoint_bytes'] for e in stages),
                    'Missing ordered verified checkpoint transfer or publication')
        if name in ('wss-setup','renewal','reconnect'):
            require(kinds.count('wss-ready')==1 and any((f.get('world') or {}).get('online') is True for f in frames),
                    'Missing connection handoff to online world')
        if name=='renewal':require(kinds.count('credential')==1,'Missing actual credential renewal')
        return result

    worlds=[f['world'] for f in frames]
    require(all(w['online'] is (role=='online') and type(w['scene_kind']) is int and w['scene_kind'] in (0,1,4)
                for w in worlds), 'Missing world or unrelated scene in gameplay')
    if role=='baseline':
        require(all(w['local_slot'] is None and w['roster_mask']==w['remote_draw_mask']==0 for w in worlds) and
                all(f['tls_bytes']==0 for f in frames), 'Baseline has an active online session')
    else:
        require(deadline>frames[-1]['clock_us'] and not any(e['kind']=='credential' for e in events),
                'Gameplay crosses or lacks a credential deadline')
        epoch=worlds[0]['epoch'];generation=worlds[0]['connection_generation']
        require(epoch>0 and generation>0 and all(w['epoch']==epoch and w['local_slot']==0 and
                w['connection_generation']==generation and w['roster_mask']==7 and w['roster_fresh'] is True and
                w['protocol']['wire_version']==1 and w['protocol']['validated_upgrade'] is True and
                w['protocol']['pong_header_words']==[0x501,epoch,0] for w in worlds) and
                all(f['tls_bytes']>0 for f in frames),'Missing three-human roster or actual protocol validation')
        obs.update(first_epoch=epoch,first_connection_generation=generation)

    if name=='cold-rooms':
        require({p['room'] for p in fixture['route']}<={w['room'] for w in worlds},'Missing prepared room')
    elif name=='positioning':
        require(all(w['room']==0 and w['scene_kind'] in (0,4) for w in worlds),'Unexpected room while positioning')
    else:
        goals=[p for p in fixture['route'] if p['name']=='dense-view']
        require(len(goals)==1,'Missing prepared dense view')
        goal=goals[0]
        require(all(w['scene_kind']==w['room']==0 and w['npc_draws']>0 and
                    all(abs(w['player_'+axis]-goal[axis])<=.125 for axis in ('x','z')) and
                    type(w['weather']) is int and w['weather']&235==235 and 0<=w['weather']<=255 for w in worlds),
                'Dense winter scene, NPC, terrain or position evidence missing')
        if role=='online':
            require(all(w['remote_draw_mask']==6 and w['remote_draws']==2 for w in worlds) and
                    all(f['network_managed_allocations']==0 for f in frames),'Remote actors missing or managed network allocations observed')
        require(summary['protected_minimum_bytes']>=min(8192, fixture['largest_record_bytes']),
                'Protected save page unavailable')
        obs['weather_all']=reduce(and_,(w['weather'] for w in worlds))
        obs['weather_any']=reduce(or_,(w['weather'] for w in worlds))
        obs['player_bounds']={axis+'_'+name:fn(w['player_'+axis] for w in worlds)
                              for axis in ('x','z') for name,fn in (('min',min),('max',max))}
        for kind in ('eye','target'):
            obs['camera_'+kind+'_bounds']={edge:[fn(f['camera'][kind][axis] for f in frames) for axis in range(3)]
                                           for edge,fn in (('minimum',min),('maximum',max))}
    return result


def validate_groups(windows,role,plan):
    require(plan==PLAN,'Development or unrecognized sampling plan cannot pass full qualification')
    groups={}
    for name in GROUPS:
        selected=[w for w in windows if w['name']==name]
        count=PLAN['extended_segments'] if name=='extended-dense' else PLAN['steady_segments']
        require(len(selected)==count and [w['segment'] for w in selected]==list(range(1,count+1)),
                'Missing, repeated or reordered fixed sample segments: '+name)
        require(all(58_000_000<=w['end_us']-w['start_us']<=62_000_000 for w in selected),
                'Sample duration differs from the fixed guest-time plan')
        intervals=sorted(t for w in selected for t in w['intervals'])
        require(len(intervals)>=(36000 if name=='extended-dense' else 6000),'Insufficient fixed sample intervals')
        p95=intervals[math.ceil(.95*len(intervals))-1]
        groups[name]={'intervals':len(intervals),'segments':count,'p95':{'minimum_us':p95,'maximum_us':p95}}
    return groups
