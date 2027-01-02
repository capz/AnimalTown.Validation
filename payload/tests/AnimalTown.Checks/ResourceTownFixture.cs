using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using AnimalTown;
using AnimalTown.Jobs;
using AnimalTown.Online;

// Host input preparation only. SaveRepository/OnlineTownProjection own every
// serialized byte. No credentials, emulated RTC writes, AI or rendering overrides.
internal static class ResourceTownFixture
{
    internal const int Seed=1838;
    internal const ulong OwnerTown=0x5245534F55524345;
    internal const float CompanionZ=29.5f;
    internal sealed class Disk:ISaveStorage
    {
        internal readonly SortedDictionary<string,byte[]> Files=new(StringComparer.Ordinal);
        public byte[] Read(string name)=>Files.TryGetValue(name,out var bytes)?(byte[])bytes.Clone():throw new FileNotFoundException(name);
        public void Write(string name,byte[] bytes)=>Files[name]=(byte[])bytes.Clone();
    }
    internal sealed record Point(string name,int room,float x,float z,int building=-1);
    internal sealed record Bundle(GameState State,Disk Card,byte[] Canonical,byte[] Checkpoint,Point[] Route,DateTimeOffset Instant,int PackedClock);
    internal static DateTimeOffset ParseInstant(string value)
    {
        if(!DateTimeOffset.TryParseExact(value,"yyyy-MM-dd'T'HH:mm:ss'Z'",CultureInfo.InvariantCulture,DateTimeStyles.AssumeUniversal|DateTimeStyles.AdjustToUniversal,out var instant))
            throw new ArgumentException("Supply an explicit UTC fixture instant: yyyy-MM-ddTHH:mm:ssZ");
        var clock=Clock(instant,out _);
        if(TerrainTiles.Season(clock.CalendarMonth)!=3)throw new ArgumentException("Resource fixture requires a real winter calendar month; it does not change the console clock");
        return instant;
    }
    internal static TownClock Clock(DateTimeOffset instant,out int packed)
    {
        if(instant.Offset!=TimeSpan.Zero||instant.Year<2000||instant.Year>2099)throw new ArgumentException("Fixture UTC clock is outside the production calendar");
        packed=instant.Minute|(instant.Hour<<6)|(instant.Day<<11)|(instant.Month<<16)|((int)instant.DayOfWeek<<20)|((instant.Year-2000)<<23);
        var clock=new TownClock();clock.Update(packed);return clock;
    }
    internal static Bundle Build(DateTimeOffset instant)
    {
        var clock=Clock(instant,out int packed);
        if(TerrainTiles.Season(clock.CalendarMonth)!=3)throw new ArgumentException("A render preview cannot establish winter");
        var state=Home("Console",Seed,0,OwnerTown,instant);
        // Keep generated service buildings, homes, water and elevation outside
        // this bounded fixture acre. The route is selected before adding trees.
        for(int i=state.Town.GroundCount-1;i>=0;i--)state.Town.RemoveGround(i);
        for(int z=11;z<=45;z++)for(int x=27;x<=59;x++)
            if(state.Town.At(x,z)!=(int)Terrain.Building){state.Town.Tiles[z*Town.Width+x]=(byte)Terrain.Grass;state.Town.Elevation[z*Town.Width+x]=0;}
        for(int z=23;z<=26;z++)for(int x=44;x<=48;x++)state.Town.Tiles[z*Town.Width+x]=(byte)Terrain.Water;
        state.Town.NotifyTerrainChanged();
        var route=new List<Point>{new("helipad",0,state.Town.Helipad.CenterX+.5f,state.Town.Helipad.Z+HelipadSite.Depth+1.5f)};
        foreach(var destination in new[]{new Point("dense-view",0,36.5f,30.5f),new Point("water-view",0,50.5f,30.5f)})AppendPath(state,route,destination);
        foreach(int building in new[]{3,7}){
            BuildingWorld.Entrance(state,building,out float x,out float z);
            AppendPath(state,route,new Point("entrance-"+building,0,x,z,building));
            int room=BuildingWorld.Space(building);BuildingWorld.InsideDoor(state,room,out float ix,out float iz);
            route.Add(new("inside-"+building,room,ix,iz,building));
            route.Add(new("exit-"+building,0,x,z,building));
        }
        AppendPath(state,route,new("return-dense-view",0,36.5f,30.5f));
        var protectedCells=new HashSet<int>();
        foreach(var point in route.Where(p=>p.room==0))for(int dz=-1;dz<=1;dz++)for(int dx=-1;dx<=1;dx++)protectedCells.Add(((int)point.z+dz)*Town.Width+(int)point.x+dx);
        foreach(int companionX in new[]{34,38})for(int dz=-1;dz<=1;dz++)for(int dx=-1;dx<=1;dx++)protectedCells.Add(((int)CompanionZ+dz)*Town.Width+companionX+dx);
        for(int i=0;i<Town.SavedVillagerCount;i++){
            var npc=state.Town.Residents[i];npc.Space=0;npc.PosX=32.5f+i*2;npc.PosZ=28.5f;npc.X=(int)npc.PosX;npc.Z=(int)npc.PosZ;
            npc.JourneyPhase=0;npc.JourneyBuilding=npc.JourneyNextX=npc.JourneyNextZ=-1;npc.Dwell=0;
            protectedCells.Add(npc.Z*Town.Width+npc.X);
        }
        // Fill the existing 512-ground-object limit, preferring the dense acre.
        foreach(var range in new[]{(left:20,top:14,right:65,bottom:60),(left:2,top:2,right:125,bottom:77)})
            for(int z=range.top;z<=range.bottom&&state.Town.GroundCount<512;z+=2)for(int x=range.left;x<=range.right&&state.Town.GroundCount<512;x+=2)
                if(!protectedCells.Contains(z*Town.Width+x)&&!state.HomeBlocks(x,z)&&state.Town.Walkable(x,z)&&state.Town.FindGround(x,z)<0)state.Town.AddGround(1,x,z,3,state.Town.Day);
        if(state.Town.GroundCount!=512)throw new Exception("Dense fixture did not fill its ground-object budget");
        FillEconomy(state);
        state.Town.Traffic.SetWinter(true);
        for(int z=0;z<Town.Height;z++)for(int x=0;x<Town.Width;x++)if(SnowWear.Covers(state.Town,x,z)){
            state.Town.Traffic.Enter(state.Town,x,z);state.Town.Traffic.Enter(state.Town,x,z);
        }
        state.X=route[0].x;state.Z=route[0].z;state.Space=0;
        var card=Save(state);state=new SaveRepository(card).Load()!;
        ValidateRoute(state,route);
        foreach(var npc in state.Town.Residents)if(!BuildingWorld.CanStand(state,npc.Space,npc.PosX,npc.PosZ,-1,false))throw new Exception("Resource NPC starting point blocked");
        foreach(float x in new[]{34.5f,38.5f}){
            var companionRoute=new List<Point>{route[0]};AppendPath(state,companionRoute,new("companion-stage",0,x,CompanionZ));ValidateRoute(state,companionRoute);
        }
        var canonical=new byte[OnlineTownProjection.MaximumBytes];int length=OnlineTownProjection.Write(state,canonical);Array.Resize(ref canonical,length);
        using var export=new SaveRepository(card).OpenCheckpointExport(state);using var checkpoint=new MemoryStream();var page=new byte[16384];int count;
        while((count=export.Read(page,0,page.Length))>0)checkpoint.Write(page,0,count);
        return new(state,card,canonical,checkpoint.ToArray(),route.ToArray(),instant,packed);
    }
    internal static GameState Home(string name,int seed,int species,ulong town,DateTimeOffset instant)
    {
        var clock=Clock(instant,out _);var state=new GameState(seed){Tutorial=7};
        for(int p=0;p<4;p++){
            state.SelectProfile(p);state.Profiles[p].Created=true;state.Name=p==0?name:"Resident"+p;state.Species=p==0?species:p;state.Tutorial=7;
        }
        state.SelectProfile(0);state.Wallet=4356;state.Savings=9021;state.Shirt=species==1?Catalog.BerryShirt:Catalog.StripedShirt;
        state.ResidentJobs.Enable(town,instant.ToUnixTimeSeconds());
        state.Rollover(10957+clock.CivilDay-(clock.MinuteOfDay<TownClock.DayRolloverMinute?1:0),clock.CalendarMonth);
        if(!state.PlaceHouse(12,22,false,true))throw new Exception("Resource fixture home plot blocked");
        state.Pockets[2]=Catalog.WritingPaper;state.Pockets[3]=10;return state;
    }
    private static void FillEconomy(GameState state)
    {
        var ledger=state.Town.Jobs;ledger.EnsureMail();string body=string.Concat(Enumerable.Repeat("\U0001f642",JobRulesV1.LetterMaximumScalars));
        for(int p=0;p<4;p++)for(int n=0;n<128;n++){
            var letter=new JobMailRecord{Id=ledger.Allocate(),Owner=ledger.Player(p),Sender=ledger.Npc(0),Recipient=ledger.Player(p),State=JobMailState.Inbox,SentAt=ledger.Watermark-86400,DueAt=ledger.Watermark};
            ledger.StoreBody(ref letter,JobTextBody.Pack(body,JobRulesV1.LetterMaximumScalars));ledger.Mail.Set(p*128+n,letter);state.Profiles[p].Mail[n]=JobContent.Letter;state.Profiles[p].MailCount=128;
        }
        state.MailCount=128;Array.Fill(state.Mail,JobContent.Letter);JobMaximumFixture.Fill(state,body);
    }
    internal static Disk Save(GameState state){var disk=new Disk();var repository=new SaveRepository(disk);repository.Save(state);repository.Save(state);return disk;}
    internal static void AppendPath(GameState state,List<Point> route,Point goal)
    {
        var from=route[^1];if(from.room!=0||goal.room!=0)throw new ArgumentException("Outdoor path endpoints required");
        int start=(int)from.z*Town.Width+(int)from.x,target=(int)goal.z*Town.Width+(int)goal.x;
        var previous=Enumerable.Repeat(-1,Town.Cells).ToArray();var queue=new Queue<int>();previous[start]=start;queue.Enqueue(start);
        while(queue.Count>0&&previous[target]<0){
            int cell=queue.Dequeue(),x=cell%Town.Width,z=cell/Town.Width;
            foreach(var delta in new[]{(x:0,z:1),(x:1,z:0),(x:0,z:-1),(x:-1,z:0)}){
                int nx=x+delta.x,nz=z+delta.z;if(!state.Town.Inside(nx,nz))continue;int next=nz*Town.Width+nx;
                if(previous[next]>=0||!BuildingWorld.Segment(state,0,x+.5f,z+.5f,nx+.5f,nz+.5f,0,false)||!TerrainElevation.Traverse(state.Town,x+.5f,z+.5f,nx+.5f,nz+.5f))continue;
                previous[next]=cell;queue.Enqueue(next);
            }
        }
        if(previous[target]<0)throw new Exception("Resource route is not reachable: "+goal.name);
        var cells=new List<int>();for(int cell=target;cell!=start;cell=previous[cell])cells.Add(cell);cells.Reverse();
        foreach(int cell in cells)route.Add(new("walk",0,cell%Town.Width+.5f,cell/Town.Width+.5f));
        route.Add(goal);
    }
    internal static void ValidateRoute(GameState state,IReadOnlyList<Point> route)
    {
        foreach(var point in route)if(!BuildingWorld.CanStand(state,point.room,point.x,point.z,0,false))throw new Exception("Resource route point blocked: "+point.name);
        for(int i=1;i<route.Count;i++){
            var a=route[i-1];var b=route[i];
            if(a.room!=b.room){if(a.building<0||a.building!=b.building||BuildingWorld.Space(a.building)!=(a.room==0?b.room:a.room))throw new Exception("Unbound resource room transition");continue;}
            if(!BuildingWorld.Segment(state,a.room,a.x,a.z,b.x,b.z,0,false)||a.room==0&&!TerrainElevation.Traverse(state.Town,a.x,a.z,b.x,b.z))throw new Exception("Resource route segment blocked");
        }
    }
    internal static string Hash(byte[] bytes)=>Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    internal static int VisibleTrees(GameState state)
    {
        bool wide=RenderView.AspectRatio>1.5f;RenderView.SetWidescreen(false);
        try{return Enumerable.Range(0,state.Town.GroundCount).Count(i=>TreeDrawBatch.Visible(state.Town,state.Town.Ground[i],36.5f,30.5f,TerrainElevation.At(state.Town,36.5f,30.5f)));}
        finally{RenderView.SetWidescreen(wide);}
    }
    internal static void Write(string output,DateTimeOffset instant)
    {
        if(Directory.Exists(output)||File.Exists(output))throw new IOException("Resource fixture output must be new");
        var bundle=Build(instant);var state=bundle.State;var ledger=state.Town.Jobs;
        Directory.CreateDirectory(output);
        foreach(string role in new[]{"baseline","online"}){
            string directory=Path.Combine(output,role,"records");Directory.CreateDirectory(directory);
            foreach(var file in bundle.Card.Files)File.WriteAllBytes(Path.Combine(directory,file.Key),file.Value);
            File.WriteAllBytes(Path.Combine(output,role,"canonical.bin"),bundle.Canonical);
        }
        var companions=new List<object>();
        for(int i=0;i<2;i++){
            string role="companion-"+(i+1);var card=Save(Home(i==0?"GuestA":"GuestB",1860+i,i+1,OwnerTown+(ulong)i+1,instant));
            string directory=Path.Combine(output,role,"records");Directory.CreateDirectory(directory);
            foreach(var file in card.Files)File.WriteAllBytes(Path.Combine(directory,file.Key),file.Value);
            var staging=new List<Point>{bundle.Route[0]};AppendPath(state,staging,new("companion-stage",0,36.5f+(i==0?-2:2),CompanionZ));
            companions.Add(new{role,species=i+1,prepared_target_x=36.5f+(i==0?-2:2),prepared_target_z=CompanionZ,staging_route=staging,records=card.Files.Select(f=>new{file=f.Key,bytes=f.Value.Length,sha256=Hash(f.Value)})});
        }
        var receipt=new{schema=1,kind="animaltown-dense-winter-inputs",target_qualified=false,physical_hardware=false,
            seed=Seed,fixture_utc=instant.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'",CultureInfo.InvariantCulture),fixture_unix_seconds=instant.ToUnixTimeSeconds(),packed_console_clock=bundle.PackedClock,
            calendar_month=state.Town.Month,town_day=state.Town.Day,season=TerrainTiles.Season(state.Town.Month),traffic_winter=state.Town.Traffic.Winter,snow_bytes=state.Town.Traffic.Snow!.Packed.Length,
            owner_species=state.Species,ground_count=state.Town.GroundCount,prepared_visible_trees=VisibleTrees(state),prepared_camera=new{kind="outdoor-default",aspect="4:3",x=36.5f,z=30.5f},water_cells=state.Town.Tiles.Count(t=>t==(byte)Terrain.Water),
            resident_count=Town.SavedVillagerCount,prepared_npc_dwell=state.Town.Residents.Select(n=>n.Dwell),
            mailboxes=Enumerable.Range(0,4).Select(p=>state.Profiles[p].MailCount),jobs=ledger.Jobs.Count(j=>j.Occupying),offers=ledger.Offers.Count(o=>o.Id.IsValid),rewards=ledger.Rewards.Count(r=>r.State!=JobRewardState.Empty),outbox=Enumerable.Range(OfflineJobLedger.InboxCount,64).Count(i=>ledger.Mail[i].State==JobMailState.Queued),
            checkpoint_bytes=bundle.Checkpoint.Length,checkpoint_sha256=Hash(bundle.Checkpoint),largest_record_bytes=bundle.Card.Files.Max(f=>f.Value.Length),canonical_sha256=Hash(bundle.Canonical),
            clock_mutation=false,ai_frozen=false,render_overrides=false,route=bundle.Route,
            records=bundle.Card.Files.Select(f=>new{file=f.Key,bytes=f.Value.Length,sha256=Hash(f.Value)}),companions,
            limitations=new[]{"Prepared inputs only: the target must observe its live calendar, winter/snow, roster, draws and route during each capture.","The driver must use a currently valid console clock for TLS; this builder neither sets nor freezes it.","Economic slot occupancy uses the existing synthetic maximum fixture; later driver must prove transfer/publication and companion admission."}};
        File.WriteAllText(Path.Combine(output,"fixture.json"),JsonSerializer.Serialize(receipt,new JsonSerializerOptions{WriteIndented=true})+"\n",new UTF8Encoding(false));
        Console.WriteLine("Prepared matched dense-winter records; no raw cards, networking or target qualification: "+output);
    }
}
