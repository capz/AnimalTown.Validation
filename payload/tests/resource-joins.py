"""Synthetic position/file joins; these never establish target acceptance."""
import copy
import hashlib
import importlib.util
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from resource_provenance import Inputs
from resource_video import VideoIndex
from resource_join import reference,native_text,waypoint,actions,frozen_window,scene_video
from resource_windows import WindowError
from profile_wire import QualificationAssembler,crc

spec=importlib.util.spec_from_file_location('window_fixture',Path(__file__).with_name('resource-windows.py'))
FIX=importlib.util.module_from_spec(spec);spec.loader.exec_module(FIX)


def video(count):
    locations=[{'file':'original.avi','file_presentation':n,'file_vi':n*2,'chunk_offset':100+n*32,
                'payload_offset':108+n*32,'payload_bytes':16} for n in range(1,count+1)]
    return {'locations':locations,'presentation_vis':[2*n for n in range(1,count+1)],'total_vi':count*2+1,
            'live':{},'frozen':{},'invalid':[],'unrecognized':[]}


def cursor(value,count):
    return {'presentations':count,'vi_frames':count*2,'last_presentation':value['locations'][count-1] if count else None}


def file_ref(root,name,data):
    (root/name).write_bytes(data)
    return {'file':name,'sha256':hashlib.sha256(data).hexdigest()}


class JoinChecks(unittest.TestCase):
    def test_cursor_checks_actual_offsets_ordinals_and_repeated_vis(self):
        value=video(4);index=VideoIndex(value)
        current=cursor(value,2);current['vi_frames']=5
        self.assertEqual(index.cursor(current),2)
        for mutate in (lambda c:c['last_presentation'].__setitem__('chunk_offset',999),
                       lambda c:c.__setitem__('presentations',3),lambda c:c.__setitem__('vi_frames',6)):
            changed=copy.deepcopy(current);mutate(changed)
            with self.assertRaises(WindowError):index.cursor(changed)
        self.assertEqual(index.cursor(cursor(value,0)),0)
        with self.assertRaises(WindowError):index.bounds(cursor(value,3),cursor(value,1))

    def test_move_cleanup_is_retained_before_the_next_action(self):
        value=video(8);index=VideoIndex(value)
        journal=[{'kind':'move','completed':True,'before':cursor(value,1),'after':cursor(value,3),'released':cursor(value,4)},
                 {'kind':'chord','completed':True,'before':cursor(value,4),'after':cursor(value,6)}]
        actions(index,journal)
        journal[1]['before']=cursor(value,3)
        with self.assertRaisesRegex(WindowError,'overlap'):actions(index,journal)

    def test_native_markers_must_come_from_original_logs(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);original=b'ANIMALTOWN QUALIFICATION START 0000002a 00000000 00000001 00000000\r\n'
            main=file_ref(root,'emulator.log',b'ordinary console output')
            native=file_ref(root,'dolphin.log',original)
            observed=file_ref(root,'observed.log',original.replace(b'\r\n',b'\n'))
            run={'native_log':observed,'native_logs':[main,native]}
            self.assertIn('QUALIFICATION START',native_text(Inputs(root),run))
            observed=file_ref(root,'observed.log',b'invented start marker\n');run['native_log']=observed
            with self.assertRaises(WindowError):native_text(Inputs(root),run)
            with self.assertRaises(WindowError):reference(Inputs(root),dict(native,sha256='0'*64))

    def test_native_text_size_is_bounded_before_decoding(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            def sparse(name,amount):
                path=root/name
                with path.open('wb') as stream:stream.truncate(amount)
                digest=hashlib.sha256()
                with path.open('rb') as stream:
                    while block:=stream.read(1024*1024):digest.update(block)
                return {'file':name,'sha256':digest.hexdigest()}
            standard=file_ref(root,'emulator.log',b'console output')
            small=file_ref(root,'one.log',b'native output')
            too_large=sparse('observed.log',65*1024*1024)
            with patch.object(Path,'read_text',side_effect=AssertionError('oversized text must not be decoded')):
                with self.assertRaisesRegex(WindowError,'combined'):
                    native_text(Inputs(root),{'native_log':too_large,'native_logs':[standard,small]})
            observed=file_ref(root,'observed.log',b'short')
            first=sparse('one.log',33*1024*1024);second=sparse('two.log',33*1024*1024)
            with patch.object(Path,'read_text',side_effect=AssertionError('oversized text must not be decoded')):
                with self.assertRaisesRegex(WindowError,'combined'):
                    native_text(Inputs(root),{'native_log':observed,'native_logs':[standard,first,second]})

    def test_camera_packets_use_individual_ranges_and_source_sequences(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);value=video(8);index=VideoIndex(value)
            world={'session':42,'sequence':4,'kind':'world','room':0,'player_x':1.,'player_z':2.}
            eye={'session':42,'sequence':1,'kind':'camera_eye','coordinates':[1.,2.,3.]}
            target={'session':42,'sequence':2,'kind':'camera_target','coordinates':[4.,5.,6.]}
            for packet,at in ((world,5),(eye,2),(target,3)):
                value['live'][(42,packet['sequence'],packet['kind'])]={'decoded':packet,'locations':[value['locations'][at-1]]}
            def evidence(name,first,last):
                return {'recording_before':cursor(value,first),'recording_after':cursor(value,last),
                        'screenshot':file_ref(root,name,b'\x89PNG\r\n\x1a\n'+name.encode())}
            goal={'name':'dense-view','room':0,'x':1.,'z':2.}
            ack={'world':world,'camera_eye':eye,'camera_target':target,'goal':goal,**evidence('world.png',4,6),
                 'camera_evidence':{'camera_eye':evidence('eye.png',1,3),'camera_target':evidence('target.png',2,4)}}
            window={'session':42,'name':'steady-dense-1','video_bounds':(0,8)}
            self.assertEqual(waypoint(Inputs(root),value,index,ack,window,{'route':[goal]}),4)
            changed=copy.deepcopy(ack);changed['camera_evidence']['camera_eye']=evidence('wrong.png',4,6)
            with self.assertRaisesRegex(WindowError,'absent'):waypoint(Inputs(root),value,index,changed,window,{'route':[goal]})
            changed=copy.deepcopy(ack);changed.pop('camera_evidence')
            with self.assertRaisesRegex(WindowError,'individual'):waypoint(Inputs(root),value,index,changed,window,{'route':[goal]})

    def test_complete_frozen_video_must_be_inside_the_claimed_window(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);qualified,records,_,_=FIX.sample();packets=FIX.FIX.QUAL.packets(records)
            for packet in packets:
                packet[4]=qualified['last_sequence']&65535;packet[5]=qualified['last_sequence']>>16;packet[15]=crc(packet[:15])
            value=video(len(packets)*3);index=VideoIndex(value);assembler=QualificationAssembler()
            observations=[];written=[]
            for n,packet in enumerate(packets*3):
                assembler.add(packet);written.append({'words':packet,'location':value['locations'][n]})
            identity=(qualified['session'],qualified['last_sequence'])
            value['frozen'][identity]={'assembler':assembler,'packets':written}
            wraps=0;last=None
            for cycle,at in ((0,230),(1,4),(1,50),(1,200),(2,3)):
                ordinal=cycle*len(packets)+at+1
                if last is not None and at<last:wraps+=1
                last=at
                observations.append({'words':packets[at],'packet_index':at,'observed_wraps':wraps,
                                     'recording_before':cursor(value,ordinal-1),'recording_after':cursor(value,ordinal),
                                     'screenshot':file_ref(root,str(ordinal)+'.png',b'\x89PNG\r\n\x1a\n'+str(ordinal).encode())})
            row={'recording_start':cursor(value,0),'recording_end':cursor(value,len(written)),
                 'export_cycle_begin':cursor(value,0),'export_cycle_end':cursor(value,len(written)),
                 'export_cycle_observations':observations}
            self.assertEqual(frozen_window(Inputs(root),value,index,row,qualified,records),(0,len(written)))
            changed=copy.deepcopy(row);changed['recording_end']=cursor(value,100)
            with self.assertRaises((WindowError,ValueError)):frozen_window(Inputs(root),value,index,changed,qualified,records)
            changed=copy.deepcopy(row);changed['export_cycle_observations'][-1]['observed_wraps']=1
            with self.assertRaisesRegex(WindowError,'wrap'):frozen_window(Inputs(root),value,index,changed,qualified,records)
            changed=copy.deepcopy(row)
            changed['export_cycle_observations'][1:3]=list(reversed(changed['export_cycle_observations'][1:3]))
            wraps=0;last=None
            for observation in changed['export_cycle_observations']:
                at=observation['packet_index']
                if last is not None and at<last:wraps+=1
                observation['observed_wraps']=wraps;last=at
            with self.assertRaisesRegex(WindowError,'reordered|overlap'):
                frozen_window(Inputs(root),value,index,changed,qualified,records)
            changed=copy.deepcopy(value)
            changed['live'][(999,1,'world')]={'decoded':{},'locations':[changed['locations'][350]]}
            with self.assertRaisesRegex(WindowError,'live packet'):
                frozen_window(Inputs(root),changed,index,row,qualified,records)
            changed=copy.deepcopy(value)
            changed['frozen'][(999,1)]={'packets':[{'words':packets[0],'location':changed['locations'][350]}]}
            with self.assertRaisesRegex(WindowError,'another frozen'):
                frozen_window(Inputs(root),changed,index,row,qualified,records)
            changed=copy.deepcopy(value)
            changed['frozen'][identity]['packets']=[packet for packet in changed['frozen'][identity]['packets']
                                                    if packet['location']!=changed['locations'][350]]
            with self.assertRaisesRegex(WindowError,'without this exact'):
                frozen_window(Inputs(root),changed,index,row,qualified,records)

    def test_exact_terminal_lag_allows_no_interior_or_extra_tail_gaps(self):
        qualified,_,_,_=FIX.sample();obs=qualified['observations']
        obs.update(first_sequence=1,last_sequence=10,scene_frames=10)
        value=video(12);index=VideoIndex(value)
        schedule=('world','world','camera_eye','camera_eye','world','world','camera_target','camera_target')
        def packet(sequence):
            kind=schedule[(sequence-1)%8]
            decoded={'session':qualified['session'],'sequence':sequence,'kind':kind}
            if kind=='world':decoded.update(room=0,local_slot=0,flags=159,roster_mask=7,remote_draw_mask=6,player_x=36.5,player_z=30.5)
            else:decoded['coordinates']=obs[kind+'_bounds']['minimum']
            return decoded
        for sequence in range(1,10):
            decoded=packet(sequence)
            value['live'][(qualified['session'],sequence,decoded['kind'])]={'decoded':decoded,'locations':[value['locations'][sequence-1]]}
        window={'session':qualified['session'],'qualified':qualified,'video_bounds':(0,12),'name':'steady-dense-1'}
        self.assertTrue(scene_video(value,index,window,'online')['terminal_scene_in_frozen_only'])
        decoded=packet(10);value['live'][(qualified['session'],10,decoded['kind'])]={'decoded':decoded,'locations':[value['locations'][9]]}
        self.assertFalse(scene_video(value,index,window,'online')['terminal_scene_in_frozen_only'])
        for missing in ((5,), (9,10)):
            changed=copy.deepcopy(value)
            for key in list(changed['live']):
                if key[1] in missing:del changed['live'][key]
            with self.assertRaisesRegex(WindowError,'gap|boundary'):scene_video(changed,index,window,'online')
        changed=copy.deepcopy(value)
        changed['live'][(qualified['session'],2,'world')]['decoded']['roster_mask']=3
        with self.assertRaisesRegex(WindowError,'roster'):scene_video(changed,index,window,'online')
        changed=copy.deepcopy(value)
        a=changed['live'][(qualified['session'],5,'world')];b=changed['live'][(qualified['session'],6,'world')]
        a['locations'],b['locations']=b['locations'],a['locations']
        with self.assertRaisesRegex(WindowError,'reordered'):scene_video(changed,index,window,'online')
        changed=copy.deepcopy(value)
        for key,entry in changed['live'].items():
            if key[1]>=7:entry['locations']=[changed['locations'][key[1]]]
        changed['live'][(qualified['session'],5,'world')]['locations'].append(changed['locations'][6])
        with self.assertRaisesRegex(WindowError,'replayed'):scene_video(changed,index,window,'online')


if __name__=='__main__':unittest.main()
