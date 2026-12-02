using AnimalTown;
using AnimalTown.Jobs;
using AnimalTown.Online;
using Dolphin.Storage;

internal static class OnlineHomeRestoreChecks
{
    internal static void Run(Action<bool,string> check)
    {
        MemoryCard.Slots.Clear();var card=new MemoryCard();SaveCards.Initialize();
        var storage=new CardSaveStorage(card,new byte[6144],new byte[2048],SaveCards.Device);
        var repository=new SaveRepository(storage);
        var original=Home(1838,0x1122334455667788);
        repository.Save(original);
        var session=TownSession.Load();var home=session.State;
        check(session.Loaded&&home.Town.Jobs.TownId==original.Town.Jobs.TownId,"Online lifecycle uses the actual selected saved home");
        var credentials=new OnlineDeviceLink("https://town.example","1122334455667788","account","device","token",long.MaxValue,1);
        session.OnlineCredentials=credentials;
        var snow=home.Town.Traffic.Snow!;var packed=(byte[])snow.Packed.Clone();var recovery=(ushort[])snow.RecoveryStamps!.Clone();
        int ticks=snow.SnowfallTicks,writes=card.Writes;string before=Fingerprint(repository,home);
        var destination=Home(1860,0x8877665544332211);var projection=Projection(destination);
        foreach(string boundary in new[]{"ordinary return","reconnect","control handoff","final cleanup"})
        {
            session.ShowOnlineWorld(projection);
            check(ReferenceEquals(session.State,projection)&&projection.Town.Jobs.TownId!=home.Town.Jobs.TownId,
                boundary+" begins in a distinct destination projection");
            Restore(session,home);
            check(ReferenceEquals(session.State,home)&&ReferenceEquals(session.OnlineCredentials,credentials),
                boundary+" restores the selected home and retains its exact active credentials");
            check(ReferenceEquals(home.Town.Traffic.Snow,snow)&&snow.Packed.SequenceEqual(packed)&&
                snow.RecoveryStamps!.SequenceEqual(recovery)&&snow.SnowfallTicks==ticks,
                boundary+" does not reset or replace authoritative home snow");
            check(card.Writes==writes&&Fingerprint(repository,home)==before,
                boundary+" performs no card write or private home mutation");
        }

        // A second public snapshot cannot become the authority for restoration.
        session.ShowOnlineWorld(projection);session.ShowOnlineWorld(Projection(destination));
        foreach(var rejected in new[]{projection,destination,Home(1839,home.Town.Jobs.TownId),WrongProfile(home)})
        {
            bool refused=false;try{Restore(session,rejected);}catch(InvalidOperationException){refused=true;}
            check(refused&&session.State.IsOnlineProjection&&ReferenceEquals(session.OnlineCredentials,credentials),
                "A public projection, other town, other seed or other profile cannot replace the selected home");
        }
        Restore(session,home);
        bool unbound=false;try{Restore(TownSession.Review(projection),home);}catch(InvalidOperationException){unbound=true;}
        check(unbound,"A public review scene without a retained private home cannot authorize restoration");

        // Publication still owns verification and generation advancement. The
        // session only adopts the newer authoritative snapshot it has returned.
        var returning=Copy(home);returning.Wallet+=17;returning.Sequence=home.Sequence+1;
        session.ShowOnlineWorld(projection);
        var published=Publish(repository,home,returning);
        Restore(session,published);
        check(published.Sequence==home.Sequence+1&&session.State.Wallet==5017&&
            ReferenceEquals(session.State,published)&&ReferenceEquals(session.OnlineCredentials,credentials)&&
            published.Town.Traffic.Snow!.Packed.SequenceEqual(packed),
            "A verified newer home publication is adopted without invalidating the active account or snow");
        var reloaded=repository.Load(published)!;Restore(session,reloaded);
        check(ReferenceEquals(session.State,reloaded)&&reloaded.Sequence==published.Sequence&&
            ReferenceEquals(session.OnlineCredentials,credentials),"A verified reload of the same home remains restorable");
        string committed=Fingerprint(repository,reloaded);int committedWrites=card.Writes;
        destination.Sequence=reloaded.Sequence+1;
        bool foreignPublication=false;try{Publish(repository,reloaded,destination);}catch(InvalidOperationException){foreignPublication=true;}
        check(foreignPublication&&repository.PublicationStage==OnlinePublicationStage.Ownership&&card.Writes==committedWrites&&
            Fingerprint(repository,reloaded)==committed,"The verified publisher still rejects a destination checkpoint before changing the home card");

        // Real two-card travel retains its separate invalidation behavior and
        // retires any temporary online projection tracking.
        session.AdoptTravel(destination);
        check(ReferenceEquals(session.State,destination)&&session.OnlineCredentials==null&&destination.Town.Traffic.Snow==null,
            "True travel to a different authoritative town still resets entry snow and invalidates credentials");
        bool staleHome=false;try{Restore(session,reloaded);}catch(InvalidOperationException){staleHome=true;}
        check(staleHome&&ReferenceEquals(session.State,destination),"A retired projection context cannot restore the preceding town after real travel");

        var profileHome=Copy(reloaded);profileHome.Profiles[1].Created=true;profileHome.SelectProfile(1);profileHome.Wallet=6000;
        repository.Save(profileHome);var selected=TownSession.Load();
        check(selected.State.ActiveProfile==1,"The selected nonzero home profile is loaded from the actual committed card");
        selected.OnlineCredentials=credentials;selected.ShowOnlineWorld(projection);Restore(selected,profileHome);
        var next=Copy(profileHome);next.Wallet+=19;next.Sequence=profileHome.Sequence+1;
        var accepted=Publish(repository,profileHome,next);Restore(selected,accepted);var sameProfile=repository.Load(accepted)!;Restore(selected,sameProfile);
        check(sameProfile.ActiveProfile==1&&sameProfile.Wallet==6019&&sameProfile.Sequence==profileHome.Sequence+1&&
            ReferenceEquals(selected.State,sameProfile)&&ReferenceEquals(selected.OnlineCredentials,credentials),
            "Verified publication and reload preserve a legitimate nonzero selected profile");

        var emptyCard=new MemoryCard(5);SaveCards.Select(SaveCards.Inspect(5));var early=TownSession.Load();
        var unlinked=early.State;bool loaded=early.Loaded;string status=early.Status;early.OnlineCredentials=credentials;
        Restore(early,unlinked);
        check(unlinked.Town.Jobs.TownId==0&&ReferenceEquals(early.State,unlinked)&&early.Loaded==loaded&&early.Status==status&&
            ReferenceEquals(early.OnlineCredentials,credentials)&&emptyCard.Writes==0,
            "Early setup cleanup keeps the exact uninitialized private home without changing its session or card");
        bool noReplacement=false;try{Restore(early,new GameState(unlinked.Town.Seed));}catch(InvalidOperationException){noReplacement=true;}
        check(noReplacement&&ReferenceEquals(early.State,unlinked),"A zero-identity private home cannot authorize another snapshot");
        early.ShowOnlineWorld(projection);bool noProjectedReturn=false;try{Restore(early,unlinked);}catch(InvalidOperationException){noProjectedReturn=true;}
        check(noProjectedReturn&&ReferenceEquals(early.State,projection),"A zero-identity private home cannot authorize a projected return");
        SaveCards.Select(SaveCards.Inspect(4));
        Console.WriteLine("Online home restoration: distinct destination, credentials, winter recovery, newer publications, profile fences and unchanged two-card travel passed; host lifecycle evidence.");
    }
    static void Restore(TownSession session,GameState home)=>session.RestoreOnlineHome(home);
    static GameState Home(int seed,ulong identity)
    {
        var home=new GameState(seed){Wallet=5000,Tutorial=7};
        home.ResidentJobs.Enable(identity,JobCalendar.At(2026,12,1,12));
        home.Town.Tiles[1]=(byte)Terrain.Grass;home.Town.Elevation[1]=0;home.Town.Traffic.SetWinter(true);
        home.Town.Traffic.Enter(home.Town,1,0);home.Town.Traffic.Enter(home.Town,1,0);
        for(int i=0;i<77;i++)home.Town.Traffic.Snow!.TickSnowfall(true);
        return home;
    }
    static GameState Copy(GameState home)=>SplitSaveCodec.Decode(SplitSaveCodec.Encode(home));
    static GameState WrongProfile(GameState home)
    {var wrong=Copy(home);wrong.Profiles[1].Created=true;wrong.SelectProfile(1);return wrong;}
    static GameState Projection(GameState town)
    {var bytes=new byte[OnlineTownProjection.MaximumBytes];int length=OnlineTownProjection.Write(town,bytes);return OnlineTownProjection.Read(bytes,length);}
    static string Fingerprint(SaveRepository repository,GameState home)
    {
        using var export=repository.OpenCheckpointExport(home);using var hash=new OnlineCheckpointHash();var bytes=new byte[16384];int count;
        while((count=export.Read(bytes,0,bytes.Length))!=0)hash.Append(bytes,0,count);return hash.Complete();
    }
    static GameState Publish(SaveRepository repository,GameState home,GameState candidate)
    {
        var records=SplitSaveCodec.Encode(candidate);var commit=SplitSaveCodec.EncodeCommit(candidate,records);
        using var bytes=new MemoryStream();using(var writer=new BinaryWriter(bytes,System.Text.Encoding.UTF8,true)){
            writer.Write(commit.Length);writer.Write(commit);foreach(var record in records){writer.Write(record.Length);writer.Write(record);}
        }
        var envelope=bytes.ToArray();using var hash=new OnlineCheckpointHash();hash.Append(envelope,0,envelope.Length);
        using var download=new OnlineCheckpointDownload(envelope.Length,hash.Complete());
        download.Append(envelope,0,envelope.Length);download.Verify();return download.Publish(repository,home);
    }
}
