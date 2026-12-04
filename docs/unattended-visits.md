# Unattended visit acceptance

`UnattendedVisitChecks.Run(origin, check)` supplements `VisitChecks` with the
Phase 2 managed backend acceptance cases. This preparation commit adds the class;
its permanent CLI and default backend-gate activation await the separate console
guest driver integration. The planned focused command is:

```text
dotnet run --project tests/AnimalTown.OnlineChecks -c Release -- --unattended-visits ORIGIN
```

That integration will run it after `VisitChecks`, which retains the separate
recipient privacy, reconnect, reopened gate generation and stale membership
checks. The combined backend run must still pass the existing overall deadline;
this preparation commit does not establish that gate coverage.

Use a disposable backend with `OnlineGameplay:EnablePlay` and
`OnlineGameplay:WebSockets` enabled. Public origins require HTTPS/WSS; HTTP is
allowed only for loopback development. There is no certificate verification
bypass. Production request, command, connection and writer limits are unchanged.

The fixture imports real split saves, links disposable accounts, creates mutual
friendships and activates a matching card reservation for every new guest. One
owner and two guests join the real gameplay transport. A third guest receives
the specific capacity refusal without displacing either admitted guest.

After the owner socket and heartbeat stop, both guests continue receiving real
snapshots and heartbeating for at least 65 monotonic seconds, exceeding the
production 60-second actor lifetime. If the owning integration supplies
`ANIMALTOWN_TEST_CONNECTION`, a read-only query also verifies the original owner
has no unexpired stored actor. No database deadlines or gameplay clocks change.
Each guest then walks to the actual shop entrance and receives both the portal
command acknowledgment and the committed inside/outside pose.

Separate cases verify owner removal and account-authenticated blocking, the
specific denied reservation and ticket reasons, and immediate reuse of only the
retired seat. The unaffected guest retains its authenticated identity and
selected inventory. Replaying the old ended visit cannot remove its replacement.
Unauthenticated and device-token account-block attempts fail before the real
account block. Closing the gate revokes both remaining sockets and denies entry.
The receive pump and commands share one receive owner; timeouts or projection
parser errors cannot count as proof of revocation. Every peer disposes its
heartbeat, socket and awaited receiver on exit.

The focused local HTTPS/WSS run against source
`057a95ea4e8bc07c35bbdce2ccd060997c918e97` passed 198 checks in 98.793 seconds,
including the read-only expiry assertion. It used an ignored test-source CLI
overlay and an isolated server with a normally trusted test certificate. An
earlier launcher setup attempt omitted the existing
WebSockets setting and failed at ticket HTTP 503; that failure is retained and
is not a production defect. These managed checks do not qualify native console
startup, card return/publication, resource budgets or physical hardware.
