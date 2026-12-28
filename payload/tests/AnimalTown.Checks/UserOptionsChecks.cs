using AnimalTown;

internal static class UserOptionsChecks
{
    internal static void Run(Action<bool,string> check)
    {
        var defaults=new UserOptions();check(defaults.Resolution==0&&!defaults.Widescreen&&!defaults.ShowDebugMenus&&defaults.EdgeSmoothing&&defaults.GroundTexture64,"new options default to smooth edges, 4:3, hidden debug menus and 64px ground");
        for(int resolution=0;resolution<=2;resolution++)foreach(bool wide in new[]{false,true})foreach(bool debug in new[]{false,true})foreach(bool smoothing in new[]{false,true})foreach(bool ground64 in new[]{false,true}){
            var expected=new UserOptions{Resolution=resolution,Widescreen=wide,ShowDebugMenus=debug,EdgeSmoothing=smoothing,GroundTexture64=ground64};byte[] bytes=expected.Encode();
            var actual=UserOptions.Decode(bytes);check(bytes[3]==(ground64?4:3)&&actual.Resolution==resolution&&actual.Widescreen==wide&&actual.ShowDebugMenus==debug&&actual.EdgeSmoothing==smoothing&&actual.HasStoredEdgeSmoothing&&actual.GroundTexture64==ground64,"video and ground settings round trip independently using the oldest valid format");
            for(int i=0;i<bytes.Length;i++){
                var damaged=(byte[])bytes.Clone();damaged[i]^=1;bool rejected=false;
                try{UserOptions.Decode(damaged);}catch(IOException){rejected=true;}
                check(rejected,"corruption cannot silently select another video mode");
            }
        }
        foreach(int length in new[]{0,4,15,17,8192}){
            bool rejected=false;try{UserOptions.Decode(new byte[length]);}catch(IOException){rejected=true;}check(rejected,"bad/truncated option records are rejected");
        }
        bool invalid=false;try{new UserOptions{Resolution=3}.Encode();}catch(InvalidOperationException){invalid=true;}
        check(invalid,"unsupported output cannot be persisted");
        byte[] legacy=Convert.FromHexString("41544f01020100000000000009c9faa2");
        var migrated=UserOptions.Decode(legacy);
        check(migrated.Resolution==2&&migrated.Widescreen&&!migrated.ShowDebugMenus&&migrated.EdgeSmoothing&&!migrated.HasStoredEdgeSmoothing,"v1 video preferences remain intact and can import the old AA choice");
        check(migrated.Encode()[3]==3,"the next explicit settings save upgrades a legacy preference record");
        byte[] v2=new UserOptions{Resolution=1,Widescreen=true,ShowDebugMenus=true,GroundTexture64=false}.Encode();v2[3]=2;v2[7]=0;Rehash(v2);
        var previous=UserOptions.Decode(v2);
        check(previous.Resolution==1&&previous.Widescreen&&previous.ShowDebugMenus&&previous.EdgeSmoothing&&!previous.HasStoredEdgeSmoothing,"v2 keeps all existing settings while defaulting an absent AA field on");
        v2[7]=1;Rehash(v2);check(Rejected(v2),"v2 padding cannot masquerade as the new edge-smoothing field");
        var badFlag=defaults.Encode();badFlag[7]=2;Rehash(badFlag);check(Rejected(badFlag),"unknown edge-smoothing values are rejected even with a valid checksum");
        var badPadding=defaults.Encode();badPadding[9]=1;Rehash(badPadding);check(Rejected(badPadding),"new options preserve strict reserved-byte validation");
        var badGround=new UserOptions{GroundTexture64=true}.Encode();badGround[8]=2;Rehash(badGround);check(Rejected(badGround),"unknown ground options are rejected even with a valid checksum");
        EraseChecks(check);
    }
    private static bool Rejected(byte[] bytes)
    {try{UserOptions.Decode(bytes);return false;}catch(IOException){return true;}}
    private static void Rehash(byte[] bytes)
    {uint hash=2166136261;for(int i=0;i<12;i++)hash=unchecked((hash^bytes[i])*16777619);for(int i=0;i<4;i++)bytes[12+i]=(byte)(hash>>(i*8));}
    private sealed class Files : ITownDataFiles,ISaveStorage
    {
        internal readonly Dictionary<string,byte[]> Data=new();
        internal int Mutations,FailAt;
        internal bool FailAfter,DamageMarker;
        public string[] Names()=>Data.Keys.ToArray();
        public byte[] Read(string name)=>Data.TryGetValue(name,out var bytes)?(byte[])bytes.Clone():throw new IOException("Missing file");
        private void Before(){Mutations++;if(Mutations==FailAt&&!FailAfter)throw new IOException("Card removed");}
        private void After(){if(Mutations==FailAt&&FailAfter)throw new IOException("Card removed after mutation");}
        public void Write(string name,byte[] bytes){Before();Data[name]=(byte[])bytes.Clone();if(DamageMarker&&name==TownDataDeletion.Marker)Data[name][0]^=1;After();}
        public void Delete(string name){Before();if(!Data.Remove(name))throw new IOException("Missing file");After();}
    }
    private static Files TownFiles()
    {
        var files=new Files();var town=new GameState(9281){Name="Erase me"};
        town.SelectProfile(1);town.Name="Erase me too";town.Town.Residents[0].Friendship=99;
        new SaveRepository(files).Save(town);
        files.Data["AnimalTown0"]=SaveCodec.Encode(town);files.Data["AnimalTown1"]=SaveCodec.Encode(town);
        for(int bank=0;bank<2;bank++)for(int kind=0;kind<=SplitSaveCodec.JobData;kind++)files.Data.TryAdd(SplitSaveCodec.FileName(kind,bank),new byte[]{1,2,3});
        foreach(string name in new[]{OnlineCredentialStore.Bank0,OnlineCredentialStore.Bank1,AnimalTown.Online.OnlineTravelStore.Bank0,AnimalTown.Online.OnlineTravelStore.Bank1})files.Data[name]=new byte[512];
        files.Data["options"]=new UserOptions{Resolution=2,Widescreen=true,ShowDebugMenus=true}.Encode();
        files.Data["dev_config"]=new DevConfig().Encode();files.Data["OtherGame"]=new byte[]{7,8,9};files.Mutations=0;return files;
    }
    private static void EraseChecks(Action<bool,string> check)
    {
        var files=TownFiles();var options=(byte[])files.Data["options"].Clone();var debug=(byte[])files.Data["dev_config"].Clone();
        TownDataDeletion.Erase(files);int writes=files.Mutations;
        check(!files.Names().Any(n=>SplitSaveCodec.IsFile(n)||TownDataDeletion.IsOnlineFile(n))&&!TownDataDeletion.Pending(files.Names()),"whole-town deletion removes save, credential and travel banks after approved online closure");
        check(new SaveRepository(files).Load()==null,"no legacy/fallback source can restore deleted villagers");
        check(files.Data["options"].SequenceEqual(options)&&files.Data["dev_config"].SequenceEqual(debug)&&files.Data["OtherGame"].SequenceEqual(new byte[]{7,8,9}),"deletion preserves options, debug settings and unrelated data byte for byte");
        files.Mutations=0;TownDataDeletion.Erase(files);check(files.Mutations==0,"deleting an already empty town does not write a marker");
        foreach(bool after in new[]{false,true})for(int fail=1;fail<=writes;fail++){
            var interrupted=TownFiles();interrupted.FailAt=fail;interrupted.FailAfter=after;bool failed=false;
            try{TownDataDeletion.Erase(interrupted);}catch(IOException){failed=true;}
            check(failed,"injected deletion I/O failure is reported");
            bool remaining=interrupted.Names().Any(n=>SplitSaveCodec.IsFile(n)||TownDataDeletion.IsOnlineFile(n));
            check(!remaining||TownDataDeletion.Pending(interrupted.Names())||fail==1&&!after,"a partly deleted town is hidden by durable intent until completion");
            check(interrupted.Data["options"].SequenceEqual(options)&&interrupted.Data["dev_config"].SequenceEqual(debug),"interruption never targets console preferences");
            interrupted.FailAt=0;TownDataDeletion.Erase(interrupted);
            check(!TownDataDeletion.Pending(interrupted.Names())&&new SaveRepository(interrupted).Load()==null&&!interrupted.Names().Any(TownDataDeletion.IsOnlineFile),"retry completes every interrupted deletion without resurrecting a villager or leaving an old-town recovery bank");
        }
        var bad=TownFiles();int original=bad.Data.Count;bad.DamageMarker=true;bool refused=false;
        try{TownDataDeletion.Erase(bad);}catch(IOException){refused=true;}
        check(refused&&bad.Data.Count==original+1,"bad marker readback stops before any town file is erased");
        bad.DamageMarker=false;TownDataDeletion.Erase(bad);check(new SaveRepository(bad).Load()==null,"a confirmed retry can recover a damaged deletion marker");
    }
}
