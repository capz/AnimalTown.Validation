# Console guest acceptance

This work extends the existing owner scenario with a console visiting a different
town. Preparation, host checks and report tests do not establish an actual
console result or physical GameCube acceptance. The source and pilot pins remain
unchanged until the reviewed harness is published and adopted.

The first bundle provides `-DolphinOnlineScenario guest-return` and
`-DolphinGuestCardSlot A|B` on `tests/server-integration.ps1`, with the existing
`-PublicTunnel -DolphinIso EXACT_ISO` genuine CI requirements. The owner default
and its movement/chat/reconnect gates are retained. The next guest modes are
`guest-rooms` and `guest-reconnect`; they fail closed until their driver and
original scene/video checks are installed.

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
select the guest cases and retain their distinct
`out/online-dolphin-guest-{return|rooms|reconnect}-{A|B}` directories. The build
receipt now binds the requested mode and selected slot in addition to the exact
source/version/ISO identity. Retain the original AVI and scene/control evidence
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
