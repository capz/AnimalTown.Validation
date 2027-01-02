# Check an aligned MEM1 reserve in a stopped GameCube heap

Use this check when a disposable emulator fork cannot call the allocator safely. Each probe restores one sparse heap snapshot in an isolated PPC32 emulator and calls the candidate's own `dlmemalign(32, 819200)`. It checks the returned pointer, allocated chunk header and arena bounds. It also reproduces real allocation requests and compares the returned addresses and captured metadata byte for byte. The result covers **only the supplied checkpoints**. Missing transitions, concurrent activity, temporary peaks and unobserved gameplay minima remain unknown.

## Requirements

Use Python 3.10 or later. Run the controlled host tests with `python3 tools/test_mem1_replay.py`. Only PPC replay needs the optional Python package `unicorn` (tested with 2.1.4). Install it in a separate environment with `python3 -m pip install unicorn==2.1.4`.

Keep the unstripped GameCube ELF, packaged DOL and exact boot ISO from one build. The current reader supports big-endian ELF32, the libogc2 dlmalloc layout with 32-byte alignment, initialized allocator state and a stopped debugger. If the allocator layout changes, verify the offsets against the pinned source before updating the reader.

## Trace a successful updater handoff

Start a disposable Dolphin instance with its local GDB stub enabled and the matching ISO paused at boot. Run the tracer on the same host, supplying the configured port and a fresh output directory. Use normal controller input to select Update when the title appears.

```sh
python3 tools/mem1_handoff.py --elf Game.elf --dol Game.dol --iso game.iso \
  --port 2195 --output run
```

The tracer locates the title input and loader calls using ELF symbols and PPC branch targets. It reads the bundled updater entry point and version from the disc. It sets and removes Dolphin breakpoints, resumes emulation and reads registers and memory. It never writes an input, launch argument or allocator field. It checks code at the title and updater entry against the expected images. A successful first attempt must supply the disc path, protocol and exact version from `version.md`. A development build with a placeholder version will fail this check. An unexpected stop, retry or unsupported compiler layout requires a separate investigation.

The tracer leaves the disposable guest at updater entry. Keep separate first-frame, pacing and recovery evidence. A debugger session is unsuitable for timing comparisons. A successful run writes five snapshots and `run/handoff.json`. Replay the observed requests and probe all five checkpoints with one command.

```sh
python3 tools/mem1_replay.py --elf Game.elf --dol Game.dol --iso game.iso --handoff run
```

## Capture

Prepare the debugger layout on the validation host.

```sh
python3 tools/mem1_replay.py --elf Game.elf --dol Game.dol --iso game.iso --prepare layout.json
```

Preparation checks the boot DOL hash, entry point, load sections, BSS and required symbols. Keep the debugger session bound to that same ISO. Copy `mem1_replay.py` and `layout.json` into the external debugger runner if necessary. At a breakpoint with every guest thread stopped, supply two read-only callbacks. The first takes an address and length and returns raw guest bytes. The second takes a general register index and returns the guest register value.

```python
import json
from pathlib import Path
from mem1_replay import capture

layout = json.loads(Path("layout.json").read_text())

def checkpoint(name):
    snapshot = capture(read, reg, layout)
    Path(name + ".json").write_text(json.dumps(snapshot))
```

The runner should record breakpoint PCs, arguments and returned addresses alongside its normal boot identity and route evidence. Capture the state immediately before and immediately after an observed successful `dlmalloc` or `dlmemalign` call. For aligned requests the supported alignment is 32. Place these breakpoints at the actual allocator call and its return, before any subsequent free or reserve check. Reject a pair if another caller mutated the heap in between. Capture additional candidate minima from an independent trace of allocator and arena changes. Never call guest functions or modify live heap memory for these probes.

## Verify

Use the actual request sizes and returned pointers from the stopped run. This example uses values observed in one updater run. Every probe starts from its own snapshot.

```sh
python3 tools/mem1_replay.py --elf Game.elf --dol Game.dol --iso game.iso \
  --observed request.json malloc 2647423 0x80d98120 staged.json \
  --observed staged.json memalign 819200 0x8101e6c0 proven.json \
  --probe title.json --probe request.json --probe staged.json --probe proven.json
```

The command requires at least one observed allocation and one probe. It fails on missing metadata, image mismatch, unexpected replay results or an unsatisfied reserve. Archive the JSON output with the raw debugger log, snapshots, trace coverage and hashes. The tool does not authenticate the debugger source or establish that a trace is complete.

The sparse snapshot contains the control structures, free lists, tree bins, designated victim, top extent, boundary headers and arena pointers. Allocated payloads are omitted. Only the emulator's thread locks and errno accessors are replaced for single-thread execution. The original allocator, `sbrk` and arena functions execute from the matched DOL. Unknown heap reads stop replay. The format does not support arbitrary guest execution, `mallinfo` walks, replaying reallocations or deriving console heap state from a host process. Check managed ordinary and save capacity separately.
