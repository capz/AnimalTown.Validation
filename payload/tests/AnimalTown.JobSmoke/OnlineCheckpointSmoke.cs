using System;
using AnimalTown;
using AnimalTown.Jobs;
using AnimalTown.Online;

internal static partial class Program
{
    private sealed class NativeSparseSnowChecks:ISparseSnowChecks
    {
        public void Check(bool condition,string message)=>Require(condition,message);
    }
    private static void PrepareOnlineCheckpoint()
    {
        BuildFullCard(0,true);
        var source=new Card(0);
        var target=new TownCardRecords(new CardBlocks(1,true),true);
        foreach(string name in source.Names())target.CopyFrom(source,name);
        var repository=new SaveRepository(new Card(1));var returned=repository.Load()!;
        returned.Wallet+=321;repository.Save(returned);
    }
    private static string OnlineCheckpointFingerprint()
    {
        var repository=new SaveRepository(new Card(1));var state=repository.Load()!;
        using var export=repository.OpenCheckpointExport(state);
        using var hash=new OnlineCheckpointHash();var page=new byte[16384];int count;
        while((count=export.Read(page,0,page.Length))!=0)hash.Append(page,0,count);
        return hash.Complete();
    }
    private static OnlineCheckpointDownload DownloadOnlineCheckpoint(GameState home,string fingerprint)
    {
        var repository=new SaveRepository(new Card(1));var state=repository.Load(home)!;
        using var export=repository.OpenCheckpointExport(state);
        var download=new OnlineCheckpointDownload(export.Length,fingerprint);var page=new byte[16384];int count;
        Require(download.Stage==OnlineCheckpointDownloadStage.Receiving,"native checkpoint cursor starts receiving before verification");
        while((count=export.Read(page,0,page.Length))!=0)download.Append(page,0,count);
        download.Verify();Require(download.Stage==OnlineCheckpointDownloadStage.Verified,"native checkpoint cursor records completed hash and commit verification");return download;
    }
    private static void OnlineCheckpointBudget()
    {
        Console.WriteLine("Native maximum online card return");
        Require(OnlineReturnFailure.InvariantReason(new InvalidOperationException("The return checkpoint fingerprint differs."))==2,
            "native return evidence maps a known invariant to its stable numeric reason");
        Require(OnlineReturnFailure.InvariantReason(new InvalidOperationException("private-unrecognized-error"))==0&&
            OnlineReturnFailure.InvariantReason(new System.IO.IOException("The return checkpoint fingerprint differs."))==0,
            "native return evidence keeps unknown messages and unrelated errors unclassified");
        PrepareOnlineCheckpoint();string fingerprint=OnlineCheckpointFingerprint();
        var repository=new SaveRepository(new Card(0));var home=repository.Load()!;int wallet=home.Wallet,sequence=home.Sequence;
        GameState returned;
        using(var download=DownloadOnlineCheckpoint(home,fingerprint)){
            returned=download.Publish(repository,home);
            Require(download.Stage==OnlineCheckpointDownloadStage.Publication&&repository.PublicationStage==OnlinePublicationStage.Completed,"native maximum-card publication reaches the completed repository stage");
        }
        var readback=repository.Load(returned)!;
        Require(readback.Sequence==sequence+1&&readback.Wallet==wallet+321&&readback.MailCount==128&&
            readback.ResidentJobs.ReadLetter(127)==home.ResidentJobs.ReadLetter(127)&&
            readback.Town.Jobs.Reward(127).State!=JobRewardState.Empty&&readback.Town.Jobs.Job(79).Occupying&&
            readback.Town.Jobs.Offers[47].Id.IsValid&&readback.Town.Traffic.Winter,
            "streamed online publication and card readback retain maximum Unicode mail, jobs, rewards and winter state");
        Console.WriteLine("Native maximum online return: verified streaming, publication and durable readback passed");
    }
    private static void SparseOnlineCheckpointBudget()
    {
        // The maximum-card frame must retire before these independent worlds.
        var assertions=new NativeSparseSnowChecks();
        for(int pattern=0;pattern<4;pattern++)SparseSnowReturnFixture.Run(new Card(0,true),pattern,assertions);
        Console.WriteLine("Native sparse snow return: shallow, sparse recovery, odd/even skips, resumed checkpoints, readback and retry passed");
    }
}
