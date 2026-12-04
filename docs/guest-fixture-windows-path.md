# Windows guest fixture path correction

Validation PR #50 at `e83a79e6ecfe634249e86941384760093107cc0f` failed
Windows run `47355694098`, job `145119473239`, on
`test_preparation_is_original_only_nonqualifying_and_depot_cycle_free`
(`payload/tests/guest-cases.py:250`). The completed log at
2026-12-04 14:49:34 UTC records 18 of 19 guest tests passing. All earlier
Windows stages passed, including the 22 publication-transport tests; Linux
passed all stages and all 19 guest tests.

The assertion used an unresolved temporary path containing `RUNNER~1`, while
the verified inventory correctly stored the resolved `runneradmin` path.
The test now shares one resolved Depot path and key for its membership and
before/after hash assertions. Its real archive mutation and changed-byte
rejection remain required. Production path canonicalization, escape guards
and qualification rules are unchanged. Linux regression checks do not replace
the required exact-head Windows CI proof.
