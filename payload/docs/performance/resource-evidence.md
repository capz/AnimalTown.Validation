# Resource evidence artifact checks

`tools/verify-online-resources.py` verifies supplied files and the existing
build receipts. It never accepts a precomputed frame report as the source of
measurements. It decodes the original frozen packet log and joins its embedded
full source SHA to the actual NKit/Depot files and their build identities.

The current driver does **not** produce session-bound protocol, continuous
roster, camera and route receipts. Until that owning producer is extended,
`qualification_provenance_verified` remains false, `comparison.result` remains
`inconclusive`, and the CLI exits 2. Numerical percentile bounds and zero
allocations within the native window are diagnostics; neither passes the gate.
There is no option to waive these missing observations.

## Explicit inputs

Supply a schema1 JSON object with `build`, `baseline` and `online` objects.
Paths are relative to that JSON file, or explicit absolute file paths. The
checker reads only the supplied files; it does not search repositories,
directories, services or accounts.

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

Each run requires `build_receipt` using the existing schema1
`online-play-build.json` fields, `qualification_log`, nonempty `recordings`
(an array of explicit capture paths), `fixture`, `canonical`, and
`configurations`. Fixture/canonical files must be disposable test inputs. Their
bytes are only hashed, never decoded or copied to the report. Credentials and
raw memory cards are not required. The fixture/recording fields do not make
these files exist in the current driver; absent inputs remain incomplete.

`configurations` maps exactly `Dolphin.ini`, `GFX.ini`, `GCPadNew.ini`,
`Logger.ini`, `AnimalTown-Debug` and `AnimalTown-Video` to their actual files.
All configuration values must match. Only the directory prefixes of
`Core.MemcardAPath`/`MemcardBPath` may differ between runs; their expected card
filenames and every device/timing setting remain checked.

Optional `online.protocol` names `request`, `response` and `pong_header` files.
These must contain the actual public, sanitized HTTP upgrade and twelve-byte
AnimalTown Pong header. The checker validates the nonce/accept pairing,
negotiated `animaltown.v1` and wire version1. Authorization/cookie headers are
rejected. Declaring a protocol name in JSON is insufficient. The current
fixture must be extended to save these observations and bind them to a capture
session; merely supplying compatible protocol bytes does not close that gap.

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

Suggested external test command:

```text
python -B tests/resource-provenance.py
```

Add this to the existing external profiling/self-test entry after review.
This bundle does not change source validation selection, the current readers,
release publication, Dockerfiles or emulator scenarios. Physical DOL-015
qualification remains separate.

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
