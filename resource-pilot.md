# Development resource pilot

This separate workflow collects one short baseline/online pair on an actual
GitHub runner using the existing Dolphin environment. It never publishes a game
or grants full resource qualification. The development sample counts remain
insufficient for the full gate even after the public evidence audit succeeds.

## Publish and select the pin

1. Review and publish harness revision **P**, containing the collector, pilot
   helper and this workflow together. P includes the catalog, B4 transition
   receipts and strict B5 verifier. Existing normal checks remain required.
2. Commit source revision **K** in `capz/AnimalTown` with its existing immutable
   validation lock/workflow pins selecting P. Publish K for the runner to fetch.
3. Dispatch `Development resource pilot` with `source-sha` equal to K's full
   lowercase forty-digit commit SHA. When dispatch is unavailable, create a
   same-repository request PR **Q** whose sole changed file is
   `pilot-request.json`, containing:

   ```json
   {"schema":1,"source_sha":"0123456789abcdef0123456789abcdef01234567"}
   ```

The example SHA must be replaced with actual K. A request PR is only a trigger:
the workflow does not install Q or run a helper from its request branch. It
checks out fixed repository `capz/AnimalTown` at exact K, freezes source main
once, then restores and runs only K's committed harness P. Fork request PRs,
additional changed files, renames, deleted requests and unknown request fields
are rejected. This keeps the pin cycle explicit instead of modifying a source
pin during a running collection.

## Existing environments and limits

The game uses the existing immutable fc02 builder, `build-linux.ps1 -Target game`
and the online-capable default. It runs no publication target. Main's frozen SHA
is propagated through `ANIMALTOWN_VERSION_MAIN_REF`. Host .NET and the container
share one explicit NuGet cache, mounted at `/root/.nuget/packages` in the builder.
The normal existing `build/Dockerfile.dolphin` build command is unchanged.

Before host-side collection, return the fixed source checkout and shared cache
to the runner's ownership. The build container creates project `bin/obj` outside
`out/`; host restore must be able to update these before either role starts.

The job has a 140-minute development-pilot deadline and the collection step has
a 45-minute guard. The helper stops collection at 43 minutes, leaving two minutes
for its owned cleanup before the parent step expires; the job also leaves setup
and artifact-retention headroom around the individual steps. These are pilot
limits, not qualification of the full case's time or memory budgets. Every
attempt is retained by the helper. A timeout,
failed card proof, missing source observation or incomplete video cannot be
retried away or converted into a passing sample. `GITHUB_ACTIONS` comes from the
real runner; local invocation is not presented as genuine-CI evidence.

## Helper and retained evidence

After the game build, the installed pinned helper prepares a frozen context with
explicit source/main/harness/package/ISO identities. Its outputs are `context`,
`public` and `failure_public`, all relative to source under one
`out/resource-dolphin/<UUID>/` directory. Collection uses that context's staged
exact ISO bytes and the existing public tunnel/server integration. Independent
audit runs inside the existing FFmpeg-capable Dolphin image.

Only a successful independent audit enables upload of that exact `public/`
directory. A failed collection/audit can upload only the prepare-owned
`failure-public/` containing frozen context and bounded helper-owned public
measurements/status. A separate public selection receipt records source, main,
harness and run identities. The workflow never uploads a blanket output tree,
raw memory cards, private record directories, credential banks, collector logs
or unaudited reports/video.

During startup only, the original collector report also records fixed app-stage
presence counts and progress through its first two recorded controller actions.
It copies no log lines, exception text, species, button/axis values, screenshots
or card data. Boot sampling stops before measured gameplay; the existing inputs,
240-second home wait and qualification/card gates are unchanged. The pilot's
sampled and final failure measurements rebuild only this exact typed allowlist.
Missing, malformed or raced current reads are unavailable; replaced identities
or regressing progress stop that role's public startup observations. An old
summary is never substituted for a missing current read. These fields describe
observed startup progress only, with no new role success or qualification claim.

A later full qualification must supply final real NKit/Depot/package receipts,
every required full sample and the original session/video/card relationships to
the strict gate before publication. This pilot establishes no physical DOL-015
result and does not change the production source or release gate.
