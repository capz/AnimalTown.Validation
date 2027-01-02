"""Synthetic external observation predicates; these tests do not establish target evidence."""
import copy
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from resource_windows import PLAN,GROUPS,WindowError,validate_window,validate_groups

spec=importlib.util.spec_from_file_location('artifact_fixtures',Path(__file__).with_name('resource-provenance.py'))
FIX=importlib.util.module_from_spec(spec);spec.loader.exec_module(FIX)
FIXTURE={'checkpoint_bytes':1729116,'largest_record_bytes':1670060,
         'route':[{'name':'dense-view','room':0,'x':36.5,'z':30.5},
                  {'name':'room-a','room':18},{'name':'room-b','room':24}]}


def presentation(role, name, at, dol, generation=1, room=0):
    online=role=='online'
    now=at*33333
    memory={'managed_bytes':5248*1024,'protected_bytes':512*1024,'continuous':True,'first_serial':at*2-1,'last_serial':at*2,
            'min_native_free':900000,'min_ordinary_block':240000,'min_protected_block':490000,
            'allocator':'memalign','minimum_us':now,
            'probe':{'at_us':now,'method':'fork','allocator':'memalign','bytes':819200,
                     'address':0x81300000,'discarded':True}}
    frame={'presentation':at,'clock_us':now,'vi':2*at,'rgb_sha256':'5'*64,'dol_sha256':dol,
           'events':[],'complete':True,'pid':155,'paused':False,'retraces':2,'memory':memory,
           'network_managed_allocations':0,'tls_bytes':2048 if online else 0}
    if name not in ('pairing','maximum-sync'):
        frame['world']={'scene_kind':1 if room else 0,'room':room,'online':online,'npc_draws':3,
              'weather':235,'player_x':36.5,'player_z':30.5,'local_slot':0 if online else None,
              'roster_mask':7 if online else 0,'remote_draw_mask':6 if online else 0,'remote_draws':2 if online else 0,
              'connection_generation':generation,'epoch':17,'roster_fresh':True,
              'protocol':{'wire_version':1,'validated_upgrade':True,'pong_header_words':[0x501,17,0]}}
        frame['camera']={'eye':[36,8,43],'target':[36,1,30],'width':640,'height':480}
    return frame


def sample(role='online',name='steady-dense-1'):
    frames=[presentation(role,name,i,'1'*64) for i in range(1,6)]
    return validate_window(frames,{'id':1,'name':name},role,FIXTURE,10**9)


class ExternalWindows(unittest.TestCase):
    def test_exact_native_floor_and_independent_save_page(self):
        window=sample()
        frames=window['frames']
        frames[1]['memory']['min_native_free']=819200
        result=validate_window(frames,{'id':1,'name':window['name']},'online',FIXTURE,10**9)
        self.assertEqual(result['qualified']['summary']['native_minimum_bytes'],819200)
        for key,value in [('continuous',False),('min_native_free',819199),('managed_bytes',6291456),
                          ('protected_bytes',0),('min_protected_block',8191)]:
            changed=copy.deepcopy(frames);changed[1]['memory'][key]=value
            with self.subTest(key=key),self.assertRaises(WindowError):
                validate_window(changed,{'id':1,'name':window['name']},'online',FIXTURE,10**9)

    def test_fragmentation_gap_routing_and_protocol(self):
        window=sample()
        for change in (lambda f:f['memory']['probe'].update(address=0),
                       lambda f:f['memory']['probe'].update(discarded=False),
                       lambda f:f['memory']['probe'].update(method='replay',requests=3,matched_requests=2),
                       lambda f:f.update(network_managed_allocations=1),
                       lambda f:f.update(paused=True),
                       lambda f:f['world'].update(roster_fresh=False),
                       lambda f:f['world'].update(remote_draw_mask=2),
                       lambda f:f['world'].update(npc_draws=0),
                       lambda f:f['world'].update(player_x=30),
                       lambda f:f['world']['protocol'].update(validated_upgrade=False)):
            frames=copy.deepcopy(window['frames']);change(frames[1])
            with self.assertRaises(WindowError):
                validate_window(frames,{'id':1,'name':window['name']},'online',FIXTURE,10**9)

    def test_observed_setup_order(self):
        row={'name':'maximum-sync','id':1}
        frames=[presentation('online',row['name'],i,'1'*64) for i in range(1,4)]
        for f,kind in zip(frames,('upload','download','publication')):
            f['events']=[dict(kind=kind,bytes=FIXTURE['checkpoint_bytes'],verified=True)]
        validate_window(frames,row,'online',FIXTURE,0)
        frames[1]['events']=[]
        with self.assertRaises(WindowError):validate_window(frames,row,'online',FIXTURE,0)


if __name__=='__main__':unittest.main()
