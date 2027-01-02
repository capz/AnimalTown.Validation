using AnimalTown;
using Dolphin.Graphics;
using Dolphin.Timing;

internal static class BuildingLookaheadChecks
{
    private static GameState Fixture()
    {
        var state=new GameState(4){HousePlaced=true,Space=0};
        Array.Fill(state.Town.Tiles,(byte)Terrain.Grass);Array.Clear(state.Town.Elevation);
        state.Town.HouseX=96;state.Town.HouseZ=90;
        foreach(var resident in state.Town.Residents){resident.HomeX=10;resident.HomeZ=10;}
        var demand=new BuildingGraphicsDemand();state.Z=96;
        for(int step=0;step<128;step++){
            state.X=99.5f-step*.25f;demand.Prepare(state,null,null,0,false,false);
            if(demand.LookaheadTypes==1&&demand.Parts.All(x=>x==0))return state;
        }
        throw new Exception("No clear exterior lookahead fixture");
    }
    internal static void Run(Action<bool,string> check)
    {
        int originalBytes=Model.ModelBytes,originalFree=NativeMemory.AvailableBytes;
        try{
            var state=Fixture();var doors=new PortalSystem();
            var pressure=new VisualMemoryPressure();pressure.Observe(VisualMemoryPressure.ReserveBytes+512*1024,0,Clock.Timestamp);
            using(var renderer=new BuildingRenderer(new Transform()){Memory=pressure}){
                renderer.PrepareDemand(state,doors,Clock.Timestamp,true);int loads=Model.Loads;
                check(!renderer.RequiredWorkPending,"missing exterior guard art never blocks actual scene readiness");
                renderer.PrepareResidency(state,doors,Clock.Timestamp,Clock.Timestamp+1000,true,allowOptional:false);
                check(Model.Loads==loads,"required phase starts no speculative guard read");
                Model.DeferNext=true;
                renderer.PrepareResidency(state,doors,Clock.Timestamp,Clock.Timestamp+1000,true,allowOptional:true);
                check(pressure.UnderPressure&&Model.Loads==loads+1&&pressure.ReservedBytes==272*1024,
                    "one imminent exterior read starts under pressure only with genuine physical safety headroom");
                doors.Actors[0].Phase=DoorPhase.Waiting;
                doors.Actors[0].Source=new ActorLocation(0,state.X,state.Z,0);
                doors.Actors[0].Destination=new ActorLocation(TownShop.Room,4,4,0);
                renderer.PrepareDemand(state,doors,Clock.Timestamp,true);Model.CompleteDeferred();
                renderer.PrepareResidency(state,doors,Clock.Timestamp,Clock.Timestamp+1000,true,allowOptional:false);
                check(renderer.ResidentBytes==9216&&pressure.RequiresObservation&&Model.Loads==loads+1&&renderer.RequiredWorkPending,
                    "a completed exterior guard drains during newly required room work without starting another read or deadlocking its peak");
                pressure.Observe(1024*1024-Model.Bytes,0,Clock.Timestamp);
                doors.Actors[0].Phase=DoorPhase.Idle;renderer.PrepareDemand(state,doors,Clock.Timestamp,true);
                check(!renderer.RequiredWorkPending&&!renderer.ReleaseUnused(state,doors,Clock.Timestamp,true,true),
                    "near-view exterior guard ownership survives pressure without pinning unseen interiors");
                state.X=140;state.Z=140;renderer.PrepareDemand(state,doors,Clock.Timestamp,true);
                check(renderer.ReleaseUnused(state,doors,Clock.Timestamp,true,true)&&renderer.ResidentBytes==0,
                    "leaving the small exterior guard returns offscreen ownership under pressure");
            }
            check(Model.Live==0&&ModelInstance.Live==0&&pressure.ReservedBytes==0,"drained lookahead owners have exact teardown");

            state=Fixture();pressure=new VisualMemoryPressure();pressure.Observe(VisualMemoryPressure.ReserveBytes+512*1024,0,Clock.Timestamp);
            using(var renderer=new BuildingRenderer(new Transform()){Memory=pressure}){
                renderer.PrepareDemand(state,doors,Clock.Timestamp,true);
                renderer.PrepareResidency(state,doors,Clock.Timestamp,Clock.Timestamp+1000,true,allowOptional:true);
                renderer.PrepareResidency(state,doors,Clock.Timestamp,Clock.Timestamp+1000,true,allowOptional:false);
                pressure.Observe(VisualMemoryPressure.ReserveBytes+323*1024,0,Clock.Timestamp);
                pressure.TryReserve(433*1024,Clock.Timestamp,true,out _);
                check(renderer.ResidentBytes>0&&renderer.ReleaseUnused(state,doors,Clock.Timestamp,true,true)&&renderer.ResidentBytes==0,
                    "an actual wait can reclaim an already prepared guard-only shell without camera movement");
                int loads=Model.Loads;
                renderer.PrepareResidency(state,doors,Clock.Timestamp,Clock.Timestamp+1000,true,allowOptional:true);
                check(Model.Loads==loads&&pressure.ReservedBytes==0,"waiting blocks immediate guard reload");
            }

            state=Fixture();pressure=new VisualMemoryPressure();
            using(var renderer=new BuildingRenderer(new Transform()){Memory=pressure}){
                renderer.PrepareDemand(state,doors,Clock.Timestamp,false);int loads=Model.Loads;
                renderer.PrepareResidency(state,doors,Clock.Timestamp,Clock.Timestamp+1000,false,allowOptional:true);
                check(Model.Loads==loads&&pressure.ReservedBytes==0&&pressure.WaitingPeakBytes==0,
                    "exterior guard waits for actual physical headroom evidence without changing essential startup policy");
            }
            pressure=new VisualMemoryPressure();pressure.Observe(VisualMemoryPressure.ReserveBytes+512*1024,0,Clock.Timestamp);
            using(var renderer=new BuildingRenderer(new Transform()){Memory=pressure}){
                renderer.PrepareDemand(state,doors,Clock.Timestamp,true);int loads=Model.Loads;
                pressure.TryReserve(1024*1024,Clock.Timestamp,true,out _);int waiting=pressure.WaitingPeakBytes;
                renderer.PrepareResidency(state,doors,Clock.Timestamp,Clock.Timestamp+1000,true,allowOptional:true);
                check(Model.Loads==loads&&pressure.ReservedBytes==0&&pressure.WaitingPeakBytes==waiting,
                    "guard work yields to actual essential headroom demand without changing its request");
            }
            pressure=new VisualMemoryPressure();pressure.Observe(VisualMemoryPressure.ReserveBytes+272*1024-1,0,Clock.Timestamp);
            using(var renderer=new BuildingRenderer(new Transform()){Memory=pressure}){
                renderer.PrepareDemand(state,doors,Clock.Timestamp,true);int loads=Model.Loads;
                renderer.PrepareResidency(state,doors,Clock.Timestamp,Clock.Timestamp+1000,true,allowOptional:true);
                check(Model.Loads==loads&&pressure.ReservedBytes==0&&pressure.WaitingPeakBytes==0&&pressure.RetryAt==0,
                    "a guard with insufficient safety headroom skips without forcing reclamation or failure backoff");
            }

            pressure=new VisualMemoryPressure();pressure.Observe(VisualMemoryPressure.ReserveBytes+512*1024,0,Clock.Timestamp);
            using(var renderer=new BuildingRenderer(new Transform()){Memory=pressure}){
                renderer.PrepareDemand(state,doors,Clock.Timestamp,true);Model.DeferNext=true;
                renderer.PrepareResidency(state,doors,Clock.Timestamp,Clock.Timestamp+1000,true,allowOptional:true);
                state.X=140;state.Z=140;renderer.PrepareDemand(state,doors,Clock.Timestamp,true);Model.CompleteDeferred();
                renderer.PrepareResidency(state,doors,Clock.Timestamp,Clock.Timestamp,true,allowOptional:false);
                check(renderer.ResidentBytes==0&&pressure.ReservedBytes==0&&Model.Live==0&&ModelInstance.Live==0,
                    "expired completed exterior guard disposes even with zero adoption credit");
            }

            // Keep the koban pinned by a real door request while the cottage is
            // in the exterior guard. Leaving a room would retire its parts
            // before the optional read could exercise the component cap.
            state=Fixture();Model.ModelBytes=100*1024;NativeMemory.AvailableBytes=10*1024*1024;
            doors.Actors[0].Phase=DoorPhase.Waiting;
            doors.Actors[0].Source=new ActorLocation(0,state.X,state.Z,0);
            doors.Actors[0].Destination=new ActorLocation(KobanSite.Room,3,5,0);
            using(var renderer=new BuildingRenderer(new Transform())){
                while(!renderer.AdvanceLoading(state,doors)){}
                int pinned=renderer.ResidentBytes,loads=Model.Loads;
                check(renderer.ReadyForSpace(state,KobanSite.Room)&&pinned>768*1024-272*1024&&pinned<=768*1024,
                    "the requested room leaves less than one exterior read of component headroom");
                renderer.PrepareResidency(state,doors,Clock.Timestamp,Clock.Timestamp+1000,false,allowOptional:true);
                check(Model.Loads==loads&&renderer.ResidentBytes==pinned,
                    "conservative exterior preloading never spends beyond remaining component-cap headroom");
                doors.Actors[0].Phase=DoorPhase.Idle;
                renderer.PrepareDemand(state,doors,Clock.Timestamp,false);
                renderer.PrepareResidency(state,doors,Clock.Timestamp,Clock.Timestamp+1000,false,allowOptional:true);
                renderer.PrepareResidency(state,doors,Clock.Timestamp,Clock.Timestamp+1000,false,allowOptional:true);
                check(Model.Loads==loads+1,"the same guard starts a read once the canceled room releases its parts");
            }
            check(Model.Live==0&&ModelInstance.Live==0&&Model.Bytes==0,"all lookahead and component-cap fixtures release exact native ownership");
        }finally{Model.ModelBytes=originalBytes;NativeMemory.AvailableBytes=originalFree;Model.DeferNext=false;}
    }
}
