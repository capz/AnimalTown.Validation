using System;
using AnimalTown;
using AnimalTown.Jobs;
using AnimalTown.Online;

internal interface ISparseSnowChecks
{
    void Check(bool condition,string message);
}

// The same functional save/return path runs with host files and the emitted
// native record-store card. Transport/reconnect qualification remains in its
// existing end-to-end fixture; this covers its retained checkpoint boundary.
internal static class SparseSnowReturnFixture
{
    internal static void Run(ISaveStorage files,int pattern,ISparseSnowChecks check)
    {
        var repository=new SaveRepository(files);
        var original=new GameState(1838){Wallet=5000,Tutorial=7};
        long now=JobCalendar.At(2026,12,1,12);
        original.ResidentJobs.Enable(0x1122334455667788,now);
        original.Rollover((int)(now/86400),2026*12+11);
        // Keep exact token-boundary cells walkable without disturbing homes.
        foreach(int cell in new[]{0,1,2,257,513,Town.Cells-2}){
            original.Town.Tiles[cell]=(byte)Terrain.Grass;original.Town.Elevation[cell]=0;
        }
        original.Town.Traffic.SetWinter(true);
        Visit(original,1,1);
        check.Check(original.Town.Traffic.Snow!.RecoveryStamps==null,"A single shallow visit has no recovery arrays");
        repository.Save(original);original=repository.Load()!;

        // Initial synchronization succeeds before the online world is entered.
        var synchronized=Copy(original);synchronized.Sequence=original.Sequence+1;synchronized.Wallet+=11;
        byte[] initial=Envelope(synchronized);
        var home=Publish(repository,original,initial,check);
        check.Check(home.Sequence==original.Sequence+1&&home.Wallet==5011,"Initial snow synchronization publishes one successor");
        byte[] homeSnow=(byte[])home.Town.Traffic.Snow!.Packed.Clone();

        var online=Copy(home);
        online.Town.Traffic.ResetSnowForTownEntry();
        check.Check(online.Town.Traffic.Snow==null,"Entering the town drops its prior snow checkpoint");
        online.Town.Traffic.SetWinter(true);
        if(pattern==0){Visit(online,0,1);Visit(online,513,1);}
        else if(pattern==1)Visit(online,1,2);
        else if(pattern==2){Visit(online,0,2);Visit(online,513,2);}
        else if(pattern==3){
            Visit(online,2,2);Visit(online,257,3);Visit(online,Town.Cells-2,1);
            for(int i=0;i<77;i++)online.Town.Traffic.Snow!.TickSnowfall(true);
        }
        else throw new ArgumentOutOfRangeException(nameof(pattern));
        var snow=online.Town.Traffic.Snow!;
        if(pattern==0)check.Check(snow.RecoveryStamps==null,"Separated shallow visits leave outer recovery storage absent");
        else{
            var recovery=snow.RecoveryStamps!;
            int occupied=0;for(int i=0;i<recovery.Length;i++)if(recovery[i]!=0)occupied++;
            check.Check(occupied>0&&occupied<=2&&recovery[1024]==0,
                "Sparse recovery has real stamps beside zero stamps and absent inner chunks");
        }
        byte[] expectedSnow=(byte[])snow.Packed.Clone();
        online.Wallet+=321;online.Sequence=home.Sequence+1;

        // Rehydrating the authoritative state is the data boundary used when
        // resuming a visit. Epoch fencing itself is tested by the transport.
        online=Copy(online);
        check.Check(Same(expectedSnow,online.Town.Traffic.Snow!.Packed),"A resumed sparse checkpoint retains every snow nibble");
        byte[] returning=Envelope(online);string expectedHash=Fingerprint(returning);
        var returned=Publish(repository,home,returning,check);
        var readback=repository.Load(returned)!;
        check.Check(returned.Sequence==home.Sequence+1&&readback.Sequence==returned.Sequence&&readback.Wallet==5332,
            "Sparse return publishes exactly one successor and one accepted wallet change");
        check.Check(readback.Town.Jobs.TownId==home.Town.Jobs.TownId&&Same(expectedSnow,readback.Town.Traffic.Snow!.Packed),
            "Sparse return readback preserves home identity and the complete snow state");
        check.Check(Same(homeSnow,home.Town.Traffic.Snow!.Packed),"Publication validation does not mutate the selected home snapshot");
        check.Check(ExportFingerprint(repository,readback)==expectedHash,"Independent card export matches the complete verified publication");

        var retried=Publish(repository,home,returning,check);
        check.Check(retried.Sequence==returned.Sequence&&retried.Wallet==5332&&ExportFingerprint(repository,retried)==expectedHash,
            "Retrying a committed sparse return neither increments generation nor repeats earnings");
        bool fenced=false;
        try{Publish(repository,original,returning,check);}catch(InvalidOperationException){fenced=true;}
        check.Check(fenced&&repository.PublicationStage==OnlinePublicationStage.Ownership,
            "A checkpoint cannot overwrite an older selected home generation");
        check.Check(ExportFingerprint(repository,retried)==expectedHash,"Rejected stale-home return leaves the committed card unchanged");
    }
    static void Visit(GameState state,int cell,int visits)
    {for(int i=0;i<visits;i++)state.Town.Traffic.Enter(state.Town,cell%Town.Width,cell/Town.Width);}
    static GameState Copy(GameState state)=>SplitSaveCodec.Decode(SplitSaveCodec.Encode(state));
    static bool Same(byte[] a,byte[] b)
    {if(a.Length!=b.Length)return false;for(int i=0;i<a.Length;i++)if(a[i]!=b[i])return false;return true;}
    static string Fingerprint(byte[] bytes)
    {using var hash=new OnlineCheckpointHash();hash.Append(bytes,0,bytes.Length);return hash.Complete();}
    static string ExportFingerprint(SaveRepository repository,GameState state)
    {
        using var export=repository.OpenCheckpointExport(state);using var hash=new OnlineCheckpointHash();
        var page=new byte[16384];int count;
        while((count=export.Read(page,0,page.Length))!=0)hash.Append(page,0,count);
        return hash.Complete();
    }
    static void Put(byte[] bytes,int at,int number)
    {for(int i=0;i<4;i++)bytes[at+i]=(byte)((uint)number>>(i*8));}
    static byte[] Envelope(GameState state)
    {
        var records=SplitSaveCodec.Encode(state);var commit=SplitSaveCodec.EncodeCommit(state,records);
        int length=4+commit.Length;for(int i=0;i<records.Length;i++)length+=4+records[i].Length;
        var bytes=new byte[length];int at=0;
        Put(bytes,at,commit.Length);at+=4;Array.Copy(commit,0,bytes,at,commit.Length);at+=commit.Length;
        for(int i=0;i<records.Length;i++){
            var record=records[i];Put(bytes,at,record.Length);at+=4;Array.Copy(record,0,bytes,at,record.Length);at+=record.Length;
        }
        return bytes;
    }
    static GameState Publish(SaveRepository repository,GameState home,byte[] bytes,ISparseSnowChecks check)
    {
        using var download=new OnlineCheckpointDownload(bytes.Length,Fingerprint(bytes));
        for(int at=0;at<bytes.Length;at+=16381)download.Append(bytes,at,Math.Min(16381,bytes.Length-at));
        download.Verify();check.Check(download.Stage==OnlineCheckpointDownloadStage.Verified,"Sparse return verifies its hash and committed records before card access");
        var result=download.Publish(repository,home);
        check.Check(repository.PublicationStage==OnlinePublicationStage.Completed,"Sparse return completes the production write and readback guards");
        return result;
    }
}
