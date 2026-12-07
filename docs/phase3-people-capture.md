# People screen capture

This opt-in functional capture uses the ordinary controller and the actual
online owner fixture, with the console plus its two managed companions.
It does not establish release, resource, or physical-console qualification.
The original screenshots require visual review against the approved People
board. The controller navigation follows the People menu in AnimalTown source
`60886d0ebc2749694265c6864ec843c5f3c92ff1`.

On a genuine independent CI runner, after building the matching online ISO:

```powershell
pwsh tests/server-integration.ps1 -PublicTunnel -DolphinIso out/AnimalTown-EXACT.nkit.iso -DolphinPeopleCapture -DolphinPeopleOutputRoot out/people-capture/EXACT_32_LOWERCASE_HEX/target
```

This option is limited to the owner/Slot A target. Guest, matched-resource and
prepare-only modes reject it. Without the option, the owner and guest scenarios
retain their normal controls and report requirements. It adds no collection
budget or publication caller.

After the existing three-human, movement and chat checks, the optional segment
opens People through START and the third online-menu row. It captures the People
list, self view-only feedback, the selected person's settings, confirmed mute, received
messages, report confirmation with Cancel selected, report submission and
confirmed unmute. The default Cancel is exercised before an explicit Send.
Selecting self leaves People open with its view-only status; it does not open a
separate self screen. Confirmation has Send at row 0 and Cancel at row 1, with
Cancel initially selected. After cancelling, the controller reopens the same
message and deliberately moves once down (wrapping to Send). The source-selected
message is the existing fixture's `Hello from GuestA`.

The opt-in fixture observer reads only its disposable accounts' state. Bounded
booleans, counts and receipt hashes establish the exact mute, selected-message
report and unmute effects; it exports no account rows, credentials or card
contents. A changed cursor, different report text, missing successful receipt,
unexpected previous operation or stopped presentation fails the segment.

`--people-observer-checks` runs the focused command-body/receipt parser checks.
`--people-observer-db-checks` additionally uses the existing disposable
`ANIMALTOWN_TEST_CONNECTION` and its own generated schema to test the observer's
SQL joins, bounds and negative cases through a read-only connection. This is
an observer-I/O check, not a server gameplay claim. The opt-in target runs it
before starting the real console fixture. Every actual target observation
then reads the production server's committed rows.

Original screenshots are named `online-play-people-*.png`. The explicitly
nonqualifying `online-people-capture.json` retains the bounded observations and
their screenshot names. Its observations do not prove that the rendered UI
received a reply; the screenshots remain the visual witness. No synthetic
controller test substitutes for that target evidence.

The segment then leaves chat settings, People and the online menu with three
Back presses, with GuestA unmuted, and resumes the
existing fence/reconnect, home publication, acknowledgment, clean-exit and
independent raw-card verification. A visual capture cannot bypass any of these
requirements or turn a failed target attempt into a passing release.

## Independent development request

The separate `Development People capture` workflow accepts a temporary request
PR that changes only `people-capture-request.json`. The request is one commit
directly on the published harness main commit; it is not intended for merge.
Its complete bounded schema is:

```json
{"schema":1,"source_sha":"<40 lowercase hex>","main_sha":"<40 lowercase hex>","harness_sha":"<40 lowercase hex>"}
```

The source must already commit that published harness pin. The workflow checks
out the exact source, freezes current source main against the requested main,
and restores and verifies only the source-committed harness. New bridge and
exporter code must be published and adopted before requesting the capture;
request-head helper code is never grafted onto an older source pin. A source
main change or a published harness base change before preflight requires a new
explicit request. Both main snapshots are frozen once; later branch advances
cannot retarget the running capture.

Only a genuine independent Linux GitHub runner can use the opt-in target. The
workflow builds a private game with `-Target game -OnlinePlay` and the existing
pinned builder, retains the existing disposable HTTPS/WSS backend fixture,
then uses the normal owner/Slot A control, clean-exit and card-oracle path.
The normal source release workflow, default online-disabled build, required
checks, publisher and resource collector are unchanged. The separate workflow
has a 140-minute development ceiling, with the existing 45-minute game build,
15-minute environment and 45-minute capture step ceilings. These are not new
full-resource budgets or hardware acceptance limits.

`people_capture.py prepare` freezes source/main/harness/build/run identities
and chooses a fresh private `out/people-capture/<run>/target` directory.
`people_capture.py export` copies only the eight exact original People PNGs,
the bounded original People observation JSON and public identity/outcome JSON.
Cards, credentials, ISO, Depot, recordings and private log trees are not artifact
inputs. Exported images still require human visual review. Even a complete
image set after a later lifecycle failure keeps the failed job outcome and the
`not-evaluated` qualification decision.

The extraction's retained resource and guest callers also use the restored
opt-in `DolphinTarget.ps1` bridge. Their existing profile, scenario, selected
card, explicit-output, canonical card checks and deadlines remain unchanged.
Prepare-only remains an explicit loopback fixture operation after backend
readiness. With no target options, the current backend/tool/NPC/recovery tests
execute their ordinary path without loading any target helper.
