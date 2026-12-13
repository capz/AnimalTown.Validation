using System.Text.Json;
using AnimalTown;
using AnimalTown.Jobs;
using AnimalTown.Online;

internal static class ResourceFixtureChecks
{
    internal static void Run(Action<bool,string> check)
    {
        var instant=ResourceTownFixture.ParseInstant("2026-12-01T12:00:00Z");
        var a=ResourceTownFixture.Build(instant);var b=ResourceTownFixture.Build(instant);
        check(a.Card.Files.Keys.SequenceEqual(b.Card.Files.Keys)&&a.Card.Files.All(f=>b.Card.Files[f.Key].SequenceEqual(f.Value)),"same explicit resource instant/seed produces byte-identical production records");
        check(a.Canonical.SequenceEqual(b.Canonical)&&a.Checkpoint.SequenceEqual(b.Checkpoint),"canonical projection and streamed checkpoint are deterministic");
        var state=a.State;var clock=ResourceTownFixture.Clock(instant,out int packed);
        check(packed==a.PackedClock&&clock.CalendarMonth==state.Town.Month&&TerrainTiles.Season(clock.CalendarMonth)==3&&state.Town.Traffic.Winter&&state.Town.Traffic.Snow?.Packed.Length==SnowWear.Bytes,"actual winter calendar and snow state survive production save reload");
        check(state.Town.Traffic.Snow!.Packed.Any(v=>v!=0)&&state.Town.Traffic.Snow.RecoveryStamps?.Any(v=>v!=0)==true,"maximum winter checkpoint retains real snow wear and recovery stamps");
        int originalClock=NativeCalendar.Time,originalSecond=NativeCalendar.Second;
        try{
            // Host hardware boundary only; link the actual production console
            // Step so a label or saved winter bit alone cannot satisfy this.
            NativeCalendar.Time=packed;NativeCalendar.Second=instant.Second;
            var liveState=new SaveRepository(a.Card).Load()!;var before=BuildingSave.Encode(liveState);var game=new TownGame(liveState);
            game.ResourceFixtureReadCalendar(); // The real constructor initializes day/month before Step.
            for(int frame=0;frame<180;frame++)game.Step(default);
            check(game.month==clock.CalendarMonth&&game.townClock.CalendarMonth==clock.CalendarMonth&&game.townClock.MinuteOfDay==clock.MinuteOfDay&&game.renderDebug.SeasonOverride==-1&&game.renderDebug.TimeOverride==-1&&liveState.Town.Traffic.Winter&&liveState.Town.Traffic.Snow!.Packed.Length==SnowWear.Bytes,"production console simulation keeps actual winter snow under its initialized calendar month without render/time overrides");
            check(!BuildingSave.Encode(liveState).SequenceEqual(before)&&game.tick==180,"production NPC journeys and simulation ticks continue on the maximum fixture");
        }finally{NativeCalendar.Time=originalClock;NativeCalendar.Second=originalSecond;}
        var projected=OnlineTownProjection.Read(a.Canonical,a.Canonical.Length);
        check(projected.Town.GroundCount==512&&state.Town.GroundCount==512&&ResourceTownFixture.VisibleTrees(state)>32,"dense canonical town exceeds one real visible tree batch");
        check(state.Town.Residents.All(n=>n.Dwell==0)&&a.Route.Any(p=>p.room==18)&&a.Route.Any(p=>p.room==24)&&a.Route.Any(p=>p.name=="water-view"),"fixture retains active NPC starting state, water and two real room transitions");
        check(state.Town.Residents.All(n=>BuildingWorld.CanStand(state,n.Space,n.PosX,n.PosZ,-1,false)),"all active NPC starting positions are physically valid");
        check(new[]{34.5f,38.5f}.All(x=>BuildingWorld.CanStand(state,0,x,ResourceTownFixture.CompanionZ,0,false)),"both companion staging positions remain walkable after dense tree placement");
        ResourceTownFixture.ValidateRoute(state,a.Route);check(true,"all prepared route segments and room sockets use production collision/elevation checks");
        float initialX=state.X,initialZ=state.Z;var walk=a.Route.First(p=>p.name=="walk");
        PlayerMovement.Move(state,0,walk.x-state.X,state.Z-walk.z,0,false,out _,out _);
        check(state.X!=initialX||state.Z!=initialZ,"ordinary production movement advances from the fixture spawn");
        check(state.Town.Jobs.Jobs.Count(j=>j.Occupying)==86&&state.Town.Jobs.Rewards.Count(r=>r.State!=JobRewardState.Empty)==128&&state.Town.Jobs.Offers.Count(o=>o.Id.IsValid)==48,"existing maximum builder fills actual bounded job/reward/offer records");
        check(Enumerable.Range(0,4).All(p=>state.Profiles[p].MailCount==128)&&state.ResidentJobs.ReadLetter(127)==string.Concat(Enumerable.Repeat("\U0001f642",JobRulesV1.LetterMaximumScalars)),"all four maximum Unicode mailboxes survive production save reload");
        check(a.Checkpoint.Length>512*(4+4*((JobRulesV1.LetterMaximumScalars*21+31)/32))&&a.Checkpoint.Length<=SaveCodec.MaximumBytes,"maximum economic checkpoint remains within the owning transport limit");
        check(a.Card.Files.Max(f=>f.Value.Length)+24<=26*65536,"largest real record plus SDK392 PPC array header preserves the existing save payload reserve");
        using(var download=new OnlineCheckpointDownload(a.Checkpoint.Length,ResourceTownFixture.Hash(a.Checkpoint).ToUpperInvariant())){
            for(int offset=0;offset<a.Checkpoint.Length;offset+=16384)download.Append(a.Checkpoint,offset,Math.Min(16384,a.Checkpoint.Length-offset));
            download.Verify();check(download.Stage==OnlineCheckpointDownloadStage.Verified,"production streaming checkpoint verifier accepts the actual maximum fixture envelope");
        }
        foreach(string value in new[]{"2026-06-01T12:00:00Z","2027-13-01T12:00:00Z","2026-12-01","2026-12-01T12:00:00+01:00"}){
            bool refused=false;try{ResourceTownFixture.ParseInstant(value);}catch(ArgumentException){refused=true;}check(refused,"invalid/nonwinter resource date cannot masquerade as real winter: "+value);
        }
        var broken=a.Route.ToArray();broken[1]=new("blocked-water",0,44.5f,23.5f);bool blocked=false;
        try{ResourceTownFixture.ValidateRoute(a.State,broken);}catch(Exception){blocked=true;}check(blocked,"water-blocked route fails production route admission");
        string fixtureName="animaltown-resource-fixture-"+Guid.NewGuid().ToString("N");
        string output=Path.GetFullPath(Path.Combine(Path.GetTempPath(),fixtureName));
        bool unsafeCleanup=false;try{CleanupFixture(Path.GetTempPath(),fixtureName);}catch(InvalidOperationException){unsafeCleanup=true;}
        check(unsafeCleanup,"fixture cleanup refuses the temporary root before any recursive delete");
        try{
            ResourceTownFixture.Write(output,instant);
            foreach(string path in Directory.GetFiles(Path.Combine(output,"baseline","records")))check(File.ReadAllBytes(path).SequenceEqual(File.ReadAllBytes(Path.Combine(output,"online","records",Path.GetFileName(path)))),"baseline/online record copies are identical: "+Path.GetFileName(path));
            check(File.ReadAllBytes(Path.Combine(output,"baseline","canonical.bin")).SequenceEqual(File.ReadAllBytes(Path.Combine(output,"online","canonical.bin"))),"baseline/online public canonical files are identical");
            using var receipt=JsonDocument.Parse(File.ReadAllText(Path.Combine(output,"fixture.json")));var root=receipt.RootElement;
            check(!root.GetProperty("target_qualified").GetBoolean()&&!root.GetProperty("physical_hardware").GetBoolean()&&!root.GetProperty("clock_mutation").GetBoolean()&&!root.GetProperty("ai_frozen").GetBoolean(),"prepared receipts cannot claim target/hardware/clock or frozen-AI qualification");
            check(root.GetProperty("companions").EnumerateArray().Select(c=>c.GetProperty("species").GetInt32()).SequenceEqual(new[]{1,2})&&root.GetProperty("checkpoint_sha256").GetString()==ResourceTownFixture.Hash(a.Checkpoint),"receipt binds actual maximum bytes and two distinct companion species");
            foreach(var record in root.GetProperty("records").EnumerateArray())check(ResourceTownFixture.Hash(File.ReadAllBytes(Path.Combine(output,"baseline","records",record.GetProperty("file").GetString()!)))==record.GetProperty("sha256").GetString(),"receipt hash names actual production record bytes");
            bool refused=false;try{ResourceTownFixture.Write(output,instant);}catch(IOException){refused=true;}check(refused,"existing fixture inputs cannot be overwritten");
        }finally{CleanupFixture(output,fixtureName);}
    }
    private static void CleanupFixture(string output,string expectedName)
    {
        const string prefix="animaltown-resource-fixture-";
        var comparison=OperatingSystem.IsWindows()?StringComparison.OrdinalIgnoreCase:StringComparison.Ordinal;
        string temporary=Path.GetFullPath(Path.GetTempPath()).TrimEnd(Path.DirectorySeparatorChar,Path.AltDirectorySeparatorChar);
        string resolved=Path.GetFullPath(output);
        if(!string.Equals(Path.GetDirectoryName(resolved),temporary,comparison)||
           Path.GetFileName(resolved)!=expectedName||!expectedName.StartsWith(prefix,StringComparison.Ordinal)||
           !Guid.TryParseExact(expectedName[prefix.Length..],"N",out _))
            throw new InvalidOperationException("Unexpected resource fixture cleanup path");
        if(Directory.Exists(resolved))Directory.Delete(resolved,true);
    }
}

// Test-only access to the private production method linked from
// TownGame.Simulation.cs. Mirror Program.cs's constructor call, not its logic.
internal sealed partial class TownGame
{
    internal void ResourceFixtureReadCalendar()=>ReadCalendar();
}
