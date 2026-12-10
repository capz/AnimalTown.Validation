using AnimalTown;

internal static class VillagerCollisionChecks
{
    internal static void Run(Action<bool,string> check)
    {
        var s=new GameState(7);Array.Fill(s.Town.Tiles,(byte)Terrain.Grass);Array.Clear(s.Town.Elevation);s.Town.GroundCount=0;
        for(int i=0;i<Town.NpcActorCount;i++)if(s.NpcPresent(i)){var v=s.Town.NpcAt(i);v.Space=24;v.PosX=v.PosZ=5;}
        var npc=s.Town.NpcAt(0);npc.Space=0;npc.PosX=npc.PosZ=50;s.X=45;s.Z=50;
        float radius=VillagerCollision.Separation(s,0,1);
        check(Math.Abs(VillagerCollision.Radius(s,0)*2-VillagerCollision.ModelWidth(s.ActorAppearance(0))*1.8f)<.000001f,"cylinder diameter equals the full rendered model width");
        check(VillagerCollision.Overlap(s,0,1,0,50-radius+.001f,50)&&!VillagerCollision.Overlap(s,0,1,0,50-radius-.001f,50),"pair contact uses the sum of both cylinder radii");
        check(!VillagerCollision.Overlap(s,0,1,0,50+radius*.8f,50+radius*.8f)&&VillagerCollision.Overlap(s,0,1,0,50+radius*.7f,50+radius*.7f),"cylinders allow square corners while blocking points inside the circular footprint");
        check(!VillagerCollision.CanMove(s,0,0,40,50,60,50)&&VillagerCollision.CanMove(s,0,0,40,50+radius+.001f,60,50+radius+.001f),"a swept cylinder cannot tunnel through a villager and allows a separated tangent path");
        check(VillagerCollision.CanMove(s,0,0,49.9f,50,49.8f,50)&&!VillagerCollision.CanMove(s,0,0,49.9f,50,50.2f,50),"overlapping old saves may separate but cannot move deeper through another cylinder");
        check(VillagerCollision.CanMove(s,0,16,40,50,60,50),"villagers in different spaces never collide");
        npc.PosX=50.1f;npc.PosZ=50.5f;s.Town.Elevation[50*Town.Width+50]=TerrainElevation.Block;
        check(!VillagerCollision.Overlap(s,0,1,0,49.9f,50.5f),"cylinder heights let actors on separate terrace levels pass in horizontal projection");
        Array.Clear(s.Town.Elevation);npc.PosX=npc.PosZ=50;s.X=50-radius-.01f;s.Z=50;float start=s.X;
        PlayerMovement.Move(s,0,1,0,0,true,out _,out _);
        check(s.X==start,"outdoor player running stops at a villager cylinder");
        PlayerMovement.Move(s,0,-1,0,0,true,out _,out _);
        check(s.X<start,"player movement can retreat from contact");
        s.X=50;s.Z=50;PlayerMovement.Move(s,0,-1,0,0,false,out _,out _);
        check(s.X<50,"player can walk out of a pre-existing coincident cylinder");
        var selection=new VillagerAppearanceSelection();float old=VillagerCollision.Radius(s,0);
        check(selection.Apply(s,0,16)&&VillagerCollision.Radius(s,0)>old&&new VillagerAppearanceSelection().Current(s,0)==16,"session appearance swaps immediately select their actual model width for physics");
        var restored=SaveCodec.Decode(SaveCodec.Encode(s));
        check(restored.ActorAppearance(0)==VillagerSpecies.Appearance(restored.Species),"session collision overrides do not change saved species or persist into a reload");
        for(int i=0;i<VillagerAppearance.Count;i++)check(VillagerCollision.ModelWidth(i)>0&&VillagerCollision.ModelWidth(i)<2,"all appearance dimensions are bounded and available without loading models");
        for(int i=0;i<1000;i++)VillagerCollision.CanMove(s,0,0,5,5,5.1f,5);
        long before=GC.GetAllocatedBytesForCurrentThread();
        for(int i=0;i<10000;i++)VillagerCollision.CanMove(s,0,0,5,5,5.1f,5);
        check(GC.GetAllocatedBytesForCurrentThread()==before,"steady-state villager cylinder tests allocate no managed memory");
        s.Space=16;npc.PosX=npc.PosZ=80.5f;
        var blocking=s.Town.NpcAt(1);blocking.Space=0;blocking.PosX=81;
        float pair=VillagerCollision.Separation(s,1,2);
        blocking.PosZ=80.5f+(float)Math.Sqrt(pair*pair-.125f);
        var nav=new VillagerNavigation();Array.Fill(nav.Paused,true);nav.Tick(s);nav.Paused[0]=false;
        var doors=new PortalSystem();doors.Actors[2].Phase=DoorPhase.Waiting;
        nav.Target(0,86,80);
        for(int tick=0;tick<450;tick++){
            nav.Tick(s,doors);float dx=npc.PosX-blocking.PosX,dz=npc.PosZ-blocking.PosZ;
            check(dx*dx+dz*dz>=pair*pair-.00001f,"local navigation never clips a cylinder between clear grid endpoints");
        }
        check(npc.PosX>85.5f,"local navigation detours around a busy villager instead of retrying an obstructed grid edge");
        s.Space=16;s.X=3.5f;s.Z=2;
        BuildingWorld.Entrance(s,1,out float doorX,out float doorZ);
        npc.Space=16;npc.PosX=2;npc.PosZ=2.65f;
        blocking.Space=0;blocking.PosX=doorX;blocking.PosZ=doorZ+.8f;
        doors=new PortalSystem();
        check(doors.Request(s,1,1)&&doors.Request(s,2,1),"opposite doorway fixture queues an exiting and entering villager");
        for(int tick=0;tick<300;tick++)doors.Tick(s);
        check(npc.Space==0&&blocking.Space==16,"model-sized cylinders step aside to resolve opposing doorway queues");
    }
}
