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
QUALIFICATION_LAYOUTS = {1: QUALIFICATION_LENGTHS, 2: {**QUALIFICATION_LENGTHS, 9: 64}}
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
        self.schema = None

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
        if packet[0] != 0x4151 or packet[1] not in QUALIFICATION_LAYOUTS or crc(packet[:15]) != packet[15]:
            raise QualificationError('Qualification packet schema or CRC mismatch')
        schema = packet[1]
        if self.schema is None:
            self.schema = schema
        elif self.schema != schema:
            raise QualificationError('Mixed qualification wire schemas')
        lengths = QUALIFICATION_LAYOUTS[schema]
        canonical_words = sum(lengths.values())
        data_packets = sum((length + 2) // 3 for length in lengths.values())
        identity = (u32(packet, 2), u32(packet, 4))
        if self.identity is None:
            self.identity = identity
        elif self.identity != identity:
            raise QualificationError('Mixed capture identities')
        kind, offset, count = packet[6:9]
        if kind in (1, 255):
            if offset != 0 or count != 3:
                raise QualificationError('Invalid qualification header')
        elif kind not in lengths or offset % 3 or offset >= lengths[kind] or count != min(3, lengths[kind] - offset):
            raise QualificationError('Invalid record kind, offset or length')
        if any(packet[9 + count * 2:15]):
            raise QualificationError('Nonzero final packet padding')
        values = tuple(u32(packet, 9 + index * 2) for index in range(count))
        if kind == 1 and (values[:2] != (schema, canonical_words) or values[2] > 65535):
            raise QualificationError('Unknown qualification record schema')
        if kind == 255 and (values[:2] != (data_packets, canonical_words) or values[2] > 65535):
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
        lengths = QUALIFICATION_LAYOUTS[self.schema]
        for kind, length in lengths.items():
            words = []
            for offset in range(0, length, 3):
                if (kind, offset) not in self.parts:
                    raise QualificationError('Missing qualification data packet')
                words.extend(self.parts[(kind, offset)])
            if len(words) != length:
                raise QualificationError('Incorrect qualification record coverage')
            records[kind] = words
        halves = [half for kind in lengths for word in records[kind] for half in (word & 65535, word >> 16)]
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
        if self.schema == 2:
            observation_report(records[9], assembler_sequence=self.identity[1])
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
    observations = observation_report(records[9], assembler_sequence=assembler.identity[1]) if 9 in records else None
    zero_managed = None
    if (summary[0] & (16 | 32 | 64 | 128 | 0x30000)) == (16 | 32 | 64 | 128 | 0x10000) and summary[4] and summary[28] and not summary[1] and (observations is None or observations['valid'] and observations['complete_scene_coverage']):
        # The continuous native window covers safepoints between explicit
        # scopes and frame snapshots; no completion ownership is assumed.
        if summary[8] == summary[29] == summary[31] == 0:
            zero_managed = True
    return {
        'schema': assembler.schema, 'session': assembler.identity[0], 'last_sequence': assembler.identity[1],
        'complete': True, 'valid': summary[1] == 0 and frozen_network and (observations is None or observations['valid']),
        'presentation_phase': 'gameplay' if summary[0] & 0x30000 == 0x10000 else 'setup' if summary[0] & 0x30000 == 0x20000 else 'mixed-or-unknown',
        'complete_presentation_coverage': bool(summary[0] & 128),
        'source_commit': ''.join(f'{word:08x}' for word in records[7]),
        'summary': values,
        'observations': observations,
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


OBSERVATION_AVAILABILITY = {
    1: 'start_anchor', 2: 'end_anchor', 4: 'scenes', 8: 'camera', 16: 'weather',
    32: 'draw_submissions', 64: 'connection', 128: 'validated_upgrade', 256: 'validated_pong',
    512: 'fresh_roster', 1024: 'complete_scene_coverage', 2048: 'adapter_begin'}
OBSERVATION_INVALID = {
    1: 'invalid_numeric_bounds', 2: 'scene_sequence_mismatch', 4: 'incomplete_scene_coverage',
    8: 'camera_unavailable', 16: 'roster_unavailable', 32: 'epoch_changed', 64: 'local_slot_changed',
    128: 'connection_changed', 256: 'public_protocol_unavailable_or_changed', 512: 'counter_overflow',
    1024: 'clock_order', 2048: 'unsupported_room', 4096: 'invalid_draw_mask'}


def _signed32(value):
    return value - 0x100000000 if value & 0x80000000 else value


def _q16(value):
    return _signed32(value) / 65536


def observation_report(words, assembler_sequence=None):
    if len(words) != 64 or words[0] != 1:
        raise QualificationError('Unknown OBS64 schema')
    available, invalid, frames = words[1:4]
    start, end = words[6] | words[7] << 32, words[8] | words[9] << 32
    if available & 3 == 3 and end < start:
        raise QualificationError('Reversed observation window anchors')
    if available & 1024:
        if not frames or words[5] < words[4] or words[5] - words[4] + 1 != frames or assembler_sequence != words[5]:
            raise QualificationError('Inconsistent complete scene sequence coverage')
    if frames and (words[10] >= 32 or words[11] >= 32 or not words[12] & 1 << words[10] or not words[12] & 1 << words[11]):
        raise QualificationError('Inconsistent observed room coverage')
    for lower, upper in ((14, 15), (16, 17), (18, 19), (20, 21), (22, 23), (24, 25), (26, 27), (28, 29)):
        if _signed32(words[lower]) > _signed32(words[upper]):
            raise QualificationError('Reversed observed coordinate bounds')
    for every, any_ in ((30, 31), (32, 33), (34, 35), (36, 37)):
        if words[every] & ~words[any_]:
            raise QualificationError('Inconsistent observed all/any masks')
    if words[34] & ~7 or words[35] & ~7 or words[36] & ~7 or words[37] & ~7 or words[38] + words[39] > frames or words[46] > frames or words[55] > frames:
        raise QualificationError('Invalid observed participant masks/counts')
    camera_missing = words[59] >> 16
    if camera_missing > frames:
        raise QualificationError('Missing-camera count exceeds scene coverage')
    if available & 2048 and (not words[60] or not start <= (words[62] | words[63] << 32) <= end):
        raise QualificationError('Adapter observation falls outside capture anchors')
    protocol_hash = 2166136261
    for octet in b'animaltown.v1':
        protocol_hash = (protocol_hash ^ octet) * 16777619 & 0xffffffff
    if available & 128 and (not words[46] or words[47:52] != [13, protocol_hash, 101, 13, protocol_hash]):
        raise QualificationError('Invalid retained validated public upgrade')
    if available & 256 and (not words[55] or words[52] != 0x501 or words[53] == 0 or words[54] >= 3):
        raise QualificationError('Invalid retained validated Pong header')
    bounds = lambda at: {'minimum': [_q16(words[at]), _q16(words[at+2]), _q16(words[at+4])],
                         'maximum': [_q16(words[at+1]), _q16(words[at+3]), _q16(words[at+5])]}
    protocol = {
        'validated_upgrade_scenes': words[46], 'request_protocol_length': words[47], 'request_protocol_fnv32': words[48],
        'response_status': words[49], 'response_protocol_length': words[50], 'response_protocol_fnv32': words[51],
        'pong_header_words': words[52:55], 'validated_pong_scenes': words[55],
        'wire_version': words[52] & 255 if available & 256 else None,
        'scope': 'Public fields retained only after actual validated upgrade/Pong; cached connection evidence is sampled for each scene.'}
    return {
        'schema': 1, 'availability': available, 'available': [name for bit, name in OBSERVATION_AVAILABILITY.items() if available & bit],
        'invalid': invalid, 'invalid_reasons': [name for bit, name in OBSERVATION_INVALID.items() if invalid & bit],
        'valid': invalid == 0 and available & 3 == 3, 'scene_frames': frames, 'first_sequence': words[4], 'last_sequence': words[5],
        'start_anchor_us': start, 'end_anchor_us': end, 'complete_scene_coverage': bool(available & 1024),
        'first_room': words[10], 'last_room': words[11], 'room_mask': words[12], 'scene_kind_mask': words[13],
        'player_bounds': {'x_min': _q16(words[14]), 'x_max': _q16(words[15]), 'z_min': _q16(words[16]), 'z_max': _q16(words[17])},
        'camera_eye_bounds': bounds(18), 'camera_target_bounds': bounds(24),
        'weather_all': words[30], 'weather_any': words[31], 'npc_draw_all': words[32], 'npc_draw_any': words[33],
        'remote_draw_all': words[34], 'remote_draw_any': words[35], 'roster_all': words[36], 'roster_any': words[37],
        'fresh_roster_scenes': words[38], 'missing_roster_scenes': words[39],
        'first_epoch': words[40], 'last_epoch': words[41], 'epoch_changes': words[42],
        'first_local_slot': words[43], 'last_local_slot': words[44], 'local_slot_changes': words[45],
        'protocol': protocol, 'first_connection_generation': words[56], 'last_connection_generation': words[57], 'connection_changes': words[58],
        'draw_count_bounds': {'npc_min': words[59] & 15, 'npc_max': words[59] >> 4 & 15, 'remote_min': words[59] >> 8 & 15, 'remote_max': words[59] >> 12 & 15},
        'missing_camera_scenes': camera_missing,
        'complete_camera_coverage': bool(frames and not camera_missing and available & 8),
        'adapter_begin': {'count': words[60], 'first_sequence': words[61], 'first_clock_us': words[62] | words[63] << 32},
        'draw_scope': 'Successful renderer submissions/batch execution, not a claim that each actor produced visible pixels.'}


def resource_live_packet(words):
    if not words or words[0] != 0x4152:
        return None
    if len(words) != 16 or any(type(word) is not int or not 0 <= word <= 65535 for word in words):
        raise QualificationError('A resource live packet must contain sixteen unsigned16 words')
    if words[1] != 1 or words[6] not in (0x90, 0x91, 0x92) or list(words[7:9]) != [0, 3] or crc(words[:15]) != words[15]:
        raise QualificationError('Resource live packet schema/kind/CRC mismatch')
    raw = [u32(words, at) for at in (9, 11, 13)]
    result = {'session': u32(words, 2), 'sequence': u32(words, 4), 'raw_values': raw}
    if words[6] == 0x90:
        packed = raw[0]
        slot = packed >> 8 & 3
        result.update(kind='world', room=packed & 255, local_slot=None if slot == 3 else slot,
                      roster_mask=packed >> 10 & 7, remote_draw_mask=packed >> 13 & 7, flags=packed >> 16,
                      player_x=_q16(raw[1]), player_z=_q16(raw[2]))
        if result['room'] >= 32 or slot < 3 and result['remote_draw_mask'] & 1 << slot:
            raise QualificationError('Invalid resource live room/local draw mask')
    else:
        result.update(kind='camera_eye' if words[6] == 0x91 else 'camera_target', coordinates=[_q16(value) for value in raw])
    return result
