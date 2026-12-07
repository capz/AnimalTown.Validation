# Reconcile Phase 3 checks with current main

AnimalTown main advanced to `60886d0ebc2749694265c6864ec843c5f3c92ff1`
while this bundle was prepared. PRs 176, 181, 184, 192 and 196 have since merged.
That source already implements People controls, reliable received-chat cursors,
authoritative mute loading and newer online/recovery behavior.

The earlier prepared implementation remains frozen in its development commits
and evidence. Its 158-check pure `OnlineModerationState` suite depends on a model
that the current implementation does not use, so that suite and its registration
are removed from this proposed payload. Restoring the alternate production model
would not validate the current implementation. This compatibility change is not
related to a content-policy block.

Received-chat parser, private gameplay-return, actual settlement and receipt
observer checks remain. Their historical results retain their original source
and harness identities; current-main results must be recorded separately.
The optional controller driver is being aligned with the actual current People
self-feedback, Cancel-default confirmation and return-to-world navigation.
Actual original screenshots still require visual review and do not authorize a
release or hardware qualification.
