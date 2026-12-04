# Received chat identity

Phase 3's first narrow bundle retains the already parsed reliable event cursor
on `OnlineChatMessage.Cursor`. It is a signed 64-bit durable event identity,
separate from the transport frame's unsigned sequence and the recipient's later
global replay cursor. The existing bounded 32-message history still stores the
original sender, name and text. Wire encoding, server commands and UI are unchanged.

`ChatIdentityChecks` is a permanent external managed suite registered in the
normal `AnimalTown.OnlineChecks` entry point. Its focused entry point is:

```text
dotnet run --project tests/AnimalTown.OnlineChecks -c Release -- --chat-identity-checks
```

It drives the actual `OnlineVisitState.Apply` parser with existing encoded events
and bounded production snapshot pages. It checks later hidden/world events,
equal-text messages, replay duplicates, history wrap/eviction, retained selected
values, cursor values above 32 bits, snapshot continuation and the existing report
command's sender/cursor fields. It performs no network, server, UI or card actions.
It also rejects valid chat prefixes with trailing bytes without changing empty
or full history, any retained message, the global cursor or a selected value.

Testing an unpublished source/harness pair requires an explicitly labeled managed
test overlay in an isolated source clone. That overlay cannot authorize publication
or change the source's committed validation pin. The parent owns eventual adoption,
full SDK emission and later approved People UI work. No target, physical hardware,
mute-state model or completed-job/reward qualification is established here.
