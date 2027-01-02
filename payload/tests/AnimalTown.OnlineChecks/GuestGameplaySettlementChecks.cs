using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Net.WebSockets;
using System.Security.Cryptography;
using System.Text.Json;
using AnimalTown;
using AnimalTown.Online;
using Npgsql;

// Dedicated managed integration, not a console fixture or public card witness.
internal static class GuestGameplaySettlementChecks
{
    sealed record Player(Guid Id, string Browser, string Access, DolphinTargetFixture.Disk Card, string Fingerprint);
    sealed class Peer(ClientWebSocket socket, HostedVisitChecks.Client client, uint epoch, CancellationToken token) : IDisposable
    {
        internal readonly HostedVisitChecks.Client Client = client;
        internal readonly uint Epoch = epoch;
        readonly CancellationTokenRegistration canceled = token.Register(socket.Abort);
        int disposed;
        public void Dispose()
        {
            if (Interlocked.Exchange(ref disposed, 1) != 0) return;
            canceled.Dispose(); try { Client.Dispose(); } finally { socket.Abort(); socket.Dispose(); }
        }
    }

    internal static async Task Run(string origin, Action<bool, string> check)
    {
        if (!Uri.TryCreate(origin, UriKind.Absolute, out var address) || address.Scheme != "https")
            throw new ArgumentException("Managed settlement requires HTTPS with ordinary certificate validation");
        string database = Environment.GetEnvironmentVariable("ANIMALTOWN_TEST_CONNECTION") ??
            throw new InvalidOperationException("Managed settlement requires its disposable database");
        using var stop = new CancellationTokenSource(TimeSpan.FromSeconds(180));
        var token = stop.Token;
        using var api = new HttpClient { BaseAddress = address, Timeout = TimeSpan.FromSeconds(15) };
        async Task<JsonElement> Request(HttpMethod method, string path, object? body = null, string? access = null)
        {
            using var request = new HttpRequestMessage(method, path);
            if (access != null) request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", access);
            if (body != null) request.Content = JsonContent.Create(body);
            using var response = await api.SendAsync(request, token);
            if (!response.IsSuccessStatusCode) throw new HttpRequestException("Managed settlement HTTP " + (int)response.StatusCode, null, response.StatusCode);
            using var json = JsonDocument.Parse(await response.Content.ReadAsStringAsync(token)); return json.RootElement.Clone();
        }
        async Task<Player> Create(string role, int seed, int profile)
        {
            ulong town = BitConverter.ToUInt64(RandomNumberGenerator.GetBytes(8)); if (town == 0) town = 1;
            var card = DolphinTargetFixture.GuestCard(seed, town, role, profile, profile + 1, 4356, 10);
            var account = await Request(HttpMethod.Post, "/v1/auth/register", new { name = role + Guid.NewGuid().ToString("N")[..7], password = Convert.ToHexString(RandomNumberGenerator.GetBytes(24)) });
            Guid id = account.GetProperty("id").GetGuid(); string browser = account.GetProperty("token").GetString()!;
            var start = await Request(HttpMethod.Post, "/v1/auth/link/start", new { town = town.ToString("X16") });
            await Request(HttpMethod.Post, "/v1/account/link", new { code = start.GetProperty("code").GetString() }, browser);
            var linked = await Request(HttpMethod.Post, "/v1/auth/link/poll", new { secret = start.GetProperty("secret").GetString() });
            string access = linked.GetProperty("token").GetString()!;
            byte[] original = Envelope(card); string fingerprint = Hash(original);
            var upload = await Request(HttpMethod.Post, $"/v1/towns/{id}/checkpoint-uploads", new { length = original.Length, sha256 = fingerprint }, access);
            for (int at = 0; at < original.Length; at += 16384)
            {
                using var request = new HttpRequestMessage(HttpMethod.Put, $"/v1/towns/{id}/checkpoint-uploads/{upload.GetProperty("id").GetGuid()}/page?offset={at}");
                request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", access);
                request.Content = new ByteArrayContent(original.AsSpan(at, Math.Min(16384, original.Length - at)).ToArray());
                request.Content.Headers.ContentType = new MediaTypeHeaderValue("application/octet-stream");
                using var response = await api.SendAsync(request, token);
                check(response.IsSuccessStatusCode, "Original split card imports through bounded HTTP pages");
            }
            var head = await Request(HttpMethod.Get, "/v1/online/card", access: access);
            check(head.GetProperty("revision").GetInt64() == 1 && head.GetProperty("sha256").GetString() == fingerprint,
                "The acknowledged initial head matches the independently retained original card");
            return new(id, browser, access, card, fingerprint);
        }

        var owner = await Create("MailOwner", 1860, 0); var guest = await Create("MailGuest", 1838, 1);
        var originalHome = new SaveRepository(guest.Card).Load()!; var destination = new SaveRepository(owner.Card).Load()!;
        check(originalHome.ActiveProfile == 1 && originalHome.Profiles.All(p => p.Created) &&
            originalHome.Profiles.Select(p => p.Name).Distinct().Count() == 4 && originalHome.Profiles.Select(p => p.Wallet).Distinct().Count() == 4,
            "The original selected profile is one of four distinct private resident profiles");
        check(originalHome.Town.Seed != destination.Town.Seed && originalHome.Town.Jobs.TownId != destination.Town.Jobs.TownId,
            "The private home and visited destination have different seed and town identities");
        string run = Guid.NewGuid().ToString("N");
        var oracle = new GuestGameplayReturnOracle(run, originalHome, destination.Town.Seed, destination.Town.Jobs.TownId);
        await Request(HttpMethod.Post, $"/v1/friends/{guest.Id}", new { }, owner.Browser);
        await Request(HttpMethod.Post, $"/v1/friends/{owner.Id}", new { }, guest.Browser);
        await TownLinks.Link(api,owner.Access,guest.Access);
        await Request(HttpMethod.Post, "/v1/online/gate/open", new { }, owner.Access);
        Guid visit = (await Request(HttpMethod.Post, "/v1/online/visits", new { host = owner.Id }, guest.Access)).GetProperty("id").GetGuid();
        async Task<Guid> Reserve(Player player, Guid membership, int profile)
        {
            Guid reservation = Guid.NewGuid();
            await Request(HttpMethod.Post, "/v1/online/reservations", new { id = reservation, host = owner.Id, visit = membership, revision = 1, fingerprint = player.Fingerprint, profile }, player.Access);
            await Request(HttpMethod.Post, $"/v1/online/reservations/{reservation}/activate", new { }, player.Access); return reservation;
        }
        await Reserve(owner, Guid.Empty, 0); Guid reservation = await Reserve(guest, visit, 1);
        async Task<Peer> Join(Player player, Guid membership, byte slot)
        {
            long deadline = Environment.TickCount64 + 30000;
            JsonElement ticket;
            while (true)
            {
                try { ticket = await Request(HttpMethod.Post, "/v1/gameplay/tickets", new { host = owner.Id, visit = membership }, player.Access); break; }
                catch (HttpRequestException error) when (error.StatusCode == HttpStatusCode.ServiceUnavailable && Environment.TickCount64 < deadline)
                { await Task.Delay(750, token); }
            }
            var socket = new ClientWebSocket(); socket.Options.AddSubProtocol("animaltown.v1"); socket.Options.CollectHttpResponseDetails = true;
            HostedVisitChecks.Client? client = null;
            try
            {
                using var canceled = token.Register(socket.Abort);
                using var handshake = CancellationTokenSource.CreateLinkedTokenSource(token); handshake.CancelAfter(TimeSpan.FromSeconds(15));
                await socket.ConnectAsync(new UriBuilder(address) { Scheme = "wss", Path = "/v1/gameplay" }.Uri, handshake.Token);
                var frame = new byte[44]; OnlineWire.TryWriteHeader(frame, 0, frame.Length, new(OnlineFrameType.GameplayTicket, 32, 0, 0));
                Convert.FromHexString(ticket.GetProperty("ticket").GetString()!).CopyTo(frame, 12);
                await socket.SendAsync(frame, WebSocketMessageType.Binary, true, handshake.Token); Array.Clear(frame);
                var hello = new byte[64]; int at = 0;
                while (true)
                {
                    if (at == hello.Length) throw new Exception("Managed settlement handshake exceeds its bound");
                    var part = await socket.ReceiveAsync(hello.AsMemory(at), handshake.Token);
                    if (part.MessageType != WebSocketMessageType.Binary || part.Count == 0) throw new Exception("Managed settlement handshake closed");
                    at += part.Count; if (part.EndOfMessage) break;
                }
                check(socket.HttpStatusCode == HttpStatusCode.SwitchingProtocols && socket.SubProtocol == "animaltown.v1" &&
                    OnlineWire.ReadFrame(hello, 0, at, out var header, out int used) == OnlineFrameRead.Complete && used == at &&
                    header.Type == OnlineFrameType.Pong && header.Epoch != 0 && header.Sequence == slot,
                    "Real WSS assigns the expected authenticated seat and protocol");
                OnlineWire.ReadFrame(hello, 0, at, out var accepted, out _);
                client = new(socket, accepted.Epoch, 0, slot); client.StartHeartbeat();
                await client.Snapshot(); while (client.Position.X == 0) { token.ThrowIfCancellationRequested(); await client.Receive(); }
                return new Peer(socket, client, accepted.Epoch, token);
            }
            catch { client?.Dispose(); socket.Dispose(); throw; }
        }

        Peer? host = null, visitor = null;
        try
        {
            host = await Join(owner, Guid.Empty, 0); visitor = await Join(guest, visit, 1);
            uint firstEpoch = host.Epoch;
            check(visitor.Epoch == firstEpoch, "The owner and selected guest share the actual writer epoch");
            check(visitor.Client.State.Wallet == originalHome.Wallet, "The selected private home profile supplies the managed visitor's wallet");
            await visitor.Client.WalkToPoint(32.5f, 28.5f);
            check((await visitor.Client.Command(new() { Kind = OnlineCommandKind.EnterRoom, A = 7 })).Status == 200,
                "Ordinary authenticated movement reaches the actual shop portal");
            await visitor.Client.WaitForRoom(TownShop.Room);
            OnlineCommand purchase = null!; HostedVisitChecks.Reply purchased = default; GuestGameplayReturnOracle.Offer offer = default;
            for (int attempt = 0; attempt < 3; attempt++)
            {
                await visitor.Client.Snapshot(); var world = visitor.Client.State.World!;
                offer = new(ShopSource.Cabinet, 1, world.Town.Shop.Revision, world.Town.Shop.Item(world, ShopSource.Cabinet, 1), world.Town.Shop.Price(world, ShopSource.Cabinet, 1));
                purchase = new() { Kind = OnlineCommandKind.Buy, A = (int)offer.Source, B = offer.Slot, Revision = offer.Revision };
                purchased = await visitor.Client.Command(purchase);
                if (purchased.Status != 409 || purchased.Error != "shop-changed") break;
            }
            check(purchased.Status == 200 && offer.Price > 0 && !purchase.Id.IsEmpty, "The pre-command observed paid offer has a matching actual successful purchase receipt");
            oracle.Purchase(purchase, purchased.Status, offer);
            var boughtAgain = await visitor.Client.Command(purchase); Same(purchased, boughtAgain, check);
            oracle.Purchase(purchase, boughtAgain.Status, offer);
            var town = visitor.Client.State.World!; int npc = Enumerable.Range(0, Town.SavedVillagerCount).First(n => town.NpcPresent(n));
            var recipient = town.Town.Jobs.Npc(npc);
            var mail = new OnlineCommand { Kind = OnlineCommandKind.SendMail, Entity = new(recipient.Town, recipient.Serial), A = 2, B = -1,
                Text = "Hello! I hope you have a lovely day in town." };
            var mailed = await visitor.Client.Command(mail); check(mailed.Status == 200 && !mail.Id.IsEmpty, "Actual resident text mail is accepted without attachments");
            oracle.TextMail(mail, mailed.Status); var mailedAgain = await visitor.Client.Command(mail); Same(mailed, mailedAgain, check); oracle.TextMail(mail, mailedAgain.Status);
            check(oracle.ReceiptCount == 2, "Identical lost-reply retries create exactly two private expected effects");
            var moderation = await Moderation(host, visitor, OnlineIdentifiers.Parse(owner.Id.ToString()), check, token);
            var purchaseId = purchase.Id; var mailId = mail.Id;
            var reportId = moderation.Command.Id;
            host.Dispose(); host = null; visitor.Dispose(); visitor = null;
            bool restarted = await BackendRestartChecks.Restart(check);
            if (restarted)
            {
                // A healthy new process does not remove the dead worker's
                // existing lease. Observe its actual DB-clock release/new epoch
                // without changing the lease or treating HTTP health as a seat.
                using var ready = CancellationTokenSource.CreateLinkedTokenSource(token); ready.CancelAfter(TimeSpan.FromSeconds(20));
                await using (var connection = new NpgsqlConnection(database))
                {
                    await connection.OpenAsync(ready.Token);
                    while (true)
                    {
                        await using var state = new NpgsqlCommand("SELECT epoch,expires<=clock_timestamp() FROM hosted_towns WHERE host=$1", connection);
                        state.Parameters.AddWithValue(owner.Id);
                        bool available;
                        await using (var row = await state.ExecuteReaderAsync(ready.Token))
                        {
                            if (!await row.ReadAsync(ready.Token)) throw new Exception("Managed restart writer observation is missing");
                            available = row.GetInt64(0) > firstEpoch || row.GetBoolean(1);
                        }
                        if (available) { check(true, "The disposable host's prior writer lease actually expired or advanced on the database clock"); break; }
                        await Task.Delay(250, ready.Token);
                    }
                }
                host = await Join(owner, Guid.Empty, 0); visitor = await Join(guest, visit, 1);
                check(host.Epoch > firstEpoch && visitor.Epoch == host.Epoch, "The controlled backend restart advances the writer epoch while preserving both seats");
                var durablePurchase = await visitor.Client.Command(purchase); var durableMail = await visitor.Client.Command(mail);
                var durableReport = await visitor.Client.Command(moderation.Command);
                Same(purchased, durablePurchase, check); Same(mailed, durableMail, check);
                Same(moderation.Receipt, durableReport, check);
                check(purchase.Id.Same(purchaseId) && mail.Id.Same(mailId) && moderation.Command.Id.Same(reportId), "The controlled restart retains all original durable operation IDs");
                oracle.Purchase(purchase, durablePurchase.Status, offer); oracle.TextMail(mail, durableMail.Status);
                host.Dispose(); host = null; visitor.Dispose(); visitor = null;
            }
            await using (var connection = new NpgsqlConnection(database))
            {
                await connection.OpenAsync(token);
                await using var count = new NpgsqlCommand("SELECT count(*) FROM hosted_mail WHERE sender=$1", connection);
                count.Parameters.AddWithValue(guest.Id);
                check((long)(await count.ExecuteScalarAsync(token))! == 1, "The real database retains one queued text-mail delivery across retries and restart");
                await using var reports = new NpgsqlCommand("SELECT reported,lines::text FROM reports WHERE reporter=$1", connection);
                reports.Parameters.AddWithValue(guest.Id);
                await using var rows = await reports.ExecuteReaderAsync(token);
                check(await rows.ReadAsync(token) && rows.GetGuid(0) == owner.Id, "The persisted report identifies the actual received sender");
                using var lines = JsonDocument.Parse(rows.GetString(1));
                check(lines.RootElement.GetArrayLength() == 1 && lines.RootElement[0].GetString() == moderation.Message.Text && !await rows.ReadAsync(token),
                    "Exactly one report retains only the selected earlier received message across retries and restart");
            }
            await Request(HttpMethod.Post, $"/v1/online/visits/{visit}/end", new { }, guest.Access);
            var settlement = await Request(HttpMethod.Post, $"/v1/online/reservations/{reservation}/settlement", new { }, guest.Access);
            var repeated = await Request(HttpMethod.Post, $"/v1/online/reservations/{reservation}/settlement", new { }, guest.Access);
            string fingerprint = settlement.GetProperty("sha256").GetString()!; int length = settlement.GetProperty("length").GetInt32();
            check(repeated.GetProperty("sha256").GetString() == fingerprint && repeated.GetProperty("length").GetInt32() == length,
                "Settlement retries stage the same immutable returned card");
            using var download = new OnlineCheckpointDownload(length, fingerprint); using var bytes = new MemoryStream();
            var page = new byte[16385];
            while (bytes.Length < length)
            {
                int wanted = Math.Min(16384, length - (int)bytes.Length);
                using var request = new HttpRequestMessage(HttpMethod.Get, $"/v1/online/reservations/{reservation}/checkpoint?offset={bytes.Length}&count={wanted}");
                request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", guest.Access);
                using var response = await api.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, token);
                check(response.IsSuccessStatusCode, "The actual settlement downloads through bounded HTTP pages");
                using var stream = await response.Content.ReadAsStreamAsync(token); int at = 0;
                while (at <= wanted) { int got = await stream.ReadAsync(page.AsMemory(at, wanted + 1 - at), token); if (got == 0) break; at += got; }
                if (at == 0 || at > wanted) throw new Exception("Managed settlement page exceeds its request bound");
                download.Append(page, 0, at); bytes.Write(page, 0, at);
            }
            download.Verify(); byte[] returned = bytes.ToArray(); check(Hash(returned) == fingerprint, "The returned original envelope matches its staged fingerprint");
            var decoded = Decode(returned); oracle.Verify(run, decoded);
            check(true, "Independent committed-save decoding preserves each protected private profile and exactly the receipted purchase/mail effects");
            var repository = new SaveRepository(guest.Card); download.Publish(repository, originalHome);
            var readback = repository.Load()!; oracle.Verify(run, readback);
            check(Hash(Envelope(guest.Card)) == fingerprint, "Actual private card publication and independent reload preserve the exact settlement bytes");
            var ack = await Request(HttpMethod.Post, $"/v1/online/reservations/{reservation}/published", new { fingerprint }, guest.Access);
            var retryAck = await Request(HttpMethod.Post, $"/v1/online/reservations/{reservation}/published", new { fingerprint }, guest.Access);
            check(ack.GetProperty("revision").GetInt64() == 2 && retryAck.GetProperty("revision").GetInt64() == 2,
                "Actual publication acknowledgement retries advance the home card head only once");
            var finalHead = await Request(HttpMethod.Get, "/v1/online/card", access: guest.Access);
            check(finalHead.GetProperty("revision").GetInt64() == 2 && finalHead.GetProperty("sha256").GetString() == fingerprint && oracle.ReceiptCount == 2,
                "The final acknowledged card is the verified receipt-derived home, without duplicate effects");
            Console.WriteLine("Managed gameplay settlement: purchase, text-mail and moderation retries, four private profiles, verified publication; restart=" + restarted + "; host evidence only.");
        }
        finally { host?.Dispose(); visitor?.Dispose(); }
    }

    static async Task<(OnlineCommand Command, HostedVisitChecks.Reply Receipt, OnlineChatMessage Message)> Moderation(
        Peer host, Peer visitor, OnlineId speaker, Action<bool, string> check, CancellationToken token)
    {
        await visitor.Client.Snapshot(); var before = visitor.Client.State;
        int wallet = before.Wallet; long savings = before.Savings, debt = before.Debt, inventory = before.InventoryRevision;
        var pockets = (int[])before.Pockets.Clone();
        async Task Received(long cursor)
        {
            long deadline = Environment.TickCount64 + 8000;
            while (visitor.Client.State.Cursor < cursor)
            {
                token.ThrowIfCancellationRequested();
                if (Environment.TickCount64 >= deadline) throw new Exception("Managed moderation did not reach the reliable cursor");
                await visitor.Client.Receive();
            }
        }
        var first = await host.Client.Command(new() { Kind = OnlineCommandKind.Chat, Text = "Received moderation selection" });
        check(first.Status == 200, "The managed sender commits a real chat event"); await Received(first.Revision);
        var selected = Enumerable.Range(0, before.ChatCount).Select(before.ChatAt).Single(m => m.Cursor == first.Revision);
        check(selected.Sender.Same(speaker) && selected.Text == "Received moderation selection", "Report selection comes from the actual received sender and reliable cursor");
        var mute = new OnlineCommand { Kind = OnlineCommandKind.Mute, Entity = selected.Sender, A = 1 };
        check((await visitor.Client.Command(mute)).Status == 200, "The recipient confirms its own mute of that sender");
        var hidden = await host.Client.Command(new() { Kind = OnlineCommandKind.Chat, Text = "Hidden moderation selection" });
        check(hidden.Status == 200, "The muted sender commits a later real event"); await Received(hidden.Revision);
        check(before.Cursor >= hidden.Revision && !Enumerable.Range(0, before.ChatCount).Any(i => before.ChatAt(i).Cursor == hidden.Revision),
            "Muted delivery advances the reliable cursor without exposing the hidden message");
        check((await visitor.Client.Command(new() { Kind = OnlineCommandKind.Mute, Entity = selected.Sender, A = 0 })).Status == 200,
            "The recipient confirms unmute through the actual operation path");
        var visible = await host.Client.Command(new() { Kind = OnlineCommandKind.Chat, Text = "Visible after unmute" });
        check(visible.Status == 200, "The unmuted sender commits a fresh real message"); await Received(visible.Revision);
        check(Enumerable.Range(0, before.ChatCount).Any(i => before.ChatAt(i).Cursor == visible.Revision && before.ChatAt(i).Text == "Visible after unmute") &&
            !Enumerable.Range(0, before.ChatCount).Any(i => before.ChatAt(i).Cursor == hidden.Revision),
            "Unmute delivers the new message without restoring previously hidden evidence");
        var report = new OnlineCommand { Kind = OnlineCommandKind.Report, Entity = selected.Sender, Revision = selected.Cursor };
        var receipt = await visitor.Client.Command(report); Same(receipt, await visitor.Client.Command(report), check);
        var wrong = await visitor.Client.Command(new() { Kind = OnlineCommandKind.Report, Entity = new(7, 11), Revision = selected.Cursor });
        var zero = await visitor.Client.Command(new() { Kind = OnlineCommandKind.Report, Entity = selected.Sender, Revision = 0 });
        check(wrong.Status == 404 && wrong.Error == "chat-evidence-expired" && zero.Status == 404 && zero.Error == "chat-evidence-expired",
            "Wrong-sender and zero-evidence reports cannot borrow an actual received event");
        await visitor.Client.Snapshot();
        check(before.Wallet == wallet && before.Savings == savings && before.Debt == debt && before.InventoryRevision == inventory && before.Pockets.SequenceEqual(pockets),
            "The separate moderation segment leaves the private economy and inventory unchanged");
        return (report, receipt, selected);
    }

    static void Same(HostedVisitChecks.Reply original, HostedVisitChecks.Reply retry, Action<bool, string> check)
        => check(original.Status == 200 && retry.Status == original.Status && retry.Revision == original.Revision &&
            retry.Error == original.Error && retry.Extra.SequenceEqual(original.Extra), "An identical operation returns its original actual receipt without another effect");
    static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes));
    static byte[] Envelope(DolphinTargetFixture.Disk card)
    {
        var repository = new SaveRepository(card); using var export = repository.OpenCheckpointExport(repository.Load()!); using var bytes = new MemoryStream();
        var page = new byte[16384]; int count; while ((count = export.Read(page, 0, page.Length)) > 0) bytes.Write(page, 0, count); return bytes.ToArray();
    }
    static GameState Decode(byte[] envelope)
    {
        using var bytes = new MemoryStream(envelope); using var reader = new BinaryReader(bytes);
        byte[] Record()
        {
            int count = reader.ReadInt32(); if (count < 32 || count > bytes.Length - bytes.Position) throw new Exception("Managed settlement record length is invalid");
            return reader.ReadBytes(count);
        }
        byte[] commit = Record(); var parts = new byte[SplitSaveCodec.PartCount][];
        for (int part = 0; part < parts.Length; part++) parts[part] = Record();
        if (bytes.Position != bytes.Length) throw new Exception("Managed settlement has trailing records");
        return SplitSaveCodec.DecodeCommitted(commit, parts);
    }
}
