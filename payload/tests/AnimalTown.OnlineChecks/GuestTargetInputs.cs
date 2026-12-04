using System.Security.Cryptography;
using System.Text.Json;
using AnimalTown;
using AnimalTown.Online;

static partial class DolphinTargetFixture
{
    internal sealed record GuestPoint(string name,int room,float x,float z,int building);
    internal static Disk GuestCard(int seed,ulong identity,string name,int profile,int species,int wallet,int item)
    {
        var state=new GameState(seed){Name="OtherResident",Tutorial=7,Wallet=2173,Species=3,Shirt=Catalog.WorkShirt};
        long now=DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        // All four stable resident identities and separate private inventories
        // make a slot mix-up observable, including a nonselected profile.
        for(int p=0;p<GameState.ProfileCount;p++)
        {
            state.SelectProfile(p);state.Name="Home"+p;state.Tutorial=7;state.Species=(species+p)%4;
            state.Wallet=2173+p*103;state.Savings=3100+p*107;state.Pockets[3]=p%2==0?10:11;
            state.Shirt=p%2==0?Catalog.WorkShirt:Catalog.BerryShirt;state.CaptureProfile();
        }
        state.SelectProfile(profile);state.Name=name;state.Species=species;state.Wallet=wallet;state.Savings=9021;
        state.Pockets[2]=Catalog.WritingPaper;state.Pockets[3]=item;state.Shirt=species==1?Catalog.BerryShirt:Catalog.StripedShirt;
        state.ResidentJobs.Enable(identity,now);state.Rollover((int)(now/86400),DateTime.UtcNow.Year*12+DateTime.UtcNow.Month-1);
        if(!state.PlaceHouse(12,22,false,true))throw new Exception("Guest fixture home plot blocked");
        for(int z=10;z<24;z++)for(int x=28;x<43;x++){state.Town.Tiles[z*Town.Width+x]=(byte)Terrain.Grass;state.Town.Elevation[z*Town.Width+x]=0;}
        for(int i=state.Town.GroundCount-1;i>=0;i--){var g=state.Town.Ground[i];if(g.X>=28&&g.X<43&&g.Z>=9&&g.Z<24)state.Town.RemoveGround(i);}
        state.Space=0;state.X=HelipadSite.CenterX+.5f;state.Z=HelipadSite.Z+HelipadSite.Depth+1.5f;
        if(!HelipadSite.Exists(state.Town)||!HelipadSite.AtGate((int)state.X,(int)state.Z)||!BuildingWorld.CanStand(state,0,state.X,state.Z,0,true))throw new Exception("Guest fixture helipad approach blocked");
        state.CaptureProfile();var disk=new Disk();var repository=new SaveRepository(disk);repository.Save(state);repository.Save(state);return disk;
    }
    static object[] GuestInventory(Disk disk)=>disk.Files.OrderBy(f=>f.Key,StringComparer.Ordinal).Select(f=>(object)new{file=f.Key,bytes=f.Value.Length,sha256=Hash(f.Value)}).ToArray();
    internal static void GuestInputs(string output,string run,string slot,Disk home,Disk other,Disk destination,string origin,string account,string device)
    {
        if(slot is not ("A" or "B")||!Guid.TryParseExact(run,"N",out _))throw new FormatException("guest-fixture-identity");
        var selected=new SaveRepository(home).Load()!;var target=new SaveRepository(destination).Load()!;
        if(selected.ActiveProfile!=1||selected.Town.Seed==target.Town.Seed||selected.Town.Jobs.TownId==target.Town.Jobs.TownId)throw new FormatException("guest-distinct-home-required");
        WriteCard(home,Path.Combine(output,"card"));WriteCard(other,Path.Combine(output,"other-card"));
        WriteCard(home,Path.Combine(output,"initial-home"));WriteCard(other,Path.Combine(output,"initial-other"));
        WriteJson(Path.Combine(output,"private-home.json"),new{schema=1,kind="console-guest-private-home",run_id=run,selected_card_slot=slot,selected_profile=1,origin,account,device,
            home_records=GuestInventory(home),other_records=GuestInventory(other),destination_seed=target.Town.Seed,destination_town=target.Town.Jobs.TownId.ToString("X16")});
        if(!OperatingSystem.IsWindows())File.SetUnixFileMode(Path.Combine(output,"private-home.json"),UnixFileMode.UserRead|UnixFileMode.UserWrite);
    }
    static Disk GuestOriginal(string root,string folder,JsonElement records)
    {
        var disk=ReadRecordDirectory(Path.Combine(root,folder));var rows=records.EnumerateArray().ToArray();
        if(rows.Length!=disk.Files.Count||rows.Select(r=>r.GetProperty("file").GetString()).Distinct(StringComparer.Ordinal).Count()!=rows.Length)throw new FormatException("guest-oracle-inventory");
        foreach(var row in rows){string name=row.GetProperty("file").GetString()!;if(!disk.Files.TryGetValue(name,out var bytes)||bytes.Length!=row.GetProperty("bytes").GetInt32()||Hash(bytes)!=row.GetProperty("sha256").GetString())throw new FormatException("guest-oracle-record-hash");}
        return disk;
    }
    internal static void GuestHome(GameState before,GameState after,int destinationSeed,string destinationTown)
    {
        if(before.ActiveProfile!=1||after.ActiveProfile!=1||after.IsOnlineProjection||after.Visiting||before.Town.Seed!=after.Town.Seed||before.Town.Jobs.TownId!=after.Town.Jobs.TownId||
           after.Town.Seed==destinationSeed||after.Town.Jobs.TownId.ToString("X16")==destinationTown)throw new Exception("guest-original-home-identity");
        before.CaptureProfile();after.CaptureProfile();
        for(int p=0;p<GameState.ProfileCount;p++)
        {
            var a=before.Profiles[p];var b=after.Profiles[p];
            if(a.Created!=b.Created||a.Name!=b.Name||a.Species!=b.Species||a.Palette!=b.Palette||a.Shirt!=b.Shirt||a.Wallet!=b.Wallet||a.Savings!=b.Savings||a.Debt!=b.Debt||
               !a.Pockets.SequenceEqual(b.Pockets)||!a.Owned.SequenceEqual(b.Owned)||a.MailCount!=b.MailCount||!a.Mail.SequenceEqual(b.Mail)||before.Town.Jobs.Player(p)!=after.Town.Jobs.Player(p))throw new Exception("guest-private-profile-or-identity");
        }
        for(int n=0;n<6;n++)if(before.Town.Jobs.Npc(n)!=after.Town.Jobs.Npc(n))throw new Exception("guest-private-resident-identity");
    }
    public static void VerifyGuestUntouched(string exportedOther,string initial)
    {
        using var oracle=JsonDocument.Parse(BoundedFile(Path.Combine(initial,"private-home.json"),1024*1024));
        var original=GuestOriginal(initial,"initial-other",oracle.RootElement.GetProperty("other_records"));
        if(!SameRecords(original,ReadRecordDirectory(exportedOther)))throw new Exception("guest-other-card-changed");
    }
    public static void VerifyGuest(string exported,string exportedOther,string initial,string statusPath,string receipt)
    {
        // A previous successful receipt can never survive a failed new check.
        if(File.Exists(receipt))File.Delete(receipt);
        using var oracleDocument=JsonDocument.Parse(BoundedFile(Path.Combine(initial,"private-home.json"),1024*1024));var oracle=oracleDocument.RootElement;
        using var statusDocument=JsonDocument.Parse(BoundedFile(statusPath,65536));var status=statusDocument.RootElement;
        if(oracle.GetProperty("schema").GetInt32()!=1||oracle.GetProperty("kind").GetString()!="console-guest-private-home"||
           status.GetProperty("schema").GetInt32()!=1||status.GetProperty("kind").GetString()!="console-guest"||status.GetProperty("run_id").GetString()!=oracle.GetProperty("run_id").GetString()||
           status.GetProperty("physical_hardware").GetBoolean()||status.GetProperty("target_qualified").GetBoolean()||!status.GetProperty("distinct_destination").GetBoolean()||!status.GetProperty("returned").GetBoolean()||!status.GetProperty("seen_console_active").GetBoolean()||
           status.GetProperty("selected_profile").GetInt32()!=1||status.GetProperty("expected_local_slot").GetInt32()!=2||status.GetProperty("selected_card_slot").GetString()!=oracle.GetProperty("selected_card_slot").GetString())throw new Exception("guest-return-status-identity");
        var original=GuestOriginal(initial,"initial-home",oracle.GetProperty("home_records"));var before=new SaveRepository(original).Load()??throw new Exception("guest-original-card-unreadable");
        var after=ReadRecordDirectory(exported);var state=new SaveRepository(after).Load()??throw new Exception("guest-return-card-unreadable");
        GuestHome(before,state,oracle.GetProperty("destination_seed").GetInt32(),oracle.GetProperty("destination_town").GetString()!);VerifyGuestUntouched(exportedOther,initial);
        string hash=Hash(Envelope(after));var journal=new OnlineTravelStore(after).Load();var credentials=new OnlineCredentialStore(after).Load()?.Credential;
        long revision=status.GetProperty("revision").GetInt64();
        if(state.Sequence<=before.Sequence||revision<=status.GetProperty("active_revision").GetInt64()||journal==null||journal.Record.Phase!=OnlineTravelPhase.Ready||journal.Record.Profile!=1||journal.Record.Revision!=revision||
           !Guid.TryParseExact(journal.Record.Reservation,"D",out var observedReservation)||status.GetProperty("console").GetProperty("reservation_sha256").GetString()!=Hash(observedReservation.ToByteArray())||
           !string.Equals(journal.Record.Fingerprint,hash,StringComparison.OrdinalIgnoreCase)||!string.Equals(status.GetProperty("fingerprint").GetString(),hash,StringComparison.OrdinalIgnoreCase)||
           journal.Record.Town!=state.Town.Jobs.TownId.ToString("X16")||journal.Record.Account!=oracle.GetProperty("account").GetString()||journal.Record.Origin!=oracle.GetProperty("origin").GetString()||
           credentials==null||credentials.Town!=journal.Record.Town||credentials.AccountId!=journal.Record.Account||credentials.Origin!=journal.Record.Origin||credentials.DeviceId!=oracle.GetProperty("device").GetString())throw new Exception("guest-published-home-binding");
        WriteJson(receipt,new{schema=1,kind="console-guest",run_id=oracle.GetProperty("run_id").GetString(),passed=true,role="guest",selected_profile=1,local_slot=2,
            selected_card_slot=oracle.GetProperty("selected_card_slot").GetString(),distinct_destination=true,selected_card_origin=true,untouched_other_card=true,untouched_other_card_scope="logical-records",home_identity=true,private_home_loaded=true,private_wallet=true,private_inventory=true,home_seed=true,resident_ids=true,
            ready_journal=true,acknowledged_fingerprint=true,checkpoint_sha256=hash,physical_hardware=false,target_qualified=false});
    }
}
