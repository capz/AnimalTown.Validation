using AnimalTown;
using Dolphin.Timing;

internal static class CompletedReservationChecks
{
    internal static void Run(Action<bool,string> check)
    {
        int originalFree=NativeMemory.AvailableBytes,originalCost=NativeMemory.ReadCostUs;
        long originalClock=Clock.Timestamp;
        try{
            var coordinator=new VisualMemoryCoordinator();var pressure=coordinator.Pressure;
            NativeMemory.AvailableBytes=2*1024*1024;
            coordinator.Sample(Clock.Timestamp);
            bool modelAdmitted=pressure.TryReserve(862528,Clock.Timestamp,true,out int model);
            bool inFlightAdmitted=pressure.TryReserve(8192,Clock.Timestamp,true,out int inFlight);
            check(modelAdmitted&&inFlightAdmitted,
                "model and unrelated in-flight owner initially reserve their real peaks");
            // Reproduce the winter trace: the model has published after the
            // opportunity's sample, but its peak remains charged until observed.
            NativeMemory.AvailableBytes=928680;coordinator.Sample(Clock.Timestamp,true);pressure.Complete(model);
            check(pressure.RequiresObservation&&pressure.ReservedBytes==870720&&
                !pressure.CanAdmit(7840,Clock.Timestamp,true),
                "completed model debt cannot admit a snow edge using stale physical headroom");
            NativeMemory.ReadResult=0;int reads=NativeMemory.ReadCalls;
            coordinator.ReconcileCompleted();
            check(NativeMemory.ReadCalls==reads+1&&pressure.RequiresObservation&&pressure.ReservedBytes==870720,
                "failed physical observation retains completed and in-flight debt for a safe retry");
            NativeMemory.ReadResult=1;
            coordinator.ReconcileCompleted();
            check(NativeMemory.ReadCalls==reads+2&&!pressure.RequiresObservation&&pressure.FreeBytes==928680&&
                pressure.ReservedBytes==8192&&pressure.HasReservation(inFlight)&&!pressure.HasReservation(model),
                "fresh physical observation releases only completed model debt before required snow admission");
            check(pressure.TryReserve(7840,Clock.Timestamp,true,out int edge),
                "the recorded snow-edge request admits in the same opportunity after physical reconciliation");
            pressure.Cancel(edge);
            NativeMemory.ReadCostUs=2500;Clock.Timestamp+=200000;
            reads=NativeMemory.ReadCalls;long clock=Clock.Timestamp,allocated=GC.GetAllocatedBytesForCurrentThread();
            for(int i=0;i<1000;i++)coordinator.ReconcileCompleted();
            check(NativeMemory.ReadCalls==reads&&Clock.Timestamp==clock&&
                GC.GetAllocatedBytesForCurrentThread()==allocated&&pressure.ReservedBytes==8192,
                "warm pre-snow reconciliation performs no allocator reads, work or managed allocations");
            check(pressure.TryReserve(1,Clock.Timestamp,true,out int completed),"next completed owner reserves before publication");
            pressure.Complete(completed);
            NativeMemory.AvailableBytes=VisualMemoryPressure.ReserveBytes+8192+7839;
            coordinator.ReconcileCompleted();
            check(!pressure.TryReserve(7840,Clock.Timestamp,true,out _)&&pressure.ReservedBytes==8192,
                "reconciliation still rejects genuinely insufficient snow headroom and preserves safety plus in-flight debt");
            pressure.Cancel(inFlight);
            check(pressure.ReservedBytes==0,"reconciled and canceled owners leave no reservation leak");
        }finally{
            NativeMemory.AvailableBytes=originalFree;NativeMemory.ReadCostUs=originalCost;NativeMemory.ReadResult=1;
            Clock.Timestamp=originalClock;
        }
    }
}
