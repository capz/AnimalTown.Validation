using System.Security.Cryptography;
using System.Text.Json;
using AnimalTown;
using AnimalTown.Online;

// Host collector only. Two initial companions and at most two replacements
// per explicit prepare fit without dropping any public protocol history.
internal sealed class ResourceTargetBudget
{
    internal const int MaximumPrepares=127,MaximumUpgrades=2+2*MaximumPrepares;
    internal int Prepares {get;private set;}
    internal int Upgrades {get;private set;}
    internal bool TryPrepare(){if(Prepares>=MaximumPrepares)return false;Prepares++;return true;}
    internal bool TryUpgrade(){if(Upgrades>=MaximumUpgrades)return false;Upgrades++;return true;}
}

internal sealed record ResourceTargetRequest(long Id,string Operation,int Companion=-1,int Point=-1,int Building=-1,int Seconds=-1)
{
    internal string Fingerprint=>Convert.ToHexString(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(this))).ToLowerInvariant();
    internal static ResourceTargetRequest Parse(byte[] bytes,int routeCount)
    {
        if(bytes.Length==0||bytes.Length>4096)throw new FormatException("request-size");
        using var document=JsonDocument.Parse(bytes);var root=document.RootElement;
        if(root.ValueKind!=JsonValueKind.Object)throw new FormatException("request-object");
        var properties=root.EnumerateObject().ToArray();
        if(properties.Select(p=>p.Name).Distinct(StringComparer.Ordinal).Count()!=properties.Length)throw new FormatException("request-duplicate-field");
        if(!root.TryGetProperty("schema",out var schema)||!schema.TryGetInt32(out int version)||version!=1||
           !root.TryGetProperty("id",out var idValue)||!idValue.TryGetInt64(out long id)||id<1||id>1000000||
           !root.TryGetProperty("operation",out var operation)||operation.ValueKind!=JsonValueKind.String)throw new FormatException("request-header");
        string kind=operation.GetString()!;var allowed=new HashSet<string>(StringComparer.Ordinal){"schema","id","operation"};
        int companion=-1,point=-1,building=-1,seconds=-1;
        if(kind is "stage" or "walk" or "enter-room" or "exit-room")
        {
            allowed.Add("companion");
            if(!root.TryGetProperty("companion",out var value)||!value.TryGetInt32(out companion)||companion is <1 or >2)throw new FormatException("request-companion");
        }
        if(kind=="walk")
        {
            allowed.Add("point");
            if(!root.TryGetProperty("point",out var value)||!value.TryGetInt32(out point)||point<0||point>=routeCount)throw new FormatException("request-point");
        }
        else if(kind=="enter-room")
        {
            allowed.Add("building");
            if(!root.TryGetProperty("building",out var value)||!value.TryGetInt32(out building)||building is not (3 or 7))throw new FormatException("request-building");
        }
        else if(kind=="prepare")
        {
            allowed.Add("seconds");
            if(!root.TryGetProperty("seconds",out var value)||!value.TryGetInt32(out seconds)||seconds is <90 or >540)throw new FormatException("request-seconds");
        }
        else if(kind is not ("stage" or "exit-room" or "fence" or "stop"))throw new FormatException("request-operation");
        if(properties.Any(p=>!allowed.Contains(p.Name)))throw new FormatException("request-unknown-field");
        return new(id,kind,companion,point,building,seconds);
    }
}

static partial class DolphinTargetFixture
{
    internal sealed record ResourcePoint(string Name,int Room,float X,float Z,int Building);
    internal sealed record PreparedResources(Disk Owner,Disk[] Companions,ResourcePoint[] Route,ResourcePoint[][] Staging,string FixtureHash,string CanonicalHash,string CheckpointHash,JsonElement Receipt)
    {
        internal static PreparedResources Load(string prepared)
        {
            byte[] receiptBytes=BoundedFile(Path.Combine(prepared,"fixture.json"),1024*1024);
            using var document=JsonDocument.Parse(receiptBytes);var receipt=document.RootElement;
            if(receipt.GetProperty("schema").GetInt32()!=1||receipt.GetProperty("kind").GetString()!="animaltown-dense-winter-inputs"||
               receipt.GetProperty("target_qualified").GetBoolean()||receipt.GetProperty("physical_hardware").GetBoolean()||
               receipt.GetProperty("clock_mutation").GetBoolean()||receipt.GetProperty("ai_frozen").GetBoolean()||receipt.GetProperty("render_overrides").GetBoolean())
                throw new FormatException("resource-input-identity");
            var baseline=ReadRecords(Path.Combine(prepared,"baseline","records"),receipt.GetProperty("records"));
            var online=ReadRecords(Path.Combine(prepared,"online","records"),receipt.GetProperty("records"));
            if(!SameRecords(baseline,online))throw new FormatException("resource-input-pair");
            var home=new SaveRepository(baseline).Load()??throw new FormatException("resource-input-home");
            if(home.Name!="Console"||home.ActiveProfile!=0||home.Species!=receipt.GetProperty("owner_species").GetInt32())throw new FormatException("resource-input-profile");
            byte[] canonical=new byte[OnlineTownProjection.MaximumBytes];int length=OnlineTownProjection.Write(home,canonical);Array.Resize(ref canonical,length);
            string canonicalHash=Hash(canonical),checkpointHash=Hash(Envelope(baseline));
            if(canonicalHash!=receipt.GetProperty("canonical_sha256").GetString()||checkpointHash!=receipt.GetProperty("checkpoint_sha256").GetString())throw new FormatException("resource-input-projection");
            foreach(string role in new[]{"baseline","online"})
                if(!BoundedFile(Path.Combine(prepared,role,"canonical.bin"),OnlineTownProjection.MaximumBytes).SequenceEqual(canonical))throw new FormatException("resource-input-canonical");
            ResourcePoint[] route=Points(receipt.GetProperty("route"),home);
            var descriptions=receipt.GetProperty("companions").EnumerateArray().ToArray();if(descriptions.Length!=2)throw new FormatException("resource-input-companions");
            var companions=new Disk[2];var staging=new ResourcePoint[2][];
            for(int i=0;i<2;i++)
            {
                string role="companion-"+(i+1);var description=descriptions[i];
                if(description.GetProperty("role").GetString()!=role||description.GetProperty("species").GetInt32()!=i+1)throw new FormatException("resource-input-companion-role");
                companions[i]=ReadRecords(Path.Combine(prepared,role,"records"),description.GetProperty("records"));
                var guest=new SaveRepository(companions[i]).Load()??throw new FormatException("resource-input-companion-save");
                if(guest.ActiveProfile!=0||guest.Species!=i+1||guest.Town.Jobs.TownId==home.Town.Jobs.TownId)throw new FormatException("resource-input-companion-identity");
                staging[i]=Points(description.GetProperty("staging_route"),home);
                if(staging[i].Any(p=>p.Room!=0))throw new FormatException("resource-input-staging-room");
            }
            if(new SaveRepository(companions[0]).Load()!.Town.Jobs.TownId==new SaveRepository(companions[1]).Load()!.Town.Jobs.TownId)throw new FormatException("resource-input-companion-town");
            return new(baseline,companions,route,staging,Hash(receiptBytes),canonicalHash,checkpointHash,receipt.Clone());
        }
        static ResourcePoint[] Points(JsonElement values,GameState world)
        {
            if(values.ValueKind!=JsonValueKind.Array||values.GetArrayLength() is <1 or >2048)throw new FormatException("resource-input-route-size");
            var points=values.EnumerateArray().Select(p=>new ResourcePoint(p.GetProperty("name").GetString()!,p.GetProperty("room").GetInt32(),p.GetProperty("x").GetSingle(),p.GetProperty("z").GetSingle(),p.GetProperty("building").GetInt32())).ToArray();
            foreach(var p in points)if(p.Name.Length is <1 or >64||!float.IsFinite(p.X)||!float.IsFinite(p.Z)||!BuildingWorld.ValidSpace(p.Room)||!BuildingWorld.CanStand(world,p.Room,p.X,p.Z,0,false))throw new FormatException("resource-input-route-point");
            for(int i=1;i<points.Length;i++)
            {
                var a=points[i-1];var b=points[i];
                if(a.Room!=b.Room){if(a.Building<0||a.Building!=b.Building||BuildingWorld.Space(a.Building)!=(a.Room==0?b.Room:a.Room))throw new FormatException("resource-input-portal");}
                else if(!BuildingWorld.Segment(world,a.Room,a.X,a.Z,b.X,b.Z,0,false)||a.Room==0&&!TerrainElevation.Traverse(world.Town,a.X,a.Z,b.X,b.Z))throw new FormatException("resource-input-route-segment");
            }
            return points;
        }
    }
    internal static string Hash(byte[] bytes)=>Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    internal static byte[] BoundedFile(string path,int maximum)
    {var file=new FileInfo(path);if(!file.Exists||file.Length<1||file.Length>maximum)throw new FormatException("resource-file-size");return File.ReadAllBytes(path);}
    internal static Disk ReadRecords(string directory,JsonElement records)
    {
        if(records.ValueKind!=JsonValueKind.Array||records.GetArrayLength() is <1 or >64)throw new FormatException("resource-record-count");
        var disk=new Disk();long total=0;
        foreach(var record in records.EnumerateArray())
        {
            string name=record.GetProperty("file").GetString()!;int expected=record.GetProperty("bytes").GetInt32();
            if(string.IsNullOrEmpty(name)||name.Length>64||Path.GetFileName(name)!=name||name.IndexOfAny(new[]{'/','\\',':'})>=0||name is "." or ".."||!SplitSaveCodec.IsFile(name)||disk.Files.ContainsKey(name))throw new FormatException("resource-record-name");
            byte[] bytes=BoundedFile(Path.Combine(directory,name),SaveCodec.MaximumBytes);
            if(bytes.Length!=expected||Hash(bytes)!=record.GetProperty("sha256").GetString()||(total+=bytes.Length)>32*1024*1024)throw new FormatException("resource-record-hash");
            disk.Files.Add(name,bytes);
        }
        if(Directory.GetFiles(directory).Select(Path.GetFileName).OrderBy(n=>n,StringComparer.Ordinal).SequenceEqual(disk.Files.Keys.OrderBy(n=>n,StringComparer.Ordinal)) is false)throw new FormatException("resource-record-extra-file");
        _=new SaveRepository(disk).Load()??throw new FormatException("resource-record-save");return disk;
    }
    internal static bool SameRecords(Disk a,Disk b)=>a.Files.Count==b.Files.Count&&a.Files.All(f=>b.Files.TryGetValue(f.Key,out var bytes)&&f.Value.SequenceEqual(bytes));
    static Disk ReadRecordDirectory(string directory)
    {
        var disk=new Disk();string[] files=Directory.GetFiles(directory);if(files.Length is <1 or >64)throw new FormatException("resource-record-count");long total=0;
        foreach(string path in files){string name=Path.GetFileName(path);if(name.Length>64||!(SplitSaveCodec.IsFile(name)||name is "AnimalTown-Link0" or "AnimalTown-Link1" or "AnimalTown-Service" or "AnimalTown-Debug" or "AnimalTown-Video" or "AnimalTown-Online0" or "AnimalTown-Online1"))throw new FormatException("resource-record-name");byte[] bytes=BoundedFile(path,SaveCodec.MaximumBytes);if((total+=bytes.Length)>32*1024*1024)throw new FormatException("resource-record-total");disk.Files.Add(name,bytes);}
        return disk;
    }
    static void WriteCard(Disk disk,string directory)
    {
        Directory.CreateDirectory(directory);
        foreach(var file in disk.Files){string path=Path.Combine(directory,file.Key);File.WriteAllBytes(path,file.Value);if(!OperatingSystem.IsWindows())File.SetUnixFileMode(path,UnixFileMode.UserRead|UnixFileMode.UserWrite);}
    }
    public static void VerifyResourceBaseline(string exported,string initial,string receipt)
    {
        var before=ReadRecordDirectory(initial);var after=ReadRecordDirectory(exported);
        if(before.Files.Any(f=>!after.Files.TryGetValue(f.Key,out var bytes)||!f.Value.SequenceEqual(bytes))||new OnlineTravelStore(after).Load()!=null)throw new Exception("Baseline exit changed original records or created online travel");
        if(Hash(Envelope(before))!=Hash(Envelope(after)))throw new Exception("Baseline canonical checkpoint changed");
        WriteJson(receipt,new{schema=1,passed=true,original_records_unchanged=true,checkpoint_sha256=Hash(Envelope(after)),physical_hardware=false});
    }
    public static void VerifyResource(string exported,string initial,string statusPath,string receipt)
    {
        var before=new SaveRepository(ReadRecordDirectory(initial)).Load()??throw new Exception("Initial resource card cannot load");
        var after=ReadRecordDirectory(exported);var state=new SaveRepository(after).Load()??throw new Exception("Returned resource card cannot load");
        using var document=JsonDocument.Parse(BoundedFile(statusPath,65536));var status=document.RootElement;string hash=Hash(Envelope(after));var journal=new OnlineTravelStore(after).Load();
        if(!status.GetProperty("returned").GetBoolean()||!status.GetProperty("seen_owner_active").GetBoolean()||state.Town.Jobs.TownId!=before.Town.Jobs.TownId||state.ActiveProfile!=before.ActiveProfile||state.Name!=before.Name||
           !string.Equals(hash,status.GetProperty("fingerprint").GetString(),StringComparison.OrdinalIgnoreCase)||journal==null||journal.Record.Phase!=OnlineTravelPhase.Ready||!string.Equals(journal.Record.Fingerprint,hash,StringComparison.OrdinalIgnoreCase))throw new Exception("Returned resource card does not match acknowledged private home and Ready journal");
        WriteJson(receipt,new{schema=1,passed=true,home_identity=true,private_home_loaded=true,ready_journal=true,acknowledged_fingerprint=true,checkpoint_sha256=hash,physical_hardware=false});
    }
}
