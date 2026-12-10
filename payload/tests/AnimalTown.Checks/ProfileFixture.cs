using AnimalTown;
using System.Text.Json;

internal static class ProfileFixture
{
    private sealed class Storage : ISaveStorage
    {
        internal readonly Dictionary<string,byte[]> Files=new();
        public byte[] Read(string name)=>Files[name];
        public void Write(string name,byte[] data)=>Files[name]=(byte[])data.Clone();
    }
    internal static void Write(string output,bool money=false,bool shop=false,int shopTier=0,bool chat=false,bool collision=false,bool automaticRun=false,bool textureStreaming=false)
    {
        Directory.CreateDirectory(output);var s=new GameState(7319);
        if(shop)s.Town.Spending=shopTier==2?100000:shopTier==1?25000:0;
        s.Rollover(21014,2027*12+7);
        string[] names={"Ari","Bram","Cleo","Dune"};
        for(int slot=0;slot<4;slot++){
            s.SelectProfile(slot);s.Name=names[slot];s.Species=slot;s.Wallet=1001+slot*100;s.Savings=5000+slot*100;s.HouseTier=1;
            bool placed=false;for(int z=20;z<Town.Height-13&&!placed;z++)for(int x=4;x<Town.Width-15&&!placed;x++)placed=s.PlaceHouse(x,z,false);
            if(!placed)throw new Exception("Fixture town has no spare home plot");
            for(int i=s.Town.GroundCount-1;i>=0;i--){var g=s.Town.Ground[i];if(g.X>=s.Town.HouseX&&g.X<s.Town.HouseX+15&&g.Z>=s.Town.HouseZ&&g.Z<s.Town.HouseZ+13)s.Town.RemoveGround(i);}
            s.Pockets[1]=10;if(!s.Place(1,1,1,0,BuildingWorld.PlayerRoom(slot)))throw new Exception("Fixture furnishing failed");
        }
        s.SelectProfile(0);s.Space=0;s.MoveToHouseEntrance();
        if(money){s.Pockets[0]=Catalog.Acorns1000;s.Pockets[1]=Catalog.Acorns10000;s.Pockets[2]=Catalog.LegacyAcorns50000;s.Wallet=GameState.WalletLimit-1000;for(int id=22;id<=24;id++)s.Owned[id]=1;}
        if(shop){
            s.SelectProfile(1);s.Pockets[0]=25;if(!s.Town.Shop.List(s,0,0,1800))throw new Exception("Shop guest-seller fixture failed");
            s.SelectProfile(0);Array.Clear(s.Pockets);s.Wallet=20000;s.Pockets[0]=11;
            if(!s.Town.Shop.List(s,1,0,2500))throw new Exception("Shop seller fixture failed");
            s.Space=0;BuildingWorld.Entrance(s,7,out s.X,out s.Z);s.Facing=(float)Math.PI;
            for(int i=0;i<6;i++)s.Town.Residents[i].Dwell=36000;
            var npc=s.Town.Residents[0];npc.Space=TownShop.Room;npc.PosX=4;npc.PosZ=7;npc.JourneyPhase=2;npc.Dwell=1;s.Town.Shop.NpcTarget[0]=0;
        }
        if(chat){
            s.Space=BuildingWorld.PlayerRoom(0);s.X=3;s.Z=5;s.Facing=(float)Math.PI;
            var npc=s.Town.Residents[0];npc.Name="Rowan";npc.Space=s.Space;npc.PosX=4.5f;npc.PosZ=3.5f;npc.JourneyPhase=3;npc.Dwell=36000;
            if(!BuildingWorld.CanStand(s,s.Space,s.X,s.Z)||!BuildingWorld.CanStand(s,s.Space,npc.PosX,npc.PosZ))throw new Exception("Chat fixture positions must be clear");
        }
        if(collision){
            s.Space=BuildingWorld.PlayerRoom(0);s.X=1;s.Z=3.5f;s.Facing=1.5707964f;
            foreach(var resident in s.Town.Residents){resident.Space=TownShop.Room;resident.JourneyPhase=3;resident.Dwell=36000;}
            var npc=s.Town.Residents[0];npc.Space=s.Space;npc.PosX=3;npc.PosZ=3.5f;npc.JourneyPhase=3;npc.Dwell=36000;
            if(!BuildingWorld.CanStand(s,s.Space,s.X,s.Z,0,true)||!BuildingWorld.CanStand(s,s.Space,npc.PosX,npc.PosZ,1,true))throw new Exception("Collision fixture must begin with clear separated cylinders");
        }
        if(automaticRun){
            s.Space=0;s.X=45.5f;s.Z=80.5f;
            Array.Fill(s.Town.Tiles,(byte)Terrain.Grass);Array.Clear(s.Town.Elevation);s.Town.GroundCount=s.Town.PlacedCount=0;
            foreach(var resident in s.Town.Residents){resident.Space=TownShop.Room;resident.JourneyPhase=3;resident.Dwell=36000;}
            if(!s.CanWalk(s.X,s.Z,0))throw new Exception("Automatic-run fixture needs a clear outdoor lane");
        }
        if(textureStreaming){
            Array.Fill(s.Town.Tiles,(byte)Terrain.Grass);Array.Clear(s.Town.Elevation);s.Town.GroundCount=s.Town.PlacedCount=0;
            for(int profile=0;profile<4;profile++){s.SelectProfile(profile);s.Town.HouseX=3+profile*16;s.Town.HouseZ=8;}
            s.SelectProfile(0);s.Space=0;s.X=46.5f;s.Z=90.5f;
            for(int i=0;i<6;i++){
                var resident=s.Town.Residents[i];resident.HomeX=4+i*6;resident.HomeZ=8;
                resident.Space=TownShop.Room;resident.JourneyPhase=3;resident.Dwell=36000;
            }
            s.Town.Residents[1].HomeX=42;s.Town.Residents[1].HomeZ=63;
            BuildingWorld.SetLocation(s,2,new ActorLocation(0,46.5f,64.5f,0));
            var visibility=new ActorFrameVisibility();visibility.Prepare(s,new PortalSystem(),new InteriorCamera(),0,0);
            if(!visibility.Visible[2]||s.NpcSpecies(1)==s.Species||!s.CanWalk(s.X,s.Z,0))throw new Exception("Texture fixture needs an independently shared distant villager and a clear lane");
            Console.WriteLine("Texture fixture: distant actor species "+s.NpcSpecies(1)+", visible "+visibility.Visible[2]);
        }
        var disk=new Storage();var repository=new SaveRepository(disk);repository.Save(s);repository.Save(s);
        foreach(var file in disk.Files)File.WriteAllBytes(Path.Combine(output,file.Key),file.Value);
        File.WriteAllText(Path.Combine(output,"fixture.json"),JsonSerializer.Serialize(new{seed=s.Town.Seed,sequence=s.Sequence,names,files=disk.Files.Keys},new JsonSerializerOptions{WriteIndented=true}));
        Console.WriteLine("Disposable four-profile fixture: "+Path.GetFullPath(output));
    }
    internal static void CollisionReport(string directory,string output)
    {
        var storage=new Storage();foreach(string file in Directory.GetFiles(directory))if(SplitSaveCodec.IsFile(Path.GetFileName(file)))storage.Files[Path.GetFileName(file)]=File.ReadAllBytes(file);
        var state=new SaveRepository(storage).Load()??throw new InvalidDataException("Collision capture has no committed town");
        var npc=state.Town.NpcAt(0);float dx=state.X-npc.PosX,dz=state.Z-npc.PosZ;
        File.WriteAllText(output,JsonSerializer.Serialize(new{state.Sequence,space=state.Space,x=state.X,z=state.Z,npcSpace=npc.Space,npcX=npc.PosX,npcZ=npc.PosZ,
            separation=VillagerCollision.Separation(state,0,1),distance=Math.Sqrt(dx*dx+dz*dz)},new JsonSerializerOptions{WriteIndented=true}));
    }
}
