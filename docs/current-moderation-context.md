# Current People context across reconnects

`--moderation-context-checks` links the source game's small
`OnlineModerationContext` directly. It protects the current UI's three copied
people, three recent received messages, menu selection, original moderation
operation and matched result. It adds no alternate People UI or mute-state
cache. The source fix is required before this linked check can compile.

The focused checks use accepted recipient chat and snapshot packets, including
a cursor above 32 bits. They cover roster reuse, history rotation, retained
confirmation/Cancel selection, pending navigation guards, mismatched receipts,
error retry with the exact original ID/body, explicit abandonment after an
error, and action-preserving row mapping when authoritative mute loading changes
the existing settings layout. Results remain available independently of later
replay or tool replies.

The source hooks restore the existing panel before input and retain a matched
result before the reliable visit clears its pending command. Actual mute loading,
mute confirmation, tools, NPCs, recovery and transport replay remain their own
existing owners. These managed checks do not execute the console renderer or
establish target, resource, publication or physical acceptance.
