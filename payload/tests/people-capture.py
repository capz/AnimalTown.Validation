"""Controller-capture orchestration; this never substitutes for visual review."""
import copy
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.dont_write_bytecode=True
PATH=Path(__file__).resolve().parents[1]/'tools/online-play-smoke.py'
sys.path.insert(0,str(PATH.parent))
SPEC=importlib.util.spec_from_file_location('people_capture_driver',PATH)
DRIVER=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(DRIVER)


def observation():
    result={'schema':1,'ready':True,'target_name':'GuestA','target_slot':1,'selected_text':'Hello from GuestA',
            'selected_cursor':(1<<40)+7,'muted':False,'report_exact_selected_message':False}
    for kind in ('mute','unmute','report'):
        result[kind+'_success_count']=0;result[kind+'_receipt_sha256']=None
    return result


class Scene:
    # A transport-free UI stand-in tests only the driver's emitted inputs and
    # error boundaries. Actual screen pixels and matching wire effects remain
    # the responsibility of the separately retained target attempt.
    def __init__(self):
        self.page='world';self.selected=0;self.value=observation();self.buttons=[];self.shots=[];self.presentations=[]
        self.commands=[];self.cancelled=False;self.bad_report=False;self.change_cursor=False
        self.self_feedback=False;self.transitions=[]
    def frames(self):self.presentations.append(len(self.presentations));return []
    def poll(self):return None
    def transition(self,page):
        self.transitions.append((self.page,page));self.page=page
        self.selected=1 if page=='confirm' else 0
    def press(self,button):
        self.buttons.append(button)
        counts={'world':1,'menu':4,'people':4,'person':4,'muted':3,'messages':2,'confirm':2,'reported':2}
        if button=='START' and self.page=='world':self.transition('menu');return
        if button=='D_DOWN':self.selected=(self.selected+1)%counts[self.page];return
        if button=='B':
            self.transition({'person':'people','muted':'people','people':'menu','menu':'world'}[self.page]);return
        if button!='A':raise AssertionError('Unexpected controller operation')
        if self.page=='menu' and self.selected==2:self.transition('people')
        elif self.page=='people':
            if self.selected==0:self.self_feedback=True
            else:self.transition('muted' if self.value['muted'] else 'person')
        elif self.page=='person' and self.selected==0:
            self.commands.append(('mute',1));self.value['mute_success_count']=1;self.value['mute_receipt_sha256']='a'*64
            self.value['muted']=True;self.transition('muted')
            if self.change_cursor:self.value['selected_cursor']+=1
        elif self.page=='muted' and self.selected==1:self.transition('messages')
        elif self.page=='messages' and self.selected==0:self.transition('confirm')
        elif self.page=='confirm':
            if self.selected==1:self.cancelled=True;self.transition('messages')
            else:
                if not self.cancelled:raise AssertionError('The driver skipped the Cancel-default check')
                self.commands.append(('report',self.value['selected_cursor']))
                self.value['report_success_count']=1;self.value['report_receipt_sha256']='b'*64
                self.value['report_exact_selected_message']=not self.bad_report;self.transition('reported')
        elif self.page=='reported' and self.selected==1:self.transition('people')
        elif self.page=='muted' and self.selected==0:
            self.commands.append(('mute',0));self.value['unmute_success_count']=1;self.value['unmute_receipt_sha256']='c'*64
            self.value['muted']=False;self.transition('person')
        else:raise AssertionError('The driver selected the wrong screen action')
    def status(self):return {'people':copy.deepcopy(self.value)}
    def wait(self,predicate,label):
        for _ in range(3):
            if predicate():return
        raise AssertionError('Bounded stand-in did not reach '+label)
    def capture(self):
        with patch.object(DRIVER.time,'sleep'):
            return DRIVER.capture_people({'check_runtime_failure':lambda:None,'p':self},self,self.press,
                                         self.status,self.wait,self.shots.append)


class PeopleCaptureChecks(unittest.TestCase):
    def test_explicit_opt_in_preserves_owner_defaults(self):
        self.assertFalse(DRIVER.people_capture_option(['--online-play']))
        self.assertTrue(DRIVER.people_capture_option(['--online-play','--online-people']))
        for args in (['--online-people'],['--online-play','--online-people','--online-people'],
                     ['--online-play','--online-people','--online-play-mode','guest-return'],
                     ['--online-play','--online-people','--online-play-card-slot','B']):
            with self.subTest(args=args),self.assertRaises(ValueError):DRIVER.people_capture_option(args)

    def test_normal_controller_sequence_captures_six_screens_and_self(self):
        scene=Scene();result=scene.capture()
        self.assertEqual(scene.page,'world');self.assertFalse(scene.value['muted']);self.assertTrue(scene.cancelled)
        self.assertTrue(scene.self_feedback);self.assertNotIn('self',[page for pair in scene.transitions for page in pair])
        self.assertEqual(scene.buttons[-3:],['B','B','B'])
        self.assertEqual(scene.transitions[-3:],[('person','people'),('people','menu'),('menu','world')])
        self.assertEqual(scene.commands,[('mute',1),('report',(1<<40)+7),('mute',0)])
        self.assertEqual(result['screenshots'],['online-play-people-'+name+'.png' for name in
            ('people','self-view-only','person','muted','messages','confirm-cancel-default','reported','unmuted')])
        self.assertEqual(result['qualification_decision'],'not-evaluated');self.assertTrue(result['visual_review_required'])
        self.assertNotIn('passed',result);self.assertEqual(scene.shots,['people-'+name for name in
            ('people','self-view-only','person','muted','messages','confirm-cancel-default','reported','unmuted')])
        self.assertEqual(result['observations']['cancelled']['report_success_count'],0)
        self.assertEqual(result['observations']['report']['report_success_count'],1)

    def test_exact_target_cursor_and_typed_receipts_are_required(self):
        original=observation();self.assertEqual(DRIVER.people_observation({'people':original}),original)
        for key,value in (('selected_cursor',0),('selected_cursor',2**63),('selected_cursor',True),('target_name','GuestB'),
                          ('target_slot',2),('selected_text','another message'),('muted',1),('schema',True),
                          ('mute_success_count',True),('mute_success_count',2),('mute_receipt_sha256','a'*64),
                          ('report_exact_selected_message',1),('private_rows',['never export'])):
            changed=copy.deepcopy(original);changed[key]=value
            with self.subTest(key=key,value=value),self.assertRaises(AssertionError):DRIVER.people_observation({'people':changed})
        changed=copy.deepcopy(original);changed['mute_success_count']=1
        with self.assertRaises(AssertionError):DRIVER.people_observation({'people':changed})
        self.assertIsNone(DRIVER.people_observation({'people':{'ready':False}}))

    def test_changed_received_cursor_cannot_retarget_the_capture(self):
        scene=Scene();scene.change_cursor=True
        with self.assertRaisesRegex(AssertionError,'selected received message changed'):scene.capture()
        self.assertEqual(scene.commands,[('mute',1)])

    def test_an_unrelated_report_cannot_satisfy_success(self):
        scene=Scene();scene.bad_report=True
        with self.assertRaisesRegex(AssertionError,'people-report'):scene.capture()
        self.assertNotIn('people-reported',scene.shots)
        self.assertEqual(scene.commands,[('mute',1),('report',(1<<40)+7)])

    def test_missing_receipt_or_unready_fixture_cannot_drive_the_menu(self):
        scene=Scene();scene.value['ready']=False
        with self.assertRaisesRegex(AssertionError,'people-initial'):scene.capture()
        self.assertEqual(scene.buttons,[])


if __name__=='__main__':unittest.main()
