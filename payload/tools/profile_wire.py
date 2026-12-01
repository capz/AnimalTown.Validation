"""Versioned AnimalTown profiling wire primitives (no emulator dependency)."""
MEMORY_NAMES = (
    'schema', 'validity', 'mem1_total_bytes', 'arena_free_bytes', 'malloc_free_bytes',
    'mem1_used_bytes', 'mem1_sampled_peak_bytes', 'managed_extent_bytes',
    'managed_extent_peak_bytes', 'managed_capacity_bytes', 'collections',
    'draw_owned_bytes', 'draw_sampled_peak_bytes', 'model_allocator_live_bytes',
    'model_allocator_lifetime_peak_bytes', 'aram_total_bytes', 'aram_used_bytes',
    'aram_largest_free_bytes', 'aram_slots', 'terrain_draw_subset_bytes',
    'terrain_cache_live_bytes', 'terrain_cache_peak_bytes', 'terrain_largest_free_bytes',
    'terrain_aram_payload_bytes', 'terrain_sync_reads', 'terrain_sync_wait_us',
    'terrain_async_reads', 'terrain_sync_read_bytes', 'memory_query_us',
    'sample_clock_low32_us', 'unattributed_mem1_estimate_bytes', 'scope_flags')


def crc(words, seed=65535):
    for word in words:
        for byte in (word & 255, (word >> 8) & 255):
            seed ^= byte << 8
            for _ in range(8):
                seed = ((seed << 1) ^ (0x1021 if seed & 32768 else 0)) & 65535
    return seed


def u32(words, at):
    return words[at] | (words[at + 1] << 16)


def valid_identity(main, detail, submissions, memory, identity):
    return (identity[:2] == [0x4149, 1] and identity[4] == main[2]
            and detail[:2] == [0x4144, main[2]]
            and submissions[:3] == [0x4153, 1, main[2]]
            and memory[:2] == [0x414d, 1] and memory[2:4] == identity[2:4]
            and memory[4:6] == identity[9:11] and 0 <= memory[6] < 8
            and crc(memory[:15]) == memory[15]
            and crc(main + detail + submissions + memory + identity[:15]) == identity[15])


def memory_report(words):
    result = dict(zip(MEMORY_NAMES, words))
    result['scope'] = ('Physical/draw peaks are sampled. Managed extent is not live occupancy. '
                       'Model peaks track owned allocations from boot. '
                       'Model requests include existing allocator headers/alignment and shared textures once. '
                       'Terrain is a subset of draw ownership; managed capacity includes managed live bytes. '
                       'Unattributed MEM1 includes executable/static data, stacks, audio, frame surfaces, '
                       'other allocators and overhead. MEM1 largest block is unknown. EFB is separate.')
    result['mem1_largest_free_bytes'] = None
    result['managed_live_bytes'] = None
    result['managed_lifetime_peak_bytes'] = None
    return result


QUALIFICATION_LENGTHS = {2: 32, 3: 16, 4: 512, 5: 32, 6: 32, 7: 5, 8: 16}
QUALIFICATION_CANONICAL_WORDS = sum(QUALIFICATION_LENGTHS.values())
QUALIFICATION_DATA_PACKETS = sum((length + 2) // 3 for length in QUALIFICATION_LENGTHS.values())
QUALIFICATION_NAMES = (
    'availability', 'invalid', 'valid_intervals', 'maximum_interval_us',
    'online_scopes', 'online_total_us', 'online_maximum_us', 'sdk_operation_maximum_us',
    'online_managed_allocations', 'network_budget_denials', 'valid_retrace_intervals',
    'missed_declared_retraces', 'maximum_retrace_delta', 'invalid_retrace_intervals',
    'heap_samples', 'managed_sampled_occupied_peak_bytes', 'managed_sampled_extent_peak_bytes',
    'managed_minimum_free_payload_bytes', 'managed_minimum_largest_ordinary_bytes',
    'managed_minimum_largest_save_bytes', 'minimum_mem1_free_bytes', 'mem1_sampled_used_peak_bytes',
    'maximum_heap_query_us', 'declared_retraces_per_presentation', 'histogram_bin_us',
    'histogram_bins', 'managed_capacity_bytes', 'managed_save_reserve_bytes',
    'all_service_scopes', 'all_service_managed_allocations', 'all_service_maximum_us',
    'continuous_window_managed_allocations')


class QualificationError(ValueError):
    pass


def qualification_log_packet(line):
    marker = 'ANIMALTOWN QUALIFICATION PACKET'
    if marker not in line:
        return None
    fields = line.split(marker, 1)[1].split()
    if len(fields) != 16 or any(len(word) != 4 or any(char not in '0123456789abcdefABCDEF' for char in word) for word in fields):
        raise QualificationError('Malformed qualification packet log record')
    return [int(word, 16) for word in fields]


class QualificationAssembler:
    """One immutable frozen export, accepting identical video repetitions."""

    def __init__(self):
        self.identity = None
        self.parts = {}
        self.invalid = False
        self.repeated = 0

    def add(self, packet):
        try:
            self._add(packet)
        except QualificationError:
            self.invalid = True
            raise

    def _add(self, packet):
        if self.invalid:
            raise QualificationError('An earlier conflicting or corrupt record invalidated this export')
        if len(packet) != 16 or any(type(word) is not int or not 0 <= word <= 65535 for word in packet):
            raise QualificationError('A qualification packet must contain sixteen unsigned16 words')
        if packet[:2] != [0x4151, 1] or crc(packet[:15]) != packet[15]:
            raise QualificationError('Qualification packet schema or CRC mismatch')
        identity = (u32(packet, 2), u32(packet, 4))
        if self.identity is None:
            self.identity = identity
        elif self.identity != identity:
            raise QualificationError('Mixed capture identities')
        kind, offset, count = packet[6:9]
        if kind in (1, 255):
            if offset != 0 or count != 3:
                raise QualificationError('Invalid qualification header')
        elif kind not in QUALIFICATION_LENGTHS or offset % 3 or offset >= QUALIFICATION_LENGTHS[kind] or count != min(3, QUALIFICATION_LENGTHS[kind] - offset):
            raise QualificationError('Invalid record kind, offset or length')
        if any(packet[9 + count * 2:15]):
            raise QualificationError('Nonzero final packet padding')
        values = tuple(u32(packet, 9 + index * 2) for index in range(count))
        if kind == 1 and (values[:2] != (1, QUALIFICATION_CANONICAL_WORDS) or values[2] > 65535):
            raise QualificationError('Unknown qualification record schema')
        if kind == 255 and (values[:2] != (QUALIFICATION_DATA_PACKETS, QUALIFICATION_CANONICAL_WORDS) or values[2] > 65535):
            raise QualificationError('Invalid qualification end receipt')
        key = (kind, offset)
        if key in self.parts:
            if self.parts[key] != values:
                raise QualificationError('Conflicting duplicate qualification record')
            self.repeated += 1
        else:
            self.parts[key] = values

    def records(self):
        if self.invalid:
            raise QualificationError('Export contains corrupt or conflicting records')
        if (1, 0) not in self.parts or (255, 0) not in self.parts:
            raise QualificationError('Missing qualification header or end receipt')
        records = {}
        for kind, length in QUALIFICATION_LENGTHS.items():
            words = []
            for offset in range(0, length, 3):
                if (kind, offset) not in self.parts:
                    raise QualificationError('Missing qualification data packet')
                words.extend(self.parts[(kind, offset)])
            if len(words) != length:
                raise QualificationError('Incorrect qualification record coverage')
            records[kind] = words
        halves = [half for kind in QUALIFICATION_LENGTHS for word in records[kind] for half in (word & 65535, word >> 16)]
        checksum = crc(halves)
        if self.parts[(1, 0)][2] != checksum or self.parts[(255, 0)][2] != checksum:
            raise QualificationError('Frozen qualification aggregate CRC mismatch')
        summary, heap, histogram, network = records[2], records[3], records[4], records[8]
        if summary[24:26] != [250, 512] or sum(histogram) != summary[2]:
            raise QualificationError('Invalid all-frame histogram contract')
        if heap[0] != 2 or network[0] != 1:
            raise QualificationError('Unknown heap or network measurement schema')
        if summary[0] & 2 and (not summary[14] or not heap[1] & 1 or not heap[14] or summary[26:28] != [heap[4], heap[8]] or heap[15] < summary[15]):
            raise QualificationError('Inconsistent heap identity or peak')
        if summary[0] & 8 and (not summary[23] or not summary[10]):
            raise QualificationError('Retrace cadence is unavailable')
        return records


def qualification_quantile(summary, histogram, numerator, denominator):
    if not 0 < numerator <= denominator or not summary[2] or summary[1]:
        return None
    rank = (summary[2] * numerator + denominator - 1) // denominator
    cumulative = 0
    for index, count in enumerate(histogram):
        cumulative += count
        if cumulative >= rank:
            lower = index * 250
            return {'minimum_us': lower, 'maximum_us': None if index == 511 else lower + 249}
    return None


def qualification_report(assembler):
    records = assembler.records()
    summary, heap, histogram, network = records[2], records[3], records[4], records[8]
    values = dict(zip(QUALIFICATION_NAMES, summary))
    managed_valid = bool(summary[0] & 2 and heap[1] & 1)
    mem1_valid = bool(summary[0] & 4 and heap[1] & 2)
    exact_tls = (network[1] & 15) == 15 and (network[2] & 3) == 3
    frozen_network = (network[1] & 73) == 73
    zero_managed = None
    if (summary[0] & (16 | 32 | 64 | 128 | 0x30000)) == (16 | 32 | 64 | 128 | 0x10000) and summary[4] and summary[28] and not summary[1]:
        # The continuous native window covers safepoints between explicit
        # scopes and frame snapshots; no completion ownership is assumed.
        if summary[8] == summary[29] == summary[31] == 0:
            zero_managed = True
    return {
        'schema': 1, 'session': assembler.identity[0], 'last_sequence': assembler.identity[1],
        'complete': True, 'valid': summary[1] == 0 and frozen_network,
        'presentation_phase': 'gameplay' if summary[0] & 0x30000 == 0x10000 else 'setup' if summary[0] & 0x30000 == 0x20000 else 'mixed-or-unknown',
        'complete_presentation_coverage': bool(summary[0] & 128),
        'source_commit': ''.join(f'{word:08x}' for word in records[7]),
        'summary': values,
        'frame_interval': {name: qualification_quantile(summary, histogram, numerator, 100)
                           for name, numerator in (('p50', 50), ('p95', 95), ('p99', 99))},
        'exact_maximum_interval_us': summary[3],
        'managed_live_bytes': heap[2] if managed_valid else None,
        'managed_lifetime_peak_bytes': heap[15] if managed_valid else None,
        'managed_largest_ordinary_bytes': heap[6] if managed_valid else None,
        'managed_largest_save_bytes': heap[7] if managed_valid else None,
        'minimum_mem1_free_bytes': summary[20] if mem1_valid else None,
        'mem1_largest_free_bytes': heap[11] if heap[1] & 4 else None,
        'zero_steady_network_managed_allocations_established': zero_managed,
        'tls_requested_live_bytes': network[3] if exact_tls else None,
        'tls_requested_window_peak_bytes': network[4] if exact_tls else None,
        'tls_requested_lifetime_peak_bytes': network[5] if exact_tls else None,
        'network_instrumentation_declared_static_bytes': network[13],
        'network_bridge_linked_static_bytes': network[14] if network[1] & 16 else None,
        'tls_linked_static_bytes': network[15] if network[1] & 32 else None,
        'whole_network_native_peak_bytes': None,
        'legacy_memory': memory_report(records[5]),
        'repeated_packets': assembler.repeated,
        'scope': 'TLS values count owned requested bytes, excluding allocator overhead and libogc ownership. '
                 'All-service allocations are not attributed to networking. '
                 'Instrumentation declared bytes exclude linker padding. '
                 'Physical/model/draw sample peaks retain their declared sampling scope.'}


def qualification_p95_comparison(baseline, online):
    """The caller must separately verify matched fixture/artifact provenance."""
    if not baseline.get('valid') or not online.get('valid'):
        return {'result': 'inconclusive', 'reason': 'Invalid or incomplete qualification'}
    if baseline.get('presentation_phase') != 'gameplay' or online.get('presentation_phase') != 'gameplay':
        return {'result': 'inconclusive', 'reason': 'Steady gameplay presentation provenance is missing'}
    if not baseline.get('complete_presentation_coverage') or not online.get('complete_presentation_coverage'):
        return {'result': 'inconclusive', 'reason': 'Actual presentation coverage is incomplete'}
    before, after = baseline['frame_interval']['p95'], online['frame_interval']['p95']
    if not before or not after or before['maximum_us'] is None or after['maximum_us'] is None:
        return {'result': 'inconclusive', 'reason': 'A p95 has no finite quantile bound'}
    lower = after['minimum_us'] - before['maximum_us']
    upper = after['maximum_us'] - before['minimum_us']
    return {'result': 'pass' if upper <= 1000 else 'fail' if lower > 1000 else 'inconclusive',
            'minimum_added_p95_us': lower, 'maximum_added_p95_us': upper, 'target_us': 1000}
