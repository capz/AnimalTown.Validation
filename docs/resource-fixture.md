# Dense winter resource inputs

Run the installed fixture against the selected AnimalTown source:

```text
dotnet run --project tests/AnimalTown.Checks -c Release -- --resource-fixture OUTPUT 2026-12-01T12:00:00Z
dotnet run --project tests/AnimalTown.Checks -c Release -- --resource-fixture-checks
```

The explicit UTC instant is an input to deterministic save preparation, not a
command to set Dolphin or console time. Use a currently valid winter date for
the later online run. The builder rejects nonwinter months and never changes
the RTC, TLS clock, debug season, time of day, AI or animation settings.
The fixed synthetic town IDs require an isolated disposable backend database;
do not import repeated runs into unrelated existing accounts.

`baseline/records/` and `online/records/` contain byte-identical owner records
written by the production `SaveRepository`. Their `canonical.bin` files contain
the same production public `OnlineTownProjection`. `companion-1/records/` and
`companion-2/records/` contain distinct deterministic homes for species 1 and 2;
the owner uses species 0. No formatted raw card, credentials or account links
are fabricated. Later integration must register disposable accounts, attach
the resulting credentials to identical owner copies, and use the existing raw
card materializer with its read-only formatted template.

`fixture.json` records actual serialized-record hashes and sizes, checkpoint
size/hash, canonical hash, explicit calendar input, ground/water/snow counts,
economic occupancy, companion inputs and an ordered route. The route contains
walkable outdoor waypoints plus explicit entrance/inside/exit points for
resident building 3 and the shop. Every ordinary segment is admitted by
production collision and elevation rules after save reload. It describes
controller destinations; it does not teleport the target or attest that the
target followed them. The fixed outdoor camera follows ordinary gameplay;
room camera actions and their observed orientation remain driver work.

The dense acre fills the existing 512-ground-object limit with trees while
preserving a route corridor, an authored pond, service buildings and six active
NPC starting positions. `prepared_visible_trees` uses production frustum and
horizon tests at the dense-view waypoint, not a screenshot or draw claim. The
existing `JobMaximumFixture` fills the four 128-letter Unicode inboxes, bounded
jobs, offers, rewards and outbox. This is synthetic slot occupancy intended to
exercise maximum serialization; it does not prove that companions were admitted
or that a transfer/publication completed.

The real calendar is decoded by `TownClock`, and `TerrainTiles.Season` must be
winter. The saved `TileTraffic` owns a real winter `SnowWear` checkpoint with
wear and recovery stamps. The game resets/restores snow on town entry and its
simulation/renderer independently reconcile the live effective season. Later
capture observations must therefore establish actual winter/snow residency on
both targets; prepared state or a render-preview label cannot establish it.
Focused host checks also link the real console simulation step. A test-only
partial helper calls the same private `ReadCalendar` method as the production
constructor before stepping, and the check requires the simulation's month to
match the decoded fixture calendar. Winter remains active and NPC journeys
advance without render/time overrides. The existing host partial supplies the
clock boundary and renderer owners; this does not establish a full renderer,
online console or physical adapter result.

These are inputs, not evidence of a target pass. `target_qualified` and
`physical_hardware` remain false. The future driver must use the same online
capable ISO and initial records, keep AI and clocks running, and bind actual
session, roster, draws, route, camera, frozen packets and recordings. Source,
SDK, harness and executable provenance are supplied by the owning resource
verifier rather than invented by the builder. Existing output directories are
refused to protect recorded inputs. Keep disposable raw cards, credentials and
private record payloads out of published artifacts; publish bounded receipts
and public observations instead.
