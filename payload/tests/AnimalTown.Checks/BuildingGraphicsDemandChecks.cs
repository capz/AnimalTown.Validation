using AnimalTown;

internal static class BuildingGraphicsDemandChecks
{
    internal static void Run(Action<bool,string> check)
    {
        var state=new GameState(4){HousePlaced=true,Space=0,X=140,Z=140};
        var doors=new PortalSystem();var camera=new InteriorCamera();
        var demand=new BuildingGraphicsDemand();
        demand.Prepare(state,doors,camera,0,false,false);
        check(demand.VisibleBuildings==0&&demand.LookaheadTypes==0&&demand.Parts.All(x=>x==0),"an offscreen town view requests no building graphics");
        BuildingWorld.Entrance(state,0,out state.X,out state.Z);state.Z+=3;
        demand.Prepare(state,doors,camera,0,false,false);
        check(demand.VisibleBuildings!=0&&demand.Parts[0]==3&&demand.Parts.All(x=>(x&~3)==0),"visible shared exteriors request only shell and door, without nearby rooms");
        doors.Actors[0].Phase=DoorPhase.Waiting;
        doors.Actors[0].Source=new ActorLocation(0,state.X,state.Z,0);doors.Actors[0].Destination=new ActorLocation(1,2,2,0);
        demand.Prepare(state,doors,camera,0,false,false);
        int roomMask=4;for(int wall=0;wall<4;wall++)if(camera.WallVisible(wall))roomMask|=1<<(wall+3);
        check(demand.Parts[0]==(roomMask|3),"an explicit crossing requests floor, drawn walls and crossing exterior, without the cutaway wall");
        doors.Actors[0].Phase=DoorPhase.Idle;state.Space=1;
        demand.Prepare(state,doors,camera,0,false,false);
        check(demand.VisibleBuildings==0&&demand.LookaheadTypes==0&&demand.Parts[0]==roomMask&&demand.Parts.Skip(1).All(x=>x==0),"an indoor view has no exterior demand and no unrelated room demand");
        long allocated=GC.GetAllocatedBytesForCurrentThread();
        for(int i=0;i<10000;i++)demand.Prepare(state,doors,camera,0,false,false);
        check(GC.GetAllocatedBytesForCurrentThread()==allocated,"building draw and loading demand reuses fixed storage without frame allocations");
        state.Space=0;state.X=state.Z=140;demand.Prepare(state,doors,camera,0,false,true);
        check(demand.Parts[0]==3,"explicit home placement preview requests its shared cottage kit");
        Lookahead(check);
    }
    private static void Lookahead(Action<bool,string> check)
    {
        var state=new GameState(4){HousePlaced=true,Space=0};
        Array.Fill(state.Town.Tiles,(byte)Terrain.Grass);Array.Clear(state.Town.Elevation);
        state.Town.HouseX=96;state.Town.HouseZ=90;
        foreach(var resident in state.Town.Residents){resident.HomeX=10;resident.HomeZ=10;}
        var occlusion=new OpaqueActorOcclusion();var demand=new BuildingGraphicsDemand(occlusion);
        state.Z=96;float visibleX=99.5f;bool found=false;
        for(int step=0;step<128;step++){
            state.X=99.5f-step*.25f;demand.Prepare(state,null,null,0,false,false);
            if((demand.VisibleBuildings&1)!=0)visibleX=state.X;
            if(demand.LookaheadTypes==1&&demand.Parts.All(x=>x==0)){found=true;break;}
        }
        check(found&&demand.VisibleBuildings==0&&demand.Parts.All(x=>x==0),"a near-view exterior guard requests its shared kit without making any part drawable or required");
        check(Math.Abs(state.X-visibleX)<=BuildingGraphicsDemand.ExteriorLookahead,
            "exterior preloading begins within the bounded movement margin of actual reveal");
        float guardX=state.X;long allocated=GC.GetAllocatedBytesForCurrentThread();int projections=occlusion.ProjectionBuilds;
        for(int i=0;i<10000;i++)demand.Prepare(state,null,null,0,false,false);
        check(GC.GetAllocatedBytesForCurrentThread()==allocated&&occlusion.ProjectionBuilds==projections,
            "warm exterior lookahead adds no storage or opaque-proxy projection passes");
        state.X=visibleX;demand.Prepare(state,null,null,0,false,false);
        check((demand.VisibleBuildings&1)!=0&&demand.Parts[0]==3,"crossing the guard into view promotes exactly shell and door to actual demand");
        state.X=140;state.Z=140;demand.Prepare(state,null,null,0,false,false);
        check(demand.LookaheadTypes==0&&demand.VisibleBuildings==0,"far views expire exterior guard demand");
        state.X=guardX;state.Z=96;state.Space=1;demand.Prepare(state,null,null,0,false,false);
        check(demand.LookaheadTypes==0&&(demand.Parts[0]&4)!=0,"interiors keep exact room demand with no outdoor guard");
    }
}
