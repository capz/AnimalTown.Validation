using System.Security.Cryptography;
using AnimalTown;
using AnimalTown.Online;

// Exercise the real parser and repository boundaries, including recovery after
// publication. Stage values must not change any existing card safety rule.
static class OnlineReturnStageChecks
{
    public static void Run(Action<bool,string> check)
    {
        var files=new StageFiles();var first=new SaveRepository(files);
        var home=new GameState(1838){Wallet=5000};
        home.ResidentJobs.Enable(0x1122334455667788,0);
        first.Save(home);home=first.Load()!;files.Writes=0;
        var returned=Copy(home);returned.Wallet+=321;returned.Sequence=home.Sequence+1;
        var parts=SplitSaveCodec.Encode(returned);var commit=SplitSaveCodec.EncodeCommit(returned,parts);
        byte[] envelope=Envelope(commit,parts);string fingerprint=Fingerprint(envelope);

        using(var incomplete=new OnlineCheckpointDownload(envelope.Length,fingerprint))
        {
            check(incomplete.Stage==OnlineCheckpointDownloadStage.Receiving,"A new checkpoint starts in the receiving stage");
            incomplete.Append(envelope,0,envelope.Length-1);
            var missing=Reject(incomplete.Verify,check,"Incomplete checkpoint cannot pass verification");
            check(incomplete.Stage==OnlineCheckpointDownloadStage.Completeness&&OnlineReturnFailure.InvariantReason(missing)==1,"Incomplete bytes are distinguished from hash or record verification");
            var repository=new SaveRepository(files);files.Owner=repository;
            Reject(()=>incomplete.Publish(repository,home),check,"An unverified checkpoint cannot enter the card repository");
            check(incomplete.Stage==OnlineCheckpointDownloadStage.Publication&&repository.PublicationStage==OnlinePublicationStage.None&&files.Writes==0,
                "A premature publish reports its boundary without touching the card repository");
        }
        using(var mismatched=Download(envelope,new string('0',64)))
        {
            var hashFailure=Reject(mismatched.Verify,check,"A complete checkpoint with the wrong fingerprint is rejected");
            check(mismatched.Stage==OnlineCheckpointDownloadStage.Fingerprint&&OnlineReturnFailure.InvariantReason(hashFailure)==2,"Fingerprint rejection is distinct from missing data or committed records");
        }
        var different=Copy(returned);different.Sequence++;
        byte[] mixed=Envelope(commit,SplitSaveCodec.Encode(different));
        using(var mismatch=Download(mixed,Fingerprint(mixed)))
        {
            var recordFailure=Reject(mismatch.Verify,check,"A correctly hashed envelope cannot mix records from a different sequence");
            check(mismatch.Stage==OnlineCheckpointDownloadStage.CommittedRecords&&OnlineReturnFailure.InvariantReason(recordFailure)==3,"Record lineage failures retain the committed-record stage");
        }
        using(var verified=Download(envelope,fingerprint))
        {
            verified.Verify();check(verified.Stage==OnlineCheckpointDownloadStage.Verified&&verified.Position==envelope.Length,
                "Arbitrary page boundaries reach verified only after the actual hash and split commit pass");
            var saved=files.Copy();var repository=new SaveRepository(saved);saved.Owner=repository;
            var published=verified.Publish(repository,home);
            check(verified.Stage==OnlineCheckpointDownloadStage.Publication&&repository.PublicationStage==OnlinePublicationStage.Completed,
                "A verified cursor reaches the completed repository publication boundary");
            check(published.Sequence==returned.Sequence&&published.Wallet==returned.Wallet&&saved.Writes>0&&saved.WriteStages.All(s=>s==OnlinePublicationStage.Write),
                "Stage tracking preserves the real durable write and economy result");
            check(saved.ReadStages.Contains(OnlinePublicationStage.CurrentManifest)&&saved.ReadStages.Contains(OnlinePublicationStage.ParentRevision)&&saved.ReadStages.Contains(OnlinePublicationStage.Readback),
                "The actual card reads cover current-manifest, parent-revision and final-readback boundaries");
        }

        var publicBytes=new byte[OnlineTownProjection.MaximumBytes];int publicLength=OnlineTownProjection.Write(home,publicBytes);
        PublicationReject(files,OnlineTownProjection.Read(publicBytes,publicLength),commit,parts,OnlinePublicationStage.SelectedHome,check,"A destination projection cannot replace the home card",6);
        var corrupt=(byte[])commit.Clone();corrupt[^1]^=1;
        PublicationReject(files,home,corrupt,parts,OnlinePublicationStage.CommittedRecords,check,"Damaged split commit is rejected before decoding or writing",5);
        var invalid=Copy(returned);invalid.Town.Residents[0].HomeX=0;
        var invalidParts=SplitSaveCodec.Encode(invalid);
        PublicationReject(files,home,SplitSaveCodec.EncodeCommit(invalid,invalidParts),invalidParts,OnlinePublicationStage.Decode,check,"Invalid home-world semantics are rejected during full decode");
        var wrongSequence=Copy(returned);wrongSequence.Sequence++;
        var wrongParts=SplitSaveCodec.Encode(wrongSequence);
        PublicationReject(files,home,SplitSaveCodec.EncodeCommit(wrongSequence,wrongParts),wrongParts,OnlinePublicationStage.Ownership,check,"A non-successor card generation is rejected before card access",7);
        var other=new GameState(1839){Sequence=returned.Sequence};other.ResidentJobs.Enable(0x2233445566778899,0);
        var otherParts=SplitSaveCodec.Encode(other);
        PublicationReject(files,home,SplitSaveCodec.EncodeCommit(other,otherParts),otherParts,OnlinePublicationStage.Ownership,check,"A different home identity cannot cross the publication guard",7);
        PublicationReject(new StageFiles(),home,commit,parts,OnlinePublicationStage.CurrentManifest,check,"A removed home card is rejected before any publication write",8);

        var changed=files.Copy();var changedHome=Copy(home);changedHome.Wallet++;
        new SaveRepository(changed).Save(changedHome);changed.Writes=0;changed.WriteStages.Clear();
        PublicationReject(changed,home,commit,parts,OnlinePublicationStage.ParentRevision,check,"A newer different card retains its revision fence",8);

        var lost=files.Copy();var lostRepository=new SaveRepository(lost);lost.Owner=lostRepository;lost.FailWrite=true;
        bool writeFailed=false;try{lostRepository.PublishOnlineCheckpoint(home,commit,parts);}catch(IOException){writeFailed=true;}
        check(writeFailed&&lostRepository.PublicationStage==OnlinePublicationStage.Write&&lost.Writes==0,"A failed first card write remains a write-stage failure without publishing");
        lost.FailWrite=false;
        var retried=lostRepository.PublishOnlineCheckpoint(home,commit,parts);
        check(lostRepository.PublicationStage==OnlinePublicationStage.Completed&&retried.Sequence==returned.Sequence&&retried.Wallet==returned.Wallet,
            "A write-stage retry preserves the intended single return");

        var readback=files.Copy();var readbackRepository=new SaveRepository(readback);readback.Owner=readbackRepository;readback.FailReadback=true;
        Reject(()=>readbackRepository.PublishOnlineCheckpoint(home,commit,parts),check,"A missing final card readback cannot complete publication");
        check(readbackRepository.PublicationStage==OnlinePublicationStage.Readback&&readback.Writes>0,"Final readback failure remains distinct after durable writes");
        readback.FailReadback=false;readback.ReadStages.Clear();int writes=readback.Writes;
        var repaired=readbackRepository.PublishOnlineCheckpoint(home,commit,parts);
        check(readbackRepository.PublicationStage==OnlinePublicationStage.Completed&&repaired.Sequence==returned.Sequence&&repaired.Wallet==returned.Wallet&&
            readback.ReadStages.Contains(OnlinePublicationStage.ExistingPublication)&&!readback.ReadStages.Contains(OnlinePublicationStage.ParentRevision)&&readback.Writes==writes,
            "Commit-before-readback retry repairs the existing publication without a new generation or repeated economy change");
        var durable=new SaveRepository(readback).Load()!;
        check(durable.Sequence==returned.Sequence&&durable.Wallet==returned.Wallet,"Stage instrumentation preserves durable exactly-once readback");

        check(OnlineReturnFailure.InvariantReason(new InvalidOperationException("The return checkpoint is incomplete."))==1&&
            OnlineReturnFailure.InvariantReason(new InvalidOperationException("The return checkpoint fingerprint differs."))==2,
            "Only known checkpoint invariants map to stable failure reasons");
        check(OnlineReturnFailure.InvariantReason(new InvalidOperationException("private-unrecognized-error"))==0&&
            OnlineReturnFailure.InvariantReason(new IOException("The return checkpoint is incomplete."))==0,
            "Unknown text and wrong exception types have no diagnostic reason code");
    }
    static InvalidOperationException Reject(Action action,Action<bool,string> check,string reason)
    {
        InvalidOperationException? rejected=null;try{action();}catch(InvalidOperationException error){rejected=error;}check(rejected!=null,reason);return rejected!;
    }
    static void PublicationReject(StageFiles baseline,GameState home,byte[] commit,byte[][] parts,OnlinePublicationStage stage,Action<bool,string> check,string reason,int invariantReason=0)
    {
        var files=baseline.Copy();var repository=new SaveRepository(files);files.Owner=repository;
        var rejection=Reject(()=>repository.PublishOnlineCheckpoint(home,commit,parts),check,reason);
        check(repository.PublicationStage==stage&&OnlineReturnFailure.InvariantReason(rejection)==invariantReason&&files.Writes==0,"Prepublication rejection reports its stable stage and preserves every existing card byte");
        check(files.Data.Count==baseline.Data.Count&&files.Data.All(p=>baseline.Data.TryGetValue(p.Key,out var old)&&p.Value.SequenceEqual(old)),"Rejected publication never replaces or removes card records");
    }
    static GameState Copy(GameState state)=>SplitSaveCodec.Decode(SplitSaveCodec.Encode(state));
    static string Fingerprint(byte[] bytes)=>Convert.ToHexString(SHA256.HashData(bytes));
    static OnlineCheckpointDownload Download(byte[] bytes,string fingerprint)
    {
        var download=new OnlineCheckpointDownload(bytes.Length,fingerprint);
        for(int at=0;at<bytes.Length;at+=31)download.Append(bytes,at,Math.Min(31,bytes.Length-at));
        return download;
    }
    static byte[] Envelope(byte[] commit,byte[][] parts)
    {
        using var output=new MemoryStream();using var writer=new BinaryWriter(output);
        writer.Write(commit.Length);writer.Write(commit);foreach(var part in parts){writer.Write(part.Length);writer.Write(part);}return output.ToArray();
    }
    sealed class StageFiles:ISaveStorage
    {
        public readonly Dictionary<string,byte[]> Data=[];
        public readonly List<OnlinePublicationStage> ReadStages=[],WriteStages=[];
        public SaveRepository? Owner;public int Writes;public bool FailWrite,FailReadback;
        public StageFiles Copy(){var copy=new StageFiles();foreach(var pair in Data)copy.Data.Add(pair.Key,(byte[])pair.Value.Clone());return copy;}
        public byte[] Read(string name)
        {
            var stage=Owner?.PublicationStage??OnlinePublicationStage.None;ReadStages.Add(stage);
            if(FailReadback&&stage==OnlinePublicationStage.Readback)throw new FileNotFoundException("Injected readback removal");
            return Data.TryGetValue(name,out var bytes)?(byte[])bytes.Clone():throw new FileNotFoundException();
        }
        public void Write(string name,byte[] bytes)
        {
            if(FailWrite)throw new IOException("Injected write removal");
            Writes++;WriteStages.Add(Owner?.PublicationStage??OnlinePublicationStage.None);Data[name]=(byte[])bytes.Clone();
        }
    }
}
