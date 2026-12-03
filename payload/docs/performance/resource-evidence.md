# Resource evidence artifact checks

`tools/verify-online-resources.py` verifies supplied files and the existing
build receipts. It never accepts a precomputed frame report as the source of
measurements. It decodes the original frozen packet log and joins its embedded
full source SHA to the actual NKit/Depot files and their build identities.

Schema2 consumes the target collector's session-bound reports and independently
decodes every explicitly listed original AVI presentation. A pass requires the
complete fixed sample plan, original source/video agreement, matched conditions,
the existing independent C# card proof, and the complete packaged-build joins.
Missing or contradictory evidence remains `inconclusive`; the CLI exits2 for
every result other than `pass`. Legacy schema1 remains readable and deliberately
inconclusive. Synthetic verifier tests do not establish target qualification.

## Explicit inputs

Supply a schema2 JSON object with `build`, `baseline_report` and `online_report`.
Paths are relative to that JSON file, or explicit absolute file paths. The
checker reads only the supplied files; it does not search repositories,
directories, services or accounts.

```json
{
  "schema": 2,
  "build": {"iso": "AnimalTown.nkit.iso", "other_required_fields": "see table"},
  "baseline_report": "baseline/resource-run.json",
  "online_report": "online/resource-run.json"
}
```

The build example is abbreviated; all table fields below are mandatory. Each
run report resolves its own file references relative to its report's directory.
The outer specification resolves build/report references relative to itself.
Explicit absolute paths are also accepted, including recordings retained by the
collector. No capture metrics supplied by the report can replace original bytes.

`build` requires these fields:

| Field | Existing owning output/input |
| --- | --- |
| `iso` | Actual compact `.nkit.iso` used by the console run |
| `nkit_receipt` | `out/nkit-validation.json` |
| `depot` | Same-build `-depot.zip` |
| `depot_build_receipt` | `out/depot-build.json` |
| `version` | `out/version.json`, including schema2 `mainCommit` |
| `revisions` | `out/build-revisions.txt` |
| `package_lock` | `game/AnimalTown.GameCube/packages.lock.json` |
| `sdk_config` | `global.json` with the selected MSBuild SDK |
| `sdk_package` | Actual selected `DolphinDotNet.Sdk` `.nupkg` |
| `engine_package` | Actual selected `Capz.Hypercube.GameCube` `.nupkg` |
| `validation_lock` | Source `validation.lock.json` |
| `validation_receipt` | `out/validation/validation-harness.json` |
| `validation_manifest` | Selected validation checkout's `payload.json` |

Each `resource-run.json` uses the collector's schema1 with a unique run ID,
role, exact ISO/build receipt, prepared fixture/canonical/public record hashes,
configuration file hashes, every capture START and EVENT, all attempted windows,
controller/companion journals, original native logs, and nonempty original AVI
references including lengths and SHA256. A failed, collecting, omitted or reused
capture cannot be selected away. Window packet-log bytes must equal their
session's exact lines in the original native output. Full source SHA and every
canonical frozen word must also agree with the independent original-video decode.
Credentials and raw memory cards are not required or retained by this checker.

`configurations` maps exactly `Dolphin.ini`, `GFX.ini`, `GCPadNew.ini`,
`Logger.ini`, `AnimalTown-Debug` and `AnimalTown-Video` to their actual files.
All configuration values must match. Only the directory prefixes of
`Core.MemcardAPath`/`MemcardBPath` may differ between runs; their expected card
filenames and every device/timing setting remain checked.

OBS64 records the actual source-observed negotiated HTTP101/subprotocol and
Pong fields on every scene, current epoch/connection generation, fresh roster,
and remote renderer submissions. Original live packets corroborate every source
scene sequence except exactly the documented final manual-freeze presentation
lag; interior gaps or reordered/replayed scenes fail. Cached camera packets keep
their own source sequence and individual original cursor/screenshot range.

Every claimed export contains all 242 frozen packets, matching the native log,
and a contiguous original-video export cycle of only that frozen identity.
Reported cursor ordinals/chunk offsets, observed index wraps, packet words and
screenshot hashes must agree with their individual original ranges. Loading
pulses or unrelated same-session video outside the capture cannot provide the
required measured duration.

The fixed full plan is `dense-winter-fixed-v1`: four 60-guest-second segments for
each of `steady-dense-1`, `steady-dense-2` and `steady-dense-3`, then twenty-one
60-second `extended-dense` segments. Every interval from every declared segment
is pooled; minimum counts are 6000 per steady group and 36000 extended. Each
group independently requires a conservative added-p95 upper bound <=1000us;
overflow or an overlapping uncertainty bound remains inconclusive. The shorter
development plan cannot pass. This is an aggregate of consecutive fixed samples,
with separately measured renewal/setup between segments, not an uninterrupted
single connection claim.

`pairing`, `maximum-sync`, `wss-setup`, `cold-rooms` and the explicit fenced
`reconnect` remain separate. Pairing START precedes the first real adapter work.
Maximum sync includes ordered native upload COMMIT, verified download,
publication/readback and a subsequent acknowledged Ready journal, with actual
checkpoint length. Renewal includes the actual unchanged credential deadline;
gameplay cannot extend beyond it. Every WSS setup is retained and owner source
connection generations advance. Optional explicit `positioning` windows stay
outside the static samples. Portal entry and its nested settled acknowledgement
retain at least100 further actual source scenes before another portal edge;
WSS handoff exit baselines use only output before the unique original world-sync
boundary, rather than consuming later expiry events. The host collector and
verifier allow at most 127 explicit companion preparation operations and retain
all 256 possible upgrade records (two initial connections plus two replacements
per preparation). Their limits are checked together; exhaustion remains an
explicit collection failure, never a request to trim history or retry a sample.

Winter proof requires actual town/rendered winter, snow-enabled terrain, ready
models and complete visible terrain. Snowfall is optional. Actual weather masks
must match corresponding segments. A changing snow/rain submission bit within
one static segment remains inconclusive because these counters do not establish
its particle distribution. Pooled weather masks cannot conceal different sample
workloads. Player/camera bounds also match per segment.

The existing separate C# process verifies exported private cards before cleanup.
The gate requires its successful invocation/exit status and hashed public receipt,
then cross-joins fixture/canonical/checkpoint identities and the final native
Ready journal to the fixture's acknowledged fingerprint. An editable outer
`passed` boolean cannot replace that proof. The public prepared record set,
canonical bytes, configurations, original videos/logs and owning receipts survive
private cleanup; B5 does not reload deleted cards or credential-bank bytes.

## Invocation and integration

Pass the expected source, main snapshot and harness revision from the build
job's established context, never by reading them from the candidate's report.
Also obtain the SHA256 of `payload.json` from that pinned harness commit; the
current installer receipt binds the revision and count but contains no manifest
digest, so a same-count manifest cannot be authenticated from that receipt:

```text
python -B tools/verify-online-resources.py inputs.json --expected-source SOURCE_SHA --expected-main MAIN_SHA --expected-harness HARNESS_SHA --expected-harness-manifest-sha256 PINNED_PAYLOAD_SHA256 --output resource-proof.json
```

The checker computes actual ISO/archive/configuration/capture/fixture hashes,
reads flat NKit payloads and boot DOL sections, checks every Depot runtime hash,
and checks NuGet archive SHA512/nuspec identities against the build receipts.
The owning package checks still enforce the complete runtime asset whitelist.

The solo baseline uses the same online-capable ISO without an active game
session. Native TLS live/window/lifetime values and the SDK-operation maximum
must be zero; compiled networking/BBA costs remain included. Online captures
must show exact native TLS session evidence. Both captures require gameplay
phase, complete presentation/native allocation coverage and the original heap
and save-reserve limits. Counter errors, contradictory maxima and incomplete
native accounting cannot be rescued by editable zero-allocation summaries.
Whole-network/libogc native ownership and the largest physical MEM1 allocation
remain explicitly unknown. This gate establishes Dolphin evidence only;
physical DOL-015 qualification remains unestablished.

Collection may run in Tests before final packaging receipts exist. Retain the
collector's exact tested ISO identity then defer the full build/session gate
until actual NKit, Depot and build receipts exist. Invoke the command above in
the existing FFmpeg-capable target environment after packaging and require exit0
**before publication**. Do not make Tests depend on later Build packaging, swap
the tested ISO, infer expected revisions from the candidate report, or treat a
development/incomplete collector result as the release gate.

Suggested external test command:

```text
python -B tests/resource-provenance.py
python -B tests/resource-sessions.py
python -B tests/resource-session-graph.py
```

The existing self-test workflow runs these on both installer platforms. The
full graph uses actual synthetic build/packet/file joins and substitutes only
the independently tested AVI decoder boundary. The video tests also perform an
actual FFV1 roundtrip when FFmpeg is installed; an unavailable codec truthfully
skips that test. Neither test fixture is a target performance observation.

## Recording and controller producer foundation

`AviGuestClock(..., track_locations=True)` retains the original recording file,
chunk/payload offsets, payload length, file VI index and nonempty-presentation
ordinal. Repeated VI chunks advance time without inventing a rendered frame;
partial writes do not publish a location.

`resource_capture.PresentedInputs` records controller chords and movement with
those cursors before and after each action. It waits for real presentations,
uses bounded deadlines, releases a chord and neutralizes movement on failure,
and leaves incomplete actions explicitly incomplete. These observations alone
do not bind a frozen session or prove a route. The target driver and verifier
must still join session identifiers, scene acknowledgements and decoded video.
The driver must own a nonblocking controller descriptor. Pipe writes have their
own deadline; cleanup gets at most one second and records its failure separately
without replacing the original action failure. Windows pipe checks use the
explicit Python 3.13 selected by the self-test job.
Cleanup terminates an unfinished command before sending neutral commands. A
failed cleanup prevents further controller actions through that helper.
