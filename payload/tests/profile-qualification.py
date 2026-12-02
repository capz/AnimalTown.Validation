"""Frozen all-frame evidence: complete coverage, immutable identity and bounds."""
import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from profile_wire import (crc, QualificationAssembler, QualificationError,
                          qualification_report, qualification_p95_comparison, memory_report, qualification_log_packet, resource_live_packet)


def data(bucket=133):
    q = [0] * 32
    q[0] = 255 | 0x10000
    q[2:4] = [100, bucket * 250 + 83]
    q[4] = q[10] = q[14] = q[28] = 1
    q[12] = q[23] = 1
    q[15:23] = [1048576, 6291456, 5000000, 4000000, 1703936, 16777216, 8388608, 4]
    q[24:28] = [250, 512, 6291456, 1703936]
    heap = [2, 3, 1048576, 6291456, 6291456, 5000000, 4000000, 1703936,
            1703936, 16777216, 8388608, 0, 123, 4, 1, 2097152]
    histogram = [0] * 512
    histogram[bucket] = 100
    return {2: q, 3: heap, 4: histogram, 5: [1] + [0] * 31, 6: [0] * 32,
            7: [0x01234567, 0x89abcdef, 0x01234567, 0x89abcdef, 0x01234567],
            8: [1, 79, 3, 4096, 8192, 12288, 1, 2, 3, 0, 0, 0, 512, 4200, 0, 0]}


def packet(kind, offset, words, schema=1):
    result = [0x4151, schema, 0x5678, 0x1234, 101, 0, kind, offset, len(words)]
    result += [half for word in words for half in (word & 65535, word >> 16)]
    result += [0] * (15 - len(result))
    return result + [crc(result)]


def packets(records=None):
    records = data() if records is None else records
    schema = 2 if 9 in records else 1
    canonical = sum(map(len, records.values()))
    count = sum((len(words)+2)//3 for words in records.values())
    checksum = crc([half for words in records.values() for word in words for half in (word & 65535, word >> 16)])
    result = [packet(1, 0, [schema, canonical, checksum], schema)]
    for kind, words in records.items():
        result += [packet(kind, at, words[at:at + 3], schema) for at in range(0, len(words), 3)]
    return result + [packet(255, 0, [count, canonical, checksum], schema)]


def assemble(values):
    result = QualificationAssembler()
    for value in values:
        result.add(value)
    return result


def report(records=None):
    return qualification_report(assemble(packets(records)))


class FrozenEvidenceChecks(unittest.TestCase):
    def test_schema2_observations_and_legacy_compatibility(self):
        records=data();obs=[0]*64;obs[:6]=[1,1151,0,101,1,101];obs[6]=1000;obs[8]=4000000;obs[12]=1;obs[13]=1
        obs[14:18]=[32*65536,33*65536,30*65536,31*65536]
        obs[18:30]=[32*65536,32*65536,10*65536,10*65536,40*65536,40*65536,32*65536,32*65536,0,0,20*65536,20*65536]
        obs[30:34]=[111,111,3,3];obs[43]=obs[44]=255;records[9]=obs
        values=packets(records);self.assertEqual(len(values),242)
        actual=qualification_report(assemble(values));self.assertTrue(actual['valid']);self.assertEqual(actual['schema'],2)
        self.assertEqual(actual['observations']['player_bounds']['x_max'],33)
        self.assertEqual(actual['observations']['camera_eye_bounds']['minimum'],[32,10,40])
        self.assertTrue(actual['observations']['complete_camera_coverage'])
        obs[59]=5<<16|0x2222;obs[13]|=16
        cold=report(records)['observations']
        self.assertTrue(cold['complete_scene_coverage']);self.assertFalse(cold['complete_camera_coverage'])
        self.assertEqual(cold['missing_camera_scenes'],5);self.assertEqual(cold['draw_count_bounds'],{'npc_min':2,'npc_max':2,'remote_min':2,'remote_max':2})
        obs[59]=0
        self.assertEqual(report()['schema'],1)
        with self.assertRaisesRegex(QualificationError,'Missing qualification data'):
            assemble([value for value in values if value[6:8]!=[9,63]]).records()
        changed=copy.deepcopy(values);changed[1][1]=1;changed[1][15]=crc(changed[1][:15])
        with self.assertRaisesRegex(QualificationError,'Mixed qualification wire'):
            assemble(changed)
        obs[5]=100
        with self.assertRaisesRegex(QualificationError,'scene sequence'):
            report(records)

    def test_live_world_and_camera_acknowledgements(self):
        value=packet(0x90,0,[0x008f0000|2<<8|7<<10|3<<13,(-2*65536)&0xffffffff,3*65536])
        value[0]=0x4152;value[15]=crc(value[:15]);actual=resource_live_packet(value)
        self.assertEqual((actual['kind'],actual['player_x'],actual['player_z'],actual['local_slot'],actual['roster_mask'],actual['remote_draw_mask']),('world',-2,3,2,7,3))
        self.assertEqual(actual['flags'],0x8f) # 128: actual visible terrain complete; no inferred readiness.
        for kind,name in ((0x91,'camera_eye'),(0x92,'camera_target')):
            value=packet(kind,0,[1*65536,2*65536,3*65536]);value[0]=0x4152;value[15]=crc(value[:15])
            self.assertEqual(resource_live_packet(value)['coordinates'],[1,2,3]);self.assertEqual(resource_live_packet(value)['kind'],name)
        self.assertIsNone(resource_live_packet(packets()[0]))
        bad=value.copy();bad[9]^=1
        with self.assertRaisesRegex(QualificationError,'CRC'):resource_live_packet(bad)
        bad=value.copy();bad[6]=0x93;bad[15]=crc(bad[:15])
        with self.assertRaises(QualificationError):resource_live_packet(bad)
    def test_log_record_shape(self):
        value=packets()[0]
        line='[OSREPORT] ANIMALTOWN QUALIFICATION PACKET '+' '.join(f'{word:04x}' for word in value)
        self.assertEqual(qualification_log_packet(line),value)
        for invalid in (line+' 0000',line.rsplit(' ',1)[0],line+' xyz'):
            with self.assertRaises(QualificationError):qualification_log_packet(invalid)
        self.assertIsNone(qualification_log_packet('ordinary runtime log'))
    def test_complete_repeated_export(self):
        values = packets()
        result = qualification_report(assemble(values + values))
        self.assertEqual(len(values), 220)
        self.assertEqual(result['repeated_packets'], 220)
        self.assertEqual(result['source_commit'], '0123456789abcdef0123456789abcdef01234567')
        self.assertEqual(result['frame_interval']['p95'], {'minimum_us': 33250, 'maximum_us': 33499})
        self.assertEqual(result['exact_maximum_interval_us'], 33333)

    def test_missing_data(self):
        with self.assertRaisesRegex(QualificationError, 'Missing qualification data'):
            assemble(packets()[:50] + packets()[51:]).records()

    def test_missing_end(self):
        with self.assertRaisesRegex(QualificationError, 'end receipt'):
            assemble(packets()[:-1]).records()

    def test_missing_header(self):
        with self.assertRaisesRegex(QualificationError, 'header'):
            assemble(packets()[1:]).records()

    def test_corrupt_wire_is_sticky(self):
        values = packets()
        values[2][9] ^= 1
        state = QualificationAssembler()
        with self.assertRaisesRegex(QualificationError, 'CRC'):
            state.add(values[2])
        with self.assertRaises(QualificationError):
            state.add(packets()[0])

    def test_conflicting_duplicate(self):
        state = assemble(packets())
        changed = copy.deepcopy(packets()[2])
        changed[9] ^= 1
        changed[15] = crc(changed[:15])
        with self.assertRaisesRegex(QualificationError, 'Conflicting duplicate'):
            state.add(changed)

    def test_mixed_identity(self):
        values = packets()
        values[2][4] += 1
        values[2][15] = crc(values[2][:15])
        with self.assertRaisesRegex(QualificationError, 'Mixed capture'):
            assemble(values)

    def test_aggregate_covers_payload(self):
        values = packets()
        values[2][9] ^= 1
        values[2][15] = crc(values[2][:15])
        with self.assertRaisesRegex(QualificationError, 'aggregate CRC'):
            assemble(values).records()

    def test_padding_is_not_payload(self):
        values = packets()
        final = next(value for value in values if value[6:9] == [4, 510, 2])
        final[14] = 1
        final[15] = crc(final[:15])
        with self.assertRaisesRegex(QualificationError, 'padding'):
            assemble(values)

    def test_offset_must_be_a_canonical_packet_boundary(self):
        values = packets()
        values[2][7] = 1
        values[2][15] = crc(values[2][:15])
        with self.assertRaisesRegex(QualificationError, 'offset'):
            assemble(values)

    def test_end_counts_are_enforced(self):
        values = packets()
        values[-1] = packet(255, 0, [217, 645, 0])
        with self.assertRaisesRegex(QualificationError, 'end receipt'):
            assemble(values)

    def test_histogram_requires_all_frame_coverage(self):
        records = data()
        records[2][2] += 1
        with self.assertRaisesRegex(QualificationError, 'histogram'):
            report(records)

    def test_invalid_capture_cannot_compare(self):
        records = data()
        records[2][1] = 2
        result = report(records)
        self.assertFalse(result['valid'])
        self.assertEqual(qualification_p95_comparison(report(), result)['result'], 'inconclusive')

    def test_overflow_quantile_has_no_finite_bound(self):
        result = report(data(511))
        self.assertIsNone(result['frame_interval']['p95']['maximum_us'])
        self.assertEqual(qualification_p95_comparison(report(), result)['result'], 'inconclusive')

    def test_conservative_p95_target(self):
        baseline = report()
        self.assertEqual(qualification_p95_comparison(baseline, report(data(136)))['result'], 'pass')
        self.assertEqual(qualification_p95_comparison(baseline, report(data(137)))['result'], 'inconclusive')
        self.assertEqual(qualification_p95_comparison(baseline, report(data(139)))['result'], 'fail')

    def test_all_service_allocations_cannot_be_ignored(self):
        self.assertTrue(report()['zero_steady_network_managed_allocations_established'])
        records = data()
        records[2][29] = 1
        self.assertIsNone(report(records)['zero_steady_network_managed_allocations_established'])

    def test_between_frame_allocations_cannot_be_ignored(self):
        records = data()
        records[2][31] = 1
        self.assertIsNone(report(records)['zero_steady_network_managed_allocations_established'])

    def test_setup_cannot_claim_steady_play(self):
        records = data()
        records[2][0] = 127 | 0x20000
        result = report(records)
        self.assertIsNone(result['zero_steady_network_managed_allocations_established'])
        self.assertEqual(qualification_p95_comparison(report(), result)['result'], 'inconclusive')

    def test_presentation_coverage_is_mandatory(self):
        records = data()
        records[2][0] &= ~128
        result = report(records)
        self.assertIsNone(result['zero_steady_network_managed_allocations_established'])
        self.assertEqual(qualification_p95_comparison(report(), result)['result'], 'inconclusive')

    def test_unsupported_ownership_is_not_zero(self):
        records = data()
        records[8][1] = 73
        records[8][14:16] = [1234, 5678]
        result = report(records)
        self.assertIsNone(result['tls_requested_window_peak_bytes'])
        self.assertIsNone(result['network_bridge_linked_static_bytes'])
        self.assertIsNone(result['tls_linked_static_bytes'])
        self.assertIsNone(result['whole_network_native_peak_bytes'])
        self.assertIsNone(result['mem1_largest_free_bytes'])

    def test_legacy_extent_is_not_live(self):
        values = [0] * 32
        values[7:9] = [6291456, 6291456]
        result = memory_report(values)
        self.assertEqual(result['managed_extent_bytes'], 6291456)
        self.assertIsNone(result['managed_live_bytes'])
        self.assertIsNone(result['managed_lifetime_peak_bytes'])


if __name__ == '__main__':
    outcome = unittest.main(argv=[sys.argv[0]], exit=False).result
    if not outcome.wasSuccessful():
        raise SystemExit(1)
    if len(sys.argv) > 1:
        exported = json.loads(Path(sys.argv[1]).read_text())
        actual = qualification_report(assemble(exported))
        assert actual['valid'] and actual['source_commit'] == '0123456789abcdef0123456789abcdef01234567'
        assert actual['last_sequence'] == 101 and actual['exact_maximum_interval_us'] == 33333
        assert actual['frame_interval']['p95'] == {'minimum_us': 33250, 'maximum_us': 33499}
        print('Actual managed frozen export decoded with complete canonical coverage.')
