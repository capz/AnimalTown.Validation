"""Check emulator DNS, native failure handling and committed card extraction."""
from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO
import ast
import importlib.util
import json
import os
import tempfile
from types import SimpleNamespace
import struct
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from dolphin_network import DNS_SERVER, online_core_settings, probe


class DolphinNetworkChecks(unittest.TestCase):
    def test_resolver_matches_console_sdk_default(self):
        self.assertEqual(DNS_SERVER, '8.8.8.8')
        self.assertIn(f'BBA_BUILTIN_DNS = {DNS_SERVER}', online_core_settings())
        self.assertIn('SerialPort1 = 12', online_core_settings())

    def run_probe(self, reply):
        udp = MagicMock()
        udp.__enter__.return_value = udp
        udp.recv.return_value = reply
        with patch('dolphin_network.socket.socket', return_value=udp), patch('dolphin_network.secrets.randbits', return_value=42), redirect_stdout(StringIO()):
            probe('online.example', timeout=3)
        return udp

    def test_uses_exact_resolver_and_bounded_query(self):
        udp = self.run_probe(struct.pack('!6H', 42, 0x8180, 1, 2, 0, 0))
        udp.connect.assert_called_once_with((DNS_SERVER, 53))
        udp.settimeout.assert_called_once_with(3)
        self.assertEqual(udp.send.call_args.args[0], struct.pack('!6H', 42, 0x0100, 1, 0, 0, 0) + b'\x06online\x07example\0\0\1\0\1')

    def test_accepts_authoritative_answers(self):
        self.run_probe(struct.pack('!6H', 42, 0x8580, 1, 1, 0, 0))

    def test_rejects_incomplete_mismatched_negative_and_truncated_answers(self):
        for reply in (b'', struct.pack('!6H', 41, 0x8180, 1, 1, 0, 0),
                      struct.pack('!6H', 42, 0x8183, 1, 0, 0, 0),
                      struct.pack('!6H', 42, 0x8380, 1, 1, 0, 0),
                      struct.pack('!6H', 42, 0x0100, 1, 1, 0, 0),
                      struct.pack('!6H', 42, 0x8180, 1, 0, 0, 0)):
            with self.subTest(reply=reply), self.assertRaises(RuntimeError):
                self.run_probe(reply)

    def test_invalid_names_do_not_open_a_socket(self):
        with patch('dolphin_network.socket.socket') as opening:
            for host in ('', 'a..example', 'https://example', 'a' * 64 + '.example', 'é.example'):
                with self.subTest(host=host), self.assertRaises(ValueError):
                    probe(host)
            opening.assert_not_called()



class OnlineFailureCaptureChecks(unittest.TestCase):
    def test_native_errors_stop_before_automatic_confirmation(self):
        driver_path = Path(__file__).resolve().parents[1] / 'tools' / 'online-play-smoke.py'
        spec = importlib.util.spec_from_file_location('online_play_driver', driver_path)
        driver = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(driver)
        for phase in ('LINK', 'FLOW'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                pressed, captured = [], []
                reader, writer = os.pipe()
                context = {
                    'root': root, 'user': root / 'user',
                    '__file__': str(driver_path.with_name('iso-smoke.py')),
                    'controller': writer,
                    'p': SimpleNamespace(poll=lambda: None),
                    'check_runtime_failure': lambda: None,
                    'runtime_log_text': lambda: 'ANIMALTOWN ONLINE ' + phase + ' FAILED io',
                    'screenshot': captured.append,
                    'press_presented': lambda button, clock: pressed.append(button),
                    'wait_profiles': lambda: None,
                    'committed_card_sequence': lambda path: 7,
                }
                try:
                    clock_module = SimpleNamespace(AviGuestClock=lambda *args, **kwargs: object())
                    with patch.object(sys, 'argv', ['iso-smoke.py', 'disc', directory, '--online-play-fixture', directory]), patch.object(sys, 'path', list(sys.path)), patch.dict(sys.modules, {'avi_guest_clock': clock_module}), patch('external_observer.Observer', return_value=SimpleNamespace(frames=lambda:[])), redirect_stdout(StringIO()):
                        with self.assertRaisesRegex(AssertionError, 'Native online operation failed'):
                            driver.run(context)
                    self.assertEqual(pressed, ['A', 'A'])
                    self.assertEqual(captured, ['online-play-' + phase.lower() + '-failure.png'])
                    self.assertFalse(json.loads((root / 'online-play-report.json').read_text())['passed'])
                    self.assertEqual(os.read(reader, 64), b'SET MAIN 0.5 0.5\n')
                finally:
                    os.close(reader)
                    os.close(writer)



    def run_return_failure(self, repeated):
        driver_path = Path(__file__).resolve().parents[1] / 'tools' / 'online-play-smoke.py'
        spec = importlib.util.spec_from_file_location('online_return_driver', driver_path)
        driver = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(driver)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pressed, captured = [], []
            reader, writer = os.pipe()
            reads = 0
            def log():
                nonlocal reads
                reads += 1
                if repeated:
                    return ('ANIMALTOWN ONLINE RETURN FAILED SocketException\n' *
                            max(1, len(pressed) - 1))
                # Keep observing the same failure before a separate fatal
                # error ends the fixture. It must trigger just one retry.
                return ('ANIMALTOWN ONLINE RETURN FAILED SocketException\n' +
                        ('ANIMALTOWN ONLINE FLOW FAILED io' if reads > 7 else ''))
            context = {
                'root': root, 'user': root / 'user',
                '__file__': str(driver_path.with_name('iso-smoke.py')),
                'controller': writer,
                'p': SimpleNamespace(poll=lambda: None),
                'check_runtime_failure': lambda: None,
                'runtime_log_text': log,
                'screenshot': captured.append,
                'press_presented': lambda button, clock: pressed.append(button),
                'wait_profiles': lambda: None,
                'committed_card_sequence': lambda path: 7,
            }
            try:
                clock_module = SimpleNamespace(AviGuestClock=lambda *args, **kwargs: object())
                with patch.object(sys, 'argv', ['iso-smoke.py', 'disc', directory, '--online-play-fixture', directory]), patch.object(sys, 'path', list(sys.path)), patch.dict(sys.modules, {'avi_guest_clock': clock_module}), patch('external_observer.Observer', return_value=SimpleNamespace(frames=lambda:[])), patch.object(driver.time, 'sleep', lambda seconds: None), redirect_stdout(StringIO()):
                    with self.assertRaisesRegex(AssertionError, 'Native online operation failed'):
                        driver.run(context)
                report = json.loads((root / 'online-play-report.json').read_text())
                self.assertFalse(report['passed'])
                self.assertEqual(os.read(reader, 64), b'SET MAIN 0.5 0.5\n')
                return pressed, captured, report
            finally:
                os.close(reader)
                os.close(writer)

    def test_return_recovery_is_bounded_and_preserves_failure_report(self):
        pressed, captured, report = self.run_return_failure(repeated=True)
        self.assertEqual(pressed, ['A', 'A', 'A', 'A'])
        self.assertEqual(report['return_retries'], 2)
        self.assertEqual(captured, ['online-play-return-retry-1.png',
                                   'online-play-return-retry-2.png',
                                   'online-play-return-failure.png'])

    def test_repeated_observation_of_one_return_error_retries_once(self):
        pressed, captured, report = self.run_return_failure(repeated=False)
        self.assertEqual(pressed, ['A', 'A', 'A'])
        self.assertEqual(report['return_retries'], 1)
        self.assertEqual(captured, ['online-play-return-retry-1.png',
                                   'online-play-flow-failure.png'])



class OnlineCardExtractionChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Load the production parsers without starting Dolphin or touching a
        # user's card. Exercise real directory/BAT and DTR1 checksum selection.
        source = Path(__file__).resolve().parents[1] / 'tools' / 'iso-smoke.py'
        parsed = ast.parse(source.read_text())
        definitions = [node for node in parsed.body if isinstance(node, ast.FunctionDef)
                       and node.name in ('archive_records', 'options_card_files', 'card_dev_config',
                                          'debug_visibility', 'set_debug_visibility', 'title_menu_row',
                                          'fill_matches', 'color_count', 'title_menu_signature',
                                          'title_bounds', 'testing_menu_options', 'testing_menu_row')]
        namespace = {'__file__':str(source), 'Path':Path}
        exec(compile(ast.Module(body=definitions, type_ignores=[]), str(source), 'exec'), namespace)
        cls.extract = staticmethod(namespace['options_card_files'])
        cls.driver = namespace

    @staticmethod
    def hash_bytes(data):
        value = 2166136261
        for byte in data:
            value = ((value ^ byte) * 16777619) & 0xffffffff
        return value

    def archive(self):
        block = 8192
        payload = bytearray(6 * block)
        struct.pack_into('<8I', payload, 0, 0x31525444, 1, 7, 6,
                         0x32435241, 4, 0, 2)
        name, value = b'AT-Town0', b'published town'
        payload[32:32 + len(name)] = name
        struct.pack_into('<4I', payload, 64, 2, 0, len(value), self.hash_bytes(value))
        payload[2 * block:2 * block + len(value)] = value
        struct.pack_into('<I', payload, block - 4, self.hash_bytes(payload[:block - 4]))
        return bytes(payload)

    @staticmethod
    def card(files):
        sector = 8192
        card = bytearray(64 * sector)
        directory = bytearray(b'\xff' * sector)
        bat = bytearray(sector)
        cursor = 5
        for index, (name, payload) in enumerate(files.items()):
            data = bytearray(96)
            data[:8] = b'DNDSAVE1'
            struct.pack_into('>II', data, 8, len(payload), 96)
            if name == 'AnimalTown':
                data[16:24] = b'DNDREC01'
            data.extend(payload)
            count = (len(data) + sector - 1) // sector
            data.extend(bytes(count * sector - len(data)))
            at = index * 64
            directory[at:at + 6] = b'AMTE01'
            encoded = name.encode('ascii')
            directory[at + 8:at + 40] = encoded + bytes(32 - len(encoded))
            struct.pack_into('>HH', directory, at + 54, cursor, count)
            for part in range(count):
                struct.pack_into('>H', bat, 10 + (cursor + part - 5) * 2,
                                 65535 if part == count - 1 else cursor + part + 1)
            card[cursor * sector:(cursor + count) * sector] = data
            cursor += count

        def checksums(data, start, end):
            words = struct.unpack('>' + str((end - start) // 2) + 'H', data[start:end])
            sums = (sum(words) & 65535, sum(word ^ 65535 for word in words) & 65535)
            return tuple(0 if value == 65535 else value for value in sums)

        for number in (1, 2):
            struct.pack_into('>H', directory, 0x1ffa, number)
            struct.pack_into('>HH', directory, 0x1ffc, *checksums(directory, 0, 0x1ffc))
            card[number * sector:(number + 1) * sector] = directory
        for number in (3, 4):
            struct.pack_into('>H', bat, 4, number - 2)
            struct.pack_into('>HH', bat, 0, *checksums(bat, 4, sector))
            card[number * sector:(number + 1) * sector] = bat
        return card

    def extract_files(self, files):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'MemoryCardA.USA.raw'
            path.write_bytes(self.card(files))
            return self.extract(path)

    def test_published_debug_versions(self):
        def read(data):
            with tempfile.TemporaryDirectory() as work:
                path = Path(work)/'MemoryCardA.USA.raw'
                path.write_bytes(self.card({'AnimalTown-Debug': data}))
                return self.driver['card_dev_config'](path)

        def seal(data):
            return bytes(data) + struct.pack('<I', self.hash_bytes(data))

        for version in range(1,16):
            size = 32 if version == 1 else 36 if version < 6 else 40 if version < 9 else 44 if version < 13 else 48
            data = bytearray(size)
            data[:4] = b'ATD' + bytes([version])
            data[4] = data[25] = 1
            if version >= 6:data[37] = 3
            if version >= 14:data[45] = 3
            if version >= 15:data[46] = 1
            record = read(seal(data))
            self.assertEqual(record['version'],version)
            self.assertEqual(record['mem1_enabled'],version < 15)
            self.assertEqual(record['texture_preload'],3 if version >= 14 else 0)
            for slot in (4,25,37,45,46):
                if slot >= size:continue
                invalid = data.copy()
                invalid[slot] += 1
                with self.assertRaises(AssertionError):read(seal(invalid))
            with self.assertRaises(AssertionError):read(seal(data)[:-1])
            with self.assertRaises(AssertionError):read(seal(data)[:-1]+bytes([seal(data)[-1]^1]))

    def test_live_debug_gesture_is_observed_in_this_boot(self):
        class Observation:
            def __init__(self):self.rows = [{'visible':False}]
            def events(self):return self.rows
            def wait(self,kind,after,seconds):
                if kind != 'debug_visibility' or not self.rows[after:]:raise AssertionError('No fresh observation')
                return self.rows[-1]
        observation = Observation()
        pressed = []
        def press(button):
            pressed.append(button)
            if len(pressed) == 3:observation.rows.append({'visible':True})
        with patch.dict(self.driver, iso=observation, press=press):
            self.driver['set_debug_visibility'](True)
            self.driver['set_debug_visibility'](True)
            self.assertEqual(pressed,['Z']*3)
            with self.assertRaisesRegex(AssertionError,'No fresh'):self.driver['set_debug_visibility'](False)
            observation.rows.append({'visible':1})
            with self.assertRaisesRegex(AssertionError,'Missing live'):self.driver['debug_visibility']()

    def test_title_signature_needs_artwork_above_the_focused_ribbon(self):
        image = bytearray(800*600*3)
        def fill(x,y,w,h,rgb):
            line = bytes(rgb)*w
            for row in range(y,y+h):
                i = (row*800+x)*3
                image[i:i+len(line)] = line
        fill(28,0,584,480,(149,198,186))
        fill(115,255,410,120,(255,245,221))
        fill(156,295,328,34,(53,105,84))
        matches = self.driver['title_menu_signature']
        self.assertFalse(matches(image))
        fill(220,310,200,50,(212,123,45))
        self.assertFalse(matches(image))
        fill(220,148,200,50,(212,123,45))
        self.assertTrue(matches(image))

    def test_title_and_town_debug_rows(self):
        title = self.driver['title_menu_row']
        self.assertEqual([title(n) for n in (2,56,23,57)],[0,7,9,17])
        for option in (0,21,33):
            with self.assertRaises(ValueError):title(option)
        self.assertEqual(self.driver['title_bounds'](3,False),
                         ([104,217,432,215],[192,132,256,128],[140,296,360,34]))
        self.assertEqual(self.driver['title_bounds'](4,True),
                         ([104,156,432,308],[192,71,256,128],[140,235,360,34]))
        # The installed payload can query the actual game source. Standalone
        # validation checkouts use a representative stable-ID list.
        root = Path(self.driver['__file__']).resolve().parents[1]
        with tempfile.TemporaryDirectory() as work:
            if not (root/'game/AnimalTown.GameCube/Program.cs').is_file():
                root = Path(work)
                program = root/'game/AnimalTown.GameCube/Program.cs'
                program.parent.mkdir(parents=True)
                program.write_text('int[] testingOptions={2,3,11,16,17,50,35,18,39,19,46,47,48,DevConfig.TexturePreloadOption,22,23,34,55,36,37,38,31,32,44,45,49,51,52,53,54,DevConfig.Mem1Option};')
            with patch.dict(self.driver,__file__=str(root/'tools/iso-smoke.py')):
                town = self.driver['testing_menu_row']
                self.assertEqual([town(n) for n in (2,3,16,'DevConfig.TexturePreloadOption','DevConfig.Mem1Option')],[0,1,3,13,30])
                for option in (0,21,41,42):
                    with self.assertRaises(AssertionError):town(option)

    def test_published_archive_preserves_independent_online_records(self):
        online = {name: ('independent ' + name).encode('ascii') for name in
                  ('AnimalTown-Online0', 'AnimalTown-Online1', 'AnimalTown-Link0',
                   'AnimalTown-Link1', 'AnimalTown-Service')}
        records = self.extract_files({'AnimalTown': self.archive(), **online,
                                      'AT-Town0': b'obsolete loose town',
                                      'AT-Obsolete': b'obsolete loose bank'})
        self.assertEqual(records, {'AT-Town0': b'published town', **online})

    def test_console_settings_keep_aliases_alongside_online_journal(self):
        records = self.extract_files({'AnimalTown': self.archive(),
                                      'AnimalTown-Online0': b'recovery',
                                      'AnimalTown-Video': b'video',
                                      'AnimalTown-Debug': b'debug'})
        self.assertEqual(records, {'AT-Town0': b'published town',
                                   'AnimalTown-Online0': b'recovery',
                                   'options': b'video', 'dev_config': b'debug'})

    def test_legacy_card_still_retains_its_town_and_online_records(self):
        files = {'AT-Town0': b'legacy town', 'AnimalTown-Online0': b'recovery'}
        self.assertEqual(self.extract_files(files), files)



class DolphinDiagnosticChecks(unittest.TestCase):
    def test_external_stall_context_is_bounded_and_excludes_private_data(self):
        from dolphin_debug import capture_native_stall
        observer=SimpleNamespace(dol='c'*64,frames=lambda:[dict(presentation=8,clock_us=120000,vi=9,
                                   world={'private':'must not escape'},events=['private'])])
        with tempfile.TemporaryDirectory() as directory, patch('external_observer.Observer',return_value=observer), redirect_stdout(StringIO()):
            path=Path(directory)/'diagnostic.json'
            report=capture_native_stall(SimpleNamespace(pid=999999999),'disc',path)
            self.assertFalse(report['progressed'])
            self.assertEqual(report['samples'],[dict(presentation=8,clock_us=120000,vi=9)]*2)
            self.assertEqual(report['dol_sha256'],'c'*64)
            self.assertNotIn('private',path.read_text())

    def test_missing_stall_input_is_explicitly_inconclusive(self):
        from dolphin_debug import capture_native_stall
        observer=SimpleNamespace(dol='c'*64,frames=lambda:[])
        with tempfile.TemporaryDirectory() as directory, patch('external_observer.Observer',return_value=observer), redirect_stdout(StringIO()):
            report=capture_native_stall(SimpleNamespace(pid=999999999),'disc',Path(directory)/'result.json')
            self.assertEqual(report['diagnostic_error'],'ValueError')
            self.assertNotIn('progressed',report)

    def test_all_iso_observations_require_the_exact_dol_and_frame(self):
        from iso_evidence import check_presentations
        dol='b'*64
        frame=dict(presentation=1,vi=2,dol_sha256=dol,rgb_sha256='e'*64)
        video=dict(rgb_sha256=['e'*64],presentation_vis=[2])
        check_presentations([frame],video,dol)
        for rows in ([],[frame,frame],[dict(frame,dol_sha256='a'*64)],[dict(frame,vi=3)],
                     [dict(frame,presentation=2)],[dict(frame,rgb_sha256='c'*64)]):
            with self.subTest(rows=rows),self.assertRaises(ValueError):
                check_presentations(rows,video,dol)

    def test_external_jobs_run_requires_240_uninterrupted_gameplay_presentations(self):
        from iso_evidence import scene_summary
        frames=[dict(presentation=i,clock_us=i*16667,world=dict(scene_kind=0),camera=dict(width=640)) for i in range(241)]
        summary=scene_summary(frames[0],frames[1:],'stationary',False)
        self.assertEqual(summary['frames'],240)
        self.assertAlmostEqual(summary['frame_ms_p95'],16.667)
        with self.assertRaises(ValueError):scene_summary(frames[0],frames[1:-1],'stationary',False)
        frames[120]['world']['scene_kind']=4
        with self.assertRaises(ValueError):scene_summary(frames[0],frames[1:],'stationary',False)

    def test_startup_order_requires_all_six_species_and_reserved_player(self):
        from iso_evidence import startup_order
        rows=[dict(kind=name) for name in ('game_start','terrain_bake_ready','startup_terrain_ready',
                                            'buildings_load_begin','buildings_load_ready')]
        rows.extend(dict(kind=name,species=6) for name in ('model_load_begin','player_model_ready','model_load_ready'))
        rows.extend(dict(kind='model_load_begin',species=i) for i in range(5))
        self.assertEqual(startup_order(rows)[0]['first_species'],6)
        for bad in ([],rows[:-1],rows[:5]+[rows[-1]]+rows[5:-1],
                    rows[:1]+[rows[2],rows[1]]+rows[3:],rows[:6]+[dict(rows[6],species=1)]+rows[7:]):
            with self.subTest(events=bad),self.assertRaises(ValueError):startup_order(bad)


unittest.main()
