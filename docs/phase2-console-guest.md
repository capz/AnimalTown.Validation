# Distinct console guest fixture

This external fixture extends Phase 2 acceptance without changing the existing
owner fixture or production code. It does not claim that a Dolphin scenario or
physical GameCube qualification has completed.

The OnlineChecks entry points are:

```text
--guest-target-checks
--dolphin-guest-fixture ORIGIN OUTPUT A|B [--prepare-only]
--dolphin-guest-verify SELECTED_RECORDS OTHER_RECORDS INITIAL_FIXTURE STATUS RECEIPT
```

The console starts with an existing profile 1 and four distinct resident
identities/private holdings. Its home seed, town identity, appearance, wallet and
inventory differ from the destination and the other card. The managed owner
binds slot 0 and another managed guest binds slot 1 before readiness; the real
console must select its approved friend flow and receive slot 2. Only the owner
is the console's mutual friend, at friend index 0. The profile picker's initial
selection is derived from the actual stored home (profile 1); the driver explicitly
confirms profile 1 with A without moving down to profile 2. Slot A and Slot B
are explicit variants, with a different logical card in the unselected slot.
Debug/video preferences use the existing resource fixture's public encodings.

`card/`, `other-card/`, `initial-home/`, `initial-other/` and `private-home.json`
are private inputs. Initial record inventories include exact SHA-256 hashes.
Credentials, record bytes and the private oracle must never enter public
artifacts. `fixture-public.json` exposes only the fresh `run_id`, role/slot
selection, named normal portal points and companion appearances. The description,
status, requests, acknowledgments and final proof all bind that run. Status never
grants target qualification.

`control.json` uses schema 1 with an increasing integer `id`, `run_id` and `op`.
Only `stage`, `walk`, `enter-room`, `exit-room`, `fence` and `stop` are supported.
Movement/portal requests select the existing managed `companion` 0 or 1. `walk`
selects a named point from the public route; `enter-room` selects actual house
building 0 or shop building 7. Other fields, stale runs and out-of-order requests
fail. An identical immediately previous request may recover its original ACK.
`ack.json` echoes the run, ID and operation only after the actual command and
authoritative pose have completed. Portal transitions never set actor state
directly. A fence changes only this disposable console's exact active connection.
The fixture remains alive after acknowledged return until a final `stop` ACK.

The managed peers each retain one serialized receiver. Their optional pose
observer sees already received network frames and creates no extra participant
or connection. `acknowledged_input` is an actual observed console pose field;
`observer_cursor` belongs to the managed recipient. The console replay cursor is
explicitly unknown. Reconnect acceptance must use actual fresh connection,
stable visit/reservation/profile/seat, world readiness, movement and rendering.

The independent card verifier uses the production repository, canonical export,
credential banks and recovery journal. It requires the original home seed/town,
selected profile 1, all four resident identities/private pockets/economy/mail,
unchanged NPC identities, a newer publication, the acknowledged fingerprint and
a Ready journal bound to the same account/device/service/profile/revision and
the reservation fingerprint actually observed for this run. It
permits normal location, shared simulation, generation and travel/journal
metadata changes, not private economic actions in this Phase 2 scenario. Inputs
start in the current calendar window; a scenario spanning a personal calendar
boundary needs an explicitly reviewed expected calendar transition.

The other-card receipt proves exact **logical record** equality. The caller must
also compare the other slot's original raw-image SHA-256 after clean shutdown
before claiming that the whole card stayed unchanged. Verification cannot leave
a prior successful receipt after failure. The focused host checks use a
synthetic successful publication through the real repository and negative
mutations of every profile; those checks are not a successful target run.
