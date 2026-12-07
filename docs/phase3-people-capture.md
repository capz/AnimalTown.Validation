# People screen capture

This opt-in functional capture uses the ordinary controller and the actual
online owner fixture, with the console plus its two managed companions.
It does not establish release, resource, or physical-console qualification.
The original screenshots require visual review against the approved People
board. The controller navigation follows the People menu in AnimalTown source
`60886d0ebc2749694265c6864ec843c5f3c92ff1`.

On a genuine independent CI runner, after building the matching online ISO:

```powershell
pwsh tests/server-integration.ps1 -PublicTunnel -DolphinIso EXACT_ISO -DolphinPeopleCapture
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
