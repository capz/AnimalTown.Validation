"""Synthetic full graph: only the separately tested AVI decoder is substituted.

Every artifact/packet/native log/cursor/receipt is deliberately synthetic. This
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
from profile_wire import QualificationAssembler,qualification_report,crc
from resource_provenance import verify_pair
from resource_windows import GROUPS,PLAN


class GraphFixture:
    def __init__(self,root,**artifacts):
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
        return location
    def image(self,role,name):return self.write(role+'/'+name+'.png',b'\x89PNG\r\n\x1a\nSYNTHETIC image reference')
    def ack(self,role,video,window,sequence,goal,portal=False):
        sid=window['start_marker']['session'];world=video['live'][(sid,sequence,'world')]['decoded']
        def evidence(at,name):
            return {'recording_before':self.cursor(video,at-1),'recording_after':self.cursor(video,at),
                    'screenshot':self.image(role,str(sid)+'-'+name)}
        camera={};packets={}
        for kind in ('camera_eye','camera_target'):
            value=max((entry for (session,seq,k),entry in video['live'].items() if session==sid and k==kind and seq<sequence),
                      key=lambda entry:entry['decoded']['sequence'])
            packets[kind]=value['decoded'];camera[kind]=evidence(value['locations'][0]['file_presentation'],kind+'-'+str(sequence))
        result={'world':world,**packets,'goal':goal,'camera_evidence':camera,
                **evidence(video['live'][(sid,sequence,'world')]['locations'][0]['file_presentation'],'world-'+str(sequence))}
        if portal:result['portal_only']=True
        return result

    def make_run(self,role):
        online=role=='online';video={'locations':[],'presentation_vis':[],'total_vi':0,'frozen':{},'live':{},'invalid':[],'unrecognized':[]}
        run={'schema':1,'producer':'animaltown-resource-target','run_id':str(__import__('uuid').uuid4()),'role':role,
             'profile':'full','physical_hardware':False,'qualification_decision':'not-evaluated',
             'plan':dict(PLAN,custom_rtc=False,ai_frozen=False),'actions':[],'windows':[],'start_markers':[],
             'native_events':[],'companion_commands':[],'artifacts':{'iso':self.write(role+'/exact.iso',(self.root/'AnimalTown-test.nkit.iso').read_bytes()),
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
        def event(kind,sid,a,b,when):
            value=f'ANIMALTOWN QUALIFICATION EVENT {kind:08x} {sid:08x} {a:08x} {b:08x} {when&0xffffffff:08x} {when>>32:08x}'
            line(value);run['native_events'].append({'kind':kind,'session':sid,'a':a,'b':b,'clock_us':when,'line':value,
                                                   'recording_observed':self.cursor(video)})
        def command(operation):
            before=self.cursor(video);self.add_frame(video);after=self.cursor(video);number=len(run['companion_commands'])+1
            request={'schema':1,'id':number,'operation':operation}
            ack={'schema':1,'id':number,'operation':operation,'status':'complete','error':'','companions':[
                {'slot':slot,'epoch':17,'room':0,'x':36.5,'z':29.5,'connected':True,'membership_sha256':str(slot)*64} for slot in (1,2)]}
            if operation=='prepare':request['seconds']=300;ack['prepared_access_seconds']=[590,590]
            run['companion_commands'].append({'request':request,'ack':ack,'status':'complete','recording_before':before,'recording_after':after})
        for item in names:
            name,segment=item if isinstance(item,tuple) else (item,None)
            if online and name=='reconnect':command('fence')
            if online and name in GROUPS:command('prepare')
            self.add_frame(video)
            sid=(1000 if online else 100)+len(run['windows']);counts[name]=counts.get(name,0)+1
            row={'id':len(run['windows'])+1,'name':name,'attempt':1 if segment else counts[name],
                 'status':'collected','recording_start':self.cursor(video),'waypoint_acks':[],'actions':[]}
            if segment:row['segment']=segment
            qualified,records,_,_=W.sample(role,name,1800)
            if name in ('wss-setup','reconnect','renewal'):connection_generation+=1
            obs=records[9];obs[6:10]=[clock&0xffffffff,clock>>32,(clock+60000000)&0xffffffff,(clock+60000000)>>32]
            if online and name not in S.SETUP:obs[56]=obs[57]=connection_generation
            if name=='pairing':obs[62:64]=[(clock+1000)&0xffffffff,(clock+1000)>>32]
            if name=='cold-rooms':obs[12]=1|(1<<18)|(1<<24)
            if name in ('cold-rooms','positioning'):obs[14:18]=[int(36.5*65536)]*2+[int(30.5*65536)]*2
            marker=f'ANIMALTOWN QUALIFICATION START {sid:08x} 00000000 {clock&0xffffffff:08x} {clock>>32:08x}'
            row['start_marker']={'session':sid,'sequence':0,'clock_us':clock,'line':marker,'log_byte_offset':len(''.join(text).encode())}
            row['start_marker_observed']=self.cursor(video);run['start_markers'].append(row['start_marker']);line(marker)
            if name=='pairing':line('ANIMALTOWN ONLINE ADAPTER BEGIN')
            if name in ('pairing','renewal'):
                deadline=clock+599000000;event(1,sid,deadline&0xffffffff,deadline>>32,clock+2000)
            if name=='maximum-sync':
                for kind in (2,3,4):event(kind,sid,self.fixture['checkpoint_bytes'],0 if kind==2 else 5 if kind==3 else 10,clock+1000*kind)
                line('ANIMALTOWN ONLINE JOURNAL phase 0 revision 6')
            if name in ('wss-setup','reconnect','renewal'):
                line('ANIMALTOWN ONLINE '+('CONNECT BEGIN' if name=='wss-setup' else 'RECONNECT BEGIN'))
                line('ANIMALTOWN ONLINE WSS BEGIN');line('ANIMALTOWN ONLINE WSS READY')
                value='ANIMALTOWN ONLINE WORLD SYNC READY';offset=len(''.join(text).encode());line(value)
                row['world_sync_ready']={'line':value,'log_byte_offset':offset};row['world_exits_before_sync']=0
            schedule=('world','world','camera_eye','camera_eye','world','world','camera_target','camera_target')
            for sequence in range(1,1801):
                location=self.add_frame(video)
                if name in S.SETUP:continue
                kind=schedule[(sequence-1)%8];packet={'session':sid,'sequence':sequence,'kind':kind}
                if kind=='world':
                    room=18 if name=='cold-rooms' and 200<=sequence<600 else 24 if name=='cold-rooms' and sequence>=600 else 0
                    packet.update(room=room,local_slot=0 if online else None,flags=159 if online else 153,
                                  roster_mask=7 if online else 0,remote_draw_mask=6 if online else 0,player_x=36.5,player_z=30.5)
                else:packet['coordinates']=[36.5,10,40.5] if kind=='camera_eye' else [36.5,0,20.5]
                video['live'][(sid,sequence,kind)]={'decoded':packet,'locations':[location]}
            if name=='cold-rooms':
                for goal,sequence in zip(self.route,(101,301,701)):
                    ack=self.ack(role,video,row,sequence,goal,goal['room']!=0)
                    if goal['room']:
                        ack['settled']=dict(self.ack(role,video,row,sequence+104,goal,True),min_scene_delta=100)
                    row['waypoint_acks'].append(ack)
            if name in GROUPS or name=='positioning':row['waypoint_acks'].append(self.ack(role,video,row,101,self.route[0]))
            packets=W.FIX.QUAL.packets(records);assembler=QualificationAssembler()
            for packet in packets:
                packet[2:6]=[sid&65535,sid>>16,1801,0];packet[15]=crc(packet[:15]);assembler.add(packet)
            qualified=qualification_report(assembler)
            frozen_lines=['ANIMALTOWN QUALIFICATION PACKET '+' '.join(f'{word:04x}' for word in packet) for packet in packets]
            row['qualification_log']=self.write(role+'/window-'+str(row['id'])+'.log',('\n'.join(frozen_lines)+'\n').encode())
            for value in frozen_lines:line(value)
            row['export_cycle_begin']=self.cursor(video);written=[];observations=[]
            for number,packet in enumerate(packets*3):
                before=self.cursor(video);location=self.add_frame(video);written.append({'words':packet,'location':location})
                if number in (230,246,292,442,487):
                    at=number%242;wraps=0 if number==230 else 1 if number<484 else 2
                    observations.append({'words':packet,'packet_index':at,'observed_wraps':wraps,
                        'recording_before':before,'recording_after':self.cursor(video),'screenshot':self.image(role,str(sid)+'-export-'+str(number))})
            row['export_cycle_observations']=observations;row['export_cycle_end']=self.cursor(video)
            row['recording_end']=self.cursor(video);video['frozen'][(sid,1801)]={'assembler':assembler,'packets':written}
            run['windows'].append(row);clock+=100000000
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
        with patch.object(S,'video_packets',side_effect=self.decoder):return verify_pair(self.spec,self.root,self.artifact.expected)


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
                       lambda r:r['windows'][0]['start_marker'].__setitem__('clock_us',123),
                       lambda r:r['windows'][0]['waypoint_acks'][1]['settled'].__setitem__('min_scene_delta',99),
                       lambda r:r['windows'][0]['export_cycle_observations'].reverse(),
                       lambda r:r['stages']['shutdown'].__setitem__('returncode',-11),
                       lambda r:r['windows'].pop(0)):
            try:
                f.reports['baseline']=copy.deepcopy(original);change(f.reports['baseline']);f.save('baseline')
                rejected=f.verify();self.assertEqual(rejected['comparison']['result'],'inconclusive',rejected)
                self.assertFalse(rejected['qualification_provenance_verified'])
            finally:f.reports['baseline']=copy.deepcopy(original);f.save('baseline')


if __name__=='__main__':unittest.main(verbosity=2)
