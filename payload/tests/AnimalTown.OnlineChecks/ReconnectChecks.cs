using AnimalTown;
using AnimalTown.Online;

static class ReconnectChecks
{
    internal static void Run(Action<bool, string> check)
    {
        const string player = "00112233-4455-6677-8899-aabbccddeeff";
        const string membership = "00000000-0000-0000-0000-000000000000";
        using var visit = new OnlinePlayVisit(player, player, membership, 0)
        {
            Connection = new OnlineGameplayConnection()
        };
        check(ApplySnapshot(visit.State), "Reconnect starts from a verified town snapshot");
        var purchase = new OnlineCommand { Kind = OnlineCommandKind.Buy, Id = new(7, 9), Revision = 14, B = 2 };
        check(visit.Send(purchase), "Purchase enters the reliable command queue");
        visit.Tick(default);
        check(visit.Connection.Sent?.Id.Same(purchase.Id) == true, "Purchase was sent before disconnection");

        visit.Reconnect(new OnlineGameplayConnection());
        visit.Reconnect(new OnlineGameplayConnection());
        visit.Tick(default);
        check(visit.Connection.Sent?.Kind == OnlineCommandKind.Replay, "Second connection requests replay");
        visit.Reconnect(new OnlineGameplayConnection());
        visit.Tick(default);
        var replay = visit.Connection.Sent!;
        check(replay.Kind == OnlineCommandKind.Replay, "An interrupted replay restarts on a new connection");
        ApplyReceipt(visit.State, replay);
        visit.Tick(default);
        var retried = visit.Connection.Sent!;
        check(!visit.Recovering && retried.Kind == purchase.Kind && retried.Id.Same(purchase.Id) &&
            retried.Revision == purchase.Revision && retried.B == purchase.B,
            "Repeated losses before and during replay retain the same purchase ID and payload");
        ApplyReceipt(visit.State, retried);
        visit.Tick(default);
        check(visit.Pending == null && visit.RepliedKind == OnlineCommandKind.Buy && visit.Status == 200,
            "The original purchase receives its receipt after recovery");
    }

    static bool ApplySnapshot(OnlineVisitState state)
    {
        var town = new GameState(59052);
        town.ResidentJobs.Enable(0x123456789abcdef, 0);
        var world = new byte[OnlineTownProjection.MaximumBytes];
        int worldLength = OnlineTownProjection.Write(town, world);
        var inventory = new byte[512];
        var pockets = new OnlinePacketWriter(inventory);
        pockets.Long(1); pockets.Int(10); pockets.Int(0); pockets.Long(0); pockets.Long(0);
        pockets.Int(0); pockets.Int(0); pockets.Int(0); pockets.Text("Mira", 32);
        for (int i = 0; i < GameState.MaximumPockets; i++) pockets.Int(0);

        var snapshot = new byte[worldLength + pockets.Count + 21];
        var body = new OnlinePacketWriter(snapshot);
        body.Byte(1); body.Long(0); body.Int(worldLength); body.Bytes(world, 0, worldLength);
        body.Int(pockets.Count); body.Bytes(inventory, 0, pockets.Count); body.Int(0);

        for (int offset = 0; offset < snapshot.Length;)
        {
            int count = Math.Min(4000, snapshot.Length - offset);
            var bytes = new byte[21 + count];
            var page = new OnlinePacketWriter(bytes);
            page.Byte(1); page.Int(1); page.Long(0); page.Int(snapshot.Length); page.Int(offset);
            page.Bytes(snapshot, offset, count);
            if (!state.Apply(new(OnlineFrameType.SnapshotPage, bytes.Length, 1, 0), bytes, 0, bytes.Length))
                return false;
            offset += count;
        }
        return state.World != null && !state.NeedsSnapshot;
    }

    static void ApplyReceipt(OnlineVisitState state, OnlineCommand command)
    {
        var bytes = new byte[64];
        var receipt = new OnlinePacketWriter(bytes);
        receipt.Byte(OnlineGameplayCodec.Result); receipt.Id(command.Id); receipt.Int(200);
        receipt.Long(state.Cursor); receipt.Text("", 128);
        if (!state.Apply(new(OnlineFrameType.ReliableEvent, receipt.Count, 1, 0), bytes, 0, receipt.Count))
            throw new InvalidOperationException("The scripted receipt was rejected");
    }
}

// Keep the real visit controller and wire codec. The host fixture stands in for
// the connection below that boundary, so each interruption is deterministic.
sealed class OnlineGameplayConnection : IDisposable
{
    internal uint Epoch => 1;
    internal bool Reviewing => false;
    internal byte LocalSlot => 0;
    internal OnlineCommand? Sent;
    internal OnlineId NewCommandId() => new(1, 2);
    internal bool Tick(OnlineMovementInput input) => true;
    internal bool Queue(OnlineFrameType type, byte[] bytes, int offset, int count, out uint sequence)
    {
        Sent = OnlineGameplayCodec.ReadCommand(bytes, offset, count);
        sequence = 1;
        return true;
    }
    internal bool TryGetActor(byte slot, out OnlineActorPosition position)
    {
        position = default;
        return false;
    }
    public void Dispose() { }
}

namespace Dolphin.Timing
{
    static class Clock
    {
        internal static long Timestamp => 0;
    }
}
