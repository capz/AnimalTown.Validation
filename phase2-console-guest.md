# Console guest acceptance

This work extends the existing owner scenario with a console visiting a different
town. Preparation, host checks and report tests do not establish an actual
console result or physical GameCube acceptance. The source and pilot pins remain
unchanged until the reviewed harness is published and adopted.

The driver provides `-DolphinOnlineScenario guest-return|guest-rooms|guest-reconnect` and
`-DolphinGuestCardSlot A|B` on `tests/server-integration.ps1`, with the existing
`-PublicTunnel -DolphinIso EXACT_ISO` genuine CI requirements. The owner default
and its movement/chat/reconnect gates are retained. Guest modes require the
matching original-evidence verifier from the same immutable payload; a report
or successful card check alone cannot establish complete guest acceptance.

The normal guest uses the ordinary two-card chooser, profile 1 and **Visit a
friend** action. Two actual managed peers occupy owner slot 0 and guest slot 1
before the console joins slot 2. Source draw observations must include both
remote slots 0 and 1. The console moves using journalled presentation-clock
inputs. Movement requires a fresh authoritative input acknowledgement and a
displaced observed pose in the same connection, epoch, visit, reservation,
profile and room, after world/draw readiness. It returns through Publishing →
read-back Published → acknowledged
Ready, leaves the online menu and renders its original home again.

A clean emulator exit precedes both private exports and the independent C#
oracle. The oracle reloads the selected card with production save code and checks
its original town/seed/resident identities, profile and private holdings against
the retained private initial state, as well as the acknowledged fingerprint and
Ready journal. It compares all logical records on the other card. Separately,
the driver freezes that other prepared raw image before launching the emulator,
rejects any boot-time change and compares it again after clean shutdown.
Only then can the report pass. Raw images, credential records, initial snapshots,
private oracle and raw-image digest are removed by the owning cleanup.

The guest fixture's public description, status and serialized control/ACK all
carry the same fresh run ID. Controls use only named fixture points, companion
slots 0/1 and the actual house/shop portals. Unknown controls, stale ACKs and
changed role/card/profile cannot become success. The fixture labels its own
status `target_qualified: false`; it never supplies the target's pass decision.

Rooms use ordinary presented movement and A, with actual accepted managed-peer
portal commands. Both house and shop exercise outside-before, inside-both,
inside-owner-only, inside-other-guest-only, outside-after and outside-both.
The actor absent from an interior occupies the other interior at the same
validated in-view XY, with distinct owner/console/guest offsets. The shop route
uses the validated aisle waypoints around its island. Every state has entry and
settled source scene observations separated by at least 100 source scenes, with
original camera/pose/control joins and actual per-room remote render masks.

Reconnect fences only the disposable console's exact active connection. The
driver requires fresh native reconnect/WSS/world synchronization, a new observed
connection with the same visit, reservation, epoch, profile and seat, then new
accepted stick movement. Separate before/after source captures retain both
remote actors. The console replay cursor remains explicitly unknown.
Input numbering restarts on a new connection. A bounded ordinary warmup must
first produce an observed pose away from the actual settled pre-fence stage,
under the fresh connection and unchanged membership. The retained warmup
status becomes a fresh baseline; a second movement must still advance its
actual ACK and displace it again inside the new source capture. Warmup cannot
stand in for that required movement or invent an observer connection ID.

Every case freezes an owning source/main/version/ISO/harness/manifest receipt
before launch and rechecks it after collection. The public graph contains only
explicit original AVI segments, six configurations, source scene images and
qualification packets, run-bound control/status JSON, the actual emulator
package receipt and the independent final card witness. A pinned derivation
exports only allowlisted native markers; blanket emulator logs and private
cards are not part of this graph. Final assembly runs after C# verification and
hashes the final report without adding a report-to-run backlink.

Guest attempts use fresh
`out/online-dolphin-<mode>-<A|B>/<GuidN>` directories and reject reuse or links.
An owning caller can select one exact fresh path with `-DolphinGuestOutputRoot`.
It assembles the closed catalog with:

```text
python3 tools/online-play-smoke.py --write-guest-catalog BUILD_MAP_JSON OUTPUT RETURN_A RETURN_B ROOMS_A ROOMS_B RECONNECT_A RECONNECT_B
```

The build map contains the existing exact thirteen B5 artifact keys. Its paths
are relative to that map file (or owning absolute inputs), and must lie inside
the output catalog's public root. Each explicit run is
`emulator/online-guest-run.json`; all references within it are relative to its
own emulator directory. The catalog checks fixed case order, unique fresh run
identities and identical frozen build identities. It emits no acceptance flag;
the strict original-evidence CLI receives expected identities from owning build
state separately. No glob, latest attempt or report-selected identity is used.

The focused compatibility test runs the actual producer and preparation API on
all six deliberately nonqualifying fixture cases. It checks the closed original
inventory, including nested B4 screenshot receipts, then requires the actual
strict CLI to reject their invalid recordings. This does not substitute a
successful verifier or establish a target result.

## Required final consumer wiring

Manual invocations do not close Phase 2. Bundle 6 must explicitly adopt the
published immutable harness and require the owner scenario plus each approved
guest case in the merge/release pipeline. The complete coverage matrix is the
three named guest modes with both A/B variants; any deliberate coverage sharing
needs review before it replaces a case. Use the same exact packaged ISO and
source/main/harness snapshot for every case. Failed, cancelled, skipped or
missing required cases remain failures, and reruns may not choose another
candidate's report.

`actions/release-tests/action.yml` currently invokes only the default owner
scenario and retains only `out/online-dolphin`. Its consumer must explicitly
select the guest cases and retain their explicit fresh attempt directories.
The build receipt binds the requested mode, slot and run to the exact
source/main/version/ISO/harness/manifest identity. Retain the original AVI and scene/control evidence
by explicit case and immutable CI artifact identity; never upload private
subdirectories or a blanket output tree. Runtime and storage placement require
actual measurements before assigning full-case budgets.

Source `tools/publish-release.ps1` currently validates and copies only owner
evidence through `Copy-OnlineEvidence`. Its future guest consumer must validate
the exact required case set, mode/slot/run identities, the full clean-exit and
both-card oracle receipts, and independent room/reconnect original evidence.
Keep the owner validator intact. Use fixed unique public filenames such as
`guest-return-a-report.json` and bounded selected screenshots in the existing
flat `release/scenarios/online/` namespace. Original videos and their complete
proof graph belong to the immutable CI artifact when they exceed the existing
Depot limits; the Depot retains bounded public references/summary only.

Do not extend the current 4096-file/2-GiB Depot budget or publish nested private
payloads to accommodate a case. Attach every nonfinal guest report before final
Depot preparation. Then the existing external full-resource verifier must bind
that final prepared asset set; no guest attachment may mutate it afterward.
PackageOnly, PublishOnly and existing-release paths keep their strict resource
publication guard. Source `tools/release-bundle.py` keeps its flat online
allowlist, and new guest filenames must remain within that policy.
