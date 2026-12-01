using System.Security.Cryptography;
using AnimalTown;
using AnimalTown.Online;
using Dolphin.Storage;

// Real production card adapters over the existing SDK-shaped memory-card
// fixture. Comparison and return retries must follow the same bank authority.
internal static class CardReferenceRoutingChecks
{
    static readonly byte[] Banner=new byte[6144],Icon=new byte[2048];
    internal static void Run(Action<bool,string> check)
    {
        MemoryCard.Slots.Clear();var card=new MemoryCard();var home=Home();
        var storage=new CardSaveStorage(card,Banner,Icon,4);var repository=new SaveRepository(storage);
        repository.Save(home);home=repository.Load()!;
        var shared=new TownCardRecords(new NativeCardBlocks(4,false,Banner,Icon),false);
        check(card.Files.ContainsKey(VillagerCardFiles.FileName(0))&&!shared.Names().Contains(VillagerCardFiles.BankName(0,0))&&!shared.Names().Contains(VillagerCardFiles.BankName(0,1)),
            "Routing fixture has actual personal banks outside the published shared archive");
        var archive=new CardArchive(card,Banner,Icon,4,initializeArchive:false);
        int writes=card.Writes;
        CheckBank(archive,VillagerCardFiles.BankName(0,0),check);
        CheckBank(archive,VillagerCardFiles.BankName(0,1),check);
        byte[] uploaded=Export(repository,home);
        check(uploaded.Length>0&&card.Writes==writes,"Streaming export compares external personal banks without any card write");

        // A valid outer villager envelope cannot make a damaged inner record's
        // stored CRC agree with the reference merely by keeping its body intact.
        string file=VillagerCardFiles.FileName(0);var original=(byte[])card.Files[file].Clone();
        int firstLength=BitConverter.ToInt32(original,4);
        byte[] personal=archive.Read(VillagerCardFiles.BankName(0,0));
        int sequence=BitConverter.ToInt32(personal,16);uint checksum=BitConverter.ToUInt32(personal,personal.Length-4);
        card.Files[file][12+firstLength-1]^=1;
        check(!archive.Matches(VillagerCardFiles.BankName(0,0),null,sequence,personal.Length,checksum,false),
            "External personal comparison rejects a corrupted stored CRC even when the body still has its referenced CRC");
        card.Files[file]=(byte[])original.Clone();card.Files[file][12+24]^=1;
        check(!archive.Matches(VillagerCardFiles.BankName(0,0),null,sequence,personal.Length,checksum,false),
            "External personal comparison rejects changed record bytes against the original reference checksum");
        card.Files[file]=original;
        check(card.Writes==writes,"Rejected external-bank comparisons leave every card record untouched");

        // Shared records continue to compare through bounded sector reads.
        var large=new byte[65537];for(int i=0;i<large.Length;i++)large[i]=(byte)(i*13);
        archive.Write("shared-large",large);writes=card.Writes;
        long allocated=GC.GetAllocatedBytesForCurrentThread();
        check(archive.Matches("shared-large",large,-1,large.Length,0,false),"Published large shared records still support streamed comparison");
        allocated=GC.GetAllocatedBytesForCurrentThread()-allocated;
        check(allocated<large.Length&&card.Writes==writes,"Large shared comparison neither copies its full body nor writes the card");

        ReturnRetry(card,new CardSaveStorage(card,Banner,Icon,4,initializeArchive:false),home,check);
        ArchivedAuthority(check);
        LegacyComparison(check);
        Console.WriteLine("Card reference routing: external personal banks, archive authority, streamed export and durable return retry passed.");
    }
    static GameState Home()
    {
        var home=new GameState(1838){Tutorial=7,Wallet=5000};
        home.ResidentJobs.Enable(0x0102030405060708,AnimalTown.Jobs.JobCalendar.At(2027,12,1,12));return home;
    }
    static void CheckBank(CardArchive archive,string name,Action<bool,string> check)
    {
        var bytes=archive.Read(name);int sequence=BitConverter.ToInt32(bytes,16);uint crc=BitConverter.ToUInt32(bytes,bytes.Length-4);
        check(archive.Matches(name,bytes,sequence,bytes.Length,crc,false)&&archive.Matches(name,null,sequence,bytes.Length,crc,false),
            "Authoritative personal bank compares both exact bytes and its sequence/checksum reference");
        check(!archive.Matches(name,bytes,sequence+1,bytes.Length,crc,false)&&!archive.Matches(name,bytes,sequence,bytes.Length,crc^1,false),
            "Personal reference comparison rejects wrong sequence and checksum");
        var changed=(byte[])bytes.Clone();changed[24]^=1;
        check(!archive.Matches(name,changed,sequence,bytes.Length,crc,false),"Personal comparison rejects different expected payload bytes");
        check(!archive.Matches(name,new byte[bytes.Length-1],sequence,bytes.Length,crc,false)&&
            !archive.Matches(name,new byte[bytes.Length+1],sequence,bytes.Length,crc,false),
            "Personal comparison refuses shorter and longer expected records without indexing outside them");
        var next=(byte[])bytes.Clone();Put(next,16,sequence+1);Put(next,next.Length-4,unchecked((int)SaveCodec.Crc(next,0,next.Length-4)));
        check(archive.Matches(name,next,sequence,bytes.Length,crc,true)&&!archive.Matches(name,next,sequence,bytes.Length,crc,false),
            "Ignoring sequence compares payload while still verifying the original stored generation and CRC");
    }
    static byte[] Export(SaveRepository repository,GameState home)
    {
        using var export=repository.OpenCheckpointExport(home);using var output=new MemoryStream();var page=new byte[16384];int count;
        while((count=export.Read(page,0,page.Length))!=0)output.Write(page,0,count);
        if(output.Length!=export.Length)throw new Exception("Incomplete fixture export");return output.ToArray();
    }
    static void ReturnRetry(MemoryCard card,CardSaveStorage storage,GameState home,Action<bool,string> check)
    {
        var returned=SplitSaveCodec.Decode(SplitSaveCodec.Encode(home));returned.Sequence=home.Sequence+1;returned.Wallet+=321;
        var parts=SplitSaveCodec.Encode(returned);var commit=SplitSaveCodec.EncodeCommit(returned,parts);
        using var envelope=new MemoryStream();using(var writer=new BinaryWriter(envelope,System.Text.Encoding.UTF8,true))
        {writer.Write(commit.Length);writer.Write(commit);foreach(var part in parts){writer.Write(part.Length);writer.Write(part);}}
        var bytes=envelope.ToArray();using var download=new OnlineCheckpointDownload(bytes.Length,Convert.ToHexString(SHA256.HashData(bytes)));
        for(int at=0;at<bytes.Length;at+=16384)download.Append(bytes,at,Math.Min(16384,bytes.Length-at));download.Verify();
        var fault=new FinalReadbackFailure(storage);var repository=new SaveRepository(fault);fault.Owner=repository;fault.Fail=true;
        bool rejected=false;try{download.Publish(repository,home);}catch(InvalidOperationException){rejected=true;}
        check(rejected&&repository.PublicationStage==OnlinePublicationStage.Readback,
            "Return fixture interrupts actual final readback after the new card publication commits");
        fault.Fail=false;int writes=card.Writes;
        var repaired=download.Publish(repository,home);
        check(repository.PublicationStage==OnlinePublicationStage.Completed&&repaired.Sequence==returned.Sequence&&repaired.Wallet==returned.Wallet&&card.Writes==writes,
            "A committed return retries through external personal-bank comparison without another write, generation or reward");
        var durable=new SaveRepository(new CardSaveStorage(card,Banner,Icon,4,initializeArchive:false));var loaded=durable.Load()!;
        check(loaded.Sequence==returned.Sequence&&loaded.Wallet==returned.Wallet&&Export(durable,loaded).Length>0&&card.Writes==writes,
            "Reopening and exporting the returned home retains its exactly-once economy and read-only routing");
    }
    static void ArchivedAuthority(Action<bool,string> check)
    {
        var card=new MemoryCard();var records=new TownCardRecords(new NativeCardBlocks(4,true,Banner,Icon),true);records.SetArchiveMarker(2,0,0);
        var home=Home();new SaveRepository(records).Save(home);
        string first=VillagerCardFiles.BankName(0,0),second=VillagerCardFiles.BankName(0,1);
        byte[] authoritative=records.Read(first),shadow=(byte[])authoritative.Clone();shadow[24]^=1;
        Put(shadow,shadow.Length-4,unchecked((int)SaveCodec.Crc(shadow,0,shadow.Length-4)));
        new VillagerCardFiles(card,Banner,Icon,card.GetEntries()).Write(0,new[]{shadow,records.Read(second)});
        var archive=new CardArchive(card,Banner,Icon,4,initializeArchive:false);int writes=card.Writes;
        int sequence=BitConverter.ToInt32(authoritative,16);uint crc=BitConverter.ToUInt32(authoritative,authoritative.Length-4);
        check(archive.Read(first).SequenceEqual(authoritative)&&archive.Matches(first,authoritative,sequence,authoritative.Length,crc,false)&&
            !archive.Matches(first,shadow,sequence,shadow.Length,crc,false)&&card.Writes==writes,
            "An archived personal bank stays authoritative while a different external copy also exists");
        var storage=new CardSaveStorage(card,Banner,Icon,4);storage.UpdateVillagerFiles(home);
        var reopened=new CardArchive(card,Banner,Icon,4,initializeArchive:false);writes=card.Writes;
        check(reopened.Read(first).SequenceEqual(authoritative)&&reopened.Matches(first,authoritative,sequence,authoritative.Length,crc,false)&&card.Writes==writes,
            "Verified migration retires the archived bank before comparison follows its external replacement");
    }
    static void LegacyComparison(Action<bool,string> check)
    {
        var card=new MemoryCard();var home=Home();new SaveRepository(new OldFiles(card)).Save(home);
        var archive=new CardArchive(card,Banner,Icon,4,initializeArchive:false);int writes=card.Writes;
        CheckBank(archive,VillagerCardFiles.BankName(0,0),check);
        check(!card.Files.ContainsKey("AnimalTown")&&card.Writes==writes,"Loose legacy comparison remains read-only and does not create an archive");
    }
    static void Put(byte[] bytes,int at,int value)=>BitConverter.GetBytes(value).CopyTo(bytes,at);
    sealed class FinalReadbackFailure(CardSaveStorage storage):ISaveStorage,ISaveSnapshotStorage,ISaveVerifiedPrefixStorage,ISaveWritePreparationStorage
    {
        public SaveRepository? Owner;public bool Fail;
        public byte[] Read(string name){if(Fail&&Owner?.PublicationStage==OnlinePublicationStage.Readback)throw new FileNotFoundException();return storage.Read(name);}
        public void Write(string name,byte[] bytes)=>storage.Write(name,bytes);
        public void PrepareWrite()=>storage.PrepareWrite();
        public bool Matches(string name,byte[]? expected,int sequence,int length,uint checksum,bool ignoreSequence)=>storage.Matches(name,expected,sequence,length,checksum,ignoreSequence);
        public byte[] ReadVerifiedPrefix(string name,int count,int sequence,int length,uint checksum)=>storage.ReadVerifiedPrefix(name,count,sequence,length,checksum);
    }
}
