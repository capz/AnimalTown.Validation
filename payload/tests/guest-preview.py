"""Original-byte preview components never establish console qualification."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import resource_release as R
import guest_cases as G

spec=importlib.util.spec_from_file_location('guest_preview_fixture',ROOT/'tests/guest-cases.py')
FIX=importlib.util.module_from_spec(spec);spec.loader.exec_module(FIX)


class PreviewChecks(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.root=Path(self.temporary.name).resolve()
        self.fixture=FIX.GuestEvidenceFixture(self.root);self.fixture.add_preview_records()
        self.destination=self.root/'preview/scenarios/online'

    def tearDown(self):self.temporary.cleanup()

    def guest(self):
        value=G.prepare_guest_summary(self.fixture.catalog,self.root,self.fixture.expected)
        return dict(spec=self.fixture.catalog,inputs=value['inputs']),value

    def test_exact_fifty_previews_copy_original_bytes_and_keep_unrelated_files(self):
        guest,prepared=self.guest();plan=R.guest_preview_plan(guest)
        self.assertEqual(len(plan),50)
        self.assertEqual(sum(name.endswith('.png') for name in plan),32)
        self.assertIn('guest-rooms-b-house-inside-owner-only.png',plan)
        self.assertIn('guest-rooms-b-shop-inside-other-guest-only.png',plan)
        self.destination.mkdir(parents=True);unrelated=self.destination/'owner-report.json';unrelated.write_bytes(b'owner unchanged')
        R.public_preview_preflight(plan,self.destination,set(prepared['inputs'].snapshots))
        R.write_public_previews(plan,self.destination)
        for name,(original,ref) in plan.items():
            self.assertEqual((self.destination/name).read_bytes(),original.read_bytes())
            self.assertEqual(hashlib.sha256((self.destination/name).read_bytes()).hexdigest(),ref['sha256'])
        before={path:path.stat().st_mtime_ns for path in self.destination.iterdir()}
        R.public_preview_preflight(plan,self.destination,set(prepared['inputs'].snapshots))
        R.write_public_previews(plan,self.destination)
        self.assertEqual(before,{path:path.stat().st_mtime_ns for path in self.destination.iterdir()})
        self.assertEqual(unrelated.read_bytes(),b'owner unchanged')
        self.assertEqual(prepared['summary']['qualification_decision'],'not-evaluated')
        self.assertFalse(G.verify_guest_cases(self.fixture.catalog,self.root,self.fixture.expected)['qualification_provenance_verified'])

    def test_missing_stale_duplicate_cross_case_or_nonpublic_originals_reject_before_copy(self):
        key='guest-rooms-a';saved=copy.deepcopy(self.fixture.runs[key])
        for mutate in ('missing','stale','duplicate-name','duplicate-image','cross-report','cross-card','cross-status','boolean-profile','private','not-png'):
            run=copy.deepcopy(saved);self.fixture.runs[key]=run
            observation=run['captures'][1]['observations'][1]
            if mutate=='missing':observation['screenshot']=dict(observation['screenshot'],file='absent.png')
            elif mutate=='stale':observation['screenshot']=dict(observation['screenshot'],sha256='f'*64)
            elif mutate=='duplicate-name':run['captures'][1]['observations'][3]['name']=observation['name']
            elif mutate=='duplicate-image':run['captures'][1]['observations'][3]['screenshot']=observation['screenshot']
            elif mutate=='cross-report':
                value=json.loads((self.root/key/run['report']['file']).read_bytes());value['fixture_run_id']='f'*32
                run['report']=self.fixture.put(key,'changed-report.json',value)
            elif mutate=='cross-card':
                value=json.loads((self.root/key/run['card_receipt']['file']).read_bytes());value['selected_card_slot']='B'
                run['card_receipt']=self.fixture.put(key,'changed-card-verification.json',value)
            elif mutate=='cross-status':
                value=json.loads((self.root/key/observation['status']['file']).read_bytes());value['run_id']='f'*32
                observation['status']=self.fixture.put(key,'changed-status.json',value)
            elif mutate=='boolean-profile':
                value=json.loads((self.root/key/run['report']['file']).read_bytes());value['selected_profile']=True
                run['report']=self.fixture.put(key,'boolean-report.json',value)
            elif mutate=='private':observation['screenshot']=self.fixture.put(key,'private-inputs/frame.png',b'not public')
            else:observation['screenshot']=self.fixture.put(key,'not-png.png',b'not a PNG')
            self.fixture.save_case(key)
            with self.subTest(mutate=mutate),self.assertRaises((ValueError,KeyError)):
                guest,_=self.guest();R.guest_preview_plan(guest)
            self.assertFalse(self.destination.exists())

    def test_conflicting_output_and_input_alias_refuse_entire_plan_before_writing(self):
        guest,prepared=self.guest();plan=R.guest_preview_plan(guest)
        self.destination.mkdir(parents=True)
        last=list(plan)[-1];conflict=self.destination/last;conflict.write_bytes(b'unrelated existing bytes')
        with self.assertRaisesRegex(ValueError,'unrelated or changed'):
            R.public_preview_preflight(plan,self.destination,set(prepared['inputs'].snapshots))
        self.assertEqual([path.name for path in self.destination.iterdir()],[last])
        conflict.unlink()
        first=list(plan)[0];protected={self.destination/first}
        with self.assertRaisesRegex(ValueError,'replace original inputs'):R.public_preview_preflight(plan,self.destination,protected)
        self.assertEqual(list(self.destination.iterdir()),[])
        alias=self.destination/first.upper();alias.write_bytes(plan[first][0].read_bytes())
        with self.assertRaisesRegex(ValueError,'unrelated or changed'):R.public_preview_preflight(plan,self.destination,set())
        self.assertEqual([path.name for path in self.destination.iterdir()],[first.upper()])

    def test_equal_png_bytes_in_distinct_owning_original_refs_are_allowed(self):
        guest,_=self.guest();plan=R.guest_preview_plan(guest)
        key='guest-return-b';run=self.fixture.runs[key]
        original=next(value for name,value in plan.items() if name=='guest-return-a-outdoor-both-visible.png')
        run['captures'][0]['observations'][1]['screenshot']=self.fixture.put(key,'copied-other-case.png',original[0].read_bytes())
        self.fixture.save_case(key)
        guest,prepared=self.guest();plan=R.guest_preview_plan(guest)
        left=plan['guest-return-a-outdoor-both-visible.png'];right=plan['guest-return-b-outdoor-both-visible.png']
        self.assertNotEqual(left[0],right[0]);self.assertEqual(left[1]['sha256'],right[1]['sha256'])
        R.public_preview_preflight(plan,self.destination,set(prepared['inputs'].snapshots))
        R.write_public_previews(plan,self.destination)
        self.assertEqual((self.destination/'guest-return-a-outdoor-both-visible.png').read_bytes(),
                         (self.destination/'guest-return-b-outdoor-both-visible.png').read_bytes())

    def test_cross_case_parent_reference_cannot_be_relabelled(self):
        key='guest-return-b';run=self.fixture.runs[key]
        other=self.fixture.runs['guest-return-a']['captures'][0]['observations'][1]['screenshot']
        run['captures'][0]['observations'][1]['screenshot']=dict(other,file='../guest-return-a/'+other['file'])
        self.fixture.save_case(key)
        with self.assertRaisesRegex(ValueError,'Nonportable'):guest,_=self.guest();R.guest_preview_plan(guest)
        self.assertFalse(self.destination.exists())


if __name__=='__main__':unittest.main(verbosity=2)
