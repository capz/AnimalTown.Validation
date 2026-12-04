# Portal pose synchronization in managed fixtures

The first combined backend run against source
`057a95ea4e8bc07c35bbdce2ccd060997c918e97` and local validation composition
`0656cba3ccb0296f507118053db1960b4a9cb8bd` failed after 71.787 seconds,
before unattended acceptance or backend restarts. The shop exit command had
succeeded, but the next walk still used the previously received indoor room.
Room-aware pathfinding correctly refused an outdoor goal inside the shop.

The production server emits the reliable command reply before the following
actor-position frames. A successful portal reply therefore does not itself
update the managed fixture's cached position. `Client.WaitForRoom` drains the
same owned receiver until it observes the expected committed room, under a
bounded deadline. Ordinary host, shopping and initial shop-exit fixture callers
now wait at their accepted portal boundaries before further navigation.

This changes no command semantics, actor state or production portal behavior.
The guest and resource fixtures retain their existing explicit pose waits.
The original aggregate failure and eight-minute overall client limit remain
part of the validation record; no successful aggregate result is implied by
the synchronization change alone.
