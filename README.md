# AnimalTown.Validation

Versioned host, native and Dolphin qualification for [AnimalTown](https://github.com/capz/AnimalTown). The initial payload is extracted from AnimalTown commit `00c9da5cb121e2bbff1f7dfbc6e3566762573be3`, preserving its source attribution and test behavior.

AnimalTown owns game/server/hosting code, build tools, validation selection and publishing. This repository owns the test projects, fixtures, emulator automation, diagnostic image and release-test action. Small diagnostic probe hooks remain in the game. Cloudflare hosting remains a product feature.

## Using the pinned dependency

AnimalTown records this repository's immutable commit in `validation.lock.json`. Run `pwsh tools/restore-validation.ps1` in AnimalTown, then use its normal `tools/test-changes.ps1` or build entry points. CI restores it automatically.

`Install-Validation.ps1 -SourceRoot PATH` materializes the manifest's files into ignored locations in that source checkout. This preserves the existing source-relative project references and native include paths without copying production code into this repo. All checks compile or run against the selected AnimalTown candidate. No test files are committed back into AnimalTown. The installer verifies the pin, clean harness checkout, payload hashes, destination paths and tracked-file collisions before copying. `-VerifyOnly` also checks the installed bytes and candidate receipt.

The release workflow uses the external action from the pinned checkout. A failed or cancelled required suite blocks the `AnimalTown validation` merge check and publication. The publisher verifies the harness again and includes its source/harness receipt in the Depot evidence. Existing ISO, backend and prepared-release checksum checks remain mandatory.

## Updating tests

Edit `payload/`, then run `pwsh ci/update-manifest.ps1` and the installer checks. Commit and publish the validation change first. In a separate AnimalTown change, update its lock and any reusable-workflow pin together. Validate that candidate before merging. Pin updates select full validation, so changed tests cannot reuse an older candidate's evidence.

Tests/diagnostics remain authorized software validation. Repository separation does not exempt any work from OpenAI or GitHub policies.
