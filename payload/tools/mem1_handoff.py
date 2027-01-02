"""Read-only Dolphin launch checkpoints for mem1_replay.py. See mem1-replay.md."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import socket
import struct
import time

from mem1_replay import RESERVE, capture, check, dol_sections, elf_symbols, layout


def at(sections, addr, size):
    for base, data in sections.items():
        if base <= addr and addr+size <= base+len(data):
            return data[addr-base:addr-base+size]
    raise ValueError('Address outside initialized DOL sections')


def calls(sections, caller, target):
    """Addresses of PPC relative branch-and-link instructions to one callee."""
    start, size = caller
    body = at(sections, start, size)
    result = []
    for offset in range(0, size, 4):
        word, = struct.unpack_from('>I', body, offset)
        if word & 0xfc000003 == 0x48000001:
            displacement = ((word & 0x03fffffc) ^ 0x02000000)-0x02000000
            if start+offset+displacement == target:
                result.append(start+offset)
    return result


def launch_sites(elf, dol):
    sections = dol_sections(dol)
    symbols = [(name, addr, size) for name, addr, size in elf_symbols(elf) if size]

    def unique(values, name):
        check(len(values) == 1, 'Expected exactly one '+name)
        return values[0]

    def function(prefix):
        return unique([(addr, size) for name, addr, size in symbols
                       if name == prefix or name.startswith(prefix+'.') or
                       prefix.endswith('_') and name.startswith(prefix)], prefix)

    def call(caller, name):
        return unique(calls(sections, caller, function(name)[0]), 'call to '+name)

    menu = function('dnd_value_AnimalTown_GameCube_TitleScreen_RunMenu_')
    loader = function('dnd_dol_begin')
    wrapper = function('animaltown_memory_malloc')
    reserve = function('dlmemalign')[0]
    checks = calls(sections, wrapper, reserve) or calls(sections, loader, reserve)
    if not checks:
        checks = calls(sections, function('confirm_reserve'), reserve)
    return dict(title=call(menu, 'dnd_value_DolphinDotNet_GameCube_Dolphin_Input_Controller_GetState_'),
                launch=call(loader, 'animaltown_memory_malloc'),
                allocation=call(wrapper, 'dlmalloc'), reserve=unique(checks, 'reserve check'))


def disc_files(iso):
    """Only take the two updater inputs from AnimalTown's flat disc filesystem."""
    result = {}
    with Path(iso).open('rb') as image:
        image.seek(0x424)
        offset, size = struct.unpack('>II', image.read(8))
        check(12 <= size <= 1024*1024, 'Invalid disc directory size')
        image.seek(offset)
        table = image.read(size)
        root, parent, count = struct.unpack_from('>III', table)
        check(root == 0x01000000 and parent == 0 and 1 < count <= 1024 and count*12 <= len(table),
              'Unexpected disc directory')
        for index in range(1, count):
            name, pos, length = struct.unpack_from('>III', table, index*12)
            start = count*12+name
            check(start < len(table), 'Expected a flat disc')
            label = table[start:table.index(b'\0', start)]
            if label in (b'animal-town-updater.dol', b'version.md'):
                check(label not in result and pos >= offset+size and 0 < length <= 24*1024*1024,
                      'Invalid updater input')
                image.seek(pos)
                result[label] = image.read(length)
                check(len(result[label]) == length, 'Truncated updater input')
    check(len(result) == 2, 'Missing updater or version')
    return result[b'animal-town-updater.dol'], result[b'version.md'].strip()


def prepare(elf, dol, iso):
    from external_observer import boot_hash
    from resource_provenance import validate_dol
    spec = layout(elf, dol, boot_hash(iso))
    sites = launch_sites(elf, dol)
    updater, version = disc_files(iso)
    validate_dol(updater)
    entry, = struct.unpack_from('>I', updater, 224)
    check(re.fullmatch(rb'\d+\.\d+\.\d+(?:[+.][0-9A-Fa-f]{12}|\.[0-9A-Fa-f]{40})?', version),
          'Unexpected disc version')
    return dict(spec=spec, sites=sites, version=version.decode('ascii'), entry=entry,
                updater_bytes=len(updater), updater_sha256=hashlib.sha256(updater).hexdigest(),
                title_code=at(dol_sections(dol), sites['title'], 32).hex(),
                entry_code=at(dol_sections(updater), entry+64, 64).hex())


def trace(plan, output, stop, read, reg):
    """Observe a successful first attempt. The caller supplies normal controller input."""
    output = Path(output)
    sites = plan['sites']

    def save(name):
        data = capture(read, reg, plan['spec'])
        with (output/(name+'.json')).open('x') as stream:
            json.dump(data, stream)

    stop(sites['title'], 'title')
    check(read(sites['title'], 32).hex() == plan['title_code'], 'Unexpected title code')
    save('title')
    stop(sites['launch'], 'updater staging')
    size = reg(3)
    check(plan['updater_bytes'] < size <= 24*1024*1024, 'Unexpected staging request')
    stop(sites['allocation'], 'malloc')
    check(reg(3) == size, 'Stage size changed')
    save('request')
    stop(sites['allocation']+4, 'malloc returned')
    stage = reg(3)
    check(stage and stage % 32 == 0, 'Stage allocation failed')
    save('staged')
    stop(sites['reserve'], 'memalign')
    check(reg(3) == 32 and reg(4) == RESERVE, 'Missing aligned reserve check')
    save('reserve')
    stop(sites['reserve']+4, 'memalign returned')
    spare = reg(3)
    check(spare and spare % 32 == 0, 'Reserve allocation failed')
    save('proven')
    stop(plan['entry'], 'updater entry')
    check(read(plan['entry']+64, 64).hex() == plan['entry_code'], 'Unexpected updater code')
    marker, address, length = struct.unpack('>III', read(plan['entry']+8, 12))
    check(marker == 0x5f617267 and 2 <= length <= 4096, 'Missing updater arguments')
    expected = b'dvd:/animal-town-updater.dol\0--animaltown-update=3\0'+plan['version'].encode()+b'\0'
    check(length == len(expected) and read(address, length) == expected, 'Updater launch arguments differ from disc')
    result = dict(plan=plan, stage_bytes=size, stage=hex(stage), reserve=hex(spare))
    with (output/'handoff.json').open('x') as stream:
        json.dump(result, stream, indent=2)
    return result


class Dolphin:
    """Small subset of the local Dolphin GDB remote protocol. No guest writes."""
    def __init__(self, connection, timeout):
        self.socket = connection
        self.stream = connection.makefile('rb')
        self.timeout = timeout

    def command(self, command):
        payload = command.encode('ascii')
        self.socket.sendall(b'$'+payload+b'#'+f'{sum(payload)&255:02x}'.encode('ascii'))
        end = time.monotonic()+self.timeout

        def byte():
            self.socket.settimeout(max(.01, end-time.monotonic()))
            data = self.stream.read(1)
            check(data and time.monotonic() <= end, 'Incomplete GDB reply')
            return data

        first = byte()
        if first == b'+':
            first = byte()
        check(first == b'$', 'Unexpected GDB framing')
        data = bytearray()
        while (item := byte()) != b'#':
            check(len(data) < 8192, 'Oversized GDB reply')
            data.extend(item)
        check(int(byte()+byte(), 16) == sum(data)&255, 'Bad GDB checksum')
        self.socket.sendall(b'+')
        return data.decode('ascii')

    def read(self, addr, size):
        data = bytes.fromhex(self.command(f'm{addr:x},{size:x}'))
        check(len(data) == size, 'Truncated debugger read')
        return data

    def reg(self, index):
        return int(self.command('g')[8*index:8*index+8], 16)

    def stop(self, pc, label):
        check(self.command(f'Z0,{pc:x},4') == 'OK', 'Breakpoint rejected')
        reply = self.command('c')
        check(self.command(f'z0,{pc:x},4') == 'OK', 'Could not remove breakpoint')
        match = re.fullmatch(r'T[0-9a-fA-F]{2}40:([0-9a-fA-F]{8});.*', reply)
        check(match and int(match.group(1), 16) == pc, 'Unexpected debugger stop')
        print(label, hex(pc), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('elf', 'dol', 'iso', 'output'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--timeout', type=int, default=420)
    args = parser.parse_args()
    plan = prepare(args.elf.read_bytes(), args.dol.read_bytes(), args.iso)
    args.output.mkdir(parents=True, exist_ok=False)
    with socket.create_connection(('127.0.0.1', args.port), timeout=10) as conn:
        debugger = Dolphin(conn, args.timeout)
        result = trace(plan, args.output, debugger.stop, debugger.read, debugger.reg)
        print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
