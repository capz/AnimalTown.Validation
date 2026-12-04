# Console guest evidence consumer

`payload/tools/guest_cases.py` independently verifies the three guest modes on
both card slots. `verify-online-guests.py` is its public command. An editable
report, a component test or a prepared summary cannot authorize publication.
Only the strict command's successful result grants guest qualification. This
is emulator evidence; it never claims physical console qualification.

## Owning identities and public graph

The catalog has exactly `schema:1`, `kind:"animaltown-console-guests"`, `build`
and `cases`. `build` is the existing B5 thirteen-artifact map: `version`, `iso`,
`nkit_receipt`, `depot`, `revisions`, `depot_build_receipt`, `package_lock`,
`sdk_package`, `engine_package`, `sdk_config`, `validation_lock`,
`validation_receipt`, `validation_manifest`. Its paths are catalog-relative.
B5 verifies the actual ISO/Depot application bytes and owning receipts.

Each case has exactly `mode`, `slot`, `run_id`, `run`. The six required pairs
are `guest-return`, `guest-rooms`, `guest-reconnect` crossed with literal `A`,
`B`. Each has a fresh distinct canonical GUID N run ID (32 lowercase hex).
`run` is a reference with exactly `file`, `bytes`, `sha256`.

All references inside a run are relative to that run file's parent. Every
reference includes actual nonzero byte length and lowercase SHA256. Paths are
portable relative ASCII and cannot traverse parents, links or private paths.
Raw `.raw`/`.gci` images, card/record/credential/oracle directories, private key
files and known `AT-*`, `AnimalTown-Link*`, `AnimalTown-Service*`,
`AnimalTown-Online*` records are forbidden independently by preparation and
strict verification. The graph contains explicit files, never a directory scan.

The exact run fields are:

```
schema kind run_id mode slot selected_profile local_slot
build_receipt dolphin_package fixture_public protocol_status report card_receipt
card_verifier_exit_code shutdown configurations native_markers marker_derivation
recordings controller_journal control_journal movement return captures reconnect
```

Run kind is `animaltown-console-guest-run`; profile is 1 and console slot is 2.
The original prelaunch build receipt binds `schema`, `commit`, `mainCommit`,
`harnessCommit`, `harnessManifestSha256`, `version`, `tag`, `isoName`,
`isoSha256`, `onlineMode`, `selectedCardSlot`, `fixtureRunId`. It binds no
preliminary Depot digest. Thus publication can preserve the unchanged relative
catalog tree and place the final immutable Depot at `build.depot`; strict B5
validation then returns the final actual `build.depotSha256`.

`dolphin_package` is the original package record from the same existing target
image, including matching executable build ID and symbols/package versions.
All six cases must use the same identified executable and normalized original
configurations: four Dolphin INIs plus selected public `AnimalTown-Debug` and
`AnimalTown-Video` bytes. Only existing per-run card path prefixes are normalized.

## Original controls, status and return

`controller_journal` is `{schema:1,kind:"console-guest-controller",run_id,actions}`.
Actions use existing B5 presentation-bound controller records. The verifier
joins them to original AVI cursors, not elapsed host time.

`control_journal` is `{schema:1,run_id,receipts}`. Each receipt has exactly
`request`, `ack`, `request_file`, `ack_file`, `recording_before`,
`recording_after`. Inline objects must equal their original files. Request IDs
are consecutive, one at a time; requests/ACKs bind the same run/id/op. Accepted
operations are `stage`, `walk`, `enter-room`, `exit-room`, `fence`, `stop` with
only their documented companion/point/building fields. Last ACK is `stop`.
Managed room history and final poses must follow ordinary movement/portals.

`movement` has exactly `before_status`, `after_status`, `recording_before`,
`recording_after`, `action_indices`. Status references are exact original C#
public snapshots. The same live membership must observe a new accepted input
ACK, displacement and original stick action, also present in original source
world packets. Both managed companions are slots 0/1. Console replay cursor
remains null/unknown; the companion observer cursor is not a console cursor.
Initial accepted movement must lie inside the first outdoor original capture.

`return` has exactly `status`, `recording_before`, `recording_after`,
`marker_start`, `marker_end`. Final status must match `protocol_status` and the
original final revision. Derived original native markers must show phase
3 Publishing, 4 Published, 0 Ready at that revision, followed by online-menu and
home-world readiness. The pre-cleanup C# card receipt must match run/profile/
card/checkpoint, all four resident/home identities, private inventory/economy,
selected-card origin, distinct destination and Ready journal. Its other-card
scope remains `logical-records`. Separately, the final report must confirm the
driver's raw other-card equality after actual clean exit, without forced kill.
This is the existing CI witness; no execution signature is invented.

## Native marker derivation

The public stream deliberately omits blanket emulator/host shutdown logs.
`native_marker_export(text, manifest)` returns `(utf8_bytes, derivation)` using
only canonical qualification START/EVENT/PACKET records, fixed online lifecycle
markers, numeric journal/video markers, normalized home-ready and normalized
required failure presence (no raw failure detail). Its own executed module
SHA256 must equal `tools/guest_cases.py` in the pinned manifest.

The derivation has exactly `schema:1`,
`kind:"animaltown-guest-public-native-v1"`, `producer:"tools/guest_cases.py"`,
`producer_sha256`, `source:"source-debug-output"`,
`scope:"derived-allowlisted-markers"`. The verifier checks the canonical stream
again and rejects required failure markers or unknown bytes. Marker offsets
refer to these exact derived bytes. Excluded private logs are not independently
re-audited and cannot be claimed as original public evidence.

## Captures, rooms and reconnect

Captures are ordered `outdoor` for return; `outdoor`, `house`, `shop` for rooms;
`outdoor-before`, `outdoor-after` for reconnect. Each has exactly `label`,
`start_marker`, `qualification_log`, `recording_start`, `recording_end`,
`export_cycle_begin`, `export_cycle_end`, `export_cycle_observations`,
`observations`, `settles`. START has `session`, `sequence`, `clock_us`, `line`,
`marker_stream_byte_offset`. Existing B5 decoders join the source's full frozen
242-packet export, original AVI presentations and export-cycle screenshots.
Guest checks do not reuse owner slot 0/mask 6 or full-resource sample thresholds.

Each observation has exactly `name`, `world`, `camera_eye`, `camera_target`,
`camera_evidence`, `recording_before`, `recording_after`, `screenshot`, `status`,
`control_ids`, optionally `goal`. Camera evidence contains both original
camera-eye/target packet observations. Every screenshot includes length/hash.
All source packet sequences and packet schedule are checked. Loading scene
kind 4 may explicitly lack a camera between room states; every claimed state
and every intervening settled world packet requires the current actual camera.

Each state has `STATE-entry` then `STATE-settled`, with exactly one settle row
`{entry,exit,min_scene_delta:100}`. The original source scene delta must be at
least 100; all intervening world packets must preserve room/seat/roster/mask.
They must also retain the console's paired XY within the ordinary tolerance;
interior states use the validated common console point.
This is a fixed source-scene assertion, not a new job/runtime budget.

Outdoor state is `both-visible`, remote mask 3. House and shop states are fixed:

| State | Mask | Managed peer rooms |
| --- | --- | --- |
| outside-before | 0 | both in the observed interior |
| inside-both | 3 | both with console |
| inside-owner-only | 1 | guest in the other interior |
| inside-other-guest-only | 2 | owner in the other interior |
| outside-after | 0 | both in the observed interior |
| outside-both | 3 | both outdoors |

The six route names `house-visible-{owner,console,guest}` and
`shop-visible-{owner,console,guest}` share each role's actual validated XY
across house room 1/building 0 and shop room 24/building 7. Distinct role offsets
avoid total occlusion. The absent peer stays at its overlapping in-view XY in
the other interior. Original camera packets and owning-source FOV/configured
display aspect must project all three positions in view, so zero mask cannot
pass merely because a peer stands outside the current camera. Current peer
movement/portal ACKs are joined to each scene; console portals require ordinary
original A-button actions.

Reconnect additionally has exactly `before_status`, `after_status`,
`recording_before`, `recording_after`, `fence_control_id`, `world_sync_ready`,
`marker_start`, `marker_end`, `movement`. Stable visit/reservation/profile/seat/
epoch, a new actual connection, bound fence ACK, ordered fresh WSS/world sync,
distinct before/after source connection generations, both actual remote draws
and new accepted movement are required. No replay cursor continuity is inferred.
Post-reconnect movement must lie inside the later outdoor capture with the new
actual source connection generation, rather than borrowing earlier footage.

## Preparation and strict command

Trusted callers derive FOV using
`owning_camera_fov(source_root, expected_source)`, which reads the committed
owning `CylinderWorld.CameraFieldOfView` only after exact Git HEAD matching.
An arbitrary report cannot choose projection parameters. The expected map is:

```python
expected = {
    'source': source40, 'main': main40, 'harness': harness40,
    'harness_manifest_sha256': manifest64,
    'camera_fov_degrees': owning_camera_fov(source_root, source40),
}
prepared = prepare_guest_summary(catalog, catalog_path.parent, expected)
```

Preparation returns `summary`, `inventory`, `inputs`. It hashes named original
files without FFmpeg/full decoding. Summary kind is
`animaltown-console-guest-capture-summary`, with `schema:1`,
`qualification_decision:"not-evaluated"`, `physical_hardware:false`, `owning`,
`cases`, `capture_digest`, `original_files`, `original_bytes`. `owning` contains
source/main/harness/manifest/version/tag/ISO name/hash/DOL hash. Each of six case
rows contains case ID/mode/slot/run ID and original file/byte counts.

Inventory kind is `animaltown-console-guest-original-inventory`, with `schema:1`,
the same `owning`/`cases` and sorted catalog-relative `files` references.
`capture_digest` is SHA256 of canonical compact sorted-key ASCII JSON inventory.
The named selection excludes the catalog, all build-map files (especially the
mutable final Depot), prepared receipt, final proof, producer ZIP and whole-graph
hashes. It therefore has no final-packaging hash cycle. `inputs.files` includes
absolute path to byte/hash records for the caller's closed transport/mount;
`inputs.snapshots` and `inputs.unchanged()` guard actual original file stats.
Those in-process handles grant no qualification.

```text
python3 -B tools/verify-online-guests.py PUBLIC/guests.json \
  --expected-source SOURCE40 --expected-main MAIN40 \
  --expected-harness HARNESS40 --expected-harness-manifest-sha256 MANIFEST64 \
  --expected-camera-fov OWNED_FOV \
  --prepare-summary SUMMARY.json --inventory-output INVENTORY.json
```

Preparation exit 0 means only that the nonqualifying summary was constructed.
Strict invocation uses the same identities with `--output PROOF.json`, omitting
both preparation flags. Only exit 0 plus `comparison.result:"pass"` and both
provenance booleans true authorize guest acceptance. Missing, canceled, skipped
or inconsistent cases fail closed/inconclusive. Caller must honor exit status
and use fresh output paths. Actual full-case runtime/storage and workflow
placement remain unset pending measurements; no source release wiring is added
by this bundle.

`payload/tests/guest-cases.py` supplies importable `GuestEvidenceFixture` for
explicitly nonqualifying preparation integration tests. Its synthetic AVI/PNG
are intentionally invalid; actual strict whole verification must reject them.
