using AnimalTown;

internal static class SplitSaveChecks
{
    internal static void Run(Action<bool,string> check)
    {
        check(SaveCodec.Crc(System.Text.Encoding.ASCII.GetBytes("123456789"),0,9)==0xcbf43926,"IEEE CRC32 published check vector");
        var crcData=new byte[257];for(int i=0;i<crcData.Length;i++)crcData[i]=(byte)(i*73+19);
        for(int start=0;start<crcData.Length;start++)for(int count=0;count<=crcData.Length-start;count++){
            uint expected=0xffffffff;
            for(int i=start;i<start+count;i++){expected^=crcData[i];for(int bit=0;bit<8;bit++)expected=(expected>>1)^((expected&1)!=0?0xedb88320u:0);}
            check(SaveCodec.Crc(crcData,start,count)==~expected,"nibble CRC matches independent bitwise oracle for offset/length spans");
        }
        var s=new GameState(7319){Sequence=42,Wallet=1234,Name="Juniper",Species=3,Palette=5,Roof=2,Savings=9876543210};s.MailCount=2;s.Mail[0]=4;s.Mail[1]=-3;
        s.Town.Residents[0].Name="Savedfox";s.Town.Residents[0].Friendship=73;s.Town.Residents[0].PosX=12.125f;s.Town.Stock[0]=1;s.Town.Stock[2]=0;s.Town.Spending=777;
        s.Town.GroundCount=2;
        var wrapped=s.Town.Ground[0];wrapped.Item=5;wrapped.X=30;wrapped.Z=40;wrapped.Kind=0;wrapped.Wrapped=true;
        var plain=s.Town.Ground[1];plain.Item=4;plain.X=31;plain.Z=40;plain.Kind=0;
        var parts=SplitSaveCodec.Encode(s);var restored=SplitSaveCodec.Decode(parts);
        check(SaveCodec.Encode(s).SequenceEqual(SaveCodec.Encode(restored)),"all fields round-trip through shared records and four profiles");
        check(restored.Town.GroundCount==2&&restored.Town.Ground[0].Wrapped&&restored.Town.Ground[0].Kind==0&&
              restored.Town.Ground[0].Item==5&&!restored.Town.Ground[1].Wrapped,
              "wrapped status persists through split save without changing item identity");
        var legacyWrapped=SaveCodec.Decode(SaveCodec.Encode(s));
        check(legacyWrapped.Town.Ground[0].Wrapped&&legacyWrapped.Town.Ground[0].Item==5&&
              !legacyWrapped.Town.Ground[1].Wrapped,
              "wrapped status also round-trips through the legacy-compatible binary save codec");
        var commit=SplitSaveCodec.EncodeCommit(s,parts);check(SplitSaveCodec.DecodeCommitted(commit,parts).Wallet==1234,"commit binds complete save set");
        long allocated=GC.GetAllocatedBytesForCurrentThread();SplitSaveCodec.VerifyCommitted(commit,parts);
        check(GC.GetAllocatedBytesForCurrentThread()-allocated<16384,"final commit verification fits a small allocation budget without reconstructing a town");
        void Reject(Action operation,string reason){bool rejected=false;try{operation();}catch{rejected=true;}check(rejected,reason);}
        for(int kind=0;kind<SplitSaveCodec.PartCount;kind++){
            var broken=parts.Select(p=>(byte[])p.Clone()).ToArray();broken[kind][32]^=1;Reject(()=>SplitSaveCodec.DecodeCommitted(commit,broken),"corrupt part rejected");
            broken=parts.Select(p=>(byte[])p.Clone()).ToArray();broken[kind]=broken[kind][..^1];Reject(()=>SplitSaveCodec.Decode(broken),"truncated part rejected");
        }
        var swapped=(byte[][])parts.Clone();swapped[1]=parts[2];Reject(()=>SplitSaveCodec.Decode(swapped),"wrong record kind rejected");
        s.Sequence++;var newer=SplitSaveCodec.Encode(s);newer[0]=parts[0];Reject(()=>SplitSaveCodec.Decode(newer),"mixed generations rejected");s.Sequence--;
        var foreign=SplitSaveCodec.Encode(new GameState(123){Sequence=42});foreign[0]=parts[0];Reject(()=>SplitSaveCodec.Decode(foreign),"mixed towns rejected");
        s.Wallet++;var changed=SplitSaveCodec.Encode(s);Reject(()=>SplitSaveCodec.DecodeCommitted(commit,changed),"commit rejects valid but different same-sequence payload");
        check(parts[0].SequenceEqual(changed[0])&&parts[1].SequenceEqual(changed[1])&&parts[2].SequenceEqual(changed[2])&&!parts[3].SequenceEqual(changed[3]),"wallet resides only in player record");s.Wallet--;
        s.Town.Stock[0]=0;changed=SplitSaveCodec.Encode(s);check(parts[0].SequenceEqual(changed[0])&&parts[1].SequenceEqual(changed[1])&&!parts[2].SequenceEqual(changed[2])&&parts[3].SequenceEqual(changed[3]),"stock resides only in shop record");s.Town.Stock[0]=restored.Town.Stock[0];
        s.Town.Residents[0].HomeX++;changed=SplitSaveCodec.Encode(s);check(parts[0].SequenceEqual(changed[0])&&!parts[1].SequenceEqual(changed[1])&&parts[2].SequenceEqual(changed[2])&&parts[3].SequenceEqual(changed[3]),"house anchors reside only in house-position record");s.Town.Residents[0].HomeX--;
        s.Town.Tiles[0]=(byte)((s.Town.Tiles[0]+1)%8);changed=SplitSaveCodec.Encode(s);check(!parts[0].SequenceEqual(changed[0])&&parts[1].SequenceEqual(changed[1])&&parts[2].SequenceEqual(changed[2])&&parts[3].SequenceEqual(changed[3]),"terrain resides only in town record");s.Town.Tiles[0]=restored.Town.Tiles[0];
        var town=new GameState(7319);
        for(int slot=0;slot<GameState.ProfileCount;slot++){
            town.SelectProfile(slot);
            var before=SplitSaveCodec.Encode(town);
            town.Town.HouseX++;
            var moved=SplitSaveCodec.Encode(town);
            for(int part=0;part<moved.Length;part++)
                check(before[part].SequenceEqual(moved[part])==(part!=3+slot),"only the owning villager stores their plot");
            check(SplitSaveCodec.Decode(moved).Town.HouseX==town.Town.HouseX,"the selected plot reloads from its villager");
        }
        IncrementalSaveChecks.Run(check);
        VillagerJobSaveChecks.Run(check);
        Console.WriteLine("Split save records, ownership, corruption, interrupted-write fallback and legacy migration checks passed");
    }
}
