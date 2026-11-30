"""Record a diagnostic source rebuild, separately from official package provenance."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


binary = Path('/stage/usr/games/dolphin-emu-nogui')
notes = output('readelf', '--notes', str(binary))
build_id = re.search(r'Build ID: ([a-f0-9]+)', notes)
if build_id is None:
    raise RuntimeError('The diagnostic executable must have a build ID')
if '__asan_init' not in output('nm', '-D', str(binary)):
    raise RuntimeError('The diagnostic executable must link AddressSanitizer')
symbols = Path('/usr/lib/debug/.build-id') / build_id[1][:2] / (build_id[1][2:] + '.debug')
target = Path('/stage') / symbols.relative_to('/')
target.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile('/build/dolphin/dolphin-emu-nogui.debug', target)
debug_link = Path('/stage/usr/lib/debug/usr/games/dolphin-emu-nogui.debug')
debug_link.parent.mkdir(parents=True, exist_ok=True)
debug_link.symlink_to(symbols)

source = Path('/src/dolphin')
patch_names = (source / '.pc/applied-patches').read_text().splitlines()
archives = []
for path in sorted(Path('/src/archives').iterdir()):
    archives.append({
        'name': path.name,
        'url': 'https://snapshot.debian.org/archive/debian/' + os.environ['ANIMALTOWN_DEBIAN_SNAPSHOT']
               + '/pool/main/d/dolphin-emu/' + path.name,
        'sha256': sha(path),
    })
report = {
    'schema': 2,
    'buildKind': 'source-address-sanitizer',
    'diagnosticOnly': True,
    'debianSnapshot': os.environ['ANIMALTOWN_DEBIAN_SNAPSHOT'],
    'baseImage': 'debian:forky-slim@sha256:d337dc50fa1d5493005d8356c64244e64ec221f72204033e93a62845f2358b05',
    'sourcePackageVersion': os.environ['ANIMALTOWN_DOLPHIN_SOURCE_VERSION'],
    'sourceArchives': archives,
    'appliedPatches': [{'name': name, 'sha256': sha(source / 'debian/patches' / name)} for name in patch_names],
    'upstreamTag': '2609b',
    'upstreamCommit': '3a5b3743b18da3e8f04cbc44f20dc50fbd3a9ef3',
    'compiler': {'cc': output('gcc', '--version').splitlines()[0],
                 'cxx': output('g++', '--version').splitlines()[0],
                 'linker': output('ld', '--version').splitlines()[0]},
    'flags': {'c': os.environ['ANIMALTOWN_ASAN_C_FLAGS'],
              'cxx': os.environ['ANIMALTOWN_ASAN_C_FLAGS'],
              'executableLinker': os.environ['ANIMALTOWN_ASAN_LINK_FLAGS'],
              'cmake': Path('/build/dolphin/arguments.txt').read_text().splitlines()},
    'asanOptions': os.environ['ANIMALTOWN_ASAN_OPTIONS'],
    'headlessVersion': output(str(binary), '--version'),
    'headlessSha256': sha(binary),
    'headlessBuildId': build_id[1],
    'matchingSymbols': str(symbols),
    'matchingSymbolsSha256': sha(target),
}
Path('/stage/usr/local/share/animaltown/dolphin-package.json').write_text(
    json.dumps(report, indent=2, sort_keys=True) + '\n')
shutil.copyfile('/build/dolphin/CMakeCache.txt', '/stage/usr/local/share/animaltown/dolphin-asan-cmake-cache.txt')
