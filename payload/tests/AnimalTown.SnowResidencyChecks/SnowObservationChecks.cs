using AnimalTown;
using Dolphin.Graphics;
using Dolphin.Timing;

internal static class SnowObservationChecks
{
    private const int PhysicalFree=VisualMemoryPressure.ReserveBytes+244680,CompletedBytes=481680,InFlightBytes=8192,PagePeak=7840;
    private sealed class Observer
    {
        internal readonly VisualMemoryPressure Memory;
        internal int Free=PhysicalFree,Reads;
        internal bool Success=true;
        internal Observer(VisualMemoryPressure memory){Memory=memory;}
        internal void Reconcile()
        {
            Reads++;
            if(Success)Memory.Observe(Free-Mesh.Bytes,0,Clock.Timestamp);
        }
    }
    private static VisualMemoryPressure Pending(out int inFlight)
    {
        var memory=new VisualMemoryPressure();memory.Observe(2*1024*1024,0,Clock.Timestamp);
        if(!memory.TryReserve(CompletedBytes,Clock.Timestamp,true,out int completed)||
            !memory.TryReserve(InFlightBytes,Clock.Timestamp,true,out inFlight))throw new Exception("Snow observation fixture admission");
        memory.Observe(PhysicalFree,0,Clock.Timestamp);memory.Complete(completed);
        return memory;
    }
    internal static void Run(Action<bool,string> check)
    {
        NativeShadows.Reset();var state=new GameState(3);
        Array.Fill(state.Town.Tiles,(byte)Terrain.Grass);Array.Clear(state.Town.Elevation);
        state.Town.Traffic.SetWinter(true);state.Town.Traffic.Enter(state.Town,20,30);
        var memory=Pending(out int inFlight);var observer=new Observer(memory);
        Action observe=observer.Reconcile;int completedPages=0;
        Action<int> complete=ticket=>{memory.Complete(ticket);completedPages++;};
        var coverage=new SnowEdges();Array.Fill(coverage.Levels,(byte)64);
        for(int x=16;x<32;x++)coverage.Edges[30*Town.Width+x]=1;
        using(var edges=new SnowEdgeRenderer()){
            edges.Begin();edges.Include(16,24,8);edges.Include(24,24,8);
            check(!edges.Prepare(state,coverage,memory,complete)&&Mesh.Bytes==0&&memory.ReservedBytes==CompletedBytes+InFlightBytes,
                "recorded completed debt can deny a required 7840-byte snow edge without a fresh observer");
            check(edges.Prepare(state,coverage,memory,complete,reconcileMemory:observe)&&completedPages==2&&observer.Reads==2,
                "each required edge observes preceding completed ownership before reserving its own page, including between pages");
            check(memory.HasReservation(inFlight)&&memory.ReservedBytes==InFlightBytes+PagePeak&&Mesh.Bytes>0,
                "edge observations retain the unrelated in-flight charge and the latest unobserved page debt");
            var terrain=new TerrainRenderer(state.Town){Memory=memory,ReconcileMemory=observe};
            int classBytes=Town.Cells*2+TerrainArchivePlan.Count+512;
            check(terrain.ReserveOwner(classBytes,out int classTicket)&&observer.Reads==3,
                "snow coverage-owner admission observes a just-completed page before allocating its fixed arrays");
            memory.Complete(classTicket);
            check(terrain.Prepare(state.Town)&&observer.Reads==4&&NativeShadows.Bytes==136*1024&&memory.HasReservation(inFlight),
                "mask admission observes completed coverage ownership in the same draw without releasing live in-flight debt");
            // The final mask ticket is still completed but unobserved. No
            // allocation is needed in these warm calls, so no sample is useful.
            int reads=observer.Reads;long allocated=GC.GetAllocatedBytesForCurrentThread();
            for(int i=0;i<100;i++){
                edges.Prepare(state,coverage,memory,complete,reconcileMemory:observe);
                terrain.Prepare(state.Town);
            }
            long growth=GC.GetAllocatedBytesForCurrentThread()-allocated;
            check(observer.Reads==reads,"warm snow pages and masks perform no observer calls even with pending completed debt");
            check(growth==0,"warm snow page/mask preparation allocates no managed objects: "+growth);
            terrain.Suspend();memory.Cancel(inFlight);
            check(memory.ReservedBytes==0,"retiring warm snow cancels its own unobserved charge without touching other ownership");
        }
        check(Mesh.Bytes==0,"snow observation fixture releases every native edge page");

        NativeShadows.Reset();memory=Pending(out inFlight);observer=new Observer(memory){Success=false};
        var failed=new TerrainRenderer(state.Town){Memory=memory,ReconcileMemory=observer.Reconcile};
        check(!failed.ReserveOwner(PagePeak,out _)&&observer.Reads==1&&memory.RequiresObservation&&
            memory.ReservedBytes==CompletedBytes+InFlightBytes&&memory.HasReservation(inFlight),
            "a failed physical observation cannot spend completed or in-flight debt on a snow owner");
        observer.Success=true;
        check(failed.ReserveOwner(PagePeak,out int owner)&&observer.Reads==2&&memory.ReservedBytes==InFlightBytes+PagePeak,
            "the same snow admission retries safely once a physical observation succeeds");
        memory.Cancel(owner);memory.Cancel(inFlight);

        memory=Pending(out inFlight);observer=new Observer(memory){Free=VisualMemoryPressure.ReserveBytes+InFlightBytes+PagePeak-1};
        var insufficient=new TerrainRenderer(state.Town){Memory=memory,ReconcileMemory=observer.Reconcile};
        check(!insufficient.ReserveOwner(PagePeak,out _)&&observer.Reads==1&&memory.ReservedBytes==InFlightBytes&&
            memory.WaitingPeakBytes==PagePeak&&memory.HasReservation(inFlight),
            "fresh observation still rejects genuinely insufficient snow headroom and requests ordinary essential reclamation");
        memory.Cancel(inFlight);
    }
}
