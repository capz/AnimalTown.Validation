using System.Reflection;
using AnimalTown;
using AnimalTown.Jobs;
using AnimalTown.Online;
using Dolphin.Storage;

// Actual production queue/commit/reconciliation and card adapters; renderer,
// asset collection and SDK card IO remain the existing explicit host model.
internal static class NpcVisitAuthorityChecks
{
    const ulong Home=44123,Host=80155;
    static readonly byte[] Banner=new byte[6144],Icon=new byte[2048];
    static readonly long Noon=JobCalendar.At(2026,6,10,12);
    internal sealed record Pair(MemoryCard A,MemoryCard B,GameState Home,GameState Host,TownSession Session,long Now);
    static long AcceptedDay()
    {
        var draw=typeof(OfflineJobLedger).GetMethod("VisitDraw",BindingFlags.Static|BindingFlags.NonPublic)!;
        for(long now=Noon;now<Noon+30*86400;now+=86400)
            if((uint)draw.Invoke(null,new object[]{Home,Host,(int)(now/86400)})!%100<15)return now;
        throw new Exception("No deterministic accepted fixture day");
    }
    internal static Pair NewPair()
    {
        MemoryCard.Slots.Clear();var a=new MemoryCard(4){Capacity=512};var b=new MemoryCard(5){Capacity=512};SaveCards.Initialize();
        long now=AcceptedDay();
        GameState Town(ulong identity){var state=new GameState((int)identity){Tutorial=7};state.ResidentJobs.Enable(identity,now);return state;}
        var home=Town(Home);var host=Town(Host);
        var ar=new SaveRepository(new CardSaveStorage(a,Banner,Icon,4));var br=new SaveRepository(new CardSaveStorage(b,Banner,Icon,5));
        ar.Save(home);br.Save(host);home=ar.Load()!;host=br.Load()!;
        return new(a,b,home,host,TownSession.GuardFixture(home),now);
    }
    internal static Dictionary<string,byte[]> Bytes(MemoryCard card)
    {
        var result=card.Files.ToDictionary(row=>row.Key,row=>(byte[])row.Value.Clone());
        foreach(var row in card.RecordPages)for(int at=0;at<row.Value.Length;at++)result[row.Key+"#"+at]=(byte[])row.Value[at].Clone();
        return result;
    }
    internal static bool Same(MemoryCard card,Dictionary<string,byte[]> before)
    {var after=Bytes(card);return before.Count==after.Count&&before.All(row=>after.TryGetValue(row.Key,out var value)&&value.SequenceEqual(row.Value));}
    static void Unchanged(Pair pair,Action action,Action<bool,string> check,string why)
    {
        var a=Bytes(pair.A);var b=Bytes(pair.B);int aw=pair.A.Writes,bw=pair.B.Writes,ao=pair.A.RecordOpens,bo=pair.B.RecordOpens;int sequence=pair.Home.Sequence;var home=pair.Session.State;
        action();
        check(ReferenceEquals(home,pair.Session.State)&&pair.Home.Sequence==sequence&&pair.A.Writes==aw&&pair.B.Writes==bw&&pair.A.RecordOpens==ao&&pair.B.RecordOpens==bo&&Same(pair.A,a)&&Same(pair.B,b),why);
    }
    static void SetOwnership(Pair pair,string kind)
    {
        if(kind=="linked")pair.Home.HostedCommerceLocked=true;
        else if(kind=="projection"){
            var bytes=new byte[OnlineTownProjection.MaximumBytes];int length=OnlineTownProjection.Write(pair.Home,bytes);
            pair.Session.GuardState(OnlineTownProjection.Read(bytes,length));
        }
        else if(kind=="recovery")pair.Session.GuardRecovery(true);
        else if(kind=="active")pair.Session.Online=new OnlinePlayVisit();
        else pair.Session.OnlineCredentials=new OnlineDeviceLink("https://town.example","000000000000ac5b","account","device","token",long.MaxValue,1);
    }
    static void ClearOwnership(Pair pair)
    {pair.Home.HostedCommerceLocked=false;pair.Session.GuardState(pair.Home);pair.Session.GuardRecovery(false);pair.Session.Online=null;pair.Session.OnlineCredentials=null;}
    static string[] Banks=>new[]{OnlineCredentialStore.Bank0,OnlineCredentialStore.Bank1,OnlineTravelStore.Bank0,OnlineTravelStore.Bank1};
    internal static void Run(Action<bool,string> check)
    {
        string folderName="animaltown-npc-authority-"+Guid.NewGuid().ToString("N");
        string folder=Path.Combine(Path.GetTempPath(),folderName);
        Directory.CreateDirectory(folder);string previous=Environment.CurrentDirectory;
        // ContentPaths normally receives a device root. Give the production
        // File.ReadAllBytes calls real small artwork inputs on each host OS.
        string assets=OperatingSystem.IsWindows()?folder.Replace('\\','/')+"/":"host:/assets/";
        Environment.CurrentDirectory=folder;Directory.CreateDirectory(assets);
        File.WriteAllBytes(Path.Combine(assets,"savebanner.rgb5a3"),Banner);File.WriteAllBytes(Path.Combine(assets,"saveicon.rgb5a3"),Icon);
        var root=typeof(ContentPaths).GetField("root",BindingFlags.Static|BindingFlags.NonPublic)!;string original=(string)root.GetValue(null)!;root.SetValue(null,assets);
        try
        {
            var pair=NewPair();pair.Session.QueueNpcVisitCheckpoint(pair.Now,Banner,Icon,false);
            check(pair.Session.NpcVisitCheckpointPending,"plain offline cards still queue an ordinary NPC checkpoint");
            int before=pair.A.Writes+pair.B.Writes;pair.Session.CommitNpcVisitCheckpoint();
            var a=new SaveRepository(new CardSaveStorage(pair.A,Banner,Icon,4)).Load()!;
            var b=new SaveRepository(new CardSaveStorage(pair.B,Banner,Icon,5)).Load()!;
            check(!pair.Session.NpcVisitCheckpointPending&&a.Town.Jobs.OutboundVisit!=null&&
                b.Town.Jobs.IncomingVisit(Home)?.Id==a.Town.Jobs.OutboundVisit.Id&&pair.A.Writes+pair.B.Writes>before,
                "the actual offline commit still publishes matching departure and arrival receipts");
            foreach(string kind in new[]{"linked","projection","recovery","active","credentials"})
            {
                pair=NewPair();SetOwnership(pair,kind);int draws=LoadingScreen.Draws,mounts=MemoryCard.Mounts;
                Unchanged(pair,()=>pair.Session.QueueNpcVisitCheckpoint(pair.Now,Banner,Icon,false),check,kind+" queue preserves exact private state and both cards");
                check(!pair.Session.NpcVisitCheckpointPending&&MemoryCard.Mounts==mounts,kind+" cannot enqueue or mount a two-card checkpoint");
                pair.Session.GuardQueue(pair.Now);Unchanged(pair,pair.Session.CommitNpcVisitCheckpoint,check,kind+" stale commit keeps the exact private state");
                check(LoadingScreen.Draws==draws&&!pair.Session.ResumeNpcVisitSaveMenu,kind+" cancelled commit avoids renderer/assets and stale menu restoration");
                using(var cards=new OfflineTravelCards(pair.Home,Banner,Icon))
                    Unchanged(pair,()=>pair.Session.GuardReconcile(cards,pair.Session.State,pair.Now),check,kind+" direct reconciliation retains the exact authoritative object without rereading archives");
                pair=NewPair();pair.Session.QueueNpcVisitCheckpoint(pair.Now,Banner,Icon,false);SetOwnership(pair,kind);
                check(!pair.Session.NpcVisitCheckpointPending&&!pair.Session.ResumeNpcVisitSaveMenu,kind+" arrival consumes an old pending checkpoint");
                ClearOwnership(pair);check(!pair.Session.NpcVisitCheckpointPending&&!pair.Session.ResumeNpcVisitSaveMenu,kind+" removal cannot revive a cancelled checkpoint");
            }
            foreach(int device in new[]{4,5})foreach(string bank in Banks)foreach(int length in new[]{0,1,100})
            {
                pair=NewPair();var card=device==4?pair.A:pair.B;card.WriteSave(bank,new byte[length],new MemoryCardSaveOptions());
                Unchanged(pair,()=>pair.Session.QueueNpcVisitCheckpoint(pair.Now,Banner,Icon,false),check,"bank presence blocks NPC queue on either card even if corrupt: "+device+"/"+bank+"/"+length);
                check(!pair.Session.NpcVisitCheckpointPending,"online ownership records cannot become scheduled NPC checkpoints");
                pair.Session.GuardQueue(pair.Now);Unchanged(pair,pair.Session.CommitNpcVisitCheckpoint,check,"NPC-only mount guard precedes archive/decode on either owned card");
                using(var cards=new OfflineTravelCards(pair.Home,Banner,Icon))
                    Unchanged(pair,()=>pair.Session.GuardReconcile(cards,pair.Home,pair.Now),check,"direct NPC reconciliation also refuses either online-owned card");
            }
            pair=NewPair();pair.Session.QueueNpcVisitCheckpoint(pair.Now,Banner,Icon,false);
            pair.B.WriteSave(OnlineTravelStore.Bank0,new byte[]{1},new MemoryCardSaveOptions());
            Unchanged(pair,pair.Session.CommitNpcVisitCheckpoint,check,"online ownership added after preview is rechecked at the actual checkpoint mount");
            pair=NewPair();pair.Session.GuardQueue(pair.Now);
            foreach(var page in pair.B.RecordPages["AnimalTown"])Array.Clear(page,0,page.Length);
            pair.B.WriteSave(OnlineCredentialStore.Bank1,new byte[]{1},new MemoryCardSaveOptions());
            Unchanged(pair,pair.Session.CommitNpcVisitCheckpoint,check,"NPC-only mount refuses online ownership before opening or initializing a malformed archive");
            foreach(int device in new[]{4,5})
            {
                pair=NewPair();using var cards=new OfflineTravelCards(pair.Home,Banner,Icon);
                (device==4?pair.A:pair.B).FailDirectoryRead=0;
                Unchanged(pair,()=>pair.Session.GuardReconcile(cards,pair.Home,pair.Now),check,"unreadable directory fails closed without an unlocked fallback reload");
            }
            pair=NewPair();pair.B.WriteSave(OnlineCredentialStore.Bank0,new byte[]{1},new MemoryCardSaveOptions());
            var preview=OfflineTravelCards.Preview(pair.Home,Banner,Icon);
            using(var cards=new OfflineTravelCards(pair.Home,Banner,Icon))
                check(preview.Home.TownId==Home&&cards.Home.Town.Jobs.TownId==Home&&cards.Destination.Town.Jobs.TownId==Host,
                    "default explicit offline travel preview/constructor keep their original behavior");
            NpcFirstOnlineChecks.Run(check);
        }
        finally
        {
            root.SetValue(null,original);Environment.CurrentDirectory=previous;
            string resolved=Path.GetFullPath(folder),temp=Path.GetFullPath(Path.GetTempPath()).TrimEnd(Path.DirectorySeparatorChar,Path.AltDirectorySeparatorChar);
            var comparison=OperatingSystem.IsWindows()?StringComparison.OrdinalIgnoreCase:StringComparison.Ordinal;
            if(!string.Equals(Path.GetDirectoryName(resolved),temp,comparison)||Path.GetFileName(resolved)!=folderName||
               !Guid.TryParseExact(folderName["animaltown-npc-authority-".Length..],"N",out _))
                throw new InvalidOperationException("Unsafe NPC authority fixture cleanup path");
            Directory.Delete(resolved,true);
        }
    }
}

internal sealed partial class TownSession
{
    internal static TownSession GuardFixture(GameState state)=>new(state,true,false,"NPC authority fixture");
    internal void GuardRecovery(bool required)=>OnlineRecoveryRequired=required;
    internal void GuardState(GameState state)=>State=state;
    internal void GuardQueue(long now){visitCheckpointAt=now;ResumeNpcVisitSaveMenu=true;}
    internal void GuardReconcile(OfflineTravelCards cards,GameState playing,long now)=>State=ReconcileNpcVisits(cards,playing,now);
}
