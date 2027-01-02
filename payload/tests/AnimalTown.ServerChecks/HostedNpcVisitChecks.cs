using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Net.WebSockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using AnimalTown;
using AnimalTown.Jobs;
using AnimalTown.Online;
using Npgsql;

internal static class HostedNpcVisitChecks
{
    private sealed record Player(Guid Id, Guid Device, string Token, GameState Town);
    private const string AuthorityPath = "/v1/online/npc-authority";

    internal static async Task Run(NpgsqlConnection connection, string server, int offset)
    {
        using var http = new HttpClient { BaseAddress = new Uri(server), Timeout = TimeSpan.FromSeconds(10) };
        long now = DateTimeOffset.UtcNow.ToUnixTimeSeconds() + 60L * offset;
        int day = CalendarMath.Day(now);
        ulong hostTown = Identity();
        var host = await Seed(connection, hostTown, "NPCHost");
        var source = await Seed(connection, QualifiedHome(hostTown, day), "NPCSource");
        var second = await Seed(connection, QualifiedHome(hostTown, day), "NPCSecond");
        var firstGuest = await Seed(connection, Identity(), "NPCGuest1");
        var nextGuest = await Seed(connection, Identity(), "NPCGuest2");
        bool postcards;
        await using (var capability = Sql(connection, "SELECT to_regclass('travel_postcards') IS NOT NULL"))
            postcards = (bool)(await capability.ExecuteScalarAsync())!;
        if (postcards)
        {
            // The complete integration suite opens other towns in this
            // database. Isolate these two new origins without changing their
            // gates, so their only eligible destination is the fixture host.
            await Execute(connection, """
                INSERT INTO blocks(blocker,blocked)
                SELECT origin.id,g.host FROM (VALUES($1),($2)) origin(id) CROSS JOIN gates g
                WHERE g.host<>origin.id AND g.host<>$3 ON CONFLICT DO NOTHING
                """, source.Id, second.Id, host.Id);
            await Execute(connection, "INSERT INTO friends(sender,recipient) VALUES ($1,$2),($2,$1),($1,$3),($3,$1)",
                host.Id, firstGuest.Id, nextGuest.Id);
        }
        else
        {
            await Execute(connection, """
                INSERT INTO friends(sender,recipient) VALUES
                ($1,$2),($2,$1),($1,$3),($3,$1),($1,$4),($4,$1),($1,$5),($5,$1)
                """, host.Id, source.Id, second.Id, firstGuest.Id, nextGuest.Id);
        }
        await LinkTowns(connection,host.Id,source.Id,second.Id,firstGuest.Id,nextGuest.Id);
        await Send(http, host, HttpMethod.Post, "/v1/online/gate/open", HttpStatusCode.OK, new { });

        Guid authority = await Activate(http, source);
        await Execute(connection, "UPDATE devices SET generation=generation+1 WHERE id=$1", source.Device);
        var current = await Send(http, source, HttpMethod.Get, AuthorityPath, HttpStatusCode.OK);
        Check(current.GetProperty("available").GetBoolean() && current.GetProperty("id").GetGuid() == authority &&
            current.GetProperty("status").GetString() == "active", "Normal device generation changes cleared hosted authority");
        string rosterPath = $"/v1/online/towns/{host.Id}/npc-visits";
        var arrival = await WaitUntil(async () =>
        {
            var roster = await Send(http, host, HttpMethod.Get, rosterPath, HttpStatusCode.OK);
            return roster.GetProperty("visitors").EnumerateArray().SingleOrDefault();
        }, "A synchronized source with its gate closed did not send its NPC");
        Guid visit = arrival.GetProperty("id").GetGuid();
        Check(arrival.GetProperty("home").GetGuid() == source.Id &&
            arrival.GetProperty("returnAt").GetInt64() > arrival.GetProperty("departure").GetInt64(),
            "The durable destination roster did not publish the source identity and schedule");
        await WaitUntil(async () =>
        {
            await using var read = Sql(connection, "SELECT actor_pose FROM hosted_npc_visits WHERE id=$1", visit);
            return await read.ExecuteScalarAsync() is int[] pose && pose.Length == 9 ? JsonSerializer.SerializeToElement(pose) : default;
        }, "The unattended hosted town did not simulate and persist the visiting actor");
        await Send(http, nextGuest, HttpMethod.Get, rosterPath, HttpStatusCode.Forbidden);
        Guid seat = (await Send(http, firstGuest, HttpMethod.Post, "/v1/online/visits", HttpStatusCode.OK, new { host = host.Id }))
            .GetProperty("id").GetGuid();
        await Send(http, nextGuest, HttpMethod.Post, "/v1/online/visits", HttpStatusCode.Conflict, new { host = host.Id });
        await CheckCommerce(connection, http, host, source, visit, arrival.GetProperty("slot").GetInt32());

        await Execute(connection, """
            UPDATE hosted_npc_visits SET departure=clock_timestamp()-interval '2 hours',
                return_at=clock_timestamp()-interval '1 second' WHERE id=$1
            """, visit);
        var absent = await Send(http, firstGuest, HttpMethod.Get, rosterPath, HttpStatusCode.OK);
        Check(absent.GetProperty("visitors").GetArrayLength() == 0, "Expired guest kept occupying the destination roster");
        var freed = await Send(http, nextGuest, HttpMethod.Post, "/v1/online/visits", HttpStatusCode.OK, new { host = host.Id });
        await WaitUntil(async () =>
        {
            await using var read = Sql(connection, "SELECT ending_reason FROM hosted_npc_visits WHERE id=$1 AND return_notified", visit);
            return await read.ExecuteScalarAsync() is string reason && reason == "scheduled" ? JsonSerializer.SerializeToElement(reason) : default;
        }, "Scheduled return was not durably recorded and announced");
        await CheckReturnedCheckpoint(http, source, arrival.GetProperty("slot").GetInt32());
        await Send(http, firstGuest, HttpMethod.Post, $"/v1/online/visits/{seat}/end", HttpStatusCode.OK, new { });
        await Send(http, nextGuest, HttpMethod.Post, $"/v1/online/visits/{freed.GetProperty("id").GetGuid()}/end", HttpStatusCode.OK, new { });

        if (postcards) await CheckPostcards(connection, http, host, source, firstGuest, visit);

        Guid secondAuthority = await Activate(http, second);
        var secondArrival = await WaitUntil(async () =>
        {
            var roster = await Send(http, host, HttpMethod.Get, rosterPath, HttpStatusCode.OK);
            return roster.GetProperty("visitors").EnumerateArray().SingleOrDefault();
        }, "A different synchronized source could not use the freed visitor seat");
        Guid secondVisit = secondArrival.GetProperty("id").GetGuid();
        await Send(http, second, HttpMethod.Delete, "/v1/online/gate", HttpStatusCode.OK);
        await using (var reason = Sql(connection, "SELECT ending_reason FROM hosted_npc_visits WHERE id=$1", secondVisit))
            Check((string?)await reason.ExecuteScalarAsync() == "gate-closed", "Closing either end did not recall the visit");
        var stillDelegated = await Send(http, second, HttpMethod.Get, $"{AuthorityPath}/{secondAuthority}", HttpStatusCode.OK);
        Check(stillDelegated.GetProperty("status").GetString() == "active", "Closing a source gate silently revoked delegation");
        var relinquished = await Send(http, source, HttpMethod.Post, $"{AuthorityPath}/{authority}/recall", HttpStatusCode.OK, new { });
        Check(relinquished.GetProperty("status").GetString() == "released", "Authority recall did not produce the terminal receipt");
        await Send(http, source, HttpMethod.Post, $"{AuthorityPath}/{authority}/activate", HttpStatusCode.OK, new { });
        var stillReleased = await Send(http, source, HttpMethod.Get, $"{AuthorityPath}/{authority}", HttpStatusCode.OK);
        Check(stillReleased.GetProperty("status").GetString() == "released", "An activation retry resurrected a recalled generation");
        var abandoned = await Send(http, nextGuest, HttpMethod.Post, AuthorityPath + "/prepare", HttpStatusCode.OK, new { });
        Guid abandonedId = abandoned.GetProperty("id").GetGuid();
        var head = await Send(http, nextGuest, HttpMethod.Get, "/v1/online/card", HttpStatusCode.OK);
        await Send(http, nextGuest, HttpMethod.Post, "/v1/online/closure", HttpStatusCode.OK, new
        {
            id = Guid.NewGuid(), revision = head.GetProperty("revision").GetInt64(),
            fingerprint = head.GetProperty("sha256").GetString(), wholeTown = true
        });
        var abandonedReceipt = await Send(http, nextGuest, HttpMethod.Get, $"{AuthorityPath}/{abandonedId}", HttpStatusCode.OK);
        Check(abandonedReceipt.GetProperty("status").GetString() == "released", "An unmarked prepare blocked closure or lost its exact terminal receipt");
        await Send(http, nextGuest, HttpMethod.Post, "/v1/online/retire", HttpStatusCode.OK, new { id = Guid.NewGuid() });
        await Send(http, host, HttpMethod.Delete, "/v1/online/gate", HttpStatusCode.OK);
        bool overnight;
        await using (var capability = Sql(connection, "SELECT EXISTS(SELECT 1 FROM pg_attribute WHERE attrelid='hosted_npc_visits'::regclass AND attname='overnight_seat' AND NOT attisdropped)"))
            overnight = (bool)(await capability.ExecuteScalarAsync())!;
        if (overnight) await CheckOvernightDepartures(connection, http, offset);
        Console.WriteLine("Hosted NPC checks passed: authority, shared seats, attended purchases and gifts, card return, recall and terminal retry.");
    }

    private static async Task CheckOvernightDepartures(NpgsqlConnection connection, HttpClient http, int offsetMinutes)
    {
        var owner = await Seed(connection, Identity(), "NightHost");
        var first = await Seed(connection, Identity(), "NightFirst");
        var second = await Seed(connection, Identity(), "NightSecond");
        var open = await Seed(connection, Identity(), "NightOpen");
        await Execute(connection, "INSERT INTO friends(sender,recipient) VALUES ($1,$2),($2,$1),($1,$3),($3,$1)", owner.Id, first.Id, second.Id);
        await Execute(connection, "INSERT INTO blocks(blocker,blocked) SELECT $1,host FROM gates WHERE host<>$1 ON CONFLICT DO NOTHING", owner.Id);
        await LinkTowns(connection,owner.Id,first.Id,second.Id,open.Id);
        await Send(http, owner, HttpMethod.Post, "/v1/online/gate/open", HttpStatusCode.OK, new { });
        async Task<Guid> Reserve(Player guest) => (await Send(http, guest, HttpMethod.Post, "/v1/online/visits", HttpStatusCode.OK, new { host = owner.Id }))
            .GetProperty("id").GetGuid();
        async Task<long> Count()
        {
            await using var q = Sql(connection, "SELECT count(*) FROM hosted_npc_visits WHERE home=$1 AND overnight_seat IS NOT NULL AND ended_at IS NULL", owner.Id);
            return (long)(await q.ExecuteScalarAsync())!;
        }
        var visit = await Reserve(first);
        Check(await Count() == 0, "A reservation alone sent a villager away");
        using var joined = await ConnectPlayer(http, owner, first, visit);
        Check(await Count() == 1, "First connected human did not send exactly one villager away");
        Guid fallback;
        await using (var row = Sql(connection, "SELECT id,host,gate,extract(epoch from return_at)::bigint FROM hosted_npc_visits WHERE home=$1 AND overnight_seat=1", owner.Id))
        await using (var data = await row.ExecuteReaderAsync())
        {
            Check(await data.ReadAsync() && data.GetGuid(1) == first.Id && data.IsDBNull(2), "The closed guest town was not used for the fallback scene");
            fallback = data.GetGuid(0);
            long now = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
            long offset = offsetMinutes * 60L;
            Check(data.GetInt64(3) == (CalendarMath.Day(now + offset) + 1L) * 86400 + CalendarMath.Boundary - offset, "Overnight visitor must return at the next 05:00 town boundary");
        }
        await Send(http, open, HttpMethod.Post, "/v1/online/gate/open", HttpStatusCode.OK, new { });
        var secondVisit = await Reserve(second);
        using var next = await ConnectPlayer(http, owner, second, secondVisit);
        Check(await Count() == 2, "Two connected guests did not send two villagers away");
        await using (var row = Sql(connection, "SELECT host FROM hosted_npc_visits WHERE home=$1 AND overnight_seat=2", owner.Id))
            Check((Guid?)await row.ExecuteScalarAsync() == open.Id, "The eligible open destination was not preferred over fallback");
        await using (var row = Sql(connection, "SELECT count(DISTINCT npc_slot) FROM hosted_npc_visits WHERE home=$1 AND overnight_seat IS NOT NULL", owner.Id))
            Check((long)(await row.ExecuteScalarAsync())! == 2, "The two trips reused one villager");
        using var reconnected = await ConnectPlayer(http, owner, first, visit);
        Check(await Count() == 2, "Reconnect sent another villager away");
        await Send(http, first, HttpMethod.Post, $"/v1/online/visits/{visit}/end", HttpStatusCode.OK, new { });
        await Send(http, owner, HttpMethod.Delete, "/v1/online/gate", HttpStatusCode.OK);
        Check(await Count() == 2, "Ending the visits early recalled an overnight villager");
        const string inbox = "/v1/online/postcards/0";
        Check((await Send(http, owner, HttpMethod.Get, inbox, HttpStatusCode.OK)).GetProperty("postcards").GetArrayLength() == 0,
            "An overnight postcard arrived early");
        await Execute(connection, "UPDATE hosted_npc_visits SET departure=clock_timestamp()-interval '2 hours', return_at=clock_timestamp()-interval '1 second' WHERE home=$1 AND overnight_seat IS NOT NULL", owner.Id);
        await WaitUntil(async () =>
        {
            var cards = (await Send(http, owner, HttpMethod.Get, inbox, HttpStatusCode.OK)).GetProperty("postcards");
            return cards.GetArrayLength() == 2 ? cards : default;
        }, "Both next-day postcards did not arrive");
        Check(await Count() == 0, "Both villagers did not return on schedule");
        await Send(http, owner, HttpMethod.Post, $"{inbox}/{fallback}/visit", HttpStatusCode.Forbidden, new { });
        await Send(http, first, HttpMethod.Post, "/v1/online/gate/open", HttpStatusCode.OK, new { });
        var accepted = await Send(http, owner, HttpMethod.Post, $"{inbox}/{fallback}/visit", HttpStatusCode.OK, new { });
        Check(accepted.GetProperty("host").GetGuid() == first.Id, "The fallback postcard could not admit its owner after the gate opened");
        await Send(http, first, HttpMethod.Delete, "/v1/online/gate", HttpStatusCode.OK);
        await Send(http, open, HttpMethod.Delete, "/v1/online/gate", HttpStatusCode.OK);
        Console.WriteLine("Overnight checks passed: live arrivals, two distinct villagers, reconnect, next-day return and delivery, and closed-town fallback.");
    }

    private static async Task CheckPostcards(NpgsqlConnection connection, HttpClient http, Player host,
        Player source, Player other, Guid trip)
    {
        const string inbox = "/v1/online/postcards/0";
        string route = $"{inbox}/{trip}/visit";
        var first = (await Send(http, source, HttpMethod.Get, inbox, HttpStatusCode.OK))
            .GetProperty("postcards").EnumerateArray().Single();
        Check(first.GetProperty("id").GetGuid() == trip && first.GetProperty("town").GetString() == host.Town.Town.Name &&
            first.GetProperty("text").GetString()!.Length > 0, "The completed visit did not produce its postcard");
        int length = first.GetProperty("sceneBytes").GetInt32();
        Check(length is > 0 and <= OnlineTownProjection.MaximumBytes, "Postcard scene length exceeded its bound");
        const int pageSize = 8192;
        var scene = new byte[length];
        for (int offset = 0; offset < length; offset += pageSize)
        {
            using var request = new HttpRequestMessage(HttpMethod.Get, $"{inbox}/{trip}/scene?offset={offset}");
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", source.Token);
            using var response = await http.SendAsync(request);
            response.EnsureSuccessStatusCode();
            byte[] chunk = await response.Content.ReadAsByteArrayAsync();
            Check(chunk.Length == Math.Min(pageSize, length - offset), "Postcard scene page exceeded its bound");
            chunk.CopyTo(scene, offset);
        }
        var view = OnlineTownProjection.Read(scene, scene.Length);
        Check(view.Town.Jobs.TownId == host.Town.Town.Jobs.TownId &&
            view.Profiles.All(profile => profile.Name.Length == 0) && view.Town.StockCount == 0,
            "The postcard scene must contain destination scenery without private profile or shop data");

        // An old postcard must not bypass revocation of a town link.
        await Send(http, host, HttpMethod.Delete, $"/v1/online/towns/{source.Id}", HttpStatusCode.OK);
        await Send(http, source, HttpMethod.Post, "/v1/online/visits", HttpStatusCode.Forbidden, new { host = host.Id });
        await Send(http, source, HttpMethod.Post, route, HttpStatusCode.Forbidden, new { });
        await LinkTowns(connection,host.Id,source.Id);
        await Send(http, other, HttpMethod.Post, route, HttpStatusCode.NotFound, new { });
        var reserved = await Send(http, source, HttpMethod.Post, route, HttpStatusCode.OK, new { });
        Guid seat = reserved.GetProperty("id").GetGuid();
        Check(reserved.GetProperty("host").GetGuid() == host.Id, "The postcard opened the wrong destination");
        await Send(http, source, HttpMethod.Post, "/v1/gameplay/tickets", HttpStatusCode.OK, new { host = host.Id, visit = seat });
        await Send(http, source, HttpMethod.Post, $"/v1/online/visits/{seat}/end", HttpStatusCode.OK, new { });
        await Execute(connection, "INSERT INTO blocks(blocker,blocked) VALUES($1,$2)", host.Id, source.Id);
        await Send(http, source, HttpMethod.Post, route, HttpStatusCode.Forbidden, new { });
        await Execute(connection, "DELETE FROM blocks WHERE blocker=$1 AND blocked=$2", host.Id, source.Id);

        var newer = new Guid[4];
        for (int i = 0; i < newer.Length; i++)
        {
            newer[i] = Guid.NewGuid();
            // The real return worker delivers these completed-outing fixtures.
            // Their staggered times make the eviction order unambiguous.
            await Execute(connection, """
                INSERT INTO hosted_npc_visits(id,home,host,authority,gate,home_town,host_town,npc_slot,npc_town,npc_serial,
                  name,catchphrase,species,outfit,departure,return_at,ended_at,ending_reason,postcard_scene)
                SELECT $2,home,host,authority,gate,home_town,host_town,npc_slot,npc_town,npc_serial,name,catchphrase,
                  species,outfit,departure,return_at,ended_at+make_interval(secs=>$3),'scheduled',postcard_scene
                FROM hosted_npc_visits WHERE id=$1
                """, trip, newer[i], (double)(i + 1));
        }
        var cards = await WaitUntil(async () =>
        {
            var received = (await Send(http, source, HttpMethod.Get, inbox, HttpStatusCode.OK)).GetProperty("postcards");
            return received.GetArrayLength() == 4 && received[0].GetProperty("id").GetGuid() == newer[3] ? received : default;
        }, "The postcard inbox did not replace its oldest entry");
        for (int i = 0; i < newer.Length; i++)
            Check(cards[i].GetProperty("id").GetGuid() == newer[3 - i], "Postcards are not ordered newest first");
        await Send(http, source, HttpMethod.Post, route, HttpStatusCode.NotFound, new { });
        Console.WriteLine("Travel postcards passed: town-link revocation, scene privacy, admission, blocks and oldest-first eviction.");
    }

    private static async Task CheckReturnedCheckpoint(HttpClient http, Player source, int slot)
    {
        var head = await Send(http, source, HttpMethod.Get, "/v1/online/card", HttpStatusCode.OK);
        Guid reservation = Guid.NewGuid();
        const string reservations = "/v1/online/reservations";
        string path = $"{reservations}/{reservation}";
        await Send(http, source, HttpMethod.Post, reservations, HttpStatusCode.OK, new
        {
            id = reservation, host = source.Id, visit = Guid.Empty, profile = 0,
            calendarProtocol = 1, localSeconds = DateTimeOffset.UtcNow.ToUnixTimeSeconds() + 19800,
            revision = head.GetProperty("revision").GetInt64(), fingerprint = head.GetProperty("sha256").GetString()
        });
        await Send(http, source, HttpMethod.Post, path + "/activate", HttpStatusCode.OK, new { });
        var staged = await Send(http, source, HttpMethod.Post, path + "/settlement", HttpStatusCode.OK, new { });
        using var checkpoint = new MemoryStream();
        int length = staged.GetProperty("length").GetInt32();
        while (checkpoint.Length < length)
        {
            using var request = new HttpRequestMessage(HttpMethod.Get, $"{path}/checkpoint?offset={checkpoint.Length}&count=16384");
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", source.Token);
            using var response = await http.SendAsync(request);
            response.EnsureSuccessStatusCode();
            byte[] page = await response.Content.ReadAsByteArrayAsync();
            Check(page.Length > 0 && checkpoint.Length + page.Length <= length, "The return checkpoint page is unbounded");
            checkpoint.Write(page);
        }
        string fingerprint = Convert.ToHexString(SHA256.HashData(checkpoint.ToArray()));
        Check(fingerprint == staged.GetProperty("sha256").GetString(), "The returned checkpoint does not match the published receipt");
        checkpoint.Position = 0;
        using var reader = new BinaryReader(checkpoint);
        byte[] commit = reader.ReadBytes(reader.ReadInt32());
        var records = new byte[7][];
        for (int i = 0; i < records.Length; i++) records[i] = reader.ReadBytes(reader.ReadInt32());
        var returned = SplitSaveCodec.DecodeCommitted(commit, records);
        Check(returned.Town.CalendarZone == -1051, "Classic town did not retain the UTC+05:30 calendar binding");
        Check(returned.Town.Shop.NpcCount[slot] == 1 && returned.Town.Shop.NpcItems[slot * TownShop.NpcCapacity] == Catalog.Pear,
            "The published home card did not contain the visiting NPC's returned possession");
        await Send(http, source, HttpMethod.Post, path + "/published", HttpStatusCode.OK, new { fingerprint });
    }

    private static async Task CheckCommerce(NpgsqlConnection connection, HttpClient http, Player host, Player source,
        Guid visit, int slot)
    {
        const int displaySlot = 0, purchase = Catalog.Apple;
        int price = Catalog.Items[purchase].Buy;
        var archive = await ReadTown(connection, source.Id);
        int originalBells = archive.Town.Shop.NpcWallet[slot];
        int originalCount = archive.Town.Shop.NpcCount[slot];
        ulong origin = archive.Town.Jobs.TownId;
        long departure = DateTimeOffset.UtcNow.ToUnixTimeSeconds() - 1;
        while (OfflineJobLedger.VisitDraw(origin, (ulong)departure, 71) % 3 == 0 ||
            OfflineJobLedger.VisitDraw(origin, (ulong)departure, 94) % 3 == 0) departure--;
        await Execute(connection, "UPDATE hosted_npc_visits SET departure=to_timestamp($2) WHERE id=$1", visit, (double)departure);
        int[] pose = [TownShop.Room, 2 * 65536, 2 * 65536, 0, 7, 3, 60, -1, -1];
        int[] selection = [0, 0, 0, 0, 0, 0, displaySlot, purchase];

        await StageDisplay();
        await WaitUntil(async () =>
        {
            await using var check = Sql(connection, "SELECT actor_pose FROM hosted_npc_visits WHERE id=$1", visit);
            return await check.ExecuteScalarAsync() is int[] advanced && advanced[6] < 60
                ? JsonSerializer.SerializeToElement(true) : default;
        }, "The unattended actor did not continue its routine");
        var unattended = await ReadTown(connection, source.Id);
        Check(unattended.Town.Shop.NpcWallet[slot] == originalBells &&
            unattended.Town.Shop.NpcCount[slot] == originalCount && (await ReadTown(connection, host.Id)).Town.Stock[displaySlot] == purchase,
            "An admitted player without a live connection enabled NPC commerce");

        using (var socket = await ConnectPlayer(http, host))
        {
            await StageDisplay();
            await WaitUntil(async () =>
            {
                await using var check = Sql(connection, "SELECT commerce_progress FROM hosted_npc_visits WHERE id=$1", visit);
                return await check.ExecuteScalarAsync() is int[] progress && (progress[0] & 1) != 0
                    ? JsonSerializer.SerializeToElement(true) : default;
            }, "A live player did not enable the simulated NPC purchase");
            var home = await ReadTown(connection, source.Id);
            Check(home.Town.Shop.NpcWallet[slot] == originalBells - price &&
                home.Town.Shop.NpcCount[slot] == originalCount + 1 &&
                home.Town.Shop.NpcItems[slot * TownShop.NpcCapacity + originalCount] == purchase &&
                (await ReadTown(connection, host.Id)).Town.Stock[displaySlot] == 0,
                "A hosted shop purchase did not transfer ordinary stock once using the visiting NPC's own wallet");

            await StageMeetup();
            await WaitUntil(async () =>
            {
                await using var check = Sql(connection, "SELECT commerce_progress FROM hosted_npc_visits WHERE id=$1", visit);
                return await check.ExecuteScalarAsync() is int[] progress && progress[0] == 7
                    ? JsonSerializer.SerializeToElement(true) : default;
            }, "A nearby local villager did not exchange gifts during the attended visit");
            var afterGifts = await ReadTown(connection, source.Id);
            var destination = await ReadTown(connection, host.Id);
            Check(afterGifts.Town.Shop.NpcWallet[slot] == originalBells - price &&
                afterGifts.Town.Shop.NpcCount[slot] == originalCount + 1 &&
                afterGifts.Town.Shop.NpcItems[slot * TownShop.NpcCapacity + originalCount] == Catalog.Pear &&
                destination.Town.Shop.NpcCount[0] == 1 && destination.Town.Shop.NpcItems[0] == purchase,
                "Gift exchange did not transfer each NPC's own item to the other town exactly once");
        }

        async Task StageDisplay()
        {
            await using var transaction = await connection.BeginTransactionAsync();
            await using (var locked = Sql(connection, "SELECT id FROM players WHERE id=$1 FOR UPDATE", host.Id))
                await locked.ExecuteScalarAsync();
            var destination = await ReadTown(connection, host.Id);
            destination.Town.Stock[displaySlot] = purchase;
            var records = SplitSaveCodec.Encode(destination);
            await Execute(connection, "UPDATE players SET town_data=$2,shop_states=$3 WHERE id=$1", host.Id, records[0], records[2]);
            await Execute(connection, "UPDATE hosted_npc_visits SET actor_pose=$2,commerce_progress=$3 WHERE id=$1", visit, pose, selection);
            await transaction.CommitAsync();
        }

        async Task StageMeetup()
        {
            await using var transaction = await connection.BeginTransactionAsync();
            await using (var locked = Sql(connection, "SELECT id FROM players WHERE id=$1 FOR UPDATE", host.Id))
                await locked.ExecuteScalarAsync();
            var destination = await ReadTown(connection, host.Id);
            var resident = destination.Town.Residents[0];
            resident.Space = 0;
            resident.Dwell = 300;
            resident.JourneyPhase = 0;
            resident.JourneyBuilding = -1;
            destination.Town.Shop.NpcCount[0] = 1;
            Array.Clear(destination.Town.Shop.NpcItems, 0, TownShop.NpcCapacity);
            destination.Town.Shop.NpcItems[0] = Catalog.Pear;
            var records = SplitSaveCodec.Encode(destination);
            int[] meetup = [0, (int)(resident.PosX * 65536), (int)(resident.PosZ * 65536), 0, -1, 0, 300, -1, -1];
            await Execute(connection, "UPDATE players SET town_data=$2,shop_states=$3 WHERE id=$1", host.Id, records[0], records[2]);
            await Execute(connection, "UPDATE hosted_npc_visits SET actor_pose=$2 WHERE id=$1", visit, meetup);
            await transaction.CommitAsync();
        }
    }

    private static async Task<ClientWebSocket> ConnectPlayer(HttpClient http, Player host, Player? guest = null, Guid visit = default)
    {
        var ticket = await Send(http, guest ?? host, HttpMethod.Post, "/v1/gameplay/tickets", HttpStatusCode.OK,
            new { host = host.Id, visit });
        var uri = new UriBuilder(http.BaseAddress!) { Scheme = "ws", Path = "/v1/gameplay" }.Uri;
        var socket = new ClientWebSocket();
        socket.Options.AddSubProtocol("animaltown.v1");
        try
        {
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));
            await socket.ConnectAsync(uri, timeout.Token);
            var frame = new byte[OnlineWire.HeaderSize + 32];
            Check(OnlineWire.TryWriteHeader(frame, 0, frame.Length, new(OnlineFrameType.GameplayTicket, 32, 0, 0)), "Could not write the gameplay ticket");
            Convert.FromHexString(ticket.GetProperty("ticket").GetString()!).CopyTo(frame, OnlineWire.HeaderSize);
            await socket.SendAsync(frame.AsMemory(), WebSocketMessageType.Binary, true, timeout.Token);
            var greeting = await socket.ReceiveAsync(frame.AsMemory(), timeout.Token);
            Check(greeting.EndOfMessage && OnlineWire.TryReadHeader(frame, 0, greeting.Count, out var hello) &&
                hello.Type == OnlineFrameType.Pong && (guest == null ? hello.Sequence == 0 : hello.Sequence is 1 or 2),
                "The player did not enter the destination over the gameplay transport");
            return socket;
        }
        catch { socket.Dispose(); throw; }
    }

    private static async Task<GameState> ReadTown(NpgsqlConnection connection, Guid player)
    {
        await using var command = Sql(connection, """
            SELECT town_data,house_positions,shop_states,player_villager,player_villager2,player_villager3,player_villager4
            FROM players WHERE id=$1
            """, player);
        await using var row = await command.ExecuteReaderAsync();
        Check(await row.ReadAsync(), "The test town archive is missing");
        var records = new byte[7][];
        for (int i = 0; i < records.Length; i++) records[i] = row.GetFieldValue<byte[]>(i);
        return SplitSaveCodec.Decode(records);
    }

    private static async Task<Guid> Activate(HttpClient http, Player owner)
    {
        var status = await Send(http, owner, HttpMethod.Get, AuthorityPath, HttpStatusCode.OK);
        Check(status.GetProperty("available").GetBoolean() && status.GetProperty("id").ValueKind == JsonValueKind.Null,
            "Unprepared town already had an authority");
        var prepared = await Send(http, owner, HttpMethod.Post, AuthorityPath + "/prepare", HttpStatusCode.OK, new { });
        Guid id = prepared.GetProperty("id").GetGuid();
        string activation = $"{AuthorityPath}/{id}/activate";
        await Send(http, owner, HttpMethod.Post, activation, HttpStatusCode.Conflict, new { });
        Check(owner.Town.Town.Jobs.StageHostedNpcAuthority(id.ToString("D")), "Fixture could not stage card authority");
        owner.Town.Sequence++;
        var parts = SplitSaveCodec.Encode(owner.Town);
        using var stream = new MemoryStream();
        using (var writer = new BinaryWriter(stream, Encoding.UTF8, leaveOpen: true))
        {
            var commit = SplitSaveCodec.EncodeCommit(owner.Town, parts);
            writer.Write(commit.Length); writer.Write(commit);
            foreach (var part in parts) { writer.Write(part.Length); writer.Write(part); }
        }
        byte[] bytes = stream.ToArray();
        var offer = new { length = bytes.Length, sha256 = Convert.ToHexString(SHA256.HashData(bytes)), parentRevision = 1 };
        string path = $"/v1/towns/{owner.Id}/checkpoint-uploads";
        var opened = await Send(http, owner, HttpMethod.Post, path, HttpStatusCode.OK, offer);
        path += $"/{opened.GetProperty("id").GetGuid()}?offset=0";
        var uploaded = await Send(http, owner, HttpMethod.Put, path, HttpStatusCode.OK, bytes);
        Check(uploaded.GetProperty("completed").GetBoolean(), "The consent checkpoint was not verified and committed");
        var activated = await Send(http, owner, HttpMethod.Post, activation, HttpStatusCode.OK, new { });
        Check(activated.GetProperty("status").GetString() == "active", "Published consent did not activate hosted travel");
        return id;
    }

    internal static async Task LinkTowns(NpgsqlConnection connection, Guid host, params Guid[] guests)
    {
        foreach (var guest in guests)
        {
            // Match the current imported-town admission model. These private
            // fixtures deliberately exercise friendly towns without requiring
            // the older account-only friendship relation.
            await using var q=Sql(connection, """
                INSERT INTO friendly_towns(home,destination,slot)
                SELECT a.town_identity,b.town_identity,
                    (SELECT n FROM generate_series(1,20) n
                     WHERE NOT EXISTS(SELECT 1 FROM friendly_towns f WHERE f.home=a.town_identity AND f.slot=n)
                     ORDER BY n LIMIT 1)
                FROM initial_town_imports a CROSS JOIN initial_town_imports b
                WHERE (a.player=$1 AND b.player=$2) OR (a.player=$2 AND b.player=$1)
                """,host,guest);
            if(await q.ExecuteNonQueryAsync()!=2)throw new Exception("Missing fixture town identity");
        }
    }

    private static async Task<Player> Seed(NpgsqlConnection connection, ulong identity, string name)
    {
        Guid id = Guid.NewGuid(), device = Guid.NewGuid();
        string token = "d2_" + Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
        string tokenHash = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(token)));
        var state = new GameState(1859) { Name = name, Tutorial = 7, Sequence = 1 };
        state.ResidentJobs.Enable(identity, DateTimeOffset.UtcNow.ToUnixTimeSeconds());
        var parts = SplitSaveCodec.Encode(state);
        await Execute(connection, """
            INSERT INTO players(id,name,salt,password,town_data,house_positions,shop_states,player_villager,
                player_villager2,player_villager3,player_villager4,revision)
            VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,1)
            """, id, name + id.ToString("N")[..4], new byte[16], new byte[32], parts[0], parts[1], parts[2], parts[3], parts[4], parts[5], parts[6]);
        var town = identity.ToString("X16");
        await Execute(connection, """
            INSERT INTO initial_town_imports(player,town_identity,fingerprint,revision,save_commit,save_records)
            VALUES($1,$2,$3,1,$4,$5)
            """, id, town, Convert.ToHexString(SHA256.HashData(parts[0])), SplitSaveCodec.EncodeCommit(state, parts), parts);
        await Execute(connection, """
            INSERT INTO devices(id,player,town_identity,access_hash,refresh_hash,access_expires,expires)
            VALUES($1,$2,$3,$4,$5,clock_timestamp()+interval '10 minutes',clock_timestamp()+interval '10 minutes')
            """, device, id, town, tokenHash, id.ToString("N"));
        return new(id, device, token, state);
    }

    private static ulong QualifiedHome(ulong destination, int day)
    {
        ulong home = Identity();
        while (home == destination || OfflineJobLedger.VisitDraw(home, destination, day) % 100 >= 15) home++;
        return home;
    }

    private static ulong Identity() => BitConverter.ToUInt64(Guid.NewGuid().ToByteArray()) | 1UL;

    private static async Task<JsonElement> WaitUntil(Func<Task<JsonElement>> read, string message)
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(35));
        while (true)
        {
            var result = await read();
            if (result.ValueKind != JsonValueKind.Undefined) return result;
            try { await Task.Delay(1500, timeout.Token); }
            catch (OperationCanceledException) { throw new InvalidOperationException(message); }
        }
    }

    private static async Task<JsonElement> Send(HttpClient http, Player player, HttpMethod method, string path,
        HttpStatusCode expected, object? body = null)
    {
        using var request = new HttpRequestMessage(method, path);
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", player.Token);
        if (body is byte[] bytes)
        {
            request.Content = new ByteArrayContent(bytes);
            request.Content.Headers.ContentType = new MediaTypeHeaderValue("application/octet-stream");
        }
        else if (body != null) request.Content = JsonContent.Create(body);
        using var result = await http.SendAsync(request);
        if (result.StatusCode != expected)
            throw new InvalidOperationException($"{path} returned {(int)result.StatusCode}, expected {(int)expected}: {await result.Content.ReadAsStringAsync()}");
        return await result.Content.ReadFromJsonAsync<JsonElement>();
    }

    private static async Task Execute(NpgsqlConnection connection, string sql, params object[] values)
    {
        await using var command = Sql(connection, sql, values);
        await command.ExecuteNonQueryAsync();
    }

    private static NpgsqlCommand Sql(NpgsqlConnection connection, string sql, params object[] values)
    {
        var command = new NpgsqlCommand(sql, connection);
        foreach (object value in values) command.Parameters.AddWithValue(value);
        return command;
    }

    private static void Check(bool success, string message)
    {
        if (!success) throw new InvalidOperationException(message);
    }
}
