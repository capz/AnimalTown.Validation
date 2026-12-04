# Managed peer retirement cleanup

The second aggregate run used unchanged source
`057a95ea4e8bc07c35bbdce2ccd060997c918e97` and validation composition
`81cb2e9c86e1188c7de88ff5139646dce36e93b9`. It passed the earlier shop
navigation boundary and reached two actual backend restarts, then failed after
176.012 seconds before unattended acceptance. A heartbeat send on a retired
socket raised an `OperationCanceledException` wrapping a connection reset;
awaiting that task during disposal propagated the exception. The original
socket state was not logged, and this result establishes no production defect.

The fixture now accepts a canceled heartbeat only when its own stop was
requested or the socket state captured in the exception filter is closing,
closed or aborted. Cancellation while still Open and not stopping propagates.
For retired sockets, a fixed anonymous numeric state is logged outside any
allocation measurement. No exception message, endpoint, credential or player
identity is logged by this addition.

Heartbeat termination cannot mark a seat ended or satisfy revocation. Existing
reader, pose freshness, denied admission and membership checks remain required.
Disposal awaits both tasks and releases its owned socket, semaphore and stop
source in `finally`, including when an unexpected task fault propagates.

The failed aggregate result is retained. A changed-code aggregate must still
complete within the existing 480-second limit before activation is accepted;
this lifecycle correction alone is not a successful combined gate or target run.
