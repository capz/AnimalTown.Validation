"""Synthetic packet predicates; these tests do not establish target evidence."""
import copy
import importlib.util
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from profile_wire import QualificationAssembler,qualification_report,crc
from resource_windows import PLAN,GROUPS,WindowError,markers,validate_window,validate_groups

spec=importlib.util.spec_from_file_location('artifact_fixtures',Path(__file__).with_name('resource-provenance.py'))
FIX=importlib.util.module_from_spec(spec);spec.loader.exec_module(FIX)
FIXTURE={'checkpoint_bytes':1729116,'largest_record_bytes':1670060,
         'route':[{'name':'dense-view','room':0,'x':36.5,'z':30.5},
                  {'name':'room-a','room':18},{'name':'room-b','room':24}]}


def sample(role='online',name='steady-dense-1',intervals=2000):
    records=FIX.EvidenceFixture.capture_records(None,role)
    q=records[2];q[2]=intervals
    for at in (4,10,14,28):q[at]=intervals
    records[4]=[0]*512;records[4][133]=intervals
    frames=intervals+1;obs=[0]*64;obs[:6]=[1,1151,0,frames,1,frames]
    obs[6]=1000;obs[8]=60001000;obs[12]=obs[13]=1
    obs[14:18]=[int(36.5*65536)]*2+[int(30.5*65536)]*2
    obs[18:30]=[int(value*65536) for value in (36.5,36.5,10,10,40.5,40.5,36.5,36.5,0,0,20.5,20.5)]
    obs[30:34]=[235,235,63,63];obs[43]=obs[44]=255;obs[59]=0x66
    if role=='online':
        obs[1]=2047;obs[34:39]=[6,6,7,7,frames];obs[40]=obs[41]=17
        obs[43]=obs[44]=0;obs[46]=obs[55]=frames;obs[56]=obs[57]=1;obs[59]=0x2266
        protocol_hash=2166136261
        for value in b'animaltown.v1':protocol_hash=(protocol_hash^value)*16777619&0xffffffff
        obs[47:55]=[13,protocol_hash,101,13,protocol_hash,0x501,17,0]
    events=[]
    if name in ('pairing','maximum-sync','wss-setup','reconnect','renewal'):
        q[0]=239|0x20000
        for at in (4,5,6,8,9):q[at]=0
        obs=[0]*64;obs[0:3]=[1,3,0];obs[6]=1000;obs[8]=60001000
        if name=='pairing':
            obs[1]|=2048;obs[60]=1;obs[62]=2000
            events=[{'kind':1,'session':0x12345678,'a':600000000,'b':0,'clock_us':3000}]
        if name=='maximum-sync':
            events=[{'kind':kind,'session':0x12345678,'a':FIXTURE['checkpoint_bytes'],
                     'b':0 if kind==2 else 5 if kind==3 else 10,'clock_us':1000+kind*1000} for kind in (2,3,4)]
    records[9]=obs
    assembler=QualificationAssembler()
    for packet in FIX.QUAL.packets(records):
        packet[4]=frames&65535;packet[5]=frames>>16;packet[15]=crc(packet[:15]);assembler.add(packet)
    qualified=qualification_report(assembler)
    start={'session':qualified['session'],'sequence':0,'clock_us':1000}
    return qualified,records,start,events


class WindowChecks(unittest.TestCase):
    def checked(self,role='online',name='steady-dense-1'):
        q,r,start,events=sample(role,name)
        return validate_window(q,r,name,role,FIXTURE,start,events)

    def test_decoded_baseline_and_online_predicates(self):
        for role in ('baseline','online'):self.assertEqual(self.checked(role)['name'],'steady-dense-1')

    def test_setup_and_verified_transfer_boundaries(self):
        for name in ('pairing','maximum-sync','wss-setup','reconnect','renewal'):self.checked(name=name)

    def test_missing_or_unverified_transfer_cannot_pass(self):
        for kind in (2,3,4):
            q,r,start,events=sample(name='maximum-sync')
            with self.assertRaises(WindowError):validate_window(q,r,'maximum-sync','online',FIXTURE,start,[event for event in events if event['kind']!=kind])
        q,r,start,events=sample(name='maximum-sync');events[-1]['b']=9
        with self.assertRaisesRegex(WindowError,'readback'):validate_window(q,r,'maximum-sync','online',FIXTURE,start,events)

    def test_scene_connection_and_allocation_gaps_reject(self):
        for mutate in (lambda q:q['observations'].__setitem__('missing_roster_scenes',1),
                       lambda q:q['observations'].__setitem__('remote_draw_all',2),
                       lambda q:q['observations'].__setitem__('epoch_changes',1),
                       lambda q:q.__setitem__('zero_steady_network_managed_allocations_established',False),
                       lambda q:q['observations'].__setitem__('weather_all',107),
                       lambda q:q['observations'].__setitem__('missing_camera_scenes',1)):
            q,r,start,events=sample();mutate(q)
            with self.assertRaises(WindowError):validate_window(q,r,'steady-dense-1','online',FIXTURE,start,events)

    def test_marker_parser_and_anchor_identity(self):
        starts,events=markers('prefix ANIMALTOWN QUALIFICATION START 12345678 00000000 000003e8 00000000\nANIMALTOWN QUALIFICATION EVENT 00000003 12345678 001a626c 00000005 000007d0 00000000\n')
        self.assertEqual(starts[0]['clock_us'],1000);self.assertEqual(events[0]['kind'],3)
        with self.assertRaises(WindowError):markers('ANIMALTOWN QUALIFICATION START 1234 0 0 0')
        q,r,start,events=sample();start['clock_us']+=1
        with self.assertRaisesRegex(WindowError,'another window'):validate_window(q,r,'steady-dense-1','online',FIXTURE,start,events)

    def test_all_fixed_segments_are_pooled_without_selection(self):
        windows=[]
        for name in GROUPS:
            for segment in range(1,(21 if name=='extended-dense' else 4)+1):
                value=self.checked(name=name);value['segment']=segment;windows.append(value)
        groups=validate_groups(windows,'online',PLAN)
        self.assertEqual(groups['extended-dense']['intervals'],42000)
        self.assertEqual(groups['steady-dense-1']['p95'],{'minimum_us':33250,'maximum_us':33499})
        with self.assertRaises(WindowError):validate_groups(windows[:-1],'online',PLAN)
        with self.assertRaises(WindowError):validate_groups(windows,'online',dict(PLAN,id='dense-winter-development-v1'))
        altered=copy.deepcopy(windows);altered[0]['records'][4][511]=1
        with self.assertRaises(WindowError):validate_groups(altered,'online',PLAN)
        altered=copy.deepcopy(windows);altered[0]['end_us']+=3000000
        with self.assertRaises(WindowError):validate_groups(altered,'online',PLAN)


if __name__=='__main__':unittest.main()
