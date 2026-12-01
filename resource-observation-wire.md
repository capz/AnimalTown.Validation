# Resource observation contract

Qualification wire schema 2 retains the schema 1 packet structure and kinds 2–8,
and adds kind 9, OBS64. It has 709 canonical u32 words, 240 data packets and two
receipts. Each record is split into at most three u32 values per packet. Meta is
`[2,709,aggregateCRC]`; End is `[240,709,aggregateCRC]`. Packet CRC, aggregate CRC,
strict zero padding and complete record coverage retain their previous rules.
The decoder continues to accept schema 1 independently; mixed schemas fail.

OBS64 is scalar storage in the admitted capture object. The seven recording
arrays are unchanged. OBS64 words are:

| Words | Meaning |
| --- | --- |
| 0–5 | OBS schema 1, availability, invalid flags, scene count, first and last scene sequence |
| 6–9 | Start and freeze guest clocks, low/high u32 each |
| 10–13 | First room, last room, observed room mask, scene kind mask |
| 14–17 | Player X min/max, Z min/max |
| 18–29 | Camera eye X/Y/Z min/max, then target X/Y/Z min/max |
| 30–37 | Weather, NPC draw, remote draw, human roster: AND/OR pair each |
| 38–45 | Fresh/missing roster scene counts, first/last epoch and changes, first/last local slot and changes |
| 46–51 | Validated upgrade scene count, actual sent public protocol length/FNV32, actual accepted response status and public protocol length/FNV32 |
| 52–58 | Actual accepted Pong header three little-endian u32 words, Pong scene count, first/last connection generation and changes |
| 59 | NPC min/max and remote min/max in low four nibbles; missing-camera scene count in high 16 bits |
| 60–63 | Adapter-begin count, first sequence, first guest clock low/high |

Coordinates are signed Q16.16. Room zero is outdoors. Scene kinds are 0 outdoor
world, 1 indoor world, 2 map, 3 menu/other, 4 loading without world camera, 5 review.
Draw masks identify successful renderer submissions/batch execution. They do not
prove visible pixels. The roster is accepted public state from the current
connected generation. Offline local slot is 255 in OBS64.

Availability bits: 1 start, 2 end, 4 scenes, 8 some camera, 16 weather, 32 draws,
64 connection, 128 validated upgrade, 256 validated Pong, 512 fresh roster,
1024 complete scene/connection coverage, 2048 adapter event.
Invalid bits: 1 numeric, 2 sequence, 4 scene coverage, 8 missing world/review
camera, 16 missing online roster, 32 epoch changed, 64 slot changed, 128 connection
changed, 256 protocol, 512 overflow, 1024 clock, 2048 room, 4096 draw mask.
The missing-camera count saturates at 65535 with overflow invalidation. Loading,
map and menu camera absence is counted; steady windows require zero absent cameras.

Weather bits: 1 actual town winter, 2 actual outdoor render season winter,
4 actual successful snow draw, 8 snow enabled, 16 actual successful rain draw,
32 terrain ready, 64 model scene ready, 128 terrain ready with no missing visible
pages or urgent stages. Snow work is observed only when it is actually submitted.

Only public protocol evidence is retained. The request fingerprint is computed
from the actual request buffer after its write loop completes. Response fields
are retained only after the actual upgrade response passes the existing status,
nonce-accept and protocol validation. Pong words are copied only after the real
header parser accepts the initial Pong, before the receive buffer is cleared.
This is numeric evidence of validated public fields, not retained nonce proof.
No account, ticket, credential, hostname, private payload or raw request is exported.

The one-time native marker is emitted before the continuous allocation and
network windows start, with no managed allocation:

`ANIMALTOWN QUALIFICATION START <session8hex> <sequence8hex> <clocklo8hex> <clockhi8hex>`

The existing adapter-begin log is separately bound into OBS64. A setup capture
records its final ordinary setup presentation and freezes before entering play.
There is a normal setup presentation/control poll before connect/reconnect work.
When debug menus are enabled, bare L+R reserves the profiling prefix. Hold it
through world disposal, press X at the first setup presentation, then release
the prefix to allow network work to start. Existing frozen captures are preserved.

Profiling-enabled lifecycle completions use one bounded native record:
`ANIMALTOWN QUALIFICATION EVENT <kind8hex> <session8hex> <a8hex> <b8hex> <clocklo8hex> <clockhi8hex>`.
Kind 1 follows actual credential assignment; a/b are the public credential expiry
guest clock low/high. Kind 2 follows successful upload completion acknowledgement
(including an idempotent already-completed acknowledgement); a is checkpoint
length, b is zero. Kind 3 follows `download.Verify`; a is position, b is download
stage. Kind 4 follows successful publication/readback; a is download position,
b is repository publication stage. These are completion anchors, not page logs.
Events are disabled with profiling, retain no strings/payloads, and add no capture
storage. The session at an event is the current profiler session; a later capture
has a new session and must be joined using the original logs and guest clocks.

While recording, the existing band at Y368 carries live magic 0x4152/schema 1,
the capture session and last completed scene sequence. Kinds 0x90 world, 0x91
camera eye and 0x92 camera target cycle A,A,B,B,A,A,C,C. Three u32 payload words
reuse the existing packet scratch; no per-frame log or recording array is added.
World word 0 packs room in bits 0–7, local slot in 8–9 (3 means offline), roster
in 10–12, remote draw mask in 13–15 and flags in 16–31; words 1–2 are player X/Z.
Camera words are X/Y/Z. Flags: 1 scene, 2 online, 4 validated current roster,
8 camera, 16 town winter, 32 snow submitted, 64 recovering/needs snapshot,
128 actual visible terrain complete (the same observed predicate as weather128).
CRC covers the same first fifteen u16 words; offset/count are 0/3.

`profile_wire.resource_live_packet(words)` returns `None` for another magic,
raises `QualificationError` for malformed live packets, and returns `session`,
`sequence`, `kind`, `raw_values` plus world fields `room`, `local_slot`,
`roster_mask`, `remote_draw_mask`, `flags`, `player_x`, `player_z`, or camera
`coordinates`. `local_slot` is `None` offline. Numeric coordinates are decoded.
Frozen reports expose `observations`, including `complete_scene_coverage`,
`complete_camera_coverage`, `missing_camera_scenes`, coordinate bounds, actual
weather/draw/roster masks, public `protocol`, generation changes and `adapter_begin`.

Live data steers a driver; frozen records bind the entire selected window.
Neither is an independent video, route, target execution or hardware proof.
