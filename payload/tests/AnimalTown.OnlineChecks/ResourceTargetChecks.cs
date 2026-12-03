using System.Text;
using System.Text.Json;
using AnimalTown;
using AnimalTown.Online;

internal static class ResourceTargetChecks
{
    internal static void Run(Action<bool,string> check)
    {
        var budget=new ResourceTargetBudget();var history=new List<int>();
        check(ResourceTargetBudget.MaximumUpgrades==2+2*ResourceTargetBudget.MaximumPrepares,"complete protocol history accommodates both initial humans plus both replacements per preparation");
        for(int i=0;i<ResourceTargetBudget.MaximumPrepares;i++)if(!budget.TryPrepare())throw new Exception("prepare budget ended early");
        check(!budget.TryPrepare()&&!budget.TryPrepare()&&budget.Prepares==127,"the 128th explicit preparation is refused without resetting or extending its budget");
        for(int i=0;i<ResourceTargetBudget.MaximumUpgrades;i++){if(!budget.TryUpgrade())throw new Exception("upgrade budget ended early");history.Add(i);}
        check(!budget.TryUpgrade()&&budget.Upgrades==256&&history.SequenceEqual(Enumerable.Range(0,256)),"history keeps all 256 ordered upgrade records and refuses overflow without trimming");
        ResourceTargetRequest Parse(string json)=>ResourceTargetRequest.Parse(Encoding.UTF8.GetBytes(json),10);
        var stage=Parse("{\"schema\":1,\"id\":1,\"operation\":\"stage\",\"companion\":1}");
        check(stage.Operation=="stage"&&stage.Companion==1,"resource staging accepts one explicitly selected companion");
        var walk=Parse("{\"schema\":1,\"id\":2,\"operation\":\"walk\",\"companion\":2,\"point\":9}");
        check(walk.Point==9&&walk.Companion==2,"resource walking selects a bounded prepared point");
        check(Parse("{\"schema\":1,\"id\":3,\"operation\":\"enter-room\",\"companion\":1,\"building\":7}").Building==7,"resource portal control names a supported actual building");
        check(Parse("{\"schema\":1,\"id\":4,\"operation\":\"exit-room\",\"companion\":1}").Operation=="exit-room","resource exit control derives its portal from observed room");
        check(Parse("{\"schema\":1,\"id\":7,\"operation\":\"prepare\",\"seconds\":300}").Seconds==300,"between-window preparation requests bounded actual credential headroom");
        check(Parse("{\"schema\":1,\"id\":5,\"operation\":\"fence\"}").Companion==-1&&Parse("{\"schema\":1,\"id\":6,\"operation\":\"stop\"}").Id==6,"global controls cannot silently select a companion");
        check(stage.Fingerprint==Parse("{\"companion\":1,\"operation\":\"stage\",\"id\":1,\"schema\":1}").Fingerprint,"request identity is canonical across JSON property order");
        foreach(string invalid in new[]{
            "{}","[]","{\"schema\":2,\"id\":1,\"operation\":\"stop\"}","{\"schema\":1,\"id\":0,\"operation\":\"stop\"}",
            "{\"schema\":1,\"id\":1000001,\"operation\":\"stop\"}","{\"schema\":1,\"id\":1.5,\"operation\":\"stop\"}",
            "{\"schema\":1,\"id\":1,\"id\":2,\"operation\":\"stop\"}","{\"schema\":1,\"id\":1,\"operation\":\"teleport\"}",
            "{\"schema\":1,\"id\":1,\"operation\":\"stage\",\"companion\":0}","{\"schema\":1,\"id\":1,\"operation\":\"walk\",\"companion\":1,\"point\":10}",
            "{\"schema\":1,\"id\":1,\"operation\":\"enter-room\",\"companion\":1,\"building\":0}","{\"schema\":1,\"id\":1,\"operation\":\"stop\",\"companion\":1}",
            "{\"schema\":1,\"id\":1,\"operation\":\"stage\",\"companion\":1,\"x\":999}",
            "{\"schema\":1,\"id\":1,\"operation\":\"prepare\"}","{\"schema\":1,\"id\":1,\"operation\":\"prepare\",\"seconds\":89}",
            "{\"schema\":1,\"id\":1,\"operation\":\"prepare\",\"seconds\":541}","{\"schema\":1,\"id\":1,\"operation\":\"prepare\",\"seconds\":300,\"companion\":1}",new string(' ',4097)})
        {
            bool refused=false;try{Parse(invalid);}catch(Exception error)when(error is FormatException or JsonException or InvalidOperationException){refused=true;}
            check(refused,"unknown, duplicate, malformed and out-of-bounds resource requests fail closed");
        }
        string name="animaltown-resource-record-check-"+Guid.NewGuid().ToString("N");string directory=Path.Combine(Path.GetTempPath(),name);Directory.CreateDirectory(directory);
        try
        {
            var disk=new DolphinTargetFixture.Disk();var repository=new SaveRepository(disk);var state=new GameState(1838){Name="Console",Wallet=4356};state.ResidentJobs.Enable(0x5253544553540001,DateTimeOffset.UtcNow.ToUnixTimeSeconds());repository.Save(state);repository.Save(state);
            foreach(var file in disk.Files)File.WriteAllBytes(Path.Combine(directory,file.Key),file.Value);
            JsonElement Records()=>JsonSerializer.SerializeToElement(disk.Files.Select(f=>new{file=f.Key,bytes=f.Value.Length,sha256=DolphinTargetFixture.Hash(f.Value)}));
            check(DolphinTargetFixture.SameRecords(disk,DolphinTargetFixture.ReadRecords(directory,Records())),"prepared record loader round-trips actual production SaveRepository bytes");
            string exported=Path.Combine(directory,"exported"),proof=Path.Combine(directory,"baseline-proof.json");Directory.CreateDirectory(exported);
            foreach(var file in disk.Files)File.WriteAllBytes(Path.Combine(exported,file.Key),file.Value);
            DolphinTargetFixture.VerifyResourceBaseline(exported,directory,proof);
            using(var receipt=JsonDocument.Parse(File.ReadAllText(proof)))check(receipt.RootElement.GetProperty("original_records_unchanged").GetBoolean()&&!receipt.RootElement.GetProperty("physical_hardware").GetBoolean(),"baseline verifier proves production records unchanged without a physical qualification claim");File.Delete(proof);
            string first=disk.Files.Keys.First();byte[] original=File.ReadAllBytes(Path.Combine(directory,first));var damaged=(byte[])original.Clone();damaged[^1]^=1;File.WriteAllBytes(Path.Combine(directory,first),damaged);
            bool refused=false;try{DolphinTargetFixture.ReadRecords(directory,Records());}catch(FormatException){refused=true;}check(refused,"record hash damage is rejected before fixture activation");File.WriteAllBytes(Path.Combine(directory,first),original);
            File.WriteAllBytes(Path.Combine(directory,"AnimalTown-Unlisted"),new byte[]{1});refused=false;
            try{DolphinTargetFixture.ReadRecords(directory,Records());}catch(FormatException){refused=true;}check(refused,"unlisted prepared records are refused");File.Delete(Path.Combine(directory,"AnimalTown-Unlisted"));
            foreach(string unsafeName in new[]{"../AnimalTown-Other","AnimalTown-../escape","AnimalTown-Other:stream"})
            {
                refused=false;try{DolphinTargetFixture.ReadRecords(directory,JsonSerializer.SerializeToElement(new[]{new{file=unsafeName,bytes=1,sha256=new string('0',64)}}));}catch(FormatException){refused=true;}
                check(refused,"prepared logical names cannot escape their record directory");
            }
            var duplicate=JsonSerializer.SerializeToElement(new[]{new{file=first,bytes=original.Length,sha256=DolphinTargetFixture.Hash(original)},new{file=first,bytes=original.Length,sha256=DolphinTargetFixture.Hash(original)}});
            refused=false;try{DolphinTargetFixture.ReadRecords(directory,duplicate);}catch(FormatException){refused=true;}check(refused,"duplicate record metadata cannot overwrite a prepared record");
            File.WriteAllBytes(Path.Combine(exported,first),damaged);refused=false;
            try{DolphinTargetFixture.VerifyResourceBaseline(exported,directory,proof);}catch(Exception error)when(error.Message.StartsWith("Baseline exit changed",StringComparison.Ordinal)){refused=true;}
            check(refused&&!File.Exists(proof),"changed baseline records cannot emit a successful verification receipt");File.WriteAllBytes(Path.Combine(exported,first),original);
            var travelled=new DolphinTargetFixture.Disk();foreach(var file in disk.Files)travelled.Files.Add(file.Key,(byte[])file.Value.Clone());
            string id=Guid.NewGuid().ToString();new OnlineTravelStore(travelled).Save(null,new("https://town.example","5253544553540001",id,id,1,0,OnlineTravelPhase.Reserved));
            foreach(var file in travelled.Files)File.WriteAllBytes(Path.Combine(exported,file.Key),file.Value);refused=false;
            try{DolphinTargetFixture.VerifyResourceBaseline(exported,directory,proof);}catch(Exception error)when(error.Message.StartsWith("Baseline exit changed",StringComparison.Ordinal)){refused=true;}
            check(refused&&!File.Exists(proof),"a baseline that started online travel cannot emit a successful verification receipt");
        }
        finally
        {
            string resolved=Path.GetFullPath(directory),temporary=Path.GetFullPath(Path.GetTempPath()).TrimEnd(Path.DirectorySeparatorChar,Path.AltDirectorySeparatorChar);
            var comparison=OperatingSystem.IsWindows()?StringComparison.OrdinalIgnoreCase:StringComparison.Ordinal;
            if(!string.Equals(Path.GetDirectoryName(resolved),temporary,comparison)||Path.GetFileName(resolved)!=name||!name.StartsWith("animaltown-resource-record-check-",StringComparison.Ordinal))throw new InvalidOperationException("Unsafe resource test cleanup path");
            Directory.Delete(resolved,true);
        }
    }
}
