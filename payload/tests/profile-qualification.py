"""Frozen all-frame evidence: complete coverage, immutable identity and bounds."""
import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from profile_wire import (crc, QualificationAssembler, QualificationError,
                          qualification_report, qualification_p95_comparison, memory_report, qualification_log_packet)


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


def packet(kind, offset, words):
    result = [0x4151, 1, 0x5678, 0x1234, 101, 0, kind, offset, len(words)]
    result += [half for word in words for half in (word & 65535, word >> 16)]
    result += [0] * (15 - len(result))
    return result + [crc(result)]


def packets(records=None):
    records = data() if records is None else records
    checksum = crc([half for words in records.values() for word in words for half in (word & 65535, word >> 16)])
    result = [packet(1, 0, [1, 645, checksum])]
    for kind, words in records.items():
        result += [packet(kind, at, words[at:at + 3]) for at in range(0, len(words), 3)]
    return result + [packet(255, 0, [218, 645, checksum])]


def assemble(values):
    result = QualificationAssembler()
    for value in values:
        result.add(value)
    return result


def report(records=None):
    return qualification_report(assemble(packets(records)))


class FrozenEvidenceChecks(unittest.TestCase):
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
