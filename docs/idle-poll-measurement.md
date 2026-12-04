# Idle polling allocation measurement

The Phase 1 development pilot's second attempt stopped before either role at
the exact-zero idle WebSocket polling assertion. The original source was
`057a95ea4e8bc07c35bbdce2ccd060997c918e97`, with validation
`daa94c9be894e36ed087b72257b0a15d19ff0da7`; completed job `145076911868`
retains that failure. Its allocation delta was not logged, and its cause remains
**UNKNOWN**. No production allocation or runtime-noise cause has been proved.

Bounded local observations on the same .NET 10.0.15 runtime did not reproduce
the failure: eight original-program processes passed, and eight counter-reporting
processes measured zero idle and empty-loop bytes. Four fresh processes each
recorded five isolated samples: idle/empty bytes were zero, while a deliberately
allocating transport measured 320,000 bytes for 10,000 polls in every sample.
These observations preserve the original failure rather than reclassifying it.

`IdlePollingChecks` improves measurement isolation and attribution. A synchronous
noninlined method owns both allocation counter reads and the same 10,000
production-stream polls. Setup, callbacks, assertions and output stay outside
that window. Exactly two full-window warmups precede the measured sample;
there is no retry-until-zero rule. The measured result must still be exactly
zero bytes, and every read must remain nonblocking with no data.

A positive control uses the same production stream with a test transport that
deliberately allocates an escaping eight-byte payload on every read. The check
requires all 10,000 reads and at least their total payload allocation, so a
broken or insensitive counter cannot satisfy the idle requirement. Warmup,
measured and positive byte deltas are printed only after the measurement windows.

The ordinary OnlineChecks gate includes this check. For a focused host run:

```text
dotnet run --project tests/AnimalTown.OnlineChecks -c Release -- --idle-poll-checks
```

Production protocol code, SDK code, runtime/tiering configuration and the
zero-allocation requirement are unchanged. This harness change does not prove
the cause of the earlier failure or authorize another pilot attempt without
review and an exact new source dependency pin.
