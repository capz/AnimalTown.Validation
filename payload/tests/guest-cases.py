"""Guest component checks are nonqualifying; complete synthetic graphs reject.

No successful whole-verifier result or original-video decoder is substituted.
"""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import uuid
import zipfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import guest_cases as G
from resource_video import VideoIndex


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); return module


ARTIFACT = load('guest_build_component_fixture', ROOT / 'tests/resource-provenance.py')


class GuestEvidenceFixture:
    """Importable NONQUALIFYING preparation graph; its AVI is deliberately invalid.

    A caller may supply an existing synthetic artifact fixture with a manifest
    containing the current guest module. This never replaces a real decoder or
    provides a successful whole-verifier test.
    """
    def __init__(self, root, *, artifact=None, manifest=None):
        self.root = Path(root)
        self.manifest = manifest or {'schema': 1, 'sourceRepository': 'capz/AnimalTown', 'files': [
            {'path': G.MODULE, 'sha256': hashlib.sha256(Path(G.__file__).read_bytes()).hexdigest()}]}
        self.artifact = artifact or ARTIFACT.EvidenceFixture(self.root, manifest=self.manifest)
        if artifact is not None:
            self.manifest = artifact.read_json('payload.json')
        self.expected = dict(self.artifact.expected, camera_fov_degrees=53.54)
        self.catalog = {'schema': 1, 'kind': 'animaltown-console-guests', 'build': self.artifact.inputs['build'], 'cases': []}
        self.runs = {}
        self.catalog_path = self.root/'guests.json'
        for mode, slot in G.CASES:
            case = {'mode': mode, 'slot': slot, 'run_id': uuid.uuid4().hex}
            case_id = mode+'-'+slot.lower(); self.catalog['cases'].append(case)
            put = lambda name, value: self.put(case_id, name, value)
            identity = dict(schema=1, kind='console-guest', run_id=case['run_id'], selected_card_slot=slot,
                            selected_profile=1, expected_local_slot=2, physical_hardware=False,
                            target_qualified=False, distinct_destination=True)
            route = [dict(name=room+'-visible-'+role, room=1 if room=='house' else 24,
                          building=0 if room=='house' else 7, x=x, z=1.35)
                     for room in ('house', 'shop') for role,x in (('owner',.75),('console',2.),('guest',3.25))]
            fixture = dict(identity, picker_initial_profile=1, friend_choice_index=0, route=route)
            console = dict(slot=2, selected_profile=1, epoch=1, acknowledged_input=4, room=0, x=2., z=1.35,
                           connection_sha256='a'*64, visit_sha256='b'*64, reservation_sha256='c'*64,
                           replay_cursor=None, observed_pose=dict(acknowledged_input=4, room=0, x=2., z=1.35))
            companions = [dict(slot=i, connected=True, epoch=1, room=0, x=x, z=1.35) for i,x in ((0,.75),(1,3.25))]
            status = dict(identity, console=console, companions=companions, joined=True, seen_console_active=True,
                          actors=3, returned=True, active_revision=1, revision=2, fingerprint='d'*64)
            status_ref=put('status.json',status)
            receipt = dict(schema=1, commit=self.expected['source'], mainCommit=self.expected['main'],
                           harnessCommit=self.expected['harness'], harnessManifestSha256=self.expected['harness_manifest_sha256'],
                           version=self.artifact.version['version'], tag=self.artifact.version['tag'],
                           isoName=Path(self.artifact.inputs['build']['iso']).name,
                           isoSha256=hashlib.sha256((self.root/self.artifact.inputs['build']['iso']).read_bytes()).hexdigest(),
                           onlineMode=mode, selectedCardSlot=slot, fixtureRunId=case['run_id'])
            package_id='e'*40
            package=dict(schema=1, headlessVersion='synthetic', headlessSha256='d'*64, upstreamCommit='f'*40,
                         sourceArchiveSha256='a'*64, headlessBuildId=package_id,
                         matchingSymbols='/usr/lib/debug/.build-id/ee/'+package_id[2:]+'.debug',
                         packages={name:dict(version='synthetic',sourceVersion='synthetic') for name in ('dolphin-emu','dolphin-emu-dbgsym')})
            data,derivation=G.native_marker_export('ANIMALTOWN ONLINE WSS READY\n',self.manifest)
            shutdown=dict(clean_exit=True,forced_kill=False,returncode=0)
            before=dict(file='synthetic.avi',vi=0);after=dict(file='synthetic.avi',vi=1)
            movement=dict(before_status=status_ref,after_status=status_ref,recording_before=before,recording_after=after,action_indices=[0])
            request=dict(schema=1,id=1,run_id=case['run_id'],op='stop')
            ack=dict(schema=1,kind='console-guest-control-ack',id=1,run_id=case['run_id'],op='stop',accepted=True,companions=companions)
            controls=dict(schema=1,run_id=case['run_id'],receipts=[dict(request=request,ack=ack,
                          request_file=put('control-request.json',request),ack_file=put('control-ack.json',ack),
                          recording_before=before,recording_after=after)])
            run=dict(schema=1,kind='animaltown-console-guest-run',run_id=case['run_id'],mode=mode,slot=slot,selected_profile=1,local_slot=2,
                     build_receipt=put('build.json',receipt),dolphin_package=put('package.json',package),
                     fixture_public=put('fixture.json',fixture),protocol_status=status_ref,
                     report=put('report.json',dict(passed=True,physical_hardware=False,shutdown=shutdown)),
                     card_receipt=put('card-verification.json',dict(passed=True,synthetic_nonqualifying=True)),
                     card_verifier_exit_code=0,shutdown=shutdown,configurations={},native_markers=put('markers.txt',data),
                     marker_derivation=derivation,recordings=[put('synthetic.avi',b'RIFF INVALID SYNTHETIC AVI '+case_id.encode())],
                     controller_journal=put('controller.json',dict(schema=1,kind='console-guest-controller',run_id=case['run_id'],actions=[])),
                     control_journal=put('controls.json',controls),movement=movement,
                     captures=[],reconnect=None)
            run['return']=dict(status=status_ref,recording_before=before,recording_after=after,marker_start=0,marker_end=len(data),
                home=dict(name='returned-private-home',id=4,recording_start=before,recording_end=after,
                          observation=put('home-debugger.json',dict(synthetic_nonqualifying=True))))
            for name in G.CONFIG_NAMES:
                body=(self.root/'online'/name).read_bytes()
                if name=='AnimalTown-Video':
                    body=bytearray(b'ATO\x03\x00\x00\x01\x01'+b'\x00'*8);checksum=2166136261
                    for octet in body[:12]:checksum=((checksum^octet)*16777619)&0xffffffff
                    body[12:]=checksum.to_bytes(4,'little');body=bytes(body)
                run['configurations'][name]=put(name,body)
            for label in G.capture_labels(mode):
                screenshot=put(label+'-synthetic.png',b'SYNTHETIC NOT ORIGINAL PNG '+label.encode())
                names=G.ROOM_STATES if label in ('house','shop') else ('both-visible',)
                observations=[]
                for state in names:
                    for phase in ('entry','settled'):
                        observations.append(dict(name=state+'-'+phase,world={},camera={},recording_before=before,
                            recording_after=after,screenshot=screenshot,status=status_ref,control_ids=[1]))
                run['captures'].append(dict(label=label,id=len(run['captures'])+1,
                    observation=put(label+'-debugger.json',dict(synthetic_nonqualifying=True)),
                    recording_start=before,recording_end=after,observations=observations,
                    settles=[dict(entry=name+'-entry',exit=name+'-settled',min_scene_delta=100) for name in names]))
            if mode=='guest-reconnect':
                run['reconnect']=dict(before_status=status_ref,after_status=status_ref,recording_before=before,recording_after=after,
                    fence_control_id=1,world_sync_ready={},marker_start=0,marker_end=len(data),movement=movement)
            self.runs[case_id]=run;self.save_case(case_id)
        self.save_catalog()

    def put(self,case_id,name,value):
        path=self.root/case_id/name;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(value if isinstance(value,bytes) else G.encoded(value))
        return dict(file=name,bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest())

    def save_case(self,case_id):
        row=next(row for row in self.catalog['cases'] if row['mode']+'-'+row['slot'].lower()==case_id)
        ref=self.put(case_id,'run.json',self.runs[case_id]);row['run']=dict(ref,file=case_id+'/run.json')

    def save_catalog(self):
        self.catalog_path.write_bytes(G.encoded(self.catalog))

    def add_preview_records(self):
        """Public attachment fixtures only; AVI still cannot qualify a target."""
        import struct
        import zlib
        for case_id,run in self.runs.items():
            run['report']=self.put(case_id,'report.json',dict(scenario='online-play',online_mode=run['mode'],
                fixture_run_id=run['run_id'],selected_card_slot=run['slot'],console_role='guest',selected_profile=1,
                local_slot=2,physical_hardware=False,passed=False,scope='synthetic nonqualifying attachment fixture'))
            run['card_receipt']=self.put(case_id,'card-verification.json',dict(schema=1,kind='console-guest',role='guest',
                run_id=run['run_id'],selected_card_slot=run['slot'],selected_profile=1,local_slot=2,physical_hardware=False,
                target_qualified=False,untouched_other_card_scope='logical-records',checkpoint_sha256='d'*64,
                passed=False,scope='synthetic nonqualifying attachment fixture'))
            for capture in run['captures']:
                for observation in capture['observations']:
                    # A valid tiny synthetic PNG, not a rendered game frame.
                    label=case_id+'-'+capture['label']+'-'+observation['name']
                    def chunk(kind,data):
                        return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data))
                    png=(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>2I5B',1,1,8,2,0,0,0))+
                         chunk(b'tEXt',b'Scope\0SYNTHETIC NONQUALIFYING '+label.encode())+
                         chunk(b'IDAT',zlib.compress(b'\x00\x00\x00\x00'))+chunk(b'IEND',b''))
                    observation['screenshot']=self.put(case_id,label+'.png',png)
            self.save_case(case_id)
        self.save_catalog()


class GuestChecks(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.manifest = {'schema': 1, 'sourceRepository': 'capz/AnimalTown', 'files': [
            {'path': G.MODULE, 'sha256': hashlib.sha256(Path(G.__file__).read_bytes()).hexdigest()}]}

    def tearDown(self):
        self.temporary.cleanup()

    def write(self, name, data):
        path = self.root / name; path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
        return {'file': name, 'bytes': path.stat().st_size, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}

    def catalog(self, build=None):
        return {'schema': 1, 'kind': 'animaltown-console-guests',
                'build': build or {key: key+'.bin' for key in G.BUILD_KEYS},
                'cases': [dict(mode=mode, slot=slot, run_id=uuid.uuid4().hex,
                               run={'file': mode+'-'+slot+'/run.json', 'bytes': 1, 'sha256': 'a'*64})
                          for mode, slot in G.CASES]}

    def video(self, count=108):
        video = dict(locations=[], presentation_vis=[], total_vi=count*2+1, rgb_sha256=['d'*64]*count)
        frames = []
        for sequence in range(1, count+1):
            location = dict(file='synthetic.avi', file_presentation=sequence, file_vi=sequence*2,
                            chunk_offset=100+sequence*32, payload_offset=108+sequence*32, payload_bytes=16)
            video['locations'].append(location); video['presentation_vis'].append(sequence*2)
            world = dict(online=True, session=1, sequence=sequence, room=0, scene_kind=0,
                         local_slot=2, roster_mask=7, remote_draw_mask=3, player_x=2., player_z=1.35,
                         roster_fresh=True, connection_generation=1, epoch=1,
                         protocol=dict(validated_upgrade=True,wire_version=1,pong_header_words=[0x501,1,2]))
            frames.append(dict(world=world, camera=dict(eye=[0.,0.,1.],target=[0.,0.,0.],width=640,height=480),
                          presentation=sequence, clock_us=sequence*16666, vi=sequence*2, rgb_sha256='d'*64,
                          pid=120, complete=True, events=[], dol_sha256='b'*64))
        return video, frames

    @staticmethod
    def cursor(video, ordinal):
        return dict(vi_frames=ordinal*2,presentations=ordinal,
                    last_presentation=video['locations'][ordinal-1] if ordinal else None)

    def active_status(self,identifier,*,connection='a'*64,ack=4,x=2.):
        return dict(schema=1,kind='console-guest',run_id=identifier,selected_card_slot='A',selected_profile=1,
                    expected_local_slot=2,physical_hardware=False,target_qualified=False,distinct_destination=True,
                    joined=True,seen_console_active=True,actors=3,
                    console=dict(slot=2,selected_profile=1,epoch=1,acknowledged_input=ack,room=0,x=x,z=1.35,
                                 connection_sha256=connection,visit_sha256='b'*64,reservation_sha256='c'*64,replay_cursor=None,
                                 observed_pose=dict(acknowledged_input=ack,room=0,x=x,z=1.35)),
                    companions=[dict(slot=slot,connected=True,epoch=1,room=0,x=px,z=1.35) for slot,px in ((0,.75),(1,3.25))])

    def test_exact_six_case_component_has_no_qualification_authority(self):
        value = self.catalog()
        self.assertEqual(len(G.catalog_cases(value)), 6)
        self.assertNotIn('passed', value)
        self.assertNotIn('qualification_provenance_verified', value)
        mutations = []
        for field in ('schema', 'kind', 'build', 'cases'):
            wrong = copy.deepcopy(value); wrong.pop(field); mutations.append(wrong)
        wrong = copy.deepcopy(value); wrong['cases'].pop(); mutations.append(wrong)
        wrong = copy.deepcopy(value); wrong['cases'][1] = wrong['cases'][0]; mutations.append(wrong)
        wrong = copy.deepcopy(value); wrong['cases'][1]['run_id'] = wrong['cases'][0]['run_id']; mutations.append(wrong)
        wrong = copy.deepcopy(value); wrong['cases'][0]['slot'] = 'a'; mutations.append(wrong)
        wrong = copy.deepcopy(value); wrong['cases'][0]['run_id'] = str(uuid.uuid4()); mutations.append(wrong)
        wrong = copy.deepcopy(value); wrong['cases'][0]['passed'] = True; mutations.append(wrong)
        wrong = copy.deepcopy(value); wrong['build']['depot'] = '../other.zip'; mutations.append(wrong)
        for wrong in mutations:
            with self.subTest(wrong=wrong), self.assertRaises((G.EvidenceError, TypeError, KeyError)):
                G.catalog_cases(wrong)

    def test_original_references_are_closed_relative_hashed_and_public(self):
        reference = self.write('case/source.txt', b'public original')
        inputs = G.GuestInputs(self.root); self.assertEqual(G.reference(inputs, reference).read_bytes(), b'public original')
        for name in ('../escape', '/absolute', 'case\\escape', 'case/private-records/AT-Commit0',
                     'case/MemoryCardA.USA.raw', 'case/AnimalTown-Link0', 'case/.git/config'):
            with self.subTest(name=name), self.assertRaises(G.EvidenceError):
                G.reference(inputs, dict(reference, file=name))
        for change in ({'bytes': True}, {'bytes': 1}, {'sha256': 'b'*64}, {'unknown': 1}):
            with self.subTest(change=change), self.assertRaises(G.EvidenceError):
                G.reference(inputs, dict(reference, **change))
        self.write('other/source.txt', b'other public original'); inputs.hash('other/source.txt')
        self.assertEqual({value['file'] for value in inputs.receipts()}, {'case/source.txt', 'other/source.txt'})
        (self.root/'case/source.txt').write_bytes(b'changed original')
        with self.assertRaises(G.EvidenceError): inputs.unchanged()

    def test_existing_private_card_and_credential_files_are_refused(self):
        # All files exist with correct lengths/hashes: missing-file refusal
        # cannot accidentally make this privacy boundary test green.
        for name in ('case/card/record.bin','case/cards/save.bin','case/records/save.bin',
                     'case/export.raw','case/export.GCI','case/credentials/data.json',
                     'case/oracle/home.json','case/AT-Player0','case/AT-Residents1',
                     'case/AnimalTown-Online0','case/AnimalTown-Link1','case/AnimalTown-Service',
                     'case/session.key','case/certificate.pfx','case/PRIVATE-inputs/data.json'):
            ref=self.write(name,b'private fixture bytes never consumed')
            with self.subTest(name=name),self.assertRaisesRegex(G.EvidenceError,'Private data'):
                G.reference(G.GuestInputs(self.root),ref)

    def test_preparation_is_original_only_nonqualifying_and_depot_cycle_free(self):
        fixture=GuestEvidenceFixture(self.root,manifest=self.manifest)
        depot=(self.root/fixture.catalog['build']['depot']).resolve()
        depot_key=str(depot)
        first=G.prepare_guest_summary(fixture.catalog,self.root,fixture.expected)
        summary,inventory=first['summary'],first['inventory']
        self.assertEqual(summary['qualification_decision'],'not-evaluated')
        self.assertNotIn('passed',summary);self.assertNotIn('qualification_provenance_verified',summary)
        self.assertEqual(summary['capture_digest'],hashlib.sha256(G.encoded(inventory)).hexdigest())
        selected={row['file'] for row in inventory['files']}
        self.assertFalse(selected & set(fixture.catalog['build'].values()))
        self.assertNotIn('guests.json',selected)
        self.assertIn(depot_key,first['inputs'].files)
        self.assertEqual(len(inventory['cases']),6)
        self.assertTrue(all(row['original_files']>0 for row in inventory['cases']))
        # A final legitimate Depot attachment changes its complete ZIP hash,
        # while original case bytes and immutable ISO identities stay frozen.
        with zipfile.ZipFile(depot,'a') as archive:
            archive.writestr('release/scenarios/online/guest-return-a-report.json',b'{"qualification_decision":"not-evaluated"}')
        second=G.prepare_guest_summary(fixture.catalog,self.root,fixture.expected)
        self.assertEqual(second['summary']['capture_digest'],summary['capture_digest'])
        self.assertNotEqual(second['inputs'].files[depot_key]['sha256'],
                            first['inputs'].files[depot_key]['sha256'])
        with self.assertRaises(G.EvidenceError):first['inputs'].unchanged()
        self.assertFalse(G.verify_guest_cases(fixture.catalog,self.root,fixture.expected)['qualification_provenance_verified'])

    def test_preparation_changes_with_originals_and_rejects_missing_or_private_inputs(self):
        fixture=GuestEvidenceFixture(self.root,manifest=self.manifest)
        original=G.prepare_guest_summary(fixture.catalog,self.root,fixture.expected)['summary']['capture_digest']
        key='guest-return-a';run=fixture.runs[key]
        run['report']=fixture.put(key,'report.json',dict(passed=True,physical_hardware=False,changed_original=True))
        fixture.save_case(key)
        changed=G.prepare_guest_summary(fixture.catalog,self.root,fixture.expected)['summary']['capture_digest']
        self.assertNotEqual(original,changed)
        saved=copy.deepcopy(run)
        for mutate in ('missing','private','omitted-mode','unknown-key'):
            fixture.runs[key]=copy.deepcopy(saved);run=fixture.runs[key]
            if mutate=='missing':run['report']=dict(run['report'],file='absent.json')
            elif mutate=='private':run['report']=fixture.put(key,'card/export.raw',b'not public')
            elif mutate=='omitted-mode':run['captures']=[]
            else:run['producer_zip_sha256']='a'*64
            fixture.save_case(key)
            with self.subTest(mutate=mutate),self.assertRaises((G.EvidenceError,KeyError)):
                G.prepare_guest_summary(fixture.catalog,self.root,fixture.expected)

    def test_real_preparation_cli_outputs_nonqualifying_summary_and_strict_still_refuses(self):
        fixture=GuestEvidenceFixture(self.root,manifest=self.manifest)
        arguments=[sys.executable,'-B',str(ROOT/'tools/verify-online-guests.py'),str(fixture.catalog_path),
                   '--expected-source',fixture.expected['source'],'--expected-main',fixture.expected['main'],
                   '--expected-harness',fixture.expected['harness'],'--expected-harness-manifest-sha256',fixture.expected['harness_manifest_sha256'],
                   '--expected-camera-fov','53.54']
        summary=self.root/'summary.json';inventory=self.root/'inventory.json'
        result=subprocess.run(arguments+['--prepare-summary',str(summary),'--inventory-output',str(inventory)],capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr.decode()+result.stdout.decode())
        value=json.loads(summary.read_bytes());self.assertEqual(value['qualification_decision'],'not-evaluated')
        self.assertEqual(value['capture_digest'],hashlib.sha256(inventory.read_bytes()).hexdigest())
        result=subprocess.run(arguments,capture_output=True)
        self.assertEqual(result.returncode,2,result.stderr.decode())
        self.assertFalse(json.loads(result.stdout)['qualification_provenance_verified'])
        original=fixture.catalog_path.read_bytes()
        result=subprocess.run(arguments+['--prepare-summary',str(fixture.catalog_path),'--inventory-output',str(inventory)],capture_output=True)
        self.assertEqual(result.returncode,2);self.assertEqual(fixture.catalog_path.read_bytes(),original)

    def test_marker_component_drops_secrets_and_keeps_failure_presence(self):
        text = ('password=DO-NOT-EXPORT\nrequest https://secret.invalid/token\n'
                '[clock] ANIMALTOWN ONLINE CONNECT BEGIN\n'
                'ANIMALTOWN ONLINE JOURNAL phase 3 revision 4\n'
                'ANIMALTOWN ONLINE RETURN FAILED private-message=DO-NOT-EXPORT\n'
                'ANIMALTOWN ONLINE WSS READY\nANIMALTOWN READY private-home-name\n')
        data, derivation = G.native_marker_export(text, self.manifest)
        self.assertNotIn(b'DO-NOT-EXPORT', data); self.assertNotIn(b'private-home-name', data)
        self.assertIn(b'ANIMALTOWN ONLINE RETURN FAILED\n', data)
        self.assertEqual(derivation['scope'], 'derived-allowlisted-markers')
        self.assertEqual(G.native_marker_export(data.decode(), self.manifest), (data, derivation))
        ref = self.write('public/native.txt', data)
        with self.assertRaisesRegex(G.EvidenceError, 'required native online operation failed'):
            G.checked_native(G.GuestInputs(self.root), dict(native_markers=ref, marker_derivation=derivation), self.manifest)
        with self.assertRaises(G.EvidenceError):
            G.native_marker_export(text, dict(files=[dict(path=G.MODULE, sha256='f'*64)]))
        with self.assertRaises(G.EvidenceError):
            G.native_marker_export('ANIMALTOWN QUALIFICATION PACKET malformed', self.manifest)

    def test_unknown_derived_bytes_and_edited_module_binding_reject(self):
        data, derivation = G.native_marker_export('ANIMALTOWN ONLINE WSS READY\n', self.manifest)
        for body, meta in ((data+b'raw private extra\n', derivation),
                           (data, dict(derivation, producer_sha256='f'*64))):
            ref = self.write('native.txt', body)
            with self.assertRaises(G.EvidenceError):
                G.checked_native(G.GuestInputs(self.root), dict(native_markers=ref, marker_derivation=meta), self.manifest)

    def test_owning_camera_comes_from_actual_git_not_a_report(self):
        repository = self.root/'source'; repository.mkdir()
        def git(*args): return subprocess.check_output(['git', '-C', str(repository), *args], stderr=subprocess.DEVNULL).decode().strip()
        git('init', '-q'); git('config', 'user.name', 'Guest camera component'); git('config', 'user.email', 'guest@example.invalid'); git('config', 'core.autocrlf', 'false')
        path = repository/'shared/AnimalTown.Domain/CylinderWorld.cs'; path.parent.mkdir(parents=True)
        path.write_text('public const float CameraFieldOfView=53.54f;\n')
        git('add', '.'); git('-c', 'commit.gpgsign=false', 'commit', '-qm', 'Camera component')
        head = git('rev-parse', 'HEAD')
        self.assertEqual(G.owning_camera_fov(repository, head), 53.54)
        with self.assertRaises(G.EvidenceError): G.owning_camera_fov(repository, 'f'*40)

    def test_common_points_are_in_both_real_projection_views_nonqualifying(self):
        points = ((.75, .9, 1.35), (2., .9, 1.35), (3.25, .9, 1.35))
        for eye, target in (((2., 5.6, 6.8), (2., .7, 2.)), ((4., 8.4, 12.4), (4., .7, 4.))):
            projected = [G.projection(eye, target, point, 53.54, 4/3) for point in points]
            self.assertEqual(len({value[0] for value in projected}), 3)
            with self.assertRaises(G.EvidenceError): G.projection(eye, target, (100., .9, 1.35), 53.54, 4/3)
            with self.assertRaises(G.EvidenceError): G.projection(eye, target, eye, 53.54, 4/3)
        for fov in (True, float('nan'), 0, 180):
            with self.subTest(fov=fov), self.assertRaises(G.EvidenceError):
                G.projection((2., 5.6, 6.8), (2., .7, 2.), points[0], fov, 4/3)

    def test_visibility_pairs_require_same_xy_distinct_offsets_and_both_rooms(self):
        route = [dict(name=room+'-visible-'+role, room=1 if room=='house' else 24, building=0 if room=='house' else 7, x=x, z=1.35)
                 for room in ('house', 'shop') for role, x in (('owner', .75), ('console', 2.), ('guest', 3.25))]
        self.assertEqual(len(G.fixture_points(dict(route=route))[1]), 3)
        for mutate in ('distant', 'same', 'missing', 'wrong-room'):
            wrong = copy.deepcopy(route)
            if mutate == 'distant': wrong[-1]['x'] = 7
            elif mutate == 'same': wrong[2]['x'] = wrong[5]['x'] = .75
            elif mutate == 'missing': wrong.pop()
            else: wrong[-1]['room'] = 0
            with self.subTest(mutate=mutate), self.assertRaises(G.EvidenceError): G.fixture_points(dict(route=wrong))
        self.assertEqual(G.MASKS['inside-owner-only'], 1)
        self.assertEqual(G.MASKS['inside-other-guest-only'], 2)

    def test_original_scene_component_checks_every_sequence_and_guest_seat(self):
        video, frames = self.video()
        self.assertEqual(len(G.guest_scenes(frames, 1, 'outdoor')), 108)
        for mutate in ('gap','owner','roster','stale','camera','generation','epoch','protocol','sequence'):
            bad = copy.deepcopy(frames)
            world = bad[34]['world']
            if mutate == 'gap': bad.pop(34)
            elif mutate == 'owner': world['local_slot'] = 0
            elif mutate == 'roster': world['roster_mask'] = 3
            elif mutate == 'stale': world['roster_fresh'] = False
            elif mutate == 'camera': bad[34]['camera']['width'] = 854
            elif mutate == 'generation': world['connection_generation'] = 2
            elif mutate == 'epoch': world['epoch'] = 2
            elif mutate == 'protocol': world['protocol']['pong_header_words'][2] = 0
            else: world['sequence'] += 1
            with self.subTest(mutate=mutate), self.assertRaises(G.EvidenceError):
                G.guest_scenes(bad, 1, 'outdoor')

    def test_guest_observation_requires_unbroken_matching_dol_and_original_frame_hashes(self):
        video, frames = self.video(4)
        index = VideoIndex(video)
        data = dict(schema=1,id=1,name='outdoor',dol_sha256='b'*64,frames=frames)
        def verify(value, dol='b'*64):
            row=dict(id=1,name='outdoor',observation=self.write('original.json',value),
                     recording_start=self.cursor(video,0),recording_end=self.cursor(video,4))
            return G.verify_window(G.GuestInputs(self.root),index,row,dol)
        self.assertEqual(verify(data),frames)
        with self.assertRaises(G.EvidenceError):verify(data,'a'*64)
        for mutate in ('empty','missing','other-dol','edited-rgb','other-process'):
            bad=copy.deepcopy(data)
            if mutate=='empty':bad['frames'].clear()
            elif mutate=='missing':bad['frames'].pop()
            elif mutate=='other-dol':bad['frames'][1]['dol_sha256']='a'*64
            elif mutate=='edited-rgb':bad['frames'][1]['rgb_sha256']='a'*64
            else:bad['frames'][1]['pid']=999
            with self.subTest(mutate=mutate),self.assertRaises(G.EvidenceError):verify(bad)

    def test_only_explicit_room_loading_can_omit_camera_between_settled_states(self):
        _, frames = self.video()
        frames[1]['world']['scene_kind']=4
        frames[1]['camera']=None
        G.guest_scenes(frames, 1, 'house')
        with self.assertRaises(G.EvidenceError):G.guest_scenes(frames, 1, 'outdoor')
        with self.assertRaises(G.EvidenceError):G.guest_world(frames[1]['world'])
        frames[1]['world']['scene_kind']=0
        with self.assertRaises(G.EvidenceError):G.guest_scenes(frames, 1, 'house')
        for frame in frames:frame['world']['scene_kind']=4
        with self.assertRaises(G.EvidenceError):G.guest_scenes(frames, 1, 'shop')

    def test_settling_checks_every_intermediate_world_pose_and_movement_window(self):
        _,frames=self.video();entries=G.guest_scenes(frames,1,'outdoor')
        first=dict(sequence=1,world=entries[1]);last=dict(sequence=105,world=entries[105])
        G.settled_worlds(entries,first,last,dict(x=2.,z=1.35))  # Nonqualifying component.
        entries[49]['player_x']=2.5
        with self.assertRaisesRegex(G.EvidenceError,'drifted'):G.settled_worlds(entries,first,last,dict(x=2.,z=1.35))
        G.movement_window((61,80),dict(video_bounds=(60,100)))
        for bounds in ((1,20),(59,80),(61,101),(70,70)):
            with self.subTest(bounds=bounds),self.assertRaises(G.EvidenceError):G.movement_window(bounds,dict(video_bounds=(60,100)))

    def test_original_controls_bind_run_ids_order_portals_and_accepted_pose(self):
        identifier=uuid.uuid4().hex;video,_=self.video();index=VideoIndex(video)
        points={'house-visible-owner':dict(room=1,x=.75,z=1.35)}
        rows=[];rooms={0:0,1:0}
        for number,(operation,fields) in enumerate((('stage',dict(companion=0)),('enter-room',dict(companion=0,building=0)),
                        ('walk',dict(companion=0,point='house-visible-owner')),('exit-room',dict(companion=0)),('stop',{})),1):
            if operation=='enter-room':rooms[0]=1
            if operation=='exit-room':rooms[0]=0
            request=dict(schema=1,id=number,run_id=identifier,op=operation,**fields)
            ack=dict(schema=1,kind='console-guest-control-ack',id=number,run_id=identifier,op=operation,accepted=True,
                     companions=[dict(slot=slot,connected=True,epoch=1,room=rooms[slot],x=x,z=1.35) for slot,x in ((0,.75),(1,3.25))])
            rows.append(dict(request=request,ack=ack,request_file=self.write(f'control-{number}-request.json',request),
                             ack_file=self.write(f'control-{number}-ack.json',ack),recording_before=self.cursor(video,number*2-1),
                             recording_after=self.cursor(video,number*2)))
        def verify(values):
            # Re-hash modified original files, so semantic checks (rather than
            # an accidentally stale file hash) must reject each mutation.
            for number,row in enumerate(values,1):
                row['request_file']=self.write(f'control-{number}-request.json',row['request'])
                row['ack_file']=self.write(f'control-{number}-ack.json',row['ack'])
            journal=self.write('controls.json',dict(schema=1,run_id=identifier,receipts=values))
            return G.checked_controls(G.GuestInputs(self.root),dict(run_id=identifier,control_journal=journal),index,points)
        self.assertEqual(len(verify(copy.deepcopy(rows))),5)
        for mutate in ('stale-id','stale-run','rejected','state-write','distant','wrong-room','reordered','missing-stop'):
            wrong=copy.deepcopy(rows)
            if mutate=='stale-id':wrong[2]['ack']['id']=2
            elif mutate=='stale-run':wrong[2]['ack']['run_id']=uuid.uuid4().hex
            elif mutate=='rejected':wrong[2]['ack']['accepted']=False
            elif mutate=='state-write':wrong[2]['request']['x']=.75
            elif mutate=='distant':wrong[2]['ack']['companions'][0]['x']=10
            elif mutate=='wrong-room':wrong[1]['ack']['companions'][0]['room']=24
            elif mutate=='reordered':wrong[2]['recording_before']=self.cursor(video,1)
            else:wrong.pop()
            with self.subTest(mutate=mutate),self.assertRaises((G.EvidenceError,G.WindowError)):verify(wrong)

    def test_return_component_requires_original_journal_revision_clean_exit_and_card_scope(self):
        identifier=uuid.uuid4().hex;video,_=self.video();index=VideoIndex(video)
        status=dict(self.active_status(identifier),returned=True,revision=2,active_revision=1,fingerprint='d'*64)
        proof=dict(schema=1,kind='console-guest',run_id=identifier,role='guest',local_slot=2,selected_profile=1,
                   selected_card_slot='A',physical_hardware=False,target_qualified=False,untouched_other_card_scope='logical-records',checkpoint_sha256='d'*64,
                   **{key:True for key in ('passed','home_identity','private_home_loaded','private_wallet','private_inventory',
                       'selected_card_origin','untouched_other_card','home_seed','resident_ids','ready_journal','acknowledged_fingerprint','distinct_destination')})
        shutdown=dict(clean_exit=True,forced_kill=False,returncode=0)
        report=dict(scenario='online-play',online_mode='guest-return',fixture_run_id=identifier,selected_card_slot='A',console_role='guest',
                    selected_profile=1,local_slot=2,physical_hardware=False,remote_slots_drawn=[0,1],shutdown=shutdown,
                    **{key:True for key in ('passed','gameplay_passed','shutdown_passed','card_exported','card_verification_passed','sdk_https',
                    'sdk_wss','three_humans','remote_actors_drawn','sdk_movement','published_and_acknowledged','distinct_destination',
                    'ordered_return_journal','ready_after_ack','returned_home_world','other_card_unchanged')})
        original=('ANIMALTOWN ONLINE JOURNAL phase 3 revision 2\nANIMALTOWN ONLINE JOURNAL phase 4 revision 2\n'
                  'ANIMALTOWN ONLINE JOURNAL phase 0 revision 2\nANIMALTOWN ONLINE MENU READY\n')
        def verify(s,p,r,text,offline=True):
            sr=self.write('return-status.json',s)
            run=dict(run_id=identifier,slot='A',mode='guest-return',protocol_status=sr,card_receipt=self.write('card-verification.json',p),
                     report=self.write('report.json',r),card_verifier_exit_code=0,shutdown=r['shutdown'])
            run['return']=dict(status=sr,recording_before=self.cursor(video,1),recording_after=self.cursor(video,10),marker_start=0,marker_end=len(text),home={})
            return G.checked_return(G.GuestInputs(self.root),run,index,text,
                                    [dict(presentation=9,world=dict(online=not offline,scene_kind=0),camera={})])
        self.assertEqual(verify(status,proof,report,original)[0]['checkpoint_sha256'],'d'*64)
        for mutate in ('revision','order','home-ready','scope','checkpoint','private-inventory','forced','raw-other-card'):
            s,p,r=copy.deepcopy((status,proof,report));text=original
            if mutate=='revision':text=text.replace('phase 4 revision 2','phase 4 revision 1')
            elif mutate=='order':text=text.replace('phase 3','phase 4',1)
            elif mutate=='home-ready':pass
            elif mutate=='scope':p['untouched_other_card_scope']='raw-image'
            elif mutate=='checkpoint':p['checkpoint_sha256']='e'*64
            elif mutate=='private-inventory':p['private_inventory']=False
            elif mutate=='forced':r['shutdown']['forced_kill']=True
            else:r['other_card_unchanged']=False
            with self.subTest(mutate=mutate),self.assertRaises(G.EvidenceError):verify(s,p,r,text,mutate!='home-ready')

    def test_reconnect_component_requires_fresh_connection_bound_fence_sync_and_new_movement(self):
        identifier=uuid.uuid4().hex;video,_=self.video();index=VideoIndex(video)
        before=self.active_status(identifier);after=self.active_status(identifier,connection='e'*64)
        moved=self.active_status(identifier,connection='e'*64,ack=5,x=2.5)
        _,frames=self.video()
        for value in frames[69:]:value['world']['player_x']=2.5
        entries=G.guest_scenes(frames,1,'outdoor')
        movement=dict(before_status=self.write('fresh.json',after),after_status=self.write('moved.json',moved),
                      recording_before=self.cursor(video,60),recording_after=self.cursor(video,80),action_indices=[0])
        action=dict(kind='move',axes=[1.,.5],before=self.cursor(video,61),after=self.cursor(video,79))
        text=''.join('ANIMALTOWN ONLINE '+word+'\n' for word in ('RECONNECT BEGIN','WSS BEGIN','WSS READY','WORLD SYNC READY'))
        row=dict(before_status=self.write('before.json',before),after_status=self.write('after.json',after),
                 recording_before=self.cursor(video,30),recording_after=self.cursor(video,50),fence_control_id=1,
                 world_sync_ready=dict(line='ANIMALTOWN ONLINE WORLD SYNC READY',marker_stream_byte_offset=text.index('ANIMALTOWN ONLINE WORLD SYNC READY')),
                 marker_start=0,marker_end=len(text),movement=movement)
        windows={key:dict(video_bounds=bounds,entries=entries,connection_generation=generation)
                 for key,bounds,generation in (('outdoor-before',(1,20),1),('outdoor-after',(60,100),2))}
        controls={1:dict(request=dict(op='fence'),bounds=(35,40))};run=dict(run_id=identifier,slot='A')
        G.checked_reconnect(G.GuestInputs(self.root),run,row,video,index,controls,[action],windows,text)
        for mutate in ('old-connection','reservation','missing-fence','stale-sync','no-generation','old-movement','no-movement','earlier-window'):
            a,r,w,c=copy.deepcopy((after,row,windows,controls))
            if mutate=='old-connection':a['console']['connection_sha256']=before['console']['connection_sha256']
            elif mutate=='reservation':a['console']['reservation_sha256']='f'*64
            elif mutate=='missing-fence':c[1]['request']['op']='stop'
            elif mutate=='stale-sync':r['world_sync_ready']['marker_stream_byte_offset']+=1
            elif mutate=='no-generation':w['outdoor-after']['connection_generation']=1
            elif mutate=='old-movement':a['console']['connection_sha256']='f'*64
            elif mutate=='earlier-window':w['outdoor-after']['video_bounds']=(81,108)
            else:r['movement']['action_indices']=[]
            r['after_status']=self.write('changed-after.json',a)
            with self.subTest(mutate=mutate),self.assertRaises(G.EvidenceError):
                G.checked_reconnect(G.GuestInputs(self.root),run,r,video,index,c,[action],w,text)

    def test_unknown_console_cursor_and_unobserved_ack_reject(self):
        value = dict(slot=2, selected_profile=1, epoch=1, room=1, acknowledged_input=4, x=2., z=1.35,
                     connection_sha256='a'*64, visit_sha256='b'*64, reservation_sha256='c'*64,
                     replay_cursor=None, observed_pose=dict(acknowledged_input=4, room=1, x=2., z=1.35))
        self.assertEqual(G.pose(dict(console=value)), value)
        for field, wrong in (('replay_cursor', 1), ('acknowledged_input', True), ('slot', 0), ('observed_pose', None)):
            with self.subTest(field=field), self.assertRaises(G.EvidenceError): G.pose(dict(console=dict(value, **{field: wrong})))

    def test_complete_summary_flags_cannot_qualify_synthetic_originals(self):
        artifact = ARTIFACT.EvidenceFixture(self.root, manifest=self.manifest)
        expected = dict(artifact.expected, camera_fov_degrees=53.54)
        catalog = self.catalog(artifact.inputs['build'])
        # Every case is deliberately synthetic. Real artifact validation runs;
        # fake success flags never substitute for the absent actual AVI stream.
        for case in catalog['cases']:
            prefix = case['mode']+'-'+case['slot']; folder = self.root/prefix
            def put(name, value):
                absolute = self.write(prefix+'/'+name, value); return dict(absolute, file=name)
            fixture = dict(schema=1, kind='console-guest', run_id=case['run_id'], selected_card_slot=case['slot'], selected_profile=1,
                           expected_local_slot=2, physical_hardware=False, target_qualified=False, distinct_destination=True,
                           picker_initial_profile=1, friend_choice_index=0,
                           route=[dict(name=room+'-visible-'+role, room=1 if room=='house' else 24, building=0 if room=='house' else 7, x=x, z=1.35)
                                  for room in ('house', 'shop') for role, x in (('owner', .75), ('console', 2.), ('guest', 3.25))])
            receipt = dict(schema=1, commit=expected['source'], mainCommit=expected['main'], harnessCommit=expected['harness'],
                           harnessManifestSha256=expected['harness_manifest_sha256'], version=artifact.version['version'], tag=artifact.version['tag'],
                           isoName='AnimalTown-test.nkit.iso', isoSha256=hashlib.sha256((self.root/'AnimalTown-test.nkit.iso').read_bytes()).hexdigest(),
                           onlineMode=case['mode'], selectedCardSlot=case['slot'], fixtureRunId=case['run_id'])
            identifier='e'*40
            package=dict(schema=1, headlessVersion='synthetic', headlessSha256='d'*64, upstreamCommit='f'*40, sourceArchiveSha256='a'*64,
                         headlessBuildId=identifier, matchingSymbols='/usr/lib/debug/.build-id/ee/'+identifier[2:]+'.debug',
                         packages={name:dict(version='synthetic', sourceVersion='synthetic') for name in ('dolphin-emu','dolphin-emu-dbgsym')})
            data, derivation = G.native_marker_export('ANIMALTOWN ONLINE WSS READY\n', self.manifest)
            run = {key: None for key in G.RUN_KEYS}
            run.update(schema=1, kind='animaltown-console-guest-run', run_id=case['run_id'], mode=case['mode'], slot=case['slot'], selected_profile=1, local_slot=2,
                       build_receipt=put('build.json', receipt), fixture_public=put('fixture.json', fixture), dolphin_package=put('package.json', package),
                       report=put('report.json', dict(passed=True, physical_hardware=False)), native_markers=put('markers.txt', data), marker_derivation=derivation,
                       recordings=[put('synthetic.avi', b'RIFF\x00\x00\x00\x00SYNTHETIC IS NOT AN ORIGINAL AVI')], configurations={})
            for name in G.CONFIG_NAMES:
                body = (self.root/'online'/name).read_bytes()
                if name == 'AnimalTown-Video':
                    body = bytearray(b'ATO\x03\x00\x00\x01\x01'+b'\x00'*8); checksum=2166136261
                    for octet in body[:12]: checksum=((checksum^octet)*16777619)&0xffffffff
                    body[12:]=checksum.to_bytes(4,'little'); body=bytes(body)
                run['configurations'][name] = put(name, body)
            case['run'] = self.write(prefix+'/run.json', run)
        result = G.verify_guest_cases(catalog, self.root, expected)
        self.assertTrue(result['artifact_provenance_verified'])
        self.assertFalse(result['qualification_provenance_verified'])
        self.assertEqual(result['comparison']['result'], 'inconclusive')
        self.assertNotEqual(result['comparison'].get('reason'), 'Guest build receipt differs from frozen owning artifacts')
        catalog_path=self.root/'guests.json'; catalog_path.write_text(json.dumps(catalog)); output=self.root/'proof.json'; output.write_text('{"passed":true}')
        result = subprocess.run([sys.executable, '-B', str(ROOT/'tools/verify-online-guests.py'), str(catalog_path),
                                 '--expected-source', expected['source'], '--expected-main', expected['main'],
                                 '--expected-harness', expected['harness'], '--expected-harness-manifest-sha256', expected['harness_manifest_sha256'],
                                 '--expected-camera-fov', '53.54', '--output', str(output)], capture_output=True)
        self.assertEqual(result.returncode, 2, result.stderr.decode())
        self.assertFalse(json.loads(output.read_text())['qualification_provenance_verified'])


if __name__ == '__main__': unittest.main(verbosity=2)
