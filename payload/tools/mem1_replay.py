"""Probe one stopped libogc2 heap in a disposable PPC emulator. See mem1-replay.md."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

RESERVE = 800 * 1024
BASE, END = 0x80000000, 0x81800000
SYMBOLS = {'_gm_', 'mparams', '__sysarena1hi', '__sysarena1lo', '__SDATA_START__',
           '_SDA2_BASE_', 'dlmalloc', 'dlmemalign', 'sbrk', '_sbrk_r', '__getreent',
           '__errno', '__libc_lock_acquire', '__libc_lock_release'}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def dol_sections(dol):
    header = struct.unpack_from('>57I', dol)
    return {header[i+18]: dol[header[i]:header[i]+header[36+i]]
            for i in range(18) if header[36+i]}


def elf_symbols(elf):
    fields = struct.unpack_from('>16s2H5I6H', elf)
    headers = [struct.unpack_from('>10I', elf, fields[6]+40*i) for i in range(fields[12])]
    for table in headers:
        if table[1] != 2:
            continue
        check(table[9] == 16 and table[6] < len(headers), 'Unexpected ELF symbol table')
        strings = headers[table[6]]
        names = elf[strings[4]:strings[4]+strings[5]]
        for off in range(table[4], table[4]+table[5], 16):
            start, addr, size = struct.unpack_from('>3I', elf, off)
            name = names[start:names.index(b'\0', start)].decode('ascii', 'replace')
            yield name, addr, size


def layout(elf, dol, boot_hash):
    """Match every initialized byte and BSS before trusting ELF symbol addresses."""
    from resource_provenance import validate_dol
    validate_dol(dol)
    check(hashlib.sha256(dol).hexdigest() == boot_hash, 'ISO boot DOL mismatch')
    bss, length, entry = struct.unpack_from('>3I', dol, 216)
    fields = struct.unpack_from('>16s2H5I6H', elf)
    check(fields[0][:7] == b'\x7fELF\x01\x02\x01' and fields[1:5] == (2, 20, 1, entry)
          and fields[9] == 32 and fields[11] == 40, 'Expected matching big-endian ELF32 PPC')
    loaded = dol_sections(dol)
    zero = []
    for i in range(fields[10]):
        kind, off, addr, _, size, memory, _, _ = struct.unpack_from('>8I', elf, fields[5]+32*i)
        if kind != 1:
            continue
        if size:
            data = loaded.pop(addr, b'')
            check(size <= len(data) < size+32 and data[:size] == elf[off:off+size]
                  and not any(data[size:]), 'ELF and DOL load sections differ')
        check(memory >= size, 'Invalid ELF segment')
        if memory > size:
            zero.append((addr+size, memory-size))
    check(not loaded and zero == [(bss, length)], 'Unmatched ELF/DOL sections or BSS')

    symbols = {}
    for name, addr, size in elf_symbols(elf):
        if name in SYMBOLS:
            check(name not in symbols and BASE <= addr < END, 'Ambiguous ELF symbol '+name)
            if name in ('_gm_', 'mparams'):
                check(size == (476 if name == '_gm_' else 24), 'Unexpected dlmalloc layout')
            symbols[name] = addr
    check(SYMBOLS == symbols.keys(), 'Missing ELF symbols '+repr(SYMBOLS-symbols.keys()))
    check(symbols['mparams'] == symbols['_gm_']+476 and
          symbols['__sysarena1lo'] == symbols['__sysarena1hi']+4, 'Unsupported libogc2 layout')
    return dict(schema=1, dol_sha256=boot_hash, elf_sha256=hashlib.sha256(elf).hexdigest(),
                symbols=symbols)


def capture(read, reg, spec):
    """Call on a paused debugger thread. No guest writes, resumes or function calls."""
    symbols = spec['symbols']
    r13 = reg(13)
    check(r13 == symbols['__SDATA_START__']+0x8000, 'Unexpected small data base')
    pieces = {}

    def save(addr, size):
        check(BASE <= addr < addr+size <= END, 'Out-of-range allocator address')
        data = read(addr, size)
        check(len(data) == size, 'Incomplete debugger read')
        pieces[hex(addr)] = data.hex()
        return struct.unpack('>'+str(size//4)+'I', data)

    gm = symbols['_gm_']
    hi, lo = save(symbols['__sysarena1hi'], 8)
    root = save(gm, 476+24)  # malloc_state and malloc_params
    least, dv, top = root[4:7]
    check(gm+500 <= least <= top < lo <= hi <= END and root[9] == root[119] != 0,
          'Uninitialized or inconsistent malloc state')
    check((top+8) % 32 == 0 and root[3] > 0 and top+root[3]+88 <= lo, 'Invalid top extent')
    check(save(top, 8)[1] == root[3]+1 and save(top+root[3], 8)[1] == 88,
          'Top header or terminal fence mismatch')

    # The designated victim is unlinked. Small bins have an in-state sentinel.
    # Large tree nodes also have two children, plus a ring of equal-sized nodes.
    pending = [(dv, False)]
    pending.extend((root[12+2*i], True) for i in range(32) if root[0] & (1 << i))
    pending.extend((root[76+i], True) for i in range(32) if root[1] & (1 << i))
    check(all(least <= addr < lo for addr, linked in pending if linked),
          'Active bin lacks a free node')
    seen = set()
    while pending:
        addr, linked = pending.pop()
        if not addr or gm <= addr < gm+476 or addr in seen:
            continue
        check(least <= addr < lo and (addr+8) % 32 == 0, 'Invalid free node')
        seen.add(addr)
        node = save(addr, 32)
        size = node[1] & ~7
        check(not node[1] & 2 and size and size % 32 == 0 and addr+size+8 <= lo,
              'Invalid free chunk')
        check(save(addr+size, 8)[0] == size, 'Free chunk footer mismatch')
        if linked:
            pending.extend((ptr, True) for ptr in node[2:6 if size >= 256 else 4])
    segment = root[115]
    while segment:
        check(least <= segment < lo and hex(segment) not in pieces, 'Bad segment chain')
        segment = save(segment, 16)[2]
    return dict(spec=spec, r13=r13, pieces=pieces)


def validate(snapshot, spec):
    check(snapshot.get('spec') == spec, 'Snapshot does not match the candidate')
    pieces = snapshot['pieces']

    def read(addr, size):
        check(hex(addr) in pieces, 'Missing allocator metadata')
        return bytes.fromhex(pieces[hex(addr)])

    rebuilt = capture(read, lambda _: snapshot['r13'], spec)
    check(snapshot == rebuilt, 'Unexpected bytes in sparse snapshot')


def replay(dol, spec, snapshot, operation, size, after=None):
    """Execute the candidate allocator in a fresh MEM1 mapping for each request."""
    validate(snapshot, spec)
    if after is not None:
        validate(after, spec)
    check(operation in ('malloc', 'memalign') and 0 < size <= END-BASE, 'Bad allocator request')
    import unicorn as uc
    from unicorn import ppc_const as ppc

    cpu = uc.Uc(uc.UC_ARCH_PPC, uc.UC_MODE_PPC32 | uc.UC_MODE_BIG_ENDIAN)
    cpu.mem_map(BASE, END-BASE)
    symbols = spec['symbols']
    for addr, data in dol_sections(dol).items():
        cpu.mem_write(addr, data)
    for addr, data in snapshot['pieces'].items():
        cpu.mem_write(int(addr, 16), bytes.fromhex(data))

    # A single isolated thread needs no locks. Redirect errno to private low
    # memory. dlmalloc, dlmemalign, sbrk and the arena code run unmodified.
    for name in ('__getreent', '__errno'):
        cpu.mem_write(symbols[name], bytes.fromhex('3c608000606300fc4e800020'))
    for name in ('__libc_lock_acquire', '__libc_lock_release'):
        cpu.mem_write(symbols[name], bytes.fromhex('386000004e800020'))

    # Fail closed if this allocator needs any other original heap bytes.
    pieces = snapshot['pieces']
    least = struct.unpack_from('>I', bytes.fromhex(pieces[hex(symbols['_gm_'])]), 16)[0]
    known = [(int(key, 16), int(key, 16)+len(data)//2) for key, data in pieces.items()]
    missing = []

    def memory(machine, access, addr, length, value, context):
        if access == uc.UC_MEM_WRITE:
            known.append((addr, addr+length))
        elif not any(start <= addr and addr+length <= end for start, end in known):
            missing.append(hex(addr))
            machine.emu_stop()

    cpu.hook_add(uc.UC_HOOK_MEM_READ | uc.UC_HOOK_MEM_WRITE, memory, begin=least, end=END-1)
    cpu.reg_write(ppc.UC_PPC_REG_1, BASE+0x2f00)
    cpu.reg_write(ppc.UC_PPC_REG_2, symbols['_SDA2_BASE_'])
    cpu.reg_write(ppc.UC_PPC_REG_13, snapshot['r13'])
    cpu.reg_write(ppc.UC_PPC_REG_3, size if operation == 'malloc' else 32)
    cpu.reg_write(ppc.UC_PPC_REG_4, size)
    stop = BASE+0x40
    cpu.reg_write(ppc.UC_PPC_REG_LR, stop)
    cpu.emu_start(symbols['dl'+operation], stop, count=1000000)
    check(not missing, 'Allocator needed uncaptured bytes at '+repr(missing))
    check(cpu.reg_read(ppc.UC_PPC_REG_PC) == stop, 'Allocator did not return')
    addr = cpu.reg_read(ppc.UC_PPC_REG_3)
    lo = int.from_bytes(cpu.mem_read(symbols['__sysarena1lo'], 4), 'big')
    check(least <= addr and addr+size <= lo <= END and addr % 32 == 0, 'No aligned allocation')
    header = int.from_bytes(cpu.mem_read(addr-4, 4), 'big')
    check(header & 2 and (header & ~7) >= size+8, 'Invalid allocated chunk')
    if after is not None:
        for key, expected in after['pieces'].items():
            check(cpu.mem_read(int(key, 16), len(expected)//2).hex() == expected,
                  'Post-allocation metadata mismatch at '+key)
    return addr


def main():
    from external_observer import boot_hash
    from resource_provenance import json_bytes
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--elf', type=Path, required=True)
    parser.add_argument('--dol', type=Path, required=True)
    parser.add_argument('--iso', type=Path, required=True)
    parser.add_argument('--prepare', type=Path, help='Write a debugger layout only')
    parser.add_argument('--handoff', type=Path, help='Replay the output of mem1_handoff.py')
    parser.add_argument('--observed', action='append', nargs=5,
                        metavar=('BEFORE', 'OP', 'BYTES', 'RETURNED', 'AFTER'))
    parser.add_argument('--probe', type=Path, action='append')
    args = parser.parse_args()
    dol = args.dol.read_bytes()
    elf = args.elf.read_bytes()
    if args.handoff:
        from mem1_handoff import prepare
        check(not args.prepare and not args.observed and not args.probe, 'Use one replay mode')
        plan = prepare(elf, dol, args.iso)
        spec = plan['spec']
        record = json_bytes((args.handoff/'handoff.json').read_bytes())
        check(record.get('plan') == plan and plan['updater_bytes'] < record['stage_bytes'],
              'Mismatched handoff candidate or request')
        args.probe = [args.handoff/(name+'.json') for name in
                      ('title', 'request', 'staged', 'reserve', 'proven')]
        _, request, staged, reserve, proven = map(str, args.probe)
        args.observed = [(request, 'malloc', str(record['stage_bytes']), record['stage'], staged),
                         (reserve, 'memalign', str(RESERVE), record['reserve'], proven)]
    else:
        spec = layout(elf, dol, boot_hash(args.iso))
    if args.prepare:
        check(not args.observed and not args.probe, 'Separate preparation and replay')
        args.prepare.write_text(json.dumps(spec, indent=2))
        return
    check(args.observed and args.probe, 'Require observed allocations and probe snapshots')
    report = dict(dol_sha256=spec['dol_sha256'], elf_sha256=spec['elf_sha256'],
                  scope='individual checkpoints only', observed=[], probes=[])
    for before, op, size, expected, after in args.observed:
        addr = replay(dol, spec, json_bytes(Path(before).read_bytes()), op, int(size, 0),
                      json_bytes(Path(after).read_bytes()))
        check(addr == int(expected, 0), 'Observed allocation address mismatch')
        report['observed'].append(dict(before=before, after=after, operation=op,
                                       bytes=int(size, 0), returned=hex(addr)))
    for path in args.probe:
        addr = replay(dol, spec, json_bytes(path.read_bytes()), 'memalign', RESERVE)
        report['probes'].append(dict(snapshot=str(path), bytes=RESERVE, returned=hex(addr)))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
