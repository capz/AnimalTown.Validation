"""Controlled host fixtures. No console files, executable guest code or Unicorn required."""
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest

import mem1_handoff as handoff
import mem1_replay as replay


def fixture():
    entry, bss = 0x80003100, 0x80004000
    symbols = {key: entry+4*i for i, key in enumerate(sorted(replay.SYMBOLS))}
    symbols.update(_gm_=bss, mparams=bss+476, __sysarena1hi=bss+512,
                   __sysarena1lo=bss+516, __SDATA_START__=bss)
    strings, table = bytearray(b'\0'), bytearray(16)
    for name, addr in symbols.items():
        size = {'_gm_': 476, 'mparams': 24}.get(name, 4)
        table.extend(struct.pack('>3I4x', len(strings), addr, size))
        strings.extend(name.encode()+b'\0')
    elf = bytearray(384)
    struct.pack_into('>16s2H5I6H', elf, 0, b'\x7fELF\x01\x02\x01', 2, 20, 1, entry,
                     52, 116, 0, 52, 32, 2, 40, 3, 0)
    struct.pack_into('>8I', elf, 52, 1, 256, entry, entry, 128, 128, 5, 32)
    struct.pack_into('>8I', elf, 84, 1, 0, bss, bss, 0, 1024, 6, 32)
    struct.pack_into('>10I', elf, 156, 0, 3, 0, 0, 384, len(strings), 0, 0, 1, 0)
    struct.pack_into('>10I', elf, 196, 0, 2, 0, 0, 384+len(strings), len(table), 1, 0, 4, 16)
    dol = bytearray(384)
    struct.pack_into('>I', dol, 0, 256)
    struct.pack_into('>I', dol, 72, entry)
    struct.pack_into('>I', dol, 144, 128)
    struct.pack_into('>3I', dol, 216, bss, 1024, entry)
    return bytes(elf+strings+table), bytes(dol), hashlib.sha256(dol).hexdigest()


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.spec = replay.layout(*fixture())
        gm = self.spec['symbols']['_gm_']
        low, top, lo = 0x80800000, 0x80900018, 0x80a00000
        self.dv, self.small, self.tree = low+24, low+120, low+248
        root = [0]*125
        root[:7] = [16, 1, 32, lo-top-88, low, self.dv, top]
        root[9] = root[119] = 1234
        root[20] = root[21] = self.small
        root[76] = self.tree
        root[113:115] = [low, lo-low]
        self.memory = {
            gm: root, gm+512: [0x81700000, lo],
            top: [0, root[3]+1], top+root[3]: [0, 88],
            self.dv: [0, 33, 99, 99, 0, 0, 0, 0], self.dv+32: [32, 66],
            self.small: [0, 33, gm+72, gm+72, 0, 0, 0, 0], self.small+32: [32, 98],
            self.tree: [0, 257, self.tree, self.tree, 0, 0, gm+304, 0],
            self.tree+256: [256, 66]}

    def snapshot(self):
        def read(addr, size):
            return struct.pack('>'+str(size//4)+'I', *self.memory[addr])
        return replay.capture(read, lambda _: 0x8000c000, self.spec)

    def test_walks_each_node_once_and_ignores_unlinked_payload(self):
        snap = self.snapshot()
        self.assertEqual(set(snap['pieces']), {hex(addr) for addr in self.memory})
        replay.validate(snap, self.spec)

    def test_rejects_mismatched_images(self):
        elf, dol, digest = fixture()
        with self.assertRaisesRegex(ValueError, 'ISO'):
            replay.layout(elf, dol, '0'*64)
        with self.assertRaisesRegex(ValueError, 'load sections'):
            replay.layout(elf[:256]+b'x'+elf[257:], dol, digest)
        with self.assertRaisesRegex(ValueError, 'BSS'):
            replay.layout(elf[:104]+struct.pack('>I', 2048)+elf[108:], dol, digest)

    def test_rejects_wrong_candidate_and_missing_or_extra_heap_data(self):
        snap = self.snapshot()
        with self.assertRaisesRegex(ValueError, 'candidate'):
            replay.validate(snap, dict(self.spec, elf_sha256='0'*64))
        snap['pieces']['0x81000000'] = '00'
        with self.assertRaisesRegex(ValueError, 'Unexpected bytes'):
            replay.validate(snap, self.spec)
        snap = self.snapshot()
        del snap['pieces'][hex(self.tree)]
        with self.assertRaisesRegex(ValueError, 'Missing allocator'):
            replay.validate(snap, self.spec)

    def test_rejects_bad_footer_or_out_of_range_tree_child(self):
        self.memory[self.small+32][0] = 0
        with self.assertRaisesRegex(ValueError, 'footer'):
            self.snapshot()
        self.memory[self.small+32][0] = 32
        self.memory[self.tree][4] = 0x81800000
        with self.assertRaisesRegex(ValueError, 'free node'):
            self.snapshot()

    def test_only_linked_relative_calls_to_the_selected_target_are_counted(self):
        body = struct.pack('>4I', 0x48000011, 0x4800000c, 0x4800000b, 0x4bfffff5)
        sections = {100: body}
        self.assertEqual(handoff.calls(sections, (100, 16), 116), [100])
        self.assertEqual(handoff.calls(sections, (100, 16), 100), [112])

    def test_external_handoff_requires_matching_arguments(self):
        sites = dict(title=100, launch=200, allocation=300, reserve=400)
        plan = dict(spec=self.spec, sites=sites, version='1.2.3', entry=500, updater_bytes=4096,
                    title_code='11'*32, entry_code='22'*64)
        arguments = b'dvd:/animal-town-updater.dol\0--animaltown-update=3\x001.2.3\0'
        extra = {100: b'\x11'*32, 564: b'\x22'*64, 508: struct.pack('>III', 0x5f617267, 600,
                                                                         len(arguments)),
                 600: arguments}
        stops = []

        def read(addr, size):
            if addr in extra:
                return extra[addr]
            return struct.pack('>'+str(size//4)+'I', *self.memory[addr])

        def reg(index):
            if index == 13:
                return 0x8000c000
            return {200: (8192,), 300: (8192,), 304: (0x80800200,), 400: (32, replay.RESERVE),
                    404: (0x80808000,)}[stops[-1]][index-3]

        def run(path):
            return handoff.trace(plan, path, lambda pc, label: stops.append(pc), read, reg)

        with tempfile.TemporaryDirectory() as output:
            result = run(output)
            self.assertEqual(stops, [100, 200, 300, 304, 400, 404, 500])
            self.assertEqual(result['stage_bytes'], 8192)
            for name in ('title', 'request', 'staged', 'reserve', 'proven'):
                replay.validate(json.loads((Path(output)/(name+'.json')).read_text()), self.spec)
        extra[600] = arguments.replace(b'1.2.3', b'0.0.0')
        with tempfile.TemporaryDirectory() as output:
            with self.assertRaisesRegex(ValueError, 'launch arguments'):
                run(output)
            self.assertFalse((Path(output)/'handoff.json').exists())


if __name__ == '__main__':
    unittest.main()
