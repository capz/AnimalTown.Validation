using AnimalTown;
using Dolphin.Timing;

int checks=0;
void Check(bool value,string message){checks++;if(!value)throw new Exception(message);}
Town Flat()
{
    var town=new Town(3);Array.Fill(town.Tiles,(byte)Terrain.Grass);Array.Clear(town.Elevation);
    town.Traffic.SetWinter(true);return town;
}
var town=Flat();var snow=town.Traffic.Snow!;
var terrain=new TerrainRenderer(town);var memory=terrain.Memory!;
NativeShadows.Reset();memory.Observe(128*1024,0,0,0);
Check(terrain.Prepare(town)&&terrain.Ready&&NativeShadows.Allocations==0,"undented winter needs no native mask or memory reservation");
town.Traffic.Enter(town,20,30);int calls=NativeShadows.Calls;
Check(!terrain.Prepare(town)&&!terrain.Ready&&NativeShadows.Calls==calls,"denied mask admission blocks publication before creating geometry holes");
Check(memory.UnderPressure&&memory.WaitingPeakBytes>128*1024,"essential snow demand asks the global policy to reclaim enough headroom");
memory.Observe(8*1024*1024,0,0,1);
Check(terrain.Prepare(town)&&terrain.Ready&&NativeShadows.Bytes==136*1024,"reclaimed headroom admits and publishes the essential dent mask");
Check(memory.ReservedBytes>0,"successful snow allocation retains its reservation until the next physical sample");
memory.Observe(8*1024*1024,0,0,2);
Check(memory.ReservedBytes==0,"a physical memory sample retires completed snow reservations");
memory.Observe(128*1024,0,0,3);town.Traffic.Enter(town,20,30);
Check(terrain.Prepare(town)&&NativeShadows.Allocations==1,"updates to an existing mask remain allocation-free under pressure");
var packed=(byte[])snow.Packed.Clone();
Check(terrain.Suspend()&&NativeShadows.Bytes==0&&snow.Winter&&snow.Packed.SequenceEqual(packed),"indoor retirement releases only native snow coverage and preserves the authoritative winter and dents");
memory.Observe(8*1024*1024,0,0,4);
Check(terrain.Prepare(town)&&NativeShadows.Allocations==2,"an exit reconstructs native coverage from preserved authoritative dents");
memory.Observe(8*1024*1024,0,0,5);
Check(terrain.Suspend(),"a second indoor transition releases the reconstructed mask");
for(int i=0;i<SnowWear.RecoverySeconds*30;i++)snow.TickSnowfall(true);
Check(terrain.Prepare(town)&&NativeShadows.Bytes==136*1024&&snow.VisitCount(20,30)==1,"main's recovered shallow dent remains authoritative and visible after indoor snowfall");
Check(terrain.Suspend(),"settled snow coverage still releases on indoor retirement");
snow.ResetForTownEntry();int settledAllocations=NativeShadows.Allocations;
Check(terrain.Prepare(town)&&NativeShadows.Bytes==0&&NativeShadows.Allocations==settledAllocations,"a cleared town-entry checkpoint recreates no unnecessary snow mask");

town.Traffic.Enter(town,20,30);NativeShadows.FailNext=true;memory.Observe(8*1024*1024,0,0,6);
Check(!terrain.Prepare(town)&&!terrain.Ready&&memory.ReservedBytes==0,"native rejection cancels its reservation and withholds the incomplete scene");
Check(memory.UnderPressure&&memory.FailedRequestBytes>0,"native snow allocation failure reaches global pressure and retry policy");
calls=NativeShadows.Calls;
Check(!terrain.Prepare(town)&&NativeShadows.Calls==calls,"failed mask creation backs off instead of retrying every frame");
Clock.Timestamp=VisualMemoryPressure.FailureBackoffUs+1;memory.Observe(8*1024*1024,0,0,Clock.Timestamp);
Check(terrain.Prepare(town)&&terrain.Ready&&NativeShadows.Bytes==136*1024,"snow publication safely retries after backoff and headroom recovery");
snow.SetWinter(false);
Check(terrain.Prepare(town)&&NativeShadows.Bytes==0,"leaving winter retires native coverage through the same admitted lifecycle");
snow.SetWinter(true);town.Traffic.Enter(town,20,30);
terrain.Memory=memory=new VisualMemoryPressure();memory.Observe(8*1024*1024,0,0,Clock.Timestamp);
Check(terrain.Prepare(town)&&NativeShadows.Bytes==136*1024,"visible rows reconstruct the bounded streamed snow strip");
memory.Observe(128*1024,0,0,Clock.Timestamp);
Check(!terrain.PrepareFull(town)&&NativeShadows.Bytes==136*1024,"a growing row interval cannot bypass admission just because a smaller mask already exists");
memory.Observe(8*1024*1024,0,0,Clock.Timestamp);
Check(terrain.PrepareFull(town)&&NativeShadows.Bytes==256*1024,"wide visible rows retain main's full-height fallback under an admitted growth budget");
town.Traffic.Enter(town,20,30);terrain.Memory=memory=new VisualMemoryPressure();memory.Observe(8*1024*1024,0,0,Clock.Timestamp);
Check(terrain.Prepare(town)&&NativeShadows.PreviewBytes>0&&NativeShadows.LastRecovery!=null,"smooth snow retains the automatic native preview and authoritative recovery stamps");
var borrowed=snow.RecoveryStamps;
memory.Observe(128*1024,0,0,Clock.Timestamp);
Check(terrain.Prepare(town)&&NativeShadows.PreviewBytes==0&&!ReferenceEquals(borrowed,snow.RecoveryStamps),"memory pressure temporarily releases smoothing workspace and the borrowed stamp view");
memory.Observe(8*1024*1024,0,0,Clock.Timestamp);
Clock.Timestamp+=VisualMemoryPressure.RecoveryGraceUs;
memory.Observe(8*1024*1024,0,0,Clock.Timestamp);
Check(terrain.Prepare(town)&&NativeShadows.PreviewBytes>0&&NativeShadows.LastRecovery!=null,"smoothing resumes automatically after the headroom recovery grace period");
Check(terrain.Suspend()&&NativeShadows.Bytes==0&&NativeShadows.PreviewBytes==0,"suspension releases both streamed mask and optional smoothing workspace");
terrain.SetExitReady(false);
Check(!terrain.PrepareSnowForExit(town,20,30),"door snow readiness waits for a complete destination terrain selection");
terrain.SetExitReady(true);memory.Observe(8*1024*1024,0,0,Clock.Timestamp);
Check(terrain.PrepareSnowForExit(town,20,30),"door preparation uses actual destination ground bounds through the snow change bridge");
// Admission follows drawable logical rows, rather than the spare rows retained
// in the native strip or a distant dent elsewhere on the curved town.
NativeShadows.Reset();var regionalTown=Flat();regionalTown.Traffic.Enter(regionalTown,20,50);
var regional=new TerrainRenderer(regionalTown);var regionalMemory=regional.Memory!;
regionalMemory.Observe(128*1024,0,0,0);
Check(regional.Prepare(regionalTown)&&regional.Ready&&NativeShadows.Allocations==0&&regionalMemory.ReservedBytes==0,"a far dent in native spare strip rows cannot block a fresh visible region behind denied mask admission");
calls=NativeShadows.Calls;
Check(!regional.PrepareRows(regionalTown,45,60)&&NativeShadows.Calls==calls,"moving the same snow revision into the dented rows recomputes essential admission before native allocation");
regionalMemory.Observe(8*1024*1024,0,0,1);
Check(regional.PrepareRows(regionalTown,45,60)&&NativeShadows.Bytes==136*1024,"visible dent rows reconstruct native coverage when headroom permits");
regionalMemory.Observe(128*1024,0,0,2);
Check(regional.Prepare(regionalTown)&&NativeShadows.Bytes==0&&regionalTown.Traffic.Snow!.VisitCount(20,50)==1,"leaving all visible dents releases the mask without erasing authoritative far wear");
regionalTown.Traffic.Enter(regionalTown,20,41);
Check(!regional.Prepare(regionalTown),"bilinear and relief guard rows retain a dent just beyond the visible interval");

NativeShadows.Reset();var edgeTown=Flat();edgeTown.Traffic.Enter(edgeTown,20,Town.Height-1);
var edges=new TerrainRenderer(edgeTown);edges.Memory!.Observe(128*1024,0,0,0);
Check(edges.PrepareRows(edgeTown,-8,8)&&NativeShadows.Allocations==0,"northern rows clamp rather than wrapping a southern dent through the curved-world projection");
edgeTown.Traffic.Enter(edgeTown,20,0);
Check(!edges.PrepareRows(edgeTown,-8,8),"the first logical row still participates in guarded mask admission");
NativeShadows.Reset();edgeTown=Flat();edgeTown.Traffic.Enter(edgeTown,20,0);edges=new TerrainRenderer(edgeTown);edges.Memory!.Observe(128*1024,0,0,0);
Check(edges.PrepareRows(edgeTown,Town.Height-8,Town.Height+8)&&NativeShadows.Allocations==0,"southern padded rows do not wrap northern snow wear");
edgeTown.Traffic.Enter(edgeTown,Town.Width-1,Town.Height-1);
Check(!edges.PrepareRows(edgeTown,Town.Height-8,Town.Height+8),"the final packed high-nibble cell remains a required southern dent");

NativeShadows.Reset();var changedTerrain=Flat();changedTerrain.Traffic.Enter(changedTerrain,20,20);Array.Fill(changedTerrain.Tiles,(byte)Terrain.Water);changedTerrain.NotifyTerrainChanged();
var eligible=new TerrainRenderer(changedTerrain);eligible.Memory!.Observe(128*1024,0,0,0);
Check(eligible.Prepare(changedTerrain)&&NativeShadows.Allocations==0,"stale wear surrounded by terrain that cannot receive snow needs no texture");
changedTerrain.Tiles[21*Town.Width+20]=(byte)Terrain.Grass;changedTerrain.NotifyTerrainChanged();
Check(!eligible.Prepare(changedTerrain),"a terrain change exposing eligible grass next to a stale stamp reintroduces required storage for native spill");

NativeShadows.Reset();var failedTown=Flat();failedTown.Traffic.Enter(failedTown,20,100);var failedRegion=new TerrainRenderer(failedTown);
failedRegion.Memory!.Observe(8*1024*1024,0,0,0);NativeShadows.FailNext=true;
Check(!failedRegion.PrepareRows(failedTown,90,110),"regional native allocation failure begins ordinary retry backoff");
Check(failedRegion.Prepare(failedTown)&&failedRegion.Ready&&NativeShadows.Bytes==0,"a fresh region can draw during an unrelated dent-mask retry backoff");
NativeShadows.Reset();var seasonalTown=Flat();seasonalTown.Traffic.Enter(seasonalTown,20,30);
var seasonal=new TerrainRenderer(seasonalTown);var seasonalMemory=seasonal.Memory!;
seasonalMemory.Observe(8*1024*1024,0,0,0);
Check(seasonal.Prepare(seasonalTown)&&seasonalMemory.ReservedBytes>0,"winter allocation has an explicit outstanding reservation");
seasonalTown.Traffic.SetWinter(false);
Check(seasonal.Prepare(seasonalTown)&&NativeShadows.Bytes==0&&NativeShadows.PreviewBytes==0&&seasonalMemory.ReservedBytes==0,"winter exit retires native storage and its unobserved reservation immediately");
int summerCalls=NativeShadows.Calls;
for(int i=0;i<100;i++)seasonal.Prepare(seasonalTown);
Check(NativeShadows.Calls==summerCalls&&seasonalTown.Traffic.Snow==null,"steady nonwinter frames make no snow bridge call and acquire no snow owner");

// Exercise the production acknowledgement boundary, including failed updates
// to an already allocated mask and additional footsteps during retry backoff.
NativeShadows.Reset();var trackedTown=Flat();trackedTown.Traffic.Enter(trackedTown,20,30);
var trackedSnow=trackedTown.Traffic.Snow!;var tracked=new TerrainRenderer(trackedTown);
tracked.Memory!.Observe(8*1024*1024,0,0,0);
Check(tracked.Prepare(trackedTown)&&NativeShadows.LastChangeCount==-1&&NativeShadows.LastBaseRevision==-1&&
    trackedSnow.MaskChangeCount==0&&trackedSnow.MaskChangeBaseRevision==trackedSnow.Revision,
    "initial native publication consumes full state before enabling sparse history");
int publishedRevision=trackedSnow.Revision,pair=(30*Town.Width+20)/2;
var trackedJournal=trackedSnow.MaskChanges;
trackedTown.Traffic.Enter(trackedTown,20,30);NativeShadows.FailNext=true;
Check(!tracked.Prepare(trackedTown)&&!tracked.Ready&&NativeShadows.Allocations==1&&
    NativeShadows.LastChangeCount==1&&NativeShadows.LastBaseRevision==publishedRevision&&NativeShadows.LastChanges!.SequenceEqual(new ushort[]{(ushort)pair})&&
    trackedSnow.MaskChangeCount==1&&trackedSnow.MaskChangeBaseRevision==publishedRevision&&ReferenceEquals(trackedJournal,trackedSnow.MaskChanges),
    "a rejected ordinary mask update retains its sparse changes and the last published base");
trackedTown.Traffic.Enter(trackedTown,21,30);trackedTown.Traffic.Enter(trackedTown,22,30);calls=NativeShadows.Calls;
Check(!tracked.Prepare(trackedTown)&&NativeShadows.Calls==calls&&trackedSnow.MaskChangeCount==3&&trackedSnow.MaskChangeBaseRevision==publishedRevision,
    "retry backoff accumulates later footsteps without acknowledging or submitting incomplete history");
Clock.Timestamp=VisualMemoryPressure.FailureBackoffUs+1;tracked.Memory.Observe(8*1024*1024,0,0,Clock.Timestamp);
Check(tracked.Prepare(trackedTown)&&tracked.Ready&&NativeShadows.LastChangeCount==3&&NativeShadows.LastBaseRevision==publishedRevision&&
    NativeShadows.LastChanges!.SequenceEqual(new ushort[]{(ushort)pair,(ushort)pair,(ushort)(pair+1)})&&
    trackedSnow.MaskChangeCount==0&&trackedSnow.MaskChangeBaseRevision==trackedSnow.Revision&&ReferenceEquals(trackedJournal,trackedSnow.MaskChanges),
    "successful retry publishes every pending offset including paired-cell duplicates before acknowledging the current revision");

// A renderer can encounter a different town with the same revision and an
// already acknowledged journal. Source identity still forces reconstruction.
var otherTown=Flat();var otherSnow=otherTown.Traffic.Snow!;
for(int i=0;i<trackedSnow.Revision;i++)otherTown.Traffic.Enter(otherTown,60,30);
otherSnow.AcknowledgeMaskChanges(otherSnow.Revision);var otherJournal=otherSnow.MaskChanges;
Check(otherSnow.Revision==trackedSnow.Revision&&otherSnow.MaskChangeCount==0,
    "source-switch fixture starts with equal revisions and separate renderer histories");
int retirements=NativeShadows.Retirements;
tracked.Memory.Observe(8*1024*1024,0,0,Clock.Timestamp);
Check(tracked.Prepare(otherTown)&&NativeShadows.Retirements==retirements+1&&ReferenceEquals(NativeShadows.LastPacked,otherSnow.Packed)&&
    NativeShadows.LastChangeCount==-1&&NativeShadows.LastBaseRevision==-1&&trackedSnow.MaskChanges==null&&
    otherSnow.MaskChangeCount==0&&!ReferenceEquals(otherJournal,otherSnow.MaskChanges),
    "same-revision owner changes retire the old snapshot and request complete state for the replacement owner");

otherTown.Traffic.Enter(otherTown,62,30);otherJournal=otherSnow.MaskChanges;
publishedRevision=otherSnow.MaskChangeBaseRevision;NativeShadows.FailNext=true;
Check(!tracked.ReleaseSnowMask(otherTown)&&!tracked.Ready&&NativeShadows.Bytes>0&&ReferenceEquals(otherJournal,otherSnow.MaskChanges)&&
    otherSnow.MaskChangeCount==1&&otherSnow.MaskChangeBaseRevision==publishedRevision,
    "failed native retirement preserves pending history and its owner while the scene remains unavailable");
otherTown.Traffic.Enter(otherTown,63,30);var otherPacked=(byte[])otherSnow.Packed.Clone();int otherRevision=otherSnow.Revision;
Check(tracked.ReleaseSnowMask(otherTown)&&NativeShadows.Bytes==0&&otherSnow.MaskChanges==null&&
    otherSnow.MaskChangeCount==-1&&otherSnow.MaskChangeBaseRevision==-1&&otherSnow.Revision==otherRevision&&otherSnow.Packed.SequenceEqual(otherPacked),
    "successful retirement releases pending history only after native state retires and preserves later authoritative footsteps");
tracked.Memory.Observe(8*1024*1024,0,0,Clock.Timestamp);
Check(tracked.Prepare(otherTown)&&NativeShadows.LastChangeCount==-1&&NativeShadows.LastBaseRevision==-1&&
    otherSnow.MaskChangeCount==0&&otherSnow.MaskChangeBaseRevision==otherRevision&&!ReferenceEquals(otherJournal,otherSnow.MaskChanges),
    "same-revision reconstruction after retirement starts from full state and then establishes a fresh sparse base");

NativeShadows.Reset();var replacementTown=Flat();replacementTown.Traffic.Enter(replacementTown,20,100);
var previousOwner=replacementTown.Traffic.Snow!;int previousRevision=previousOwner.Revision;
var replacement=new TerrainRenderer(replacementTown);replacement.Memory!.Observe(8*1024*1024,0,0,0);
Check(replacement.Prepare(replacementTown)&&NativeShadows.Bytes==0&&NativeShadows.Allocations==0,
    "an old owner's distant wear caches an undented visible row interval without native storage");
replacementTown.Traffic.SetWinter(false);replacementTown.Traffic.SetWinter(true);replacementTown.Traffic.Enter(replacementTown,20,30);
var replacementOwner=replacementTown.Traffic.Snow!;
Check(!ReferenceEquals(previousOwner,replacementOwner)&&replacementOwner.Revision==previousRevision,
    "a replaced winter controller can reuse the previous owner's revision in the same town");
Check(replacement.Prepare(replacementTown)&&NativeShadows.Bytes==136*1024&&NativeShadows.Allocations==1&&
    NativeShadows.LastChangeCount==-1&&NativeShadows.LastBaseRevision==-1&&replacementOwner.MaskChangeCount==0,
    "same-town owner replacement invalidates cached no-wear demand before publishing a visible dent at the same revision");
SnowObservationChecks.Run(Check);
SnowStripDemandChecks.Run(Check);
Console.WriteLine(checks+" snow residency checks passed using production admission/retirement code");

internal sealed partial class TerrainRenderer
{
    internal VisualMemoryPressure? Memory=new VisualMemoryPressure();
    private Town? cachedTown;
    private bool legacy=false;
    private TerrainArchive? archive;
    private int season=3;
    private ulong snowGroundMask=1;
    internal TerrainRenderer(Town town){cachedTown=town;}
    internal bool Ready=>snowMaskReady;
    internal bool Prepare(Town town)=>PrepareSnowMask(town,20,30,0,40);
    internal bool PrepareFull(Town town)=>PrepareSnowMask(town,20,30,0,Town.Height);
    internal bool PrepareRows(Town town,int minZ,int maxZ)=>PrepareSnowMask(town,20,30,minZ,maxZ);
    internal bool Suspend()=>SuspendSnowMask();
    internal bool ReserveOwner(int bytes,out int ticket)=>ReserveSnowMemory(bytes,Clock.Timestamp,out ticket);
    internal void SetExitReady(bool ready)=>archive=new TerrainArchive{Presentable=ready};
}
internal sealed class TerrainArchive
{
    internal bool Ready=true,Presentable=true;
    internal void GroundBounds(ulong mask,out int minZ,out int maxZ){minZ=0;maxZ=40;}
}
internal static class NativeShadows
{
    internal static int Bytes,PreviewBytes,Allocations,Calls,Retirements,LastChangeCount,LastBaseRevision;internal static bool FailNext;
    internal static ushort[]? LastRecovery;
    internal static ushort[]? LastChanges;
    internal static byte[]? LastPacked;
    internal static void Reset(){Bytes=PreviewBytes=Allocations=Calls=Retirements=0;LastChangeCount=LastBaseRevision=-1;FailNext=false;LastRecovery=LastChanges=null;LastPacked=null;Clock.Timestamp=0;}
    internal static int Stats(int kind)=>kind==14?Bytes:kind==15?PreviewBytes:kind==16||kind==17?0:throw new ArgumentOutOfRangeException();
    internal static int Snow(byte[]? packed,byte[]? tiles,byte[]? elevation,ushort[]? recovery,ushort[]? changes,int revision,int terrainRevision,int winter,int focus,int elapsedMs,int snowfallTicks,int minZ,int maxZ,int changeBaseRevision,int changeCount)
    {
        Calls++;LastRecovery=recovery;LastPacked=packed;LastChangeCount=changeCount;LastBaseRevision=changeBaseRevision;
        LastChanges=changes!=null&&changeCount>=0?changes.Take(changeCount).ToArray():null;
        if(FailNext){FailNext=false;return 0;}
        bool empty=true;if(packed!=null)for(int i=0;i<packed.Length;i++)if(packed[i]!=0){empty=false;break;}
        if(winter==0||empty){Bytes=PreviewBytes=0;Retirements++;return 1;}
        int near=Math.Max(0,minZ-1),far=maxZ+1,desired=(far-near<=67?136:256)*1024;
        if(Bytes!=desired){Bytes=desired;Allocations++;}
        PreviewBytes=focus>=0?5400:0;
        return 1;
    }
}
namespace Dolphin.Timing {internal static class Clock {internal static long Timestamp;}}
namespace Dolphin.Diagnostics {internal static class DebugOverlay {internal static void WriteLine(string value){}}}
