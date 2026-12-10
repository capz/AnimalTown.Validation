using AnimalTown;
using AnimalTown.Jobs;

internal static class ModelResidencyDemandChecks
{
    internal static void Run(Action<bool,string> check)
    {
        var state=new GameState(204){HousePlaced=true,Species=0,Space=1,X=2,Z=2};
        var doors=new PortalSystem();var demand=new ModelResidencyDemand();
        for(int i=0;i<6;i++){state.Town.Residents[i].Space=16+i;state.Town.Residents[i].PosX=2;state.Town.Residents[i].PosZ=2;}
        demand.Prepare(state,doors);
        check(demand.Required[0]&&demand.Required.Count(x=>x)==1,"the player pins its shared species even when its NPC lives elsewhere");
        state.Town.Residents[2].Space=1;demand.Prepare(state,doors);
        check(demand.Required[2],"every current-room model stays pinned independently of camera culling");
        state.Town.Residents[2].Space=18;
        var npc=doors.Actors[3];npc.Phase=DoorPhase.Waiting;npc.Source=new ActorLocation(1,2,2,0);npc.Destination=new ActorLocation(18,2,2,0);
        demand.Prepare(state,doors);check(demand.Required[2],"a pending doorway keeps both sides of its model active");npc.Phase=DoorPhase.Idle;
        var player=doors.Actors[0];player.Phase=DoorPhase.Waiting;player.Source=new ActorLocation(1,2,2,0);player.Destination=new ActorLocation(19,2,2,0);
        demand.Prepare(state,doors);check(demand.Required[3]&&demand.DestinationSpace==19,"a player doorway prefetches the destination before its location commits");
        player.Phase=DoorPhase.Idle;demand.Prepare(state,doors,true);check(demand.Required.All(x=>x),"UV/creation inspection can pin the complete shared set");
        demand.Prepare(state,doors);check(!demand.Required[3],"obsolete destination and debug demand do not become permanent pins");

        state.Space=16;BuildingWorld.Entrance(state,1,out float ex,out float ez);
        state.Town.Residents[1].Space=0;state.Town.Residents[1].PosX=ex+1;state.Town.Residents[1].PosZ=ez-2;
        state.Town.Residents[2].Space=0;state.Town.Residents[2].PosX=ex<Town.Width/2?Town.Width-1:0;state.Town.Residents[2].PosZ=ez<Town.Height/2?Town.Height-1:0;
        demand.Prepare(state,doors,false,0);
        check(demand.Required[1]&&!demand.Required[2],"outdoor destination restoration includes a generous guard without fetching distant hidden species");
        state.Space=0;state.X=ex;state.Z=ez;
        var visibility=new ActorFrameVisibility();var camera=new InteriorCamera();
        for(int species=0;species<6;species++)state.Town.Residents[species].Space=0;
        for(int z=8;z<153;z+=24)for(int x=8;x<153;x+=24){
            state.X=x;state.Z=z;demand.Prepare(state,doors);visibility.Prepare(state,doors,camera,0,TerrainElevation.At(state.Town,x,z));
            for(int actor=1;actor<BuildingWorld.Actors;actor++)check(!visibility.Visible[actor]||demand.Required[state.NpcSpecies(actor-1)],"every drawable outdoor actor is inside residency lookahead");
        }
        demand.Prepare(state,doors);long allocated=GC.GetAllocatedBytesForCurrentThread();
        for(int i=0;i<10000;i++)demand.Prepare(state,doors);
        check(GC.GetAllocatedBytesForCurrentThread()==allocated,"shared-model demand and lookahead are allocation-free");

        var inspection=new GameState(204){HousePlaced=true,Species=0,Space=0,X=20,Z=20};
        Array.Fill(inspection.Town.Tiles,(byte)Terrain.Grass);
        inspection.Town.Tiles[80*Town.Width+80]=(byte)Terrain.Water;inspection.Town.Tiles[81*Town.Width+80]=(byte)Terrain.Water;inspection.Town.NotifyTerrainChanged();
        var inspected=inspection.Town.Residents[1];inspected.Space=0;inspected.PosX=80.5f;inspected.PosZ=86.5f;
        var inspectionDoors=new PortalSystem();
        check(!ModelResidencyDemand.DrawableUsesSpace(inspection,inspectionDoors,1,0),"a distant inspection actor is initially outside the camera");
        WaterInspection.Focus(inspection,1);visibility.Prepare(inspection,inspectionDoors,camera,0,TerrainElevation.At(inspection.Town,inspection.X,inspection.Z));
        check(visibility.Visible[2]&&ModelResidencyDemand.DrawableUsesSpace(inspection,inspectionDoors,1,0),"final camera readiness follows a late water-inspection focus change");

        state.Space=16;state.X=2;state.Z=2;BuildingWorld.Entrance(state,1,out ex,out ez);
        player=doors.Actors[0];player.Phase=DoorPhase.Waiting;player.Source=new ActorLocation(16,2,2,0);player.Destination=new ActorLocation(0,ex,ez+1,0);
        var edge=state.Town.Residents[1];edge.Space=0;bool distinguishesLanding=false;
        for(float z=Math.Max(1,ez-45);z<Math.Min(Town.Height-1,ez+12);z+=.5f)for(float x=Math.Max(1,ex-30);x<Math.Min(Town.Width-1,ex+30);x+=.5f){
            edge.PosX=x;edge.PosZ=z;
            bool indoor=ModelResidencyDemand.DrawableUsesSpace(state,doors,1,0);
            state.Space=0;state.X=ex;state.Z=ez+1;bool landing=ModelResidencyDemand.DrawableUsesSpace(state,doors,1,0);
            state.Z=ez;bool socket=ModelResidencyDemand.DrawableUsesSpace(state,doors,1,0);
            state.Space=16;state.X=2;state.Z=2;
            check(indoor==landing,"door admission uses the exact committed outdoor landing camera");
            distinguishesLanding|=landing!=socket;
        }
        check(distinguishesLanding,"the destination fixture includes actors affected by the one-metre landing offset");
        player.Phase=DoorPhase.Idle;
        state.Space=0;state.X=60;state.Z=60;
        var distant=state.Town.Residents[1];distant.Space=0;
        int beyondOldLimit=0,prefetchOnly=0;
        for(int dz=-65;dz<=65;dz+=2)for(int dx=-65;dx<=65;dx+=2){
            distant.PosX=state.X+dx;distant.PosZ=state.Z+dz;
            float height=TerrainElevation.At(state.Town,state.X,state.Z);
            visibility.Prepare(state,doors,camera,0,height);demand.Prepare(state,doors);
            bool drawable=ModelResidencyDemand.DrawableUsesSpace(state,doors,1,0);
            check(drawable==visibility.Visible[2],"model readiness and drawing share the entire viewport and horizon envelope");
            check(!drawable||demand.Required[1],"every visible silhouette stays resident regardless of ground distance");
            if(drawable&&dx*dx+dz*dz>Town.ScreenTileSize*Town.ScreenTileSize)beyondOldLimit++;
            if(demand.Required[1]&&!drawable)prefetchOnly++;
        }
        check(beyondOldLimit>0&&prefetchOnly>0,"visible actors beyond twenty metres and hidden ARAM prefetch are both exercised");
        distant.PosX=state.X+100;distant.PosZ=state.Z+100;demand.Prepare(state,doors);
        check(!demand.Required[1],"the expanded visible envelope still prunes distant species");
        state.Space=0;state.X=80;state.Z=80;edge.PosX=80;edge.PosZ=80;
        var visual=doors.Actors[2];visual.Phase=DoorPhase.Crossing;visual.Building=1;visual.Tick=14;visual.Source=new ActorLocation(0,80,80,0);visual.Destination=new ActorLocation(16,2,2,0);
        var actual=doors.VisualLocation(state,2);state.X=actual.X;state.Z=actual.Z;
        visibility.Prepare(state,doors,camera,0,TerrainElevation.At(state.Town,state.X,state.Z));
        check(visibility.Visible[2]&&ModelResidencyDemand.DrawableUsesSpace(state,doors,1,0),"readiness uses doorway visual interpolation rather than stale logical coordinates");

        var gated=new GameState(204){HousePlaced=true};BuildingWorld.Entrance(gated,1,out ex,out ez);gated.X=ex;gated.Z=ez;gated.Facing=(float)Math.PI;
        for(int i=0;i<6;i++){gated.Town.Residents[i].Space=0;gated.Town.Residents[i].PosX=100+i;gated.Town.Residents[i].PosZ=100;}
        var portal=new PortalSystem();check(portal.ResourcesReady.All(x=>x)&&portal.Request(gated,0,1),"existing portal users start with rendering admission granted");
        portal.ResourcesReady[0]=false;for(int i=0;i<PortalSystem.MaximumWait*3+1;i++)portal.Tick(gated);
        check(portal.Actors[0].Phase==DoorPhase.Waiting&&portal.Actors[0].Wait==0&&gated.Space==0&&gated.X==ex,"restore work exceeding the traffic timeout stays pending without opening, committing or spending traffic wait");
        portal.ResourcesReady[0]=true;for(int i=0;i<PortalSystem.CommitTick-1;i++)portal.Tick(gated);
        portal.ResourcesReady[0]=false;for(int i=0;i<PortalSystem.MaximumWait*3+1;i++)portal.Tick(gated);
        check(portal.Busy(0)&&portal.Actors[0].Tick==PortalSystem.CommitTick-1&&portal.Actors[0].Wait==0&&gated.Space==0,"lost readiness exceeding the traffic timeout keeps the original atomic commit boundary pending");
        portal.ResourcesReady[0]=true;portal.Tick(gated);
        check(gated.Space==16&&portal.Actors[0].Committed,"successful restoration admits the original destination exactly once");
        var restored=SaveCodec.Decode(SaveCodec.Encode(gated));check(restored.Space==16,"resource admission does not change persistent space semantics");

        var host=new GameState(204){HousePlaced=true,Species=0,Space=1,X=2,Z=2};
        var hostDoors=new PortalSystem();
        host.SetTownVisitors(new[]{
            new SavedVisitor(20,0,new JobIdentity(20,1),"First","Hello!",3,0),
            new SavedVisitor(21,0,new JobIdentity(21,1),"Second","Hi there!",5,0)
        });
        int guestActor=BuildingWorld.Actors-1;
        BuildingWorld.SetLocation(host,guestActor,new ActorLocation(1,2,2,0));
        demand.Prepare(host,hostDoors);
        check(demand.Required[5]&&ModelResidencyDemand.DrawableUsesSpace(host,hostDoors,5,1),"a visitor pins the species from its saved NPC record");
        host.SetTownVisitors(Array.Empty<SavedVisitor>());
        demand.Prepare(host,hostDoors);
        check(!demand.Required[5]&&!ModelResidencyDemand.DrawableUsesSpace(host,hostDoors,5,1),"an unoccupied visitor slot adds no residency demand");
        host.Town.Residents[1].Space=1;host.Town.Residents[1].PosX=2;host.Town.Residents[1].PosZ=2;
        demand.Prepare(host,hostDoors,visibleActors:1);
        check(demand.RequiredActors==1&&demand.Required.Count(x=>x)==1,"a culled room resident cannot trigger package or instance demand");
        demand.Prepare(host,hostDoors,visibleActors:1|4);
        check(demand.Required[1]&&demand.RequiredActors==5,"the final visibility bit requests the exact newly visible actor");
        hostDoors.Actors[0].Phase=DoorPhase.Waiting;hostDoors.Actors[0].Destination=new ActorLocation(1,2,2,0);
        demand.Prepare(host,hostDoors,visibleActors:1);
        check(!demand.Required[1],"a destination room does not speculate on residents that have not passed its draw culling");
        demand.Prepare(host,hostDoors,pinAll:true,visibleActors:1);
        check(demand.Required.All(x=>x),"explicit complete-model inspection still overrides culling");
        check(Enumerable.Range(0,ModelResidencyDemand.SpeciesCount).All(x=>demand.SceneRequired(x)&&demand.Priority(x)==0),"complete-model inspection keeps foreground admission for species outside the current actor roster");
        demand.Prepare(host,hostDoors,pinAll:true);
        check(Enumerable.Range(0,ModelResidencyDemand.SpeciesCount).All(x=>demand.Required[x]&&demand.SceneRequired(x)&&demand.Priority(x)==0),"legacy complete-model demand preserves foreground readiness for every species too");
        demand.Prepare(host,hostDoors,visibleActors:1,imminentActors:1|4,lookaheadActors:1|4|8);
        check(demand.RequiredActors==1&&demand.Required[1]&&demand.Required[2]&&!demand.Required[3],"bounded guard actors request shared packages without creating instance or current-scene demand");
        check(demand.SceneRequired(host.Species)&&!demand.SceneRequired(1)&&demand.Priority(1)==1&&demand.Priority(2)==2,"current, imminent and outer package priorities remain distinct");
        demand.Prepare(host,hostDoors,underMemoryPressure:true,visibleActors:1,imminentActors:1|4,lookaheadActors:1|4|8);
        check(demand.Required[1]&&!demand.Required[2]&&demand.RequiredActors==1,"physical pressure shrinks package lookahead to the existing imminent guard");
        demand.Prepare(host,hostDoors,waitingForHeadroom:true,visibleActors:1,imminentActors:1|4,lookaheadActors:1|4|8);
        check(demand.Required.Count(x=>x)==1&&demand.RequiredActors==1,"an essential headroom wait suppresses both optional guards without hiding current actors");
        demand.Prepare(host,hostDoors,visibleActors:1|4,imminentActors:1|4,lookaheadActors:1|4|8);
        check(demand.RequiredActors==5&&demand.SceneRequired(1)&&demand.Priority(1)==0&&!demand.SceneRequired(2),"crossing the drawable boundary promotes only that exact actor and its shared species");
        allocated=GC.GetAllocatedBytesForCurrentThread();
        for(int i=0;i<10000;i++)demand.Prepare(host,hostDoors,visibleActors:1|4,imminentActors:1|4,lookaheadActors:1|4|8);
        check(GC.GetAllocatedBytesForCurrentThread()==allocated,"visibility-driven package and instance demand is allocation free");
    }
}
