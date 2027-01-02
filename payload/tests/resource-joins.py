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
from resource_join import reference,native_text,waypoint,actions
from resource_windows import WindowError

spec=importlib.util.spec_from_file_location('window_fixture',Path(__file__).with_name('resource-windows.py'))
FIX=importlib.util.module_from_spec(spec);spec.loader.exec_module(FIX)


def video(count):
    locations=[{'file':'original.avi','file_presentation':n,'file_vi':n*2,'chunk_offset':100+n*32,
                'payload_offset':108+n*32,'payload_bytes':16} for n in range(1,count+1)]
    return {'locations':locations,'presentation_vis':[2*n for n in range(1,count+1)],'total_vi':count*2+1,
            'rgb_sha256':['5'*64]*count}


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
            root=Path(folder);original=b'ANIMALTOWN ONLINE WSS READY\r\n'
            main=file_ref(root,'emulator.log',b'ordinary console output')
            native=file_ref(root,'dolphin.log',original)
            observed=file_ref(root,'observed.log',original.replace(b'\r\n',b'\n'))
            run={'native_log':observed,'native_logs':[main,native]}
            self.assertIn('ONLINE WSS READY',native_text(Inputs(root),run))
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

    def test_observation_requires_hash_bound_complete_avi_coverage(self):
        from external_observer import verify_window, verify_ack
        import json
        with TemporaryDirectory() as folder:
            root=Path(folder);original=video(4);index=VideoIndex(original)
            dol='1'*64
            row={'id':1,'name':'positioning','recording_start':cursor(original,0),'recording_end':cursor(original,4)}
            frames=[FIX.presentation('baseline','positioning',i,dol) for i in range(1,5)]
            def verify(frames):
                report={'schema':1,'id':1,'name':row['name'],'dol_sha256':dol,'frames':frames}
                row['observation']=file_ref(root,'trace.json',json.dumps(report).encode())
                return verify_window(Inputs(root),index,row,dol)
            actual=verify(frames)
            ack={'recording_before':cursor(original,1),'recording_after':cursor(original,2),
                 'world':actual[1]['world'],'camera':actual[1]['camera']}
            self.assertEqual(verify_ack(index,actual,ack),2)
            for change in (lambda f:f.pop(1),lambda f:f[0].update(presentation=0),lambda f:f[3].update(vi=9),
                           lambda f:f[1].update(clock_us=f[0]['clock_us']),lambda f:f[2].update(dol_sha256='2'*64),
                           lambda f:f[0].update(rgb_sha256='3'*64),lambda f:f[0].update(complete=False),
                           lambda f:f[3].update(pid=999)):
                mutated=copy.deepcopy(frames);change(mutated)
                with self.assertRaises(ValueError):verify(mutated)
            with self.assertRaises(ValueError):verify_ack(index,actual,dict(ack,camera={}))
            with self.assertRaises(ValueError):verify_ack(index,actual,dict(ack,recording_after=cursor(original,1)))


if __name__=='__main__':unittest.main()
