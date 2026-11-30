# AnimalTown.Validation

Versioned host, native and Dolphin qualification for [AnimalTown](https://github.com/capz/AnimalTown). The initial payload is extracted from AnimalTown commit `00c9da5cb121e2bbff1f7dfbc6e3566762573be3`, preserving its source attribution and test behavior.

AnimalTown owns game/server/hosting code, build tools, validation selection and publishing. This repository owns the test projects, fixtures, emulator automation, diagnostic image and release-test action. Small diagnostic probe hooks remain in the game. Cloudflare hosting remains a product feature.

## Using the pinned dependency

AnimalTown records this repository's immutable commit in `validation.lock.json`. Run `pwsh tools/restore-validation.ps1` in AnimalTown, then use its normal `tools/test-changes.ps1` or build entry points. CI restores it automatically.

`Install-Validation.ps1 -SourceRoot PATH` materializes the manifest's files into ignored locations in that source checkout. This preserves the existing source-relative project references and native include paths without copying production code into this repo. All checks compile or run against the selected AnimalTown candidate. No test files are committed back into AnimalTown. The installer verifies the pin, clean harness checkout, payload hashes, destination paths and tracked-file collisions before copying. `-VerifyOnly` also checks the installed bytes and candidate receipt.

The release workflow uses the external action from the pinned checkout. A failed or cancelled required suite blocks the `pipeline` merge check and publication. The publisher verifies the harness again and includes its source/harness receipt in the Depot evidence. Existing ISO, backend and prepared-release checksum checks remain mandatory.

## Updating tests

Edit `payload/`, then run `pwsh ci/update-manifest.ps1` and the installer checks. Commit and publish the validation change first. In a separate AnimalTown change, update its lock and any reusable-workflow pin together. Validate that candidate before merging. Pin updates select full validation, so changed tests cannot reuse an older candidate's evidence.

Tests/diagnostics remain authorized software validation. Repository separation does not exempt any work from OpenAI or GitHub policies.

## Emulator qualification

The diagnostic image pins the official Debian Dolphin `2609.b+dfsg-1+b1` runtime
and matching debug symbols, with `2609.b+dfsg-1` data and source. Its Debian base digest and signed package
snapshot are fixed in `payload/build/Dockerfile.dolphin`. This replaces the older
2503 package used by the failing networked-play shutdown qualification.

Image construction verifies the installed headless executable's version and
matching symbol build ID. It records the package checksums, upstream/source
identity and binary checksum in
`/usr/local/share/animaltown/dolphin-package.json`; online qualification retains
that report with its existing evidence. Update the package, symbols, snapshot
and provenance together. The existing shutdown, DNS, real console controls and
clean raw-card verification checks remain required.

## Source-built diagnostic image

`build/Dockerfile.dolphin-asan` builds the same Debian `2609.b+dfsg-1` source
package with AddressSanitizer, including its original Debian patches. All three
source-package archives have fixed checksums and come from the same frozen
snapshot. Build it from this repository with:

```sh
docker build -f build/Dockerfile.dolphin-asan --build-arg ASAN_BUILD_JOBS=2 -t animaltown-dolphin-test build
```

This image supports the existing SDK scenario's X11/OGL rendering, controller
pipes and AVI captures. Its executable reports `2609b-asan`, retains matching
separate symbols and has the patched source available at `/src/dolphin`.
AddressSanitizer reports go to the existing emulator log and preserve a failing
process exit. Leak detection is disabled for this diagnostic, and Dolphin keeps
its own normal segmentation-fault handler for JIT operation.

The image's `dolphin-package.json` uses schema 2 and
`buildKind: source-address-sanitizer`. It records source and patch hashes,
compiler versions, build flags, sanitizer options and the custom executable and
symbol identities. The full CMake cache is retained beside it. Run this image
in a separate diagnostic workflow against the existing SDK scenario; releases
continue to require the standard package image and existing gates.

The **Dolphin address-sanitizer diagnosis** Actions workflow rebuilds an explicit
AnimalTown source commit using its own pinned harness and the original immutable
toolchain. Its default source/main snapshots reproduce the observed shutdown
failure. It runs the existing public HTTPS/WSS console scenario, retaining the
actual ISO hash, SDK build revisions, diagnostic emulator provenance and bounded
scenario evidence. Prepared identities live outside the scenario's disposable
output directory so failures retain them. The workflow produces diagnostic
artifacts and leaves the source release gate unchanged.
