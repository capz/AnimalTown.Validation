# External Dolphin observations

The validation harness runs the packaged disc and checks the boot DOL directly. It reads a separate debugger stream and the original lossless video. The controller journal records the actual AVI position before and after each action. Each measured window has a SHA-256 reference to its own JSON file. The verifier decodes every original frame and checks its position and RGB digest against the observer.

## Collect or replay a run

The adapter needs the exact candidate ISO, the Dolphin process ID, an external trace and one frame per presentation. Keep the candidate's ELF, linker map and process ID with the private trace. Use the same PID namespace as the test process. Have the external debugger record the boot DOL hash from the same disc. Hash the bytes beginning at the boot offset in the disc header through the end of the last DOL section, excluding all filesystem padding. The adapter independently checks this span and executable section ranges.

From the installed candidate root, use the two live input pipes supplied by the emulator observer. The adapter writes a new file beside the run's controller and video evidence. Feed it RGB24 frames at 640 by 480 pixels in row-major order. Use nearest-neighbor scaling matching the pinned FFmpeg decoder. Supply every new frame exactly once and omit zero-size repeated VI chunks.

```sh
python3 -B tools/external_observer.py --iso "$ISO" --pid "$DOLPHIN_PID" \
  --trace "$RUN/observer-trace.pipe" --rgb "$RUN/observer-pixels.pipe" \
  --output "$RUN/debugger.jsonl"
```

For offline replay use an empty output location and pass the retained AVI files in chronological order.

```sh
python3 -B tools/external_observer.py --iso "$ISO" --pid "$DOLPHIN_PID" \
  --trace "$RUN/raw-observations.jsonl" --avi "$RUN"/Frames/*.avi \
  --output "$REPLAY/debugger.jsonl"
```

The debugger must start before the first presentation and keep observing until clean shutdown. For every restart use a fresh PID, trace and output. Clock values are monotonic guest microseconds. A run that stops guest execution for debugger inspection cannot supply the unpaused frame pacing comparison.

**Current integration boundary.** The adapter converts observations and video. Stock Dolphin does not provide the game-specific trace by itself. A tracing host must resolve the candidate's symbols, collect the fields below, and perform the allocator checks independently. The harness does not install code in the game, manufacture missing events, invoke an allocator in the live session or grant physical hardware coverage. Without the host trace the affected target checks fail. The synthetic and FFV1 round-trip tests check the harness only.

## Trace records

Supply one UTF-8 JSON object per line. Each record includes `pid`, `dol_sha256`, `clock_us` and `record`. Every raw record must belong to the same process and DOL. The adapter accepts three values for `record`.

| Record | Required data |
| --- | --- |
| `present` | `presentation` is the consecutive 1-based original frame ordinal. `vi` is the original 1-based VI count including empty repeats. Set `complete` only after the presentation and its events have been observed. Include the current world and camera when rendered. |
| `event` | `kind` identifies an observed transition. Include the measured fields used by its scenario. Events are ordered between the preceding and current presentation. |
| `allocator` | `serial` increases by one from 1. `op` is `begin` at the previous presentation clock (zero at boot), the actual allocator operation for each change, or `end` at the current clock. Each record gives the allocator identity and memory state below. |

The adapter adds `rgb_sha256` computed from the actual pixels, groups the events in order and calculates allocator minima between presentations. It rejects missing images, extra images, stale process IDs, mismatched DOLs, reversed clocks and gaps in the event sequence. The verifier independently checks the recorded AVI chunk offsets, frame order, VI counts, pixels, exact DOL and window identity.

## Runtime fields

For ISO menu and chat scenarios, emit `debug_visibility` once at boot and again after each accepted three-Z gesture, with a boolean `visible` read from the live menu state. The old video preference byte is ignored. Emit `sdk_overlay` with boolean `visible` when the SDK panel changes visibility, including automatic suppression and restoration around Settings. Record a `display` event at startup and after each video activation, even on a repeated choice. It carries the active `mode`, `wide`, `smoothing`, `parts`, `width` and `height`. Record `title_logo` on load with native dimensions and texture bytes and `title_layout` on changes with `rows`, `status`, `step` and `panel`, `logo` and `menu` rectangles in logical pixels.

When a scenario uses existing public console status lines, read the actual SDK console write argument at the call site and emit a `console` event with a single-line `text` field. The hidden console ring does not reliably reach Dolphin's process log. Include only the public status lines required by the scenario. Exclude user-entered messages, credentials, private records and network payloads. These observations come from the host debugger with no guest logging patch.

For gameplay, `world` contains `scene_kind` (0 outdoor, 1 indoor, 4 transition), `room`, `player_x`, `player_z`, `online`, `npc_draws`, `weather`, `local_slot`, `roster_mask`, `remote_draw_mask` and `remote_draws`. Use the actual scene and submitted actors. Online scenes also include `epoch`, `connection_generation`, `roster_fresh` and `protocol`. Observe the validated handshake, wire version and actual Pong header as `validated_upgrade`, `wire_version` and `pong_header_words`. Never retain credentials or private frame payloads. The guest verifier requires the third local slot and the observed epoch. Offline scenes use a null local slot and zero roster masks. The `camera` contains the three-component arrays `eye` and `target` and the observed `width` and `height`. Preserve the original viewport for projection checks.

Resource runs also record `retraces`, `paused`, `tls_bytes` and `network_managed_allocations` per frame. Observe `adapter`, `credential` with `deadline_us`, verified `upload`, `download` and `publication` with `bytes` and `verified`, and `wss-ready` at their actual boundaries. The [ISO scenarios](payload/tools/iso-smoke.py) and [startup checks](payload/tools/iso_evidence.py) specify the extra scene events for title, daylight, water and residency. ISO events include `world_ready`, `title_ready`, `game_start`, `display`, `save_committed` with quit flag and sequence, `flight_land` with seed and `path_residency` with path bytes. Track both suspension and restoration of terrain and floors, model demotions and restores, and `water_draw` and `water_optics` when applicable. ISO verification checks every original VI position and RGB digest and retains the controller events. After each clean shutdown, multi-boot tests rename the observer file and recording directory before starting the next child. Inputs, prompts, device identity, card readback and companion acknowledgements remain independently checked.

## MEM1 and pacing

Trace each change to arena or allocator ownership, including temporary allocations. Report `allocator`, `native_free`, `managed_bytes`, `protected_bytes`, `ordinary_block` and `protected_block` in bytes. The last two are independently usable largest managed payloads after headers. The required capacities are 5,248 KiB managed and 512 KiB protected. Every native minimum must leave at least 819,200 bytes. For the lowest sample in each window include an independent `probe` with the same `allocator`, `at_us`, `bytes` and returned 32-byte-aligned `address` inside MEM1. When several intervals tie, verify each tied minimum. In a disposable emulator fork use `method` equal to `fork` and record `discarded` after disposal. Offline replay uses `method` equal to `replay` with positive `requests` and `matched_requests` that agree for the exact allocator. Unverified minima block certification.

The full baseline and online runs use the same release ISO, settings, setup records and route. Each full steady group has four 60-second segments and the extended group has 21. The verifier pools the observed intervals and computes the nearest-rank 95th percentile. The development pilot cannot qualify a release. The VI clock, lossless frame hashes and controller boundaries must agree independently. A passing host fixture is separate from target evidence.
