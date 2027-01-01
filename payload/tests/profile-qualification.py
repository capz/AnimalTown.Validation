"""Public evidence adapter tests with an independently generated boot image."""
import hashlib
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import types
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from external_observer import Observer, adapt, boot_hash
from resource_video import FRAME_BYTES
from resource_provenance import EvidenceError


class DebuggerEvidence(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.disc=self.root/'candidate.iso'
        image=bytearray(0x11000)
        for offset,value in ((0x1c,0xc2339f3d),(0x420,0x10000),(0x424,len(image)),
                             (0x10000,256),(0x10048,0x80010000),(0x10090,32),(0x100e0,0x80010000)):
            struct.pack_into('>I',image,offset,value)
        self.disc.write_bytes(image)
        self.dol=hashlib.sha256(image[0x10000:0x10120]).hexdigest()
        self.observer=Observer({'root':self.root,'disc':self.disc,'p':types.SimpleNamespace(pid=112)})
        self.pixels=[b'x'*FRAME_BYTES,b'y'*FRAME_BYTES]
        self.records=[]
        for i in range(2):
            for op,clock,amount in (('begin',i*30000,2000000),('alloc',i*30000+600,820000),('end',(i+1)*30000,1900000)):
                self.records.append(dict(record='allocator',op=op,clock_us=clock,native_free=amount,
                    ordinary_block=100000,protected_block=211456,managed_bytes=5248*1024,
                    protected_bytes=512*1024,allocator='memalign',serial=i*3+{'begin':1,'alloc':2,'end':3}[op]))
            self.records.append(dict(record='event',kind='game_start',clock_us=(i+1)*30000))
            self.records.append(dict(record='present',presentation=i+1,vi=(i+1)*2,clock_us=(i+1)*30000,complete=True))
        for row in self.records:
            row.update(pid=112,dol_sha256=self.dol)

    def convert(self):
        source=io.BytesIO(b''.join(json.dumps(row).encode()+b'\n' for row in self.records))
        with self.observer.path.open('x') as out:
            return adapt(source,iter(self.pixels),out,self.dol,112)

    def test_exact_boot_span_and_transient_peak(self):
        self.assertEqual(self.dol,boot_hash(self.disc))
        self.assertEqual(self.convert(),2)
        frames=self.observer.frames()
        self.assertEqual(len(frames),2)
        self.assertEqual(frames[0]['memory']['min_native_free'],820000)
        self.assertEqual(frames[0]['memory']['minimum_us'],600)
        self.assertEqual(frames[1]['rgb_sha256'],hashlib.sha256(self.pixels[1]).hexdigest())
        self.assertEqual(frames[1]['events'],[{'kind':'game_start','clock_us':60000}])
        row=dict(id=1,name='title',recording_start={'presentations':0},recording_end={'presentations':2})
        self.observer.publish(row,lambda:None)
        data=(self.root/row['observation']['file']).read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(),row['observation']['sha256'])
        self.assertEqual(json.loads(data)['frames'],frames)

    def test_stale_dol(self):
        original=bytearray(self.disc.read_bytes())
        original[0x10100] ^= 1
        self.disc.write_bytes(original)
        self.assertNotEqual(boot_hash(self.disc),self.dol)
        self.records[0]['dol_sha256']=boot_hash(self.disc)
        with self.assertRaises(EvidenceError):self.convert()

    def test_missing_allocator_event(self):
        del self.records[1]
        with self.assertRaises(EvidenceError):self.convert()

    def test_wrong_dolphin_process(self):
        self.records[-1]['pid']=113
        with self.assertRaises(EvidenceError):self.convert()

    def test_unmatched_video(self):
        self.pixels.pop()
        with self.assertRaises(EvidenceError):self.convert()

    def test_partial_last_record_cannot_finish_a_window(self):
        self.observer.path.write_bytes(b'{"present')
        row={'recording_start':{'presentations':0},'recording_end':{'presentations':2}}
        with self.assertRaises(EvidenceError):self.observer.publish(row,lambda:None,timeout=0)

    def test_no_in_game_recorder_dependency(self):
        tools=ROOT/'tools'
        for name in ('profile_wire.py','read-frame-profile.py','read-profile-dump.py'):
            self.assertFalse((tools/name).exists())
        for name in ('resource-target-smoke.py','resource_provenance.py','resource_video.py','guest_cases.py'):
            self.assertNotIn('from profile_wire', (tools/name).read_text())


if __name__=='__main__':unittest.main()
