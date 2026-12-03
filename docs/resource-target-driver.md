# Matched resource target collector

This opt-in collector drives the actual online-capable GameCube ISO on Dolphin.
It prepares one owner card through the production save repository and starts
two fresh emulator processes with byte-identical initial owner records, public
debug/video preferences, formatted-card template, BBA configuration and ISO.
The baseline never opens an online session. Online uses two distinct companions
against the same disposable public HTTPS/WSS backend. Do not publish private
cards, credentials, exported records or database contents.

Run through the existing independent public-runner environment:

```powershell
./tests/server-integration.ps1 -PublicTunnel -DolphinIso out/AnimalTown.iso -DolphinResources -ResourceProfile development
```

`development` collects 600 valid scene intervals in each of three steady groups
and 3600 in the extended group. It is an incomplete experiment, never full
resource acceptance. `full` declares `dense-winter-fixed-v1`: four consecutive
60 guest-second segments in EACH `steady-dense-1/2/3` group and 21 consecutive
60 guest-second segments in `extended-dense`. Every segment is retained and
pooled, with minimums of 6000 intervals per steady group and 36000 extended.
There is no best-run selection, trimming, replacement or automatic retry.
Native source anchors and original AVI VI spans must independently establish
the actual duration; controller wall-clock deadlines establish no performance
measurement. Allow about two hours for the full pair in the existing job.

The fixture uses the current valid UTC winter calendar date. No custom RTC,
season preview, time preview or AI freeze is set. Actual winter, snow support, loaded
terrain, camera, roster and remote renderer submissions must be observed in
the target packets; prepared labels cannot establish them. Cold rooms follow
the prepared walkable route and real portal admission. A closed NPC door fails
that attempt rather than manufacturing an interior acknowledgement.
Natural snow/rain particle submissions are retained and matched when present;
dry winter weather is valid and is never relabeled as active snowfall.

Online captures `pairing`, `maximum-sync`, `wss-setup`, `cold-rooms`, `reconnect`,
the steady groups and extended group. Baseline captures cold rooms and the same
steady/extended plan. Pairing starts before the first adapter request using the
ordinary first loading-screen control poll. Maximum sync requires the real
upload completion, verified download, publication/readback and Ready journal;
choosing a menu action is insufficient. Debug-only bare L+R keeps the ordinary
setup poll before ticket/connect work while X starts a fresh setup capture.
Frozen export and dismissal preserve that prefix. No new player panel exists.

Production credentials retain their 600-second lifetime. Before a timed online
segment, the collector requires at least 90 source-clock seconds remaining,
with a five-second conservative reserve. If renewal is due, it holds the normal
setup boundary until legitimate expiry, captures `renewal` separately, continues
the existing finished pairing panel and verifies a higher actual generation.
Companion status retains actual generations, stable visit hashes and all bounded
HTTP 101/subprotocol/Pong observations. Connections may change between segments;
the collector makes no uninterrupted 20-minute-connection claim. Any missing
deadline event, lost roster, failed renewal or incomplete export fails the run.
Companion `prepare` commands run only between captures and query actual
database-clock access expiry. Both guests need 300 seconds remaining before a
timed segment; replacements are serialized there and preserve actual memberships.
The idle fixture never replaces a companion inside a measured window. If expiry
occurs while measuring, the attempt fails rather than concealing a coverage gap.
The final cold-room return settles the actual dense-view pose within 0.10 units.
After reconnect or renewal, an explicit `positioning` capture settles and records
the pose again before static sampling. These retained preparation windows do not
replace, trim or contribute intervals to the predeclared steady groups. A steady
capture performs no corrective walk and fails if its starting pose exceeds 0.125.

`resource-run.json` schema 1 records role/profile, predeclared plan, fixture and
ISO hashes, all native START/event records, actions with original AVI cursors,
each window/segment/attempt including failures, immutable waypoint images,
world/camera acknowledgements, companion request/acknowledgements, unmodified
frozen packet logs, all original AVIs, clean shutdown and independent card proof.
Automatic setup waits for the subsequent ordinary loaded-world boundary before
export. Dismissal requires at least 500 original AVI presentations and two actual
CRC-valid frozen packet-index wraps in the same capture. The retained pixel and
recording acknowledgements show a full Complete-driven export cycle even if
loading pulses contribute extra AVI frames. This guard does not replace B5's
independent complete 242-packet assembly from the original recording.
Setup retains exactly one ordered `WORLD SYNC READY` line and its original UTF-8
byte offset between this capture's START and first valid same-session frozen
packet. Its `world_exits_before_sync` counts only the original prefix before
that handoff. A new world exit during frozen export remains pending for the
next setup capture; missing or ambiguous handoff evidence fails the attempt.
After every cold-room transition, the original entry waypoint ACK is retained
before waiting for at least 100 later source scenes in the same capture and room.
The later packet, image, camera evidence and recording cursors are nested in
`entry.settled`, with `min_scene_delta: 100`; prepared top-level route order is
unchanged. The source simulates at 30 Hz and ordinary retraced world rendering
is at most 60 Hz. At the portal's commit tick 18, its 36-tick transition and
30-tick cooldown leave 48 ticks; 100 admitted scene advances conservatively span
50 ticks. This is settling before another ordinary A press, not direct portal
readiness telemetry or a timing qualification. Loading, source progress or
admission failures remain failures; the next actual room ACK still decides
whether the next portal succeeded. Wall time bounds failure waiting only.
Live screenshots steer the controller only. B5 must independently decode those
observations from the original recording and join session/sequence/source clocks.
Each cached camera packet has its own immutable image and original before/after
cursors in `camera_evidence`. World, eye and target packets carry their separate
source sequences; they are not described as simultaneous observations.
Paths in a run report are absolute or relative to that report's directory.
The collector never sets a resource `passed` field.

The clean-exit gate requires exit 0 without forced termination. Only then are
current logical records exported. The C# baseline verifier checks every original
record and the canonical checkpoint unchanged, with no travel journal. The online
verifier loads the actual exported home, checks identity/profile and its canonical
fingerprint against the acknowledged server head and Ready journal. The Python
finalizer only records that independent receipt and fails closed on missing
collection, shutdown or proof. Failed attempts retain public evidence; generated
private record directories and raw cards are removed inside their owned GUID run.

Full artifact verification follows packaging, before release publication. Reuse
the existing Dolphin image (which includes ffmpeg), mounting the same source
checkout and required NuGet archives/receipts, and run:

```text
python3 tools/verify-online-resources.py inputs.json --expected-source SOURCE40 --expected-main MAIN40 --expected-harness PIN40 --expected-harness-manifest-sha256 PAYLOADSHA --output resource-proof.json
```

`inputs.json` schema 2 contains `baseline_report`, `online_report` and the complete
`build` artifact references documented in `payload/docs/performance/resource-evidence.md`.
Expected identities come from the owning build job, never the candidate report.
Collector tests can precede NKit/Depot packaging: retain the exact test ISO hash
and report deferred artifact qualification rather than inventing missing build
receipts. The later published ISO must match that exact hash. Full B5 exit 0 is
required for full Phase 1 acceptance; a development exit 2 is explicitly incomplete.
Physical DOL-015 proof remains separate.

Focused local boundaries:

```text
python3 -B payload/tests/resource-target.py
dotnet run --project tests/AnimalTown.OnlineChecks -c Release -- --resource-target-checks
```

The pure checks cover input/record validation, observed movement, same-session
transfer completion, controller cleanup, private baseline proof and failed final
verification. They do not establish native, Dolphin or physical resource budgets.
