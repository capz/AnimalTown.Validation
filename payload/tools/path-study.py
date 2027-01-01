"""Matched baseline and roads study on an unmodified boot ISO."""
from pathlib import Path
import runpy
import sys
import time
import json


def collect(context):
    from iso_evidence import measure_scene
    root=context['root']
    iso=context['iso']
    press=context['press']
    screenshot=context['screenshot']
    report={'hardware_timing':False,'dol_sha256':iso.observer.dol,'samples':[]}
    context['wait_title']()
    press('A')
    context['wait_profiles']('paths-picker.png')
    press('A')
    context['wait_onboarding']('world','paths-world.png')
    iso.wait('world_ready')
    screenshot('world-ready.png')

    def measure(name,moving=False):
        screenshot(name+'-before.png')
        offset=len(iso.events())
        data=measure_scene(iso,name,moving)
        path=[row for row in iso.events()[offset:] if row['kind']=='path_residency' and
              data['first_presentation']<=row['presentation']<=data['last_presentation']]
        if not path or any(type(row.get('path_bytes')) is not int or row['path_bytes']<0 for row in path):
            raise AssertionError('Missing actual path texture residency')
        data['memory']={'path_bytes':path[-1]['path_bytes']}
        report['samples'].append(data)
        (root/'measurements.json').write_text(json.dumps(report,indent=2)+'\n')
        screenshot(name+'-after.png')
        return data['memory']['path_bytes']

    if measure('stationary') and '--study-remote' in sys.argv:
        raise AssertionError('Path page retained without selected terrain demand')
    if '--study-travel' in sys.argv:measure('travel',True)
    if '--study-door' in sys.argv:
        press('A');time.sleep(8);context['building_view']('indoor.png',True)
        if measure('indoors'):raise AssertionError('Path texture retained indoors')
        press('A');time.sleep(8);context['building_view']('outdoor-return.png',False)
        if not measure('returned'):raise AssertionError('Path texture failed to reload outdoors')
    context['check_runtime_failure']()


if __name__=='__main__':
    if not (Path(sys.argv[2])/'MemoryCardA.USA.raw').is_file():raise SystemExit('Install a disposable path fixture first')
    sys.argv.append('--path-study')
    runpy.run_path(str(Path(__file__).with_name('iso-smoke.py')),run_name='__main__')
