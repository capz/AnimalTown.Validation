using AnimalTown;
using AnimalTown.Online;

static class OnlineModerationChecks
{
    static readonly OnlineId Self = new(101, 103), Rowan = new(107, 109), Fern = new(113, 127);

    public static void Run(Action<bool, string> check)
    {
        bool refused = false;
        try { _ = new OnlineModerationState(default); } catch (ArgumentException) { refused = true; }
        check(refused, "People state requires the authenticated local identity");
        using var state = new OnlineVisitState();
        Roster(state, Self, "You", Rowan, "Rowan", Fern, "Fern");
        var model = new OnlineModerationState(Self);
        check(model.Page == OnlinePeoplePage.Closed && !model.HasMessage && model.Operation == null && !model.Waiting,
            "A new model has no selected message, operation or assumed mute state");
        check(model.ConfirmedMute(Rowan) == OnlineMuteKnowledge.Unknown && model.OpenPeople(state) && model.PeopleCount == 3,
            "People copies the bounded accepted roster without treating unknown mute as unmuted");
        check(model.MoveSelection(-1, 3) && model.Selected == 2 && model.MoveSelection(1, 3) && model.Selected == 0 &&
            !model.MoveSelection(1, 34) && !model.MoveSelection(2, 3), "Visit-owned selection wraps within a bounded menu and rejects unsupported movement");
        state.Humans[1].Id = new(131, 137); state.Humans[1].Name = "Reused slot";
        check(model.PersonIdAt(1).Same(Rowan) && model.PersonNameAt(1) == "Rowan" && model.SelectPerson(1) &&
            model.PersonId.Same(Rowan) && model.PersonName == "Rowan" && model.Selected == 0, "A roster slot reused after opening cannot retarget the copied person or the new screen cursor");
        var mute = model.PrepareMute(true)!;
        check(mute != null && mute.Kind == OnlineCommandKind.Mute && mute.Entity.Same(Rowan) && mute.A == 1 &&
            model.Page == OnlinePeoplePage.Person && !model.Sent(), "Mute sends from its action page but cannot wait without a reliable command ID");
        mute!.Id = new(139, 149);
        check(model.Sent() && model.Waiting && model.ConfirmedMute(Rowan) == OnlineMuteKnowledge.Unknown,
            "Sending a mute does not optimistically confirm it");
        check(!model.Back() && !model.Done() && !model.MoveSelection(1, 3) && !model.OpenPeople(state) && !model.SelectPerson(2) && model.PrepareMute(false) == null,
            "An uncertain in-flight operation cannot be canceled or retargeted by navigation");
        check(!model.ApplyReply(new(151, 157), OnlineCommandKind.Mute, 200, "") &&
            !model.ApplyReply(mute.Id, OnlineCommandKind.Report, 200, "") && model.Waiting,
            "Another operation's ID or kind cannot confirm this mute");
        check(model.ApplyReply(mute.Id, OnlineCommandKind.Mute, 200, "") && !model.Waiting && model.Operation == null &&
            model.Page == OnlinePeoplePage.Muted && model.ConfirmedMute(Rowan) == OnlineMuteKnowledge.Muted,
            "Only the matching successful receipt confirms the frozen person's mute");
        check(model.ConfirmedMute(state.Humans[1].Id) == OnlineMuteKnowledge.Unknown &&
            !model.ApplyReply(mute.Id, OnlineCommandKind.Mute, 200, ""), "Success neither marks the replacement person nor re-applies a stale receipt");

        var unmute = model.PrepareMute(false)!; unmute.Id = new(163, 167);
        check(model.Sent() && model.ApplyReply(unmute.Id, OnlineCommandKind.Mute, 429, "private endpoint/token/body"),
            "An actual failed receipt ends waiting while retaining its retry context");
        check(model.Page == OnlinePeoplePage.Muted && model.ConfirmedMute(Rowan) == OnlineMuteKnowledge.Muted &&
            !model.Status.Contains("private") && !model.Status.Contains("token") && ReferenceEquals(model.Operation, unmute) &&
            ReferenceEquals(model.PrepareMute(false), unmute) && model.PrepareMute(true) == null && !model.OpenPeople(state),
            "Failed unmute keeps its action page, previous confirmed state and exact operation; raw errors cannot become display text");
        var originalId = unmute.Id; unmute.Id = new(173, 179);
        check(!model.Sent(), "A retry cannot silently replace an already sent idempotency ID");
        unmute.Id = originalId; unmute.Entity = Fern;
        check(!model.Sent(), "A retry cannot change the originally captured person");
        unmute.Entity = Rowan;
        check(model.Sent() && model.ApplyReply(originalId, OnlineCommandKind.Mute, 200, "") &&
            model.Page == OnlinePeoplePage.Person && model.ConfirmedMute(Rowan) == OnlineMuteKnowledge.Unmuted,
            "A retry using the same body and ID can confirm unmute without constructing a new operation");
        check(new OnlineModerationState(Self).ConfirmedMute(Rowan) == OnlineMuteKnowledge.Unknown,
            "A different visit model cannot inherit another object's mute assumptions");
        var sameVisit = model;
        check(sameVisit.Done() && sameVisit.OpenPeople(state) && sameVisit.ConfirmedMute(Rowan) == OnlineMuteKnowledge.Unmuted,
            "Screen recreation and roster refresh on the same visit-owned model preserve confirmed knowledge");
        check(model.SelectPerson(0) && model.SelfSelected && model.PrepareMute(true) == null && !model.OpenMessages(state) &&
            model.PrepareReport() == null, "The authenticated self remains view-only");
        model.Done(); state.Humans[2].Id = Self;
        check(model.OpenPeople(state) && model.PeopleCount == 2, "A duplicate ID is not a second selectable person");
        state.Humans[1].Present = false; state.Humans[2].Id = default;
        model.Done(); check(model.OpenPeople(state) && model.PeopleCount == 1, "Absent and empty identities cannot become actions");

        using var chat = new OnlineVisitState();
        Roster(chat, Self, "You", Rowan, "Rowan", Fern, "Fern");
        check(Chat(chat, 1, Rowan, "Rowan", "Same text") && Chat(chat, 2, Fern, "Fern", "Same text") &&
            Chat(chat, 3, Rowan, "Rowan", "Same text"), "Received messages use the actual recipient packet parser");
        check(model.Done() && model.OpenPeople(chat) && model.SelectPerson(1) && model.OpenMessages(chat) && model.MessageCount == 2 &&
            model.MessageAt(0).Cursor == 1 && model.MessageAt(1).Cursor == 3,
            "The received-message snapshot includes only the copied sender, retaining distinct original cursors for equal text");
        check(model.SelectMessage(1) && model.Page == OnlinePeoplePage.Confirm && model.Selected == 0 && model.Operation == null && model.HasMessage,
            "Selecting received evidence opens confirmation without sending or preparing a report");
        for (int cursor = 4; cursor <= 40; cursor++) check(Chat(chat, cursor, Fern, "Fern", "Replacement text"), "Accepted later events rotate the real chat ring");
        chat.Humans[1].Id = new(181, 191); chat.Humans[1].Name = "Replacement";
        var report = model.PrepareReport()!;
        check(model.SelectedMessage.Cursor == 3 && model.SelectedMessage.Sender.Same(Rowan) && model.SelectedMessage.Text == "Same text" &&
            report.Entity.Same(Rowan) && report.Revision == 3 && report.Revision != chat.Cursor && chat.ChatAt(0).Cursor == 9,
            "Report retains the exact received sender/cursor/text across global progress, ring eviction and actor reuse");
        report.Id = new(193, 197);
        var bytes = new byte[4096]; int length = OnlineGameplayCodec.WriteCommand(bytes, report);
        var decoded = OnlineGameplayCodec.ReadCommand(bytes, 0, length);
        check(decoded.Kind == OnlineCommandKind.Report && decoded.Id.Same(report.Id) && decoded.Entity.Same(Rowan) && decoded.Revision == 3 && decoded.Text == "",
            "The real codec carries the captured message identity rather than displayed text or a live slot");
        check(model.Sent() && model.ApplyReply(report.Id, OnlineCommandKind.Report, 404, "private server detail") &&
            model.Page == OnlinePeoplePage.Confirm && ReferenceEquals(model.PrepareReport(), report) && model.SelectedMessage.Cursor == 3,
            "Report error preserves the selected original and the same retry operation");
        check(!model.SelectMessage(0) && !model.SelectPerson(2) && !model.OpenMessages(chat), "Failed report context cannot be retargeted through a new selection");
        check(model.Sent() && !model.ApplyReply(new(199, 211), OnlineCommandKind.Report, 200, "") &&
            model.ApplyReply(report.Id, OnlineCommandKind.Report, 201, "") && model.Page == OnlinePeoplePage.Reported && model.Operation == null,
            "Only a matching successful report receipt opens the reported screen");
        var afterReport = model.PrepareMute(true)!; afterReport.Id = new(223, 227);
        check(model.Sent() && model.ApplyReply(afterReport.Id, OnlineCommandKind.Mute, 429, "") && model.Page == OnlinePeoplePage.Reported &&
            ReferenceEquals(model.PrepareMute(true), afterReport), "The reported screen's optional mute keeps that action page and exact operation after failure");
        check(model.Sent() && model.ApplyReply(afterReport.Id, OnlineCommandKind.Mute, 200, "") && model.Page == OnlinePeoplePage.Muted,
            "The optional post-report mute still requires its own successful matching receipt");
        check(model.Done() && model.Page == OnlinePeoplePage.People && !model.HasMessage, "Done returns to the copied People list and clears message selection");

        // A genuine accepted snapshot establishes a watermark beyond 32 bits.
        using var resumed = new OnlineVisitState();
        const long watermark = (1L << 40) + 17;
        Snapshot(resumed, watermark, check); Roster(resumed, Self, "You", Rowan, "Rowan", Fern, "Fern");
        check(Chat(resumed, watermark + 1, Rowan, "Rowan", "A retained long cursor"), "Received chat can follow a large snapshot watermark");
        check(model.OpenPeople(resumed) && model.SelectPerson(1) && model.OpenMessages(resumed) && model.SelectMessage(0), "The long-cursor message can be selected normally");
        var longReport = model.PrepareReport()!;
        check(longReport.Revision == watermark + 1 && model.SelectedMessage.Cursor == watermark + 1, "All 64 received cursor bits survive screen state and report preparation");
        check(model.Back() && model.Page == OnlinePeoplePage.Messages && model.Operation == null && !model.HasMessage,
            "An explicit pre-send Back cancels confirmation without falsely reporting success");
        check(model.Back() && model.Back() && model.Back() && model.Page == OnlinePeoplePage.Closed,
            "Ordinary navigation unwinds messages, person and People without an action");

        var bounded = new OnlineModerationState(Self);
        for (int i = 0; i < 33; i++)
        {
            var id = new OnlineId((ulong)(500 + i), 1); Roster(state, id, "Visitor", default, "", default, "");
            check(bounded.OpenPeople(state) && bounded.PeopleCount == 1 && bounded.SelectPerson(0), "A confirmed person is selected by ID");
            var command = bounded.PrepareMute(true)!; command.Id = new(700, (ulong)i + 1);
            check(bounded.Sent() && bounded.ApplyReply(command.Id, OnlineCommandKind.Mute, 200, "") && bounded.Done(), "A real matching operation updates the bounded cache");
        }
        check(bounded.ConfirmedMute(new(500, 1)) == OnlineMuteKnowledge.Unknown && bounded.ConfirmedMute(new(501, 1)) == OnlineMuteKnowledge.Muted &&
            bounded.ConfirmedMute(new(532, 1)) == OnlineMuteKnowledge.Muted, "After 33 distinct confirmations only 32 IDs remain known; evicted IDs return unknown");
        foreach (int index in new[] { -1, 3 })
        {
            refused = false; try { model.PersonIdAt(index); } catch (ArgumentOutOfRangeException) { refused = true; }
            check(refused, "Copied People access enforces its bounds");
        }
    }

    static void Roster(OnlineVisitState state, OnlineId first, string firstName, OnlineId second, string secondName, OnlineId third, string thirdName)
    {
        var ids = new[] { first, second, third }; var names = new[] { firstName, secondName, thirdName };
        for (int i = 0; i < 3; i++) { state.Humans[i].Present = !ids[i].IsEmpty; state.Humans[i].Id = ids[i]; state.Humans[i].Name = names[i]; }
    }

    static bool Chat(OnlineVisitState state, long cursor, OnlineId sender, string name, string text)
    {
        var bytes = new byte[2048]; var w = new OnlinePacketWriter(bytes);
        w.Byte(OnlineGameplayCodec.Event); w.Long(cursor); w.Int(4); w.Id(sender); w.Text(name, 32); w.Text(text, TownChat.MaximumLength);
        return state.Apply(new(OnlineFrameType.ReliableEvent, w.Count, 9, 17), bytes, 0, w.Count);
    }

    static void Snapshot(OnlineVisitState state, long cursor, Action<bool, string> check)
    {
        var home = new GameState(59052) { Name = "Snapshot resident" }; home.ResidentJobs.Enable(0x123456789abcdef, 0);
        var world = new byte[OnlineTownProjection.MaximumBytes]; int length = OnlineTownProjection.Write(home, world);
        var inventory = new byte[512]; var personal = new OnlinePacketWriter(inventory);
        personal.Long(1); personal.Int(home.Capacity); personal.Int(home.Wallet); personal.Long(home.Savings); personal.Long(home.Debt);
        personal.Int(home.Species); personal.Int(home.Palette); personal.Int(home.Shirt); personal.Text(home.Name, 32);
        foreach (int item in home.Pockets) personal.Int(item);
        var body = new byte[OnlineVisitState.SnapshotLimit]; var w = new OnlinePacketWriter(body);
        w.Byte(1); w.Long(cursor); w.Int(length); w.Bytes(world, 0, length); w.Int(personal.Count); w.Bytes(inventory, 0, personal.Count); w.Int(0);
        for (int offset = 0; offset < w.Count;)
        {
            int count = Math.Min(OnlineWire.MaxPayloadSize - 21, w.Count - offset); var page = new byte[OnlineWire.MaxPayloadSize]; var p = new OnlinePacketWriter(page);
            p.Byte(1); p.Int(1); p.Long(cursor); p.Int(w.Count); p.Int(offset); p.Bytes(body, offset, count);
            check(state.Apply(new(OnlineFrameType.SnapshotPage, p.Count, 9, 17), page, 0, p.Count), "Production snapshot pages establish the large cursor without a synthetic setter");
            offset += count;
        }
        check(state.Cursor == cursor && !state.NeedsSnapshot, "The large-cursor snapshot completed normally");
    }
}
