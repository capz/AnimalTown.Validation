using AnimalTown;
using AnimalTown.Jobs;

internal static class ImminentInstancePreparationChecks
{
    internal static void Run(Action<bool,string> check)
    {
        var state=new GameState(204){Species=0,Space=0,X=64,Z=60,HousePlaced=true};
        Array.Fill(state.Town.Tiles,(byte)Terrain.Grass);Array.Clear(state.Town.Elevation);
        state.Town.Residents[Town.LocalResidentCount].Request=0;
        state.SetTownVisitors(new[]{
            new SavedVisitor(20,0,new JobIdentity(20,1),"First","Hello!",1,0),
            new SavedVisitor(21,0,new JobIdentity(21,1),"Second","Hi!",1,0)
        });
        var manager=new ModelResidency();var doors=new PortalSystem();
        int firstVisitor=1<<(Town.LocalResidentCount+1),secondVisitor=1<<(Town.LocalResidentCount+2);
        check(state.NpcVisitor(Town.LocalResidentCount).HasValue&&state.NpcVisitor(Town.LocalResidentCount+1).HasValue,
            "bounded imminent instance fixture has two independently present same-species visitors");
        const int actual=1|4; // Player and the normal species-one resident.
        manager.VisibleActors=actual;
        manager.ImminentActors=actual|8|firstVisitor|secondVisitor;
        manager.LookaheadActors=manager.ImminentActors|16;
        manager.Require(state,doors,0);
        int bounded=manager.InstanceActorsForLoad(state,1,1);
        check(manager.RequiredActors==actual&&bounded==(actual|firstVisitor),
            "an imminent cold package keeps the exact current cohort and adds at most one matching upcoming visitor skin");
        check(manager.InstanceActorsForLoad(state,1,0)==actual&&manager.InstanceActorsForLoad(state,1,2)==actual,
            "foreground and outer package loads never expand their reserved skin cohort");
        check(manager.InstanceActorsForLoad(state,2,1)==(actual|8)&&manager.InstanceActorsForLoad(state,5,1)==actual,
            "extra imminent skin admission follows the package species rather than unrelated or absent actors");
        check((bounded&manager.ImminentInstanceActors)==bounded&&(manager.ImminentInstanceActors&16)==0,
            "reserved imminent skins remain adoptable while far-only actors never acquire skin demand");
        manager.ImminentActors&=~firstVisitor;manager.Require(state,doors,1);
        check((bounded&manager.ImminentInstanceActors)==actual&&manager.InstanceActorsForLoad(state,1,1)==(actual|secondVisitor),
            "a departed guard is filtered from adoption and the next request can admit only the remaining matching imminent actor");
        manager.VisibleActors=actual|firstVisitor|secondVisitor;
        manager.ImminentActors=manager.VisibleActors|8;manager.Require(state,doors,2);
        check(manager.InstanceActorsForLoad(state,1,1)==manager.RequiredActors,
            "a real drawable same-species cohort retains every required instance without an extra speculative copy");
        var memory=new VisualMemoryPressure();manager.Memory=memory;
        memory.Observe(1400*1024,0,0,3);
        manager.VisibleActors=actual;manager.ImminentActors=actual|8|firstVisitor|secondVisitor;
        manager.Require(state,doors,3);
        const int instancePeak=128*1024+ModelMemoryPlan.LoadGuardBytes;
        check(ModelResidency.CanAdmitLookahead(memory,1,instancePeak,3)&&manager.InstanceActorsForLoad(state,1,1)==(actual|firstVisitor),
            "bounded imminent skin work can fit real headroom below the pressure watermark");
        memory.Observe(VisualMemoryPressure.SafetyBytes+instancePeak-1,0,0,4);
        check(!ModelResidency.CanAdmitLookahead(memory,1,instancePeak,4)&&memory.WaitingPeakBytes==0&&memory.ReservedBytes==0,
            "insufficient optional skin headroom skips preparation without reserving or requesting reclamation");
        memory.Observe(1400*1024,0,0,5);
        check(!memory.TryReserve(2*1024*1024,5,true,out _),"skin fixture has a genuine foreground headroom wait");
        manager.Require(state,doors,5);
        check(manager.ImminentInstanceActors==actual&&manager.InstanceActorsForLoad(state,1,1)==actual&&
            !ModelResidency.CanAdmitLookahead(memory,1,instancePeak,5),
            "foreground headroom waits suppress speculative skin selection and admission while preserving the exact scene cohort");
    }
}
