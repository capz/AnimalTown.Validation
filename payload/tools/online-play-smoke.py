"""Real GameCube SDK HTTPS/WSS on Dolphin's broadband adapter, through CI's tunnel."""
import json
import os
import re
import shutil
from pathlib import Path
import sys
import time
import struct
import zlib


def frame_clock_context(clock):
    """Numeric capture progress only; never include private card/fixture data."""
    try:
        frames=clock.frames()
        captures=[]
        for path,(offset,count) in sorted(clock.state.items()):
            info={'file':path.name,'bytes':path.stat().st_size,
                  'parsed_bytes':offset,'vi_chunks':count}
            if offset is not None:
                with path.open('rb') as capture:
                    capture.seek(offset);header=capture.read(8)
                if len(header)==8:
                    info['next_chunk_tag']=header[:4].decode('ascii','backslashreplace')
                    info['next_chunk_bytes']=struct.unpack_from('<I',header,4)[0]
            captures.append(info)
        usage=shutil.disk_usage(clock.root)
        return {'vi_chunks':frames,'presentations':len(clock.presentations),'captures':captures,
                'host_free_bytes':usage.free,'host_capacity_bytes':usage.total}
    except Exception as error:
        return {'unavailable':type(error).__name__}


def run(context):
    c=context;root=c['root'];fixture=Path(sys.argv[sys.argv.index('--online-play-fixture')+1]).resolve()
    sys.path.insert(0,str(Path(c['__file__']).resolve().parents[1]/'docs/performance'))
    from avi_guest_clock import AviGuestClock
    clock=AviGuestClock(c['user']/'Dump/Frames',track_presentations=True)
    report={'scenario':'online-play','passed':False,'gameplay_passed':False,
            'shutdown_passed':False,'card_exported':False,'card_verification_passed':False,
            'target':'Dolphin / broadband adapter HLE',
            'physical_hardware':False,'screenshots':[],'return_retries':0}
    seen_return_failures=0
    def alive():
        nonlocal seen_return_failures
        c['check_runtime_failure']()
        if c['p'].poll() is not None:raise AssertionError('Dolphin stopped during online qualification')
        log=c['runtime_log_text']()
        for phase in ('LINK','FLOW'):
            if 'ANIMALTOWN ONLINE '+phase+' FAILED' in log:
                shot(phase.lower()+'-failure');setup_context()
                raise AssertionError('Native online operation failed; see the redacted setup checkpoints')
        failures=log.count('ANIMALTOWN ONLINE RETURN FAILED')
        if failures>seen_return_failures:
            seen_return_failures=failures
            setup_context()
            if failures>2:
                shot('return-failure')
                raise AssertionError('Native online operation failed after two return retries')
            # Exercise the approved Retry saving action on the same journal.
            # The final hash, Ready journal and readback checks remain required.
            report['return_retries']=failures
            shot('return-retry-'+str(failures))
            print('Online target return recovery attempt '+str(failures),flush=True)
            press('A')
    def status():
        return json.loads((fixture/'status.json').read_text())
    def shot(name):
        name='online-play-'+name+'.png';c['screenshot'](name);report['screenshots'].append(name)
    def setup_context():
        lines=c['runtime_log_text']().splitlines()
        checkpoints=[line for line in lines if 'ANIMALTOWN ONLINE ' in line or 'ANIMALTOWN SAVE TOTAL:' in line or 'SAVE ERROR:' in line]
        print('Online setup checkpoints:\n'+'\n'.join(checkpoints[-80:]),flush=True)
    def press(button):c['press_presented'](button,clock)
    def wait(predicate,label,seconds=240,activate=False):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            alive()
            if predicate():
                print('Online target checkpoint: '+label,flush=True)
                print('Online frame clock: '+json.dumps(frame_clock_context(clock),sort_keys=True),flush=True)
                return
            if activate:press('A')
            else:time.sleep(.25)
        shot('failure-'+label)
        setup_context()
        print('Online runtime context:\n'+'\n'.join(line for line in c['runtime_log_text']().splitlines() if 'ANIMALTOWN' in line)[-6000:],flush=True)
        raise AssertionError('Online target did not reach '+label)
    def world(count,label):
        wait(lambda:c['runtime_log_text']().count('ANIMALTOWN READY ')>=count,label)
        # Required world assets and terrain can complete on separate frames.
        deadline=time.monotonic()+180
        while time.monotonic()<deadline:
            alive();c['screenshot']('online-play-loading.png');pixels=c['rgb']('online-play-loading.png')
            if c['onboarding_signature'](pixels,'world'):
                shot(label);return
            time.sleep(1)
        raise AssertionError('Online world remained behind a loading panel')
    try:
        report['card_sequence_before']=c['committed_card_sequence'](root/'MemoryCardA.USA.raw')
        press('A');c['wait_profiles']();press('A');world(1,'home')
        # The disposable home is at the real helipad. Z keeps the existing
        # card-travel controls and enters the approved online flow.
        press('A');press('Z')
        wait(lambda:status().get('renewed',False),'sdk-https-renewal',activate=True)
        # Initial card sync uploads and downloads bounded pages through real
        # console TLS handshakes. Keep each request's 20-second deadline, but
        # allow the full setup ten minutes; fail immediately on native errors.
        wait(lambda:status().get('gate',False),'gate-open',seconds=600,activate=True)
        wait(lambda:status().get('joined',False) and status().get('actors',0)==3,'three-humans')
        world(2,'three-humans')
        wait(lambda:all(re.search(r'ANIMALTOWN ONLINE ACTOR DRAW slot '+str(slot)+r' species ',c['runtime_log_text']()) for slot in (1,2)),'both-remote-actors-drawn')
        report['remote_actors_drawn']=True
        report['remote_actor_samples']=[dict(slot=int(slot),species=int(species),instance_bytes=int(size),sampled_mem1_free_bytes=int(free))
            for slot,species,size,free in re.findall(r'ANIMALTOWN ONLINE ACTOR READY slot (\d+) species (\d+) instance bytes (\d+) sampled free (\d+)',c['runtime_log_text']())]
        shot('remote-actors-drawn')
        report['sdk_https']=True;report['sdk_wss']=True;report['three_humans']=True
        os.write(c['controller'],b'SET MAIN 0.5 0.1\n')
        try:wait(lambda:status().get('moved',False),'sdk-movement',seconds=45)
        finally:os.write(c['controller'],b'SET MAIN 0.5 0.5\n')
        shot('movement');report['sdk_movement']=True
        # The shared QWERTY keyboard starts on q; a is one row below it.
        press('R');press('D_DOWN');press('A');shot('chat-draft');press('START')
        wait(lambda:status().get('chatReceived',False),'chat-received-by-both-guests')
        shot('chat');report['chat_both_guests']=True
        (fixture/'disconnect').write_text('Fence only the disposable console connection.\n')
        wait(lambda:status().get('fenced',False),'connection-fenced')
        wait(lambda:status().get('reconnected',False),'same-endpoint-reconnect',activate=True)
        world(3,'reconnected');report['same_endpoint_reconnect']=True
        press('START')
        for _ in range(3):press('D_DOWN')
        press('A')
        wait(lambda:status().get('returned',False),'card-published-and-acknowledged',seconds=300)
        def ready_journal():
            try:
                records=c['options_card_files'](root/'MemoryCardA.USA.raw');banks=[]
                for name in ('AnimalTown-Online0','AnimalTown-Online1'):
                    data=records.get(name,b'')
                    if len(data)==512 and struct.unpack_from('<I',data)[0]==0x31564e4f and zlib.crc32(data[:-4])==struct.unpack_from('<I',data,508)[0]:
                        banks.append((struct.unpack_from('<I',data,4)[0],struct.unpack_from('<I',data,8)[0],struct.unpack_from('<q',data,12)[0]))
                return bool(banks) and max(banks)[1:]==(0,status()['revision'])
            except (ValueError,OSError):return False
        wait(ready_journal,'ready-journal-after-acknowledgment',seconds=90)
        # Leave the online hub only after its final gate query completes.
        # Returning to actual home play also disposes the API/flow before the
        # emulator is stopped; the acknowledged raw-card hash is still checked.
        wait(lambda:c['runtime_log_text']().count('ANIMALTOWN ONLINE MENU READY')>=2,'returned-online-menu')
        press('B');world(4,'returned-home-world');report['returned_home_world']=True
        report['card_sequence_after']=c['committed_card_sequence'](root/'MemoryCardA.USA.raw')
        if report['card_sequence_after']<=report['card_sequence_before']:raise AssertionError('Online return did not publish a newer home card')
        shot('returned');report['published_and_acknowledged']=True;report['gameplay_passed']=True
    except Exception as error:
        report['failure_stage']='gameplay'
        report['failure_kind']=type(error).__name__
        report['frame_clock']=frame_clock_context(clock)
        setup_context()
        print('Online frame clock at failure: '+json.dumps(report['frame_clock'],sort_keys=True),flush=True)
        print('Online runtime context at failure:\n'+'\n'.join(line for line in c['runtime_log_text']().splitlines() if 'ANIMALTOWN' in line)[-6000:],flush=True)
        print('Online capture context at failure:\n'+'\n'.join(line for line in c['runtime_log_text']().splitlines() if 'FRAMEDUMP' in line)[-2000:],flush=True)
        raise
    finally:
        os.write(c['controller'],b'SET MAIN 0.5 0.5\n')
        (root/'online-play-report.json').write_text(json.dumps(report,indent=2)+'\n')


def finish(context,shutdown):
    # Reuse the production card extractor after Dolphin closes its file. Keep
    # the exported credential/travel records private and out of artifacts.
    c=context;root=c['root'];report=json.loads((root/'online-play-report.json').read_text())
    report['passed']=False;report['shutdown']=shutdown
    report['shutdown_passed']=False;report['card_exported']=False;report['card_verification_passed']=False
    write_report(root/'online-play-report.json',report)
    print('Online emulator shutdown: '+json.dumps(shutdown,sort_keys=True),flush=True)
    if report.get('gameplay_passed') is not True:return
    stage='shutdown'
    try:
        if report.get('failure_stage'):raise AssertionError('A failed online qualification cannot be resumed as successful')
        if shutdown['forced_kill'] or not shutdown['clean_exit'] or shutdown['returncode']!=0:
            log=root/'emulator.log'
            if log.exists():
                lines=log.read_text(errors='replace').splitlines()
                details=[line for line in lines if re.search(r'signal|shutdown|stopp|terminat|error|fault|abort|corrupt|free|card',line,re.I)]
                print('Online emulator shutdown context:\n'+'\n'.join(details)[-4000:],flush=True)
            raise AssertionError('Online card verification requires a clean emulator shutdown')
        report['shutdown_passed']=True;stage='card_export'
        from jobs_smoke import write_records
        write_records(root/'private-records',c['options_card_files'](root/'MemoryCardA.USA.raw'))
        report['card_exported']=True
    except Exception as error:
        report.setdefault('failure_stage',stage);report['failure_kind']=type(error).__name__
        raise
    finally:write_report(root/'online-play-report.json',report)


def write_report(path,report):
    path.write_text(json.dumps(report,indent=2)+'\n')


def finalize_report(report_path,verification_path,verification_exit_code):
    """Consume the C# verifier's receipt; never substitute exported card bytes for it."""
    report_path=Path(report_path);report=json.loads(report_path.read_text())
    report['passed']=False;report['card_verification_passed']=False
    write_report(report_path,report)
    try:
        if report.get('failure_stage'):raise AssertionError('A failed online qualification cannot be finalized')
        if report.get('scenario')!='online-play' or report.get('physical_hardware') is not False:
            raise AssertionError('Online qualification report identity is invalid')
        for stage in ('gameplay_passed','shutdown_passed','card_exported'):
            if report.get(stage) is not True:raise AssertionError('Online qualification stage did not pass: '+stage)
        shutdown=report.get('shutdown',{})
        if shutdown.get('forced_kill') is not False or shutdown.get('clean_exit') is not True or shutdown.get('returncode')!=0:
            raise AssertionError('Online qualification requires a clean emulator shutdown')
        if verification_exit_code!=0:raise AssertionError('The canonical home-card verifier failed')
        verification=json.loads(Path(verification_path).read_text())
        for field in ('passed','home_identity','private_wallet','ready_journal','acknowledged_fingerprint'):
            if verification.get(field) is not True:raise AssertionError('Canonical home-card receipt did not verify: '+field)
        if verification.get('physical_hardware') is not False:raise AssertionError('Dolphin card verification cannot claim physical qualification')
        report['card_verification_passed']=True;report['passed']=True
    except Exception as error:
        report.setdefault('failure_stage','card_verification');report['failure_kind']=type(error).__name__
        raise
    finally:write_report(report_path,report)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='Finalize the online report after canonical C# home-card verification.')
    parser.add_argument('--finalize-report',nargs=3,metavar=('REPORT','VERIFICATION','VERIFIER_EXIT_CODE'),required=True)
    args=parser.parse_args()
    finalize_report(args.finalize_report[0],args.finalize_report[1],int(args.finalize_report[2]))
