using System.Reflection;
using AnimalTown;
using AnimalTown.Jobs;
using AnimalTown.Online;
using Dolphin.Storage;

// Functional first-link/lineage and torn NPC-return checks. The production
// session/save code runs over the existing explicit host card model.
internal static class NpcFirstOnlineChecks
{
    static readonly byte[] Banner=new byte[6144],Icon=new byte[2048];
    const string Account="11111111-2222-4333-8444-555555555555",Device="22222222-3333-4444-8555-666666666666",Reservation="33333333-4444-4555-8666-777777777777";
    static SaveRepository Repo(MemoryCard card)=>new(new CardSaveStorage(card,Banner,Icon,card.Device,preserveVillagerLayout:true));
    static OnlineCardCredential Credential(GameState state)=>new("https://town.example",state.Town.Jobs.TownId.ToString("X16"),Account,Device,"r2_"+new string('a',64),1);
    static OnlineTravelRecord Journal(GameState state,OnlineTravelPhase phase=OnlineTravelPhase.Ready,long revision=1,string fingerprint="")=>
        new("https://town.example",state.Town.Jobs.TownId.ToString("X16"),Account,Reservation,revision,state.ActiveProfile,phase,fingerprint);
    static NpcVisitAuthorityChecks.Pair Scheduled()
    {
        var pair=NpcVisitAuthorityChecks.NewPair();
        // Keep this scenario one-way; the source's ordinary completed tutorial
        // remains eligible to send a visitor to this destination.
        pair.Host.Tutorial=6;Repo(pair.B).Save(pair.Host);
        pair.Session.QueueNpcVisitCheckpoint(pair.Now,Banner,Icon,false);pair.Session.CommitNpcVisitCheckpoint();
        var home=Repo(pair.A).Load()!;var host=Repo(pair.B).Load()!;
        if(home.Town.Jobs.OutboundVisit==null||host.Town.Jobs.IncomingVisit(home.Town.Jobs.TownId)==null||host.Town.Jobs.OutboundVisit!=null)
            throw new Exception("The first-online fixture needs actual matching one-way NPC visit receipts");
        return new(pair.A,pair.B,home,host,TownSession.GuardFixture(home),pair.Now);
    }
    static void Refuses(NpcVisitAuthorityChecks.Pair pair,Action action,Action<bool,string> check,string why)
    {
        var a=NpcVisitAuthorityChecks.Bytes(pair.A);var b=NpcVisitAuthorityChecks.Bytes(pair.B);int aw=pair.A.Writes,bw=pair.B.Writes;
        bool refused=false;try{action();}catch(IOException){refused=true;}
        check(refused&&pair.A.Writes==aw&&pair.B.Writes==bw&&NpcVisitAuthorityChecks.Same(pair.A,a)&&NpcVisitAuthorityChecks.Same(pair.B,b),why);
    }
    static bool Pending(GameState state)=>(bool)typeof(OfflineJobLedger).GetProperty("HasUnsettledNpcVisits")!.GetValue(state.Town.Jobs)!;
    static long Later(NpcVisitAuthorityChecks.Pair pair)=>(pair.Home.Town.Jobs.OutboundVisit!.ReturnAt/86400+1)*86400+18*3600;
    internal static void Run(Action<bool,string> check)
    {
        var pair=Scheduled();
        Console.WriteLine("First ownership fixture: actual offline queue/commit produced matching departure/arrival receipts.");
#if NPC_FIRST_ONLINE_FENCE
        var sourceGrant=Repo(pair.A).ReadNpcVisitGrant();var destinationGrant=Repo(pair.B).ReadNpcVisitGrant();
        check(sourceGrant.TownId==pair.Home.Town.Jobs.TownId&&sourceGrant.Sequence==pair.Home.Sequence&&
            sourceGrant.OutboundId==pair.Home.Town.Jobs.OutboundVisit!.Id&&sourceGrant.OutboundDestination==pair.Host.Town.Jobs.TownId&&
            destinationGrant.TownId==pair.Host.Town.Jobs.TownId&&destinationGrant.OutboundId.IsEmpty,
            "bounded verified summaries decode actual nonempty outbound and incoming-only ledgers");
#endif
        foreach(var row in new[]{(Card:pair.A,State:pair.Home),(Card:pair.B,State:pair.Host)})
        {
            SaveCards.SelectVerifiedDevice(row.Card.Device);
            Refuses(pair,()=>OnlineCredentialCard.Save(row.State,null,Credential(row.State)),check,
                "actual outgoing and incoming NPC receipts prevent the first physical online credential write");
            Refuses(pair,()=>OnlineTravelCard.Save(row.State,null,Journal(row.State)),check,
                "actual outgoing and incoming NPC receipts prevent the first physical online lineage write");
            check(OnlineCredentialCard.Load(row.State)==null&&OnlineTravelCard.Load(row.State)==null,
                "unsettled first ownership rejection preserves readable absent credential and recovery records");
            using var export=Repo(row.Card).OpenCheckpointExport(row.State);
            check(export.Length>0&&Pending(row.State),"general checkpoint export stays read-only and available to existing recovery");
            row.State.AdvanceNpcVisitClock(Later(pair));
            Refuses(pair,()=>OnlineCredentialCard.Save(row.State,null,Credential(row.State)),check,
                "clock expiry alone cannot release an unsettled NPC receipt for first online ownership");
        }
        SaveCards.SelectVerifiedDevice(4);
        using(var cards=new OfflineTravelCards(pair.Home,Banner,Icon))cards.Travel.ReconcileNpcVisits(pair.Home.Town.Jobs.TownId,Later(pair));
        foreach(var card in new[]{pair.A,pair.B})
        {
            var state=Repo(card).Load()!;SaveCards.SelectVerifiedDevice(card.Device);
            check(!Pending(state),"actual two-card return settlement clears the first-link fence on both towns");
            var credential=OnlineCredentialCard.Save(state,null,Credential(state));
            var journal=OnlineTravelCard.Save(state,null,Journal(state));
            check(credential.Credential.Town==journal.Record.Town,"settled towns can create their first verified credentials and lineage");
        }
#if NPC_FIRST_ONLINE_FENCE
        ExistingRecovery(check);
        TornSettlement(check);
        CleanupRefusals(check);
#endif
        Console.WriteLine("First online ownership: real offline visit receipts, expired reservations, settlement and unchanged recovery paths passed; host evidence.");
    }
#if NPC_FIRST_ONLINE_FENCE
    sealed class PhysicalRecords(MemoryCard card):ISaveStorage
    {
        public byte[] Read(string name)=>card.ReadAllBytes(name);
        public void Write(string name,byte[] bytes)=>card.WriteSave(name,bytes,new MemoryCardSaveOptions());
    }
    static void ExistingRecovery(Action<bool,string> check)
    {
        var pair=Scheduled();var home=pair.Home;SaveCards.SelectVerifiedDevice(4);
        // Model already accepted records from the preceding version, rather
        // than creating fresh ownership through the newly fenced entry points.
        var files=new PhysicalRecords(pair.A);var old=new OnlineCredentialStore(files).Save(null,Credential(home));
        var travel=new OnlineTravelStore(files);var journal=travel.Save(null,Journal(home));
        journal=travel.Save(journal,Journal(home,OnlineTravelPhase.Reserved));
        journal=travel.Save(journal,Journal(home,OnlineTravelPhase.Active));
        check(OnlineCredentialCard.Load(home)!=null&&OnlineTravelCard.Load(home)?.Record.Phase==OnlineTravelPhase.Active,
            "existing credential and accepted active lineage reads remain available with legacy NPC receipts");
        OnlineCredentialCard.RequireFirstLink(home,old);
        var renewed=OnlineCredentialCard.Save(home,old,old.Credential.WithRotation(Reservation));
        check(renewed.Credential.RotationId==Reservation,"existing credential refresh preserves its accepted rotation path");
        journal=OnlineTravelCard.Rebind(home,journal,"https://return.example");
        check(journal.Record.Origin=="https://return.example","verified existing lineage rebind remains available");
        pair.A.Delete(OnlineCredentialStore.Bank0);pair.A.Delete(OnlineCredentialStore.Bank1);
        OnlineCredentialCard.RequireFirstLink(home,null);
        check(OnlineCredentialCard.Save(home,null,Credential(home))!=null,
            "a valid same-town accepted lineage permits recovery of missing credentials");
        var returning=SplitSaveCodec.Decode(SplitSaveCodec.Encode(home));returning.Sequence=home.Sequence+1;returning.Wallet+=13;
        byte[][] records=SplitSaveCodec.Encode(returning);byte[] commit=SplitSaveCodec.EncodeCommit(returning,records);
        var returned=Repo(pair.A).PublishOnlineCheckpoint(home,commit,records);
        journal=OnlineTravelCard.Save(returned,journal,new OnlineTravelRecord(journal.Record.Origin,journal.Record.Town,Account,Reservation,2,returned.ActiveProfile,OnlineTravelPhase.Publishing,new string('b',64)));
        journal=OnlineTravelCard.Save(returned,journal,new OnlineTravelRecord(journal.Record.Origin,journal.Record.Town,Account,Reservation,2,returned.ActiveProfile,OnlineTravelPhase.Published,new string('b',64)));
        journal=OnlineTravelCard.Save(returned,journal,new OnlineTravelRecord(journal.Record.Origin,journal.Record.Town,Account,Reservation,2,returned.ActiveProfile,OnlineTravelPhase.Ready,new string('b',64)));
        check(returned.Wallet==home.Wallet+13&&Pending(returned)&&journal.Record.Phase==OnlineTravelPhase.Ready,
            "accepted return publication/readback and journal completion preserve their existing path");
        pair=Scheduled();SaveCards.SelectVerifiedDevice(4);
        var foreign=Journal(pair.Host);new OnlineTravelStore(new PhysicalRecords(pair.A)).Save(null,foreign);
        Refuses(pair,()=>OnlineCredentialCard.Save(pair.Home,null,Credential(pair.Home)),check,
            "an unrelated valid journal cannot bypass the first-link fence");
        pair=Scheduled();SaveCards.SelectVerifiedDevice(4);pair.A.WriteSave(OnlineTravelStore.Bank0,new byte[]{1},new MemoryCardSaveOptions());
        Refuses(pair,()=>OnlineCredentialCard.Save(pair.Home,null,Credential(pair.Home)),check,
            "a malformed journal cannot be mistaken for accepted recovery authority");
    }
    static void TornSettlement(Action<bool,string> check)
    {
        var pair=Scheduled();var receipt=pair.Host.Town.Jobs.IncomingVisit(pair.Home.Town.Jobs.TownId)!;
        pair.Host.Town.Stock[0]=Catalog.Pear;
        bool bought=(bool)typeof(TownShop).GetMethod("BuyVisitorDisplay",BindingFlags.Instance|BindingFlags.NonPublic)!
            .Invoke(pair.Host.Town.Shop,new object[]{pair.Host,receipt,0,Catalog.Pear})!;
        check(bought&&receipt.ItemCount==1&&receipt.Item(0)==Catalog.Pear,"the torn-return fixture first accepts a real offline NPC purchase");
        Repo(pair.B).Save(pair.Host);long later=Later(pair);int npc=pair.Home.Town.Jobs.OutboundVisit!.Guest.Slot;
        pair.B.FailBlockWrite=0;bool torn=false;
        try{new OfflineTownTravel(Repo(pair.A),Repo(pair.B),pair.Home).ReconcileNpcVisits(pair.Home.Town.Jobs.TownId,later);}catch(IOException){torn=true;}
        pair.B.FailBlockWrite=-1;var home=Repo(pair.A).Load()!;var host=Repo(pair.B).Load()!;
        check(torn&&!Pending(home)&&host.Town.Jobs.IncomingVisit(home.Town.Jobs.TownId)!=null&&
            home.Town.Shop.NpcWallet[npc]==receipt.Bells&&home.Town.Shop.NpcCount[npc]==1&&home.Town.Shop.NpcItems[npc*TownShop.NpcCapacity]==Catalog.Pear,
            "actual destination write failure leaves an expired orphan only after the home accepted NPC money and items");
        SaveCards.SelectVerifiedDevice(4);OnlineCredentialCard.Save(home,null,Credential(home));
        var tornHome=pair.A.Copy();var tornHost=pair.B.Copy();MemoryCard.Slots[4]=pair.A;MemoryCard.Slots[5]=pair.B;
        var linked=NpcVisitAuthorityChecks.Bytes(pair.A);int writes=pair.A.Writes,sequence=home.Sequence;
        SaveCards.SelectVerifiedDevice(5);var session=TownSession.GuardFixture(host);
        check(NpcVisitOrphanCleanup.CanQueue(host,later),"the verified orphan has a bounded matching source proof before scheduling");
        session.QueueNpcVisitCheckpoint(later,Banner,Icon,false);
        check(session.NpcVisitCheckpointPending,"the ordinary peer can queue only the expired orphan's completion against its linked source");
        session.CommitNpcVisitCheckpoint();var completed=Repo(pair.B).Load()!;
        check(!Pending(completed)&&!session.NpcVisitCheckpointPending&&pair.A.Writes==writes&&NpcVisitAuthorityChecks.Same(pair.A,linked)&&
            Repo(pair.A).Load()!.Sequence==sequence&&Repo(pair.A).Load()!.Town.Shop.NpcWallet[npc]==receipt.Bells,
            "orphan cleanup clears only the peer receipt and preserves every linked source byte, accepted balance and revision");
        using var card=SaveCards.Mount();var readOnly=new NpcVisitOrphanCleanup.ReadOnlyStorage(new CardSaveStorage(card,Banner,Icon,5,initializeArchive:false));
        bool denied=false;try{readOnly.Write("forbidden",new byte[]{1});}catch(IOException){denied=true;}
        check(denied&&(object)readOnly is not ISaveWritePreparationStorage,"the peer proof reader physically withholds write and migration capabilities");
        void DeferredRefusal(Action<MemoryCard,MemoryCard> change,string why)
        {
            var source=tornHome.Copy();var destination=tornHost.Copy();SaveCards.SelectVerifiedDevice(5);
            var playing=Repo(destination).Load()!;var deferred=TownSession.GuardFixture(playing);
            deferred.QueueNpcVisitCheckpoint(later,Banner,Icon,false);
            check(deferred.NpcVisitCheckpointPending,"the unchanged torn return is eligible before "+why);
            change(source,destination);source=MemoryCard.Slots[4];destination=MemoryCard.Slots[5];
            var sourceBytes=NpcVisitAuthorityChecks.Bytes(source);var destinationBytes=NpcVisitAuthorityChecks.Bytes(destination);
            int sourceWrites=source.Writes,destinationWrites=destination.Writes;
            deferred.CommitNpcVisitCheckpoint();
            check(ReferenceEquals(deferred.State,playing)&&!deferred.NpcVisitCheckpointPending&&source.Writes==sourceWrites&&
                destination.Writes==destinationWrites&&NpcVisitAuthorityChecks.Same(source,sourceBytes)&&NpcVisitAuthorityChecks.Same(destination,destinationBytes),why);
        }
        DeferredRefusal((source,destination)=>{
            var replacement=new MemoryCard(4){Capacity=512};var changed=new GameState(9013){Tutorial=7};changed.ResidentJobs.Enable(77333,later);Repo(replacement).Save(changed);
            new OnlineCredentialStore(new PhysicalRecords(replacement)).Save(null,Credential(changed));
        },"source-card replacement after preview preserves both cards and the exact playing object");
        DeferredRefusal((source,destination)=>{
            var replacement=new MemoryCard(5){Capacity=512};var changed=new GameState(9014){Tutorial=7};changed.ResidentJobs.Enable(77334,later);Repo(replacement).Save(changed);
        },"selected-card replacement after preview cannot redirect the receipt write");
        DeferredRefusal((source,destination)=>source.WriteSave(TownDataDeletion.Marker,new byte[]{1},new MemoryCardSaveOptions()),
            "source deletion intent after preview keeps the ordinary receipt and every linked byte");
        DeferredRefusal((source,destination)=>destination.WriteSave(TownDataDeletion.Marker,new byte[]{1},new MemoryCardSaveOptions()),
            "selected deletion intent after preview cannot be bypassed by orphan cleanup");
    }
    static void CleanupRefusals(Action<bool,string> check)
    {
        void Link(MemoryCard card,GameState home)=>new OnlineCredentialStore(new PhysicalRecords(card)).Save(null,Credential(home));
        void Reject(NpcVisitAuthorityChecks.Pair pair,long now,string why)
        {
            SaveCards.SelectVerifiedDevice(5);var session=TownSession.GuardFixture(pair.Host);
            var a=NpcVisitAuthorityChecks.Bytes(pair.A);var b=NpcVisitAuthorityChecks.Bytes(pair.B);int aw=pair.A.Writes,bw=pair.B.Writes;
            session.QueueNpcVisitCheckpoint(now,Banner,Icon,false);
            bool queued=session.NpcVisitCheckpointPending;
            try{var result=NpcVisitOrphanCleanup.Commit(pair.Host,Banner,Icon,now);check(ReferenceEquals(result,pair.Host),why+" keeps the same playing object");}
            catch(Exception error) when(error is IOException or InvalidOperationException){}
            check(!queued&&ReferenceEquals(session.State,pair.Host)&&pair.A.Writes==aw&&pair.B.Writes==bw&&
                NpcVisitAuthorityChecks.Same(pair.A,a)&&NpcVisitAuthorityChecks.Same(pair.B,b),why);
        }
        var pair=Scheduled();Link(pair.A,pair.Home);Reject(pair,pair.Now,"unexpired incoming NPC receipts cannot use orphan cleanup");
        pair=Scheduled();Link(pair.A,pair.Home);Reject(pair,Later(pair),"a matching committed outbound grant keeps its expired receipt and all belongings");
        pair=Scheduled();Link(pair.A,pair.Home);Link(pair.B,pair.Host);Reject(pair,Later(pair),"a selected online-owned card cannot use orphan cleanup");
        pair=Scheduled();Link(pair.A,pair.Home);
        foreach(var page in pair.A.RecordPages["AnimalTown"])Array.Clear(page,0,page.Length);
        Reject(pair,Later(pair),"an unreadable source archive cannot authorize a receipt removal or initialize a replacement");
        pair=Scheduled();var replacement=new MemoryCard(4){Capacity=512};var other=new GameState(9011){Tutorial=7};other.ResidentJobs.Enable(77331,pair.Now);Repo(replacement).Save(other);Link(replacement,other);
        pair=new(replacement,pair.B,pair.Home,pair.Host,pair.Session,pair.Now);
        Reject(pair,Later(pair),"a linked source with the wrong committed town identity cannot clear another town's receipt");
    }
#endif
}
