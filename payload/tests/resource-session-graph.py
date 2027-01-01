"""Synthetic full graph: only the separately tested AVI decoder is substituted.

Every artifact/observation/native log/cursor/receipt is deliberately synthetic. This
exercises verifier composition and must never be reported as a target run.
"""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
import resource_sessions as S
W=load('window_fixture_graph',ROOT/'tests/resource-windows.py')
from resource_provenance import verify_pair
from resource_windows import GROUPS,PLAN


class GraphFixture:
    def __init__(self,root,full=True,**artifacts):
        self.full=full
        self.root=root;self.artifact=W.FIX.EvidenceFixture(root,**artifacts);self.reports={};self.videos={}
        self.route=[{'name':'dense-view','room':0,'x':36.5,'z':30.5},
                    {'name':'inside-3','room':18,'building':3},
                    {'name':'inside-7','room':24,'building':7}]
        records=[self.write('prepared/baseline/records/AT-Synthetic',b'x'*(1024*1024+1),public=True)]
        self.write('prepared/online/records/AT-Synthetic',b'x'*(1024*1024+1))
        canonical=self.write('prepared/baseline/canonical.bin',b'synthetic public canonical bytes')
        self.write('prepared/online/canonical.bin',b'synthetic public canonical bytes')
        companions=[]
        for index in (1,2):
            role='companion-'+str(index)
            companions.append({'role':role,'species':index,'records':[
                self.write('prepared/'+role+'/records/AT-Synthetic',b'synthetic companion '+bytes([index]),public=True)]})
        self.fixture={'schema':1,'kind':'animaltown-dense-winter-inputs','target_qualified':False,'physical_hardware':False,
            'clock_mutation':False,'ai_frozen':False,'render_overrides':False,'season':3,'traffic_winter':True,
            'ground_count':512,'resident_count':6,'snow_bytes':7680,'mailboxes':[128]*4,'jobs':86,'offers':48,
            'rewards':128,'outbox':64,'checkpoint_bytes':1729116,'checkpoint_sha256':'c'*64,
            'largest_record_bytes':1024*1024+1,'canonical_sha256':canonical['sha256'],'companions':companions,
            'records':records,'route':self.route,'synthetic':True}
        self.fixture_ref=self.write_json('prepared/fixture.json',self.fixture)
        for role in ('baseline','online'):self.make_run(role)
        self.spec={'schema':2,'build':self.artifact.inputs['build'],
                   'baseline_report':'baseline/resource-run.json','online_report':'online/resource-run.json'}

    def write(self,path,data,public=False):
        target=self.root/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
        return {'file':target.name if public else str(target),'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
    def write_json(self,path,value):return self.write(path,json.dumps(value,separators=(',',':'),sort_keys=True).encode())
    def save(self,role):self.write_json(role+'/resource-run.json',self.reports[role])
    def cursor(self,video,count=None):
        if count is None:count=len(video['locations'])
        return {'presentations':count,'vi_frames':count*2,'last_presentation':video['locations'][count-1] if count else None}
    def add_frame(self,video):
        at=len(video['locations'])+1
        location={'file':'synthetic.avi','file_presentation':at,'file_vi':at*2,'chunk_offset':100+at*32,
                  'payload_offset':108+at*32,'payload_bytes':16}
        video['locations'].append(location);video['presentation_vis'].append(at*2);video['total_vi']=at*2+1
        video['rgb_sha256'].append('5'*64)
        return location
    development=False

    def make_run(self,role):
        online=role=='online';video={'locations':[],'presentation_vis':[],'total_vi':0,'rgb_sha256':[]}
        run={'schema':1,'producer':'animaltown-resource-target','run_id':str(__import__('uuid').uuid4()),'role':role,
             'profile':'full','physical_hardware':False,'qualification_decision':'not-evaluated',
             'plan':dict(PLAN,custom_rtc=False,ai_frozen=False),'actions':[],'windows':[],'dol_sha256':hashlib.sha256(W.FIX.make_dol(1)).hexdigest(),
             'companion_commands':[],'artifacts':{'iso':self.write(role+'/exact.iso',(self.root/'AnimalTown-test.nkit.iso').read_bytes()),
                'build_receipt':'online-play-build.json'},'configurations':{},
             'fixture':{'receipt':self.fixture_ref,'initial_records':self.fixture['records'],
                        'canonical':self.write(role+'/canonical-public.bin',b'synthetic public canonical bytes')}}
        for name,path in self.artifact.inputs[role]['configurations'].items():run['configurations'][name]=self.write(role+'/'+name,(self.root/path).read_bytes())
        names=['cold-rooms'] if not online else ['pairing','maximum-sync','wss-setup','cold-rooms','reconnect','renewal','positioning']
        segments=0
        for group in GROUPS:
            for segment in range(1,(21 if group=='extended-dense' else 4)+1):
                if online and segments and segments%3==0:names+=['renewal','positioning']
                names.append((group,segment));segments+=1
        text=[];clock=1000;counts={};connection_generation=0
        def line(value):text.append(value+'\n')
        if self.development:
            from resource_pilot_audit import DEVELOPMENT_PLAN
            run.update(profile='development',plan=copy.deepcopy(DEVELOPMENT_PLAN))
            names=(['pairing','maximum-sync','wss-setup','cold-rooms','reconnect','positioning'] if online else ['cold-rooms'])+list(GROUPS)
        def command(operation):
            before=self.cursor(video);self.add_frame(video);after=self.cursor(video);number=len(run['companion_commands'])+1
            request={'schema':1,'id':number,'operation':operation}
            ack={'schema':1,'id':number,'operation':operation,'status':'complete','error':'','companions':[
                {'slot':slot,'epoch':17,'room':0,'x':36.5,'z':29.5,'connected':True,'membership_sha256':str(slot)*64} for slot in (1,2)]}
            if operation=='prepare':request['seconds']=300;ack['prepared_access_seconds']=[590,590]
            run['companion_commands'].append({'request':request,'ack':ack,'status':'complete','recording_before':before,'recording_after':after})
        def action(button,begin):
            run['actions'].append({'kind':'chord','buttons':[button],'completed':True,
                                   'before':self.cursor(video,begin),'after':self.cursor(video,begin+1)})
            return len(run['actions'])-1
        for n in range(2):
            self.add_frame(video)
            action('A',n)
        for item in names:
            name,segment=item if isinstance(item,tuple) else (item,None)
            if online and name=='reconnect':command('fence')
            if online and name in GROUPS:command('prepare')
            self.add_frame(video)
            sid=(1000 if online else 100)+len(run['windows']);counts[name]=counts.get(name,0)+1
            row={'id':len(run['windows'])+1,'name':name,'attempt':1 if segment else counts[name],
                 'status':'collected','recording_start':self.cursor(video),'waypoint_acks':[],'actions':[]}
            if segment:row['segment']=segment
            if name in ('wss-setup','reconnect','renewal'):
                connection_generation+=1
                line('ANIMALTOWN ONLINE WSS BEGIN')
            count=4
            if name=='cold-rooms':count=210
            elif name in GROUPS:
                if self.development:count=3601 if name=='extended-dense' else 801
                elif self.full:count=1801
            frames=[]
            for offset in range(count):
                at=self.add_frame(video)['file_presentation']
                room=18 if name=='cold-rooms' and 2<=offset<=102 else 24 if name=='cold-rooms' and 104<=offset<=204 else 0
                frame=W.presentation(role,name,at,run['dol_sha256'],connection_generation,room)
                if offset==0:
                    def event(kind,**extra):frame['events'].append(dict(kind=kind,clock_us=frame['clock_us'],**extra))
                    if name=='pairing':event('adapter')
                    if name in ('pairing','renewal'):event('credential',deadline_us=frame['clock_us']+300_000_000)
                    if name=='maximum-sync':
                        for kind in ('upload','download','publication'):event(kind,bytes=self.fixture['checkpoint_bytes'],verified=True)
                    if name in ('wss-setup','reconnect','renewal'):event('wss-ready')
                frames.append(frame)
            opening=row['recording_start']['presentations']
            if name=='pairing':row['actions']=[action('Z',opening)]
            if name=='cold-rooms':row['actions']=[action('A',opening+1),action('A',opening+103)]
            def ack(offset,goal):
                item=frames[offset];n=item['presentation']
                return {'world':dict(item['world'],sequence=n,session=row['id']),'camera':item['camera'],
                        'goal':goal,'recording_before':self.cursor(video,n-1),'recording_after':self.cursor(video,n)}
            if name not in S.SETUP:
                row['waypoint_acks'].append(ack(0,self.route[0]))
            if name=='cold-rooms':
                for offset,goal in ((2,self.route[1]),(104,self.route[2])):
                    portal=ack(offset,goal)
                    portal.update(portal_only=True,settled=dict(ack(offset+100,goal),portal_only=True,min_scene_delta=100))
                    row['waypoint_acks'].append(portal)
            row['observation']=self.write_json(role+'/window-'+str(row['id'])+'.json',
                {'schema':1,'name':name,'id':row['id'],'dol_sha256':run['dol_sha256'],'frames':frames})
            row['recording_end']=self.cursor(video)
            run['windows'].append(row)
        line('ANIMALTOWN ONLINE JOURNAL phase 0 revision 7' if online else 'synthetic baseline end')
        encoded=''.join(text).encode();native=self.write(role+'/original-native.log',encoded)
        run['native_log']=self.write(role+'/observed.log',encoded);run['native_logs']=[self.write(role+'/emulator.log',b''),native]
        run['recordings']=[self.write(role+'/synthetic.avi',b'SYNTHETIC decoder substitution; never a recording proof')]
        status={'schema':1,'kind':'resource-target','physical_hardware':False,'returned':online,'seen_owner_active':online,
            'fixture_sha256':self.fixture_ref['sha256'],'canonical_sha256':self.fixture['canonical_sha256'],
            'checkpoint_sha256':'c'*64,'fingerprint':'e'*64,'revision':7,'fenced':online,'reconnected':online,
            'prepare_count':sum(row['request']['operation']=='prepare' for row in run['companion_commands']),
            'maximum_prepares':127,'maximum_upgrades':256,'last_command_id':len(run['companion_commands']),
            'upgrades':[{'slot':slot,'epoch':17,'http_status':101,'subprotocol':'animaltown.v1','wire_version':1,
                'type':'Pong','device_generation':generation,'membership_sha256':str(slot)*64} for generation in (1,2) for slot in (1,2)]}
        run['fixture']['protocol_status']=self.write_json(role+'/status.json',status)
        proof={'schema':1,'passed':True,'physical_hardware':False,'checkpoint_sha256':'e'*64 if online else 'c'*64}
        proof.update({'home_identity':True,'private_home_loaded':True,'ready_journal':True,'acknowledged_fingerprint':True} if online else {'original_records_unchanged':True})
        receipt=self.write_json(role+'/card-proof.json',proof)
        run['stages']={'scenario_complete':True,'card_exported':True,'shutdown':{'returncode':0,'clean_exit':True,'forced_kill':False},
                       'card_verification':{'receipt':receipt['file'],'sha256':receipt['sha256'],'verifier_exit_code':0}}
        self.reports[role]=run;self.videos[role]=video;self.save(role)

    def decoder(self,inputs,rows):
        for row in rows:S.reference(inputs,row)
        return self.videos['online' if '/online/' in rows[0]['file'].replace('\\','/') else 'baseline']
    def verify(self):
        with patch.object(S,'video_frames',side_effect=self.decoder):return verify_pair(self.spec,self.root,self.artifact.expected)


class FullGraphChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary=tempfile.TemporaryDirectory(prefix='animaltown-synthetic-session-graph-')
        cls.fixture=GraphFixture(Path(cls.temporary.name))
    @classmethod
    def tearDownClass(cls):cls.temporary.cleanup()
    def test_complete_composition_and_edited_reports_fail_closed(self):
        f=self.fixture;result=f.verify()
        self.assertEqual(result['comparison']['result'],'pass',result['comparison'])
        self.assertTrue(result['artifact_provenance_verified']);self.assertTrue(result['qualification_provenance_verified'])
        self.assertEqual(result['groups']['extended-dense']['online']['intervals'],37800)
        self.assertIsNone(result['unknown_measurements']['physical_hardware_qualification'])
        original=copy.deepcopy(f.reports['baseline'])
        for change in (lambda r:r.__setitem__('profile','development'),
                       lambda r:r.__setitem__('dol_sha256','0'*64),
                       lambda r:r.__setitem__('actions',[]),
                       lambda r:r['windows'][0]['waypoint_acks'][1]['settled'].__setitem__('min_scene_delta',99),
                       lambda r:r['windows'][0]['observation'].__setitem__('sha256','1'*64),
                       lambda r:r['stages']['shutdown'].__setitem__('returncode',-11),
                       lambda r:r['windows'].pop(0)):
            try:
                f.reports['baseline']=copy.deepcopy(original);change(f.reports['baseline']);f.save('baseline')
                rejected=f.verify();self.assertEqual(rejected['comparison']['result'],'inconclusive',rejected)
                self.assertFalse(rejected['qualification_provenance_verified'])
            finally:f.reports['baseline']=copy.deepcopy(original);f.save('baseline')


if __name__=='__main__':unittest.main(verbosity=2)
