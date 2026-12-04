using AnimalTown;
using AnimalTown.Jobs;

internal static class NpcVisitChecks
{
    private const ulong Home = 44123;
    private const ulong Host = 80155;
    private static readonly long Noon = JobCalendar.At(2026, 6, 10, 12);

    private sealed class Card : ISaveStorage
    {
        private readonly Dictionary<string, byte[]> records = new();
        internal Action? Before, After;
        public byte[] Read(string name) => records.TryGetValue(name, out var bytes) ? (byte[])bytes.Clone() : throw new IOException("Missing record");
        public void Write(string name, byte[] bytes)
        {
            Before?.Invoke();
            records[name] = (byte[])bytes.Clone();
            After?.Invoke();
        }
        internal Card Copy()
        {
            var other = new Card();
            foreach (var record in records) other.records.Add(record.Key, (byte[])record.Value.Clone());
            return other;
        }
    }

    private static GameState Town(ulong identity, int item)
    {
        var state = new GameState((int)identity) { Tutorial = 7 };
        state.ResidentJobs.Enable(identity, Noon);
        for (int npc = 0; npc < AnimalTown.Town.LocalResidentCount; npc++)
        {
            state.Town.Shop.NpcCount[npc] = 1;
            state.Town.Shop.NpcItems[npc * TownShop.NpcCapacity] = item;
        }
        return state;
    }

    private static void Pair(Card home, Card host, long now, bool swapped = false)
    {
        var a = new SaveRepository(home);
        var b = new SaveRepository(host);
        var travel = swapped ? new OfflineTownTravel(b, a) : new OfflineTownTravel(a, b);
        travel.ReconcileNpcVisits(Host, now);
    }

    internal static void Run(Action<bool, string> check)
    {
        var home = Town(Home, Catalog.Pear);
        var host = Town(Host, Catalog.Apple);
        long start = Noon;
        while (OfflineJobLedger.VisitDraw(Home, Host, (int)(start / 86400)) % 100 >= 15) start += 86400;
        var a = new Card();
        var b = new Card();
        var aRepo = new SaveRepository(a);
        var bRepo = new SaveRepository(b);
        aRepo.Save(home); bRepo.Save(host);

        var declinedA = a.Copy(); var declinedB = b.Copy();
        long decline = Noon;
        while (OfflineJobLedger.VisitDraw(Home, Host, (int)(decline / 86400)) % 100 < 75) decline += 86400;
        Pair(declinedA, declinedB, decline);
        var declined = new SaveRepository(declinedA);
        var firstDecision = declined.Load()!;
        Pair(declinedA, declinedB, decline + 60, swapped: true);
        check(firstDecision.Town.Jobs.OutboundVisit == null && declined.Load()!.Sequence == firstDecision.Sequence,
            "a persisted decline survives repeated checks and card slot swaps");

        RecoverEveryWrite(a, b, start, (x, y) => x.Town.Jobs.OutboundVisit is { } granted &&
            y.Town.Jobs.IncomingVisit(Home)?.Id == granted.Id, check, "departure");
        Pair(a, b, start);
        home = aRepo.Load()!;
        host = bRepo.Load()!;
        var grant = home.Town.Jobs.OutboundVisit!;
        var guest = host.Town.Jobs.IncomingVisit(Home)!;
        home.LoadNpcVisits(start); host.LoadNpcVisits(start);
        int guestSlot = Enumerable.Range(0, AnimalTown.Town.NpcActorCount).Single(i => host.NpcVisitor(i)?.Identity == grant.Guest.Identity);
        check(!home.NpcPresent(grant.Guest.Slot) && host.NpcPresent(guestSlot) && guest.Id == grant.Id, "departure publishes one durable guest and marks their home resident away");
        check(guest.Item(0) == Catalog.Pear && guest.Bells == 6000, "visitor starts with the resident's own belongings");
        check(!host.Town.Jobs.AdmitVisit(grant), "source already occupies one guest slot");

        var saturated = b.Copy();
        ulong otherHome = 9;
        while (OfflineJobLedger.VisitDraw(otherHome, Host, (int)(start / 86400)) % 100 >= 15) otherHome++;
        var otherRepo = new SaveRepository(new Card());
        otherRepo.Save(Town(otherHome, Catalog.Apple));
        var saturatedRepo = new SaveRepository(saturated);
        new OfflineTownTravel(otherRepo, saturatedRepo).ReconcileNpcVisits(Host, start + 1);
        var twoGuests = saturatedRepo.Load()!;
        twoGuests.LoadNpcVisits(start + 1);
        check(Enumerable.Range(0, AnimalTown.Town.NpcActorCount).Count(i => twoGuests.NpcVisitor(i).HasValue) == 2,
            "a guest from a distinct source can arrive after the first source card was removed");
        var unchangedHome = new SaveRepository(a.Copy());
        try { new OfflineTownTravel(unchangedHome, saturatedRepo).Depart(0, start + 2); }
        catch (InvalidOperationException error) when (error.Message.StartsWith("Both guest places")) { }
        check(!unchangedHome.Load()!.ProfileLocked(0) && !saturatedRepo.Load()!.Visiting,
            "a full destination keeps the player home without preparing a partial trip");

        var playerTravel = new OfflineTownTravel(aRepo, bRepo);
        var playerGuest = playerTravel.Depart(0, start + 1);
        playerGuest.LoadNpcVisits(start + 1);
        check(playerGuest.Visiting && Enumerable.Range(0, AnimalTown.Town.NpcActorCount).Count(i => playerGuest.NpcVisitor(i).HasValue) == 1,
            "a live guest and one visiting NPC share the two guest slots");
        playerTravel.Return(start + 2);
        host = bRepo.Load()!;
        host.LoadNpcVisits(start + 2);
        guest = host.Town.Jobs.IncomingVisit(Home)!;
        check(!host.Visiting && host.NpcVisitor(guestSlot)?.Identity == guest.Guest.Identity, "player return leaves the NPC's day trip active");

        var shop = host.Town.Shop;
        host.Town.Stock[0] = Catalog.PineSapling;
        check(shop.BuyVisitorDisplay(host, guest, 0, Catalog.PineSapling) &&
            !shop.BuyVisitorDisplay(host, guest, 0, Catalog.PineSapling) && shop.Item(host, ShopSource.Display, 0) == 0,
            "visitor purchases deduct their own Bells and consume ordinary display stock once");
        int local = Enumerable.Range(0, AnimalTown.Town.LocalResidentCount).First(i => host.ResidentPresent(i));
        shop.ExchangeVisitGifts(host, guest, local);
        var gifts = (guest.GaveGift, guest.ReceivedGift, guest.ItemCount, shop.NpcCount[local]);
        shop.ExchangeVisitGifts(host, guest, local);
        check(gifts.GaveGift && gifts.ReceivedGift &&
            gifts == (guest.GaveGift, guest.ReceivedGift, guest.ItemCount, shop.NpcCount[local]) &&
            guest.ItemCount + shop.NpcCount[local] == 3, "simulated gifts conserve NPC-owned items and cannot repeat");
        bRepo.Save(host);

        long end = guest.ReturnAt;
        home = aRepo.Load()!; home.LoadNpcVisits(end);
        host = bRepo.Load()!; host.LoadNpcVisits(end);
        check(home.NpcPresent(grant.Guest.Slot) && home.Town.Jobs.VisitBelongingsReserved(grant.Guest.Slot) &&
            !host.NpcPresent(guestSlot), "scheduled return restores presence without the matching card and ends destination activity");
        check(home.Town.Shop.NpcWallet[grant.Guest.Slot] == 6000 && !host.Town.Jobs.IncomingVisit(Home)!.Active(end),
            "clock catch-up uses last saved belongings and creates no off-screen purchases");
        RecoverEveryWrite(a, b, end, (x, y) => x.Town.Jobs.OutboundVisit == null && y.Town.Jobs.IncomingVisit(Home) == null &&
            x.Town.Shop.NpcWallet[grant.Guest.Slot] == guest.Bells && x.Town.Shop.NpcCount[grant.Guest.Slot] == guest.ItemCount,
            check, "return");
        Pair(a, b, end, swapped: true);
        home = aRepo.Load()!;
        check(Enumerable.Range(0, guest.ItemCount).All(i => home.Town.Shop.NpcItems[grant.Guest.Slot * TownShop.NpcCapacity + i] == guest.Item(i)),
            "matching cards settle the saved inventory exactly");
    }

    private static void RecoverEveryWrite(Card a, Card b, long now, Func<GameState, GameState, bool> finished,
        Action<bool, string> check, string phase)
    {
        int writes = 0;
        var countA = a.Copy(); var countB = b.Copy();
        countA.Before = countB.Before = () => writes++;
        Pair(countA, countB, now);
        check(writes > 0, "NPC visit " + phase + " writes a checkpoint");
        for (int cut = 1; cut <= writes; cut++)
        for (int after = 0; after <= 1; after++)
        {
            int seen = 0;
            var x = a.Copy(); var y = b.Copy();
            Action fail = () => { if (++seen == cut) throw new IOException("Simulated card removal"); };
            if (after == 0) x.Before = y.Before = fail; else x.After = y.After = fail;
            try { Pair(x, y, now); } catch (IOException) { }
            x.Before = y.Before = x.After = y.After = null;
            Pair(x, y, now, swapped: true);
            check(finished(new SaveRepository(x).Load()!, new SaveRepository(y).Load()!),
                "NPC visit " + phase + " recovers a cut at write " + cut + " after=" + after);
        }
    }
}
