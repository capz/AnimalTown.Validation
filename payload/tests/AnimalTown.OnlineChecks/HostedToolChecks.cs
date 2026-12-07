using System.Text.Json;
using AnimalTown;
using AnimalTown.Online;

static partial class HostedVisitChecks
{
    const int ToolX=40, PlantZ=12, HoleZ=13, FindZ=14, BuriedZ=15, TreeZ=16, FishZ=17, WildZ=18;

    internal static void PrepareToolTown(GameState state)
    {
        var town=state.Town;
        for(int z=PlantZ;z<=WildZ;z++)
        {
            town.SetTerrain(ToolX-1,z,Terrain.Grass);
            town.SetTerrain(ToolX,z,Terrain.Grass);
        }
        town.SetTerrain(ToolX,FishZ,Terrain.Water);
        var local=TownItemActor.LocalResident(state);
        int wild=Array.FindIndex(town.Ground,0,town.GroundCount,ground=>ground.Kind==3&&Catalog.Has(ground.Item,ItemFlags.Fruit)&&ground.IsGenerated);
        if(!town.AddHostedFind(16,ToolX,FindZ,1)||!TownItemActions.MoveGround(state,state,local,wild,ToolX,WildZ)||
            !town.AddGround(16,ToolX,BuriedZ,1,town.Day)||!town.AddGround(Catalog.PineSapling,ToolX,TreeZ,3,town.Day))
            throw new Exception("Couldn't seed the ordinary and generated ground fixtures.");
    }

    static async Task Tools(Client host,Client guest,string guestName,Func<string,object?,Task<JsonElement>> review,Action<bool,string> check)
    {
        await guest.Snapshot();
        var status=await guest.Command(new(){Kind=OnlineCommandKind.ToolStatus});
        var read=new OnlinePacketReader(status.Extra,0,status.Extra.Length);
        check(status.Status==200&&read.Int()==(int)OnlineToolOutcome.Equipped&&read.Int()==Catalog.Shovel&&
            read.Int()==(1<<Catalog.Shovel|1<<Catalog.Axe|1<<Catalog.FishingRod),"Any host profile's tool history unlocks the tool, independently of the visitor's gear.");
        read.End();
        var locked=await guest.Command(new(){Kind=OnlineCommandKind.EquipTool,Revision=guest.State.InventoryRevision,
            A=Array.IndexOf(guest.State.Pockets,Catalog.BugNet),B=Catalog.BugNet});
        check(locked.Status==403&&locked.Error=="tool-locked-in-town","A guest cannot equip a tool absent from the host town's unlocks.");

        await guest.WalkToPoint(ToolX-.5f,PlantZ+.5f);
        var plant=new OnlineCommand{Kind=OnlineCommandKind.Plant,Revision=guest.State.InventoryRevision,
            Entity=new OnlineId((ulong)guest.State.WorldCursor,0),A=Array.IndexOf(guest.State.Pockets,2),B=2,C=ToolX,D=PlantZ};
        var planted=await guest.Command(plant);
        check(Outcome(planted)==OnlineToolOutcome.Planted&&(await guest.Command(plant)).Extra.SequenceEqual(planted.Extra),
            "A planting retry consumes one item and produces one shared plant.");
        await host.Snapshot();
        check(host.State.World!.Town.FindGround(ToolX,PlantZ,2)>=0,"The host receives the guest's planting in the public town.");
        await guest.Snapshot();
        await guest.WalkToPoint(ToolX-.5f,HoleZ+.5f);
        check(Outcome(await Use(HoleZ,0,-1))==OnlineToolOutcome.Dug,"Shovel creates an empty hole.");
        check((await Use(HoleZ,16,1)).Error=="tool-target-changed","The same item and kind cannot stand in for a newer ground snapshot.");
        await guest.Snapshot();
        check(Outcome(await Use(HoleZ,16,1))==OnlineToolOutcome.Filled,"Shovel fills the hole without yielding a fossil.");
        await guest.Snapshot();
        await guest.WalkToPoint(ToolX-.5f,FindZ+.5f);
        var collect=ToolCommand(FindZ,16,1);
        var found=await guest.Command(collect);
        check(Outcome(found)==OnlineToolOutcome.Collected&&(await guest.Command(collect)).Extra.SequenceEqual(found.Extra),
            "A generated find transfers to the visitor exactly once across a retry.");
        await guest.Snapshot();
        await guest.WalkToPoint(ToolX-.5f,BuriedZ+.5f);
        check(Outcome(await Use(BuriedZ,16,1))==OnlineToolOutcome.SentToKoban,
            "A similar buried player possession remains in the host town.");
        await guest.Snapshot();
        await guest.WalkToPoint(ToolX-.5f,WildZ+.5f);
        var wild=guest.State.World!.Town.Ground[guest.State.World.Town.FindGround(ToolX,WildZ,3)];
        check(Outcome(await Use(WildZ,wild.Item,3))==OnlineToolOutcome.Collected,"Wild fruit is granted directly to a visiting player's pockets.");
        await guest.Snapshot();
        var rod=await guest.Command(new(){Kind=OnlineCommandKind.EquipTool,Revision=guest.State.InventoryRevision,
            A=Array.IndexOf(guest.State.Pockets,Catalog.FishingRod),B=Catalog.FishingRod});
        check(Outcome(rod)==OnlineToolOutcome.Equipped,"A visitor can use a rod another resident unlocked.");
        await guest.Snapshot();
        await guest.WalkToPoint(ToolX-.5f,FishZ+.5f);
        check(Outcome(await Use(FishZ,0,-1,Catalog.FishingRod))==OnlineToolOutcome.Collected,"Fishing beside water grants a portable catch.");
        await guest.Snapshot();
        var equip=await guest.Command(new(){Kind=OnlineCommandKind.EquipTool,Revision=guest.State.InventoryRevision,
            A=Array.IndexOf(guest.State.Pockets,Catalog.Axe),B=Catalog.Axe});
        check(Outcome(equip)==OnlineToolOutcome.Equipped,"A tool unlocked by the host's second profile equips normally.");
        await guest.Snapshot();
        await guest.WalkToPoint(ToolX-.5f,TreeZ+.5f);
        check(Outcome(await Use(TreeZ,Catalog.PineSapling,3,Catalog.Axe))==OnlineToolOutcome.RemovalRequested,
            "An axe queues an authenticated request for the host.");
        await host.Snapshot();
        check(host.State.World!.Town.FindGround(ToolX,TreeZ,3)>=0,"The shared world still shows the tree before review.");
        var begun=await host.Command(new(){Kind=OnlineCommandKind.ReviewBegin});
        check(begun.Status==200,"A pending tool edit can open the same review lease as a placement.");
        string lease=OnlineIdentifiers.Format(new OnlinePacketReader(begun.Extra,0,begun.Extra.Length).Id());
        while(host.State.NeedsSnapshot)await host.Receive();
        var row=(await review(lease+"/ground",null)).GetProperty("entry");
        check(row.GetProperty("villager").GetString()==guestName,"Ground review displays the requesting guest's account name.");
        check(row.GetProperty("available").GetBoolean()&&row.GetProperty("x").GetInt32()==ToolX&&
            row.GetProperty("z").GetInt32()==TreeZ&&row.GetProperty("item").GetInt32()==Catalog.PineSapling,
            "The leased review returns the exact original object's location and species.");
        var decision=new{id=Guid.NewGuid(),removal=row.GetProperty("id").GetGuid(),approve=true};
        check((await review(lease+"/ground/ops",decision)).GetProperty("approved").GetBoolean()&&
            (await review(lease+"/ground/ops",decision)).GetProperty("approved").GetBoolean(),"An approval is durable and idempotent.");
        check((await host.Command(new(){Kind=OnlineCommandKind.ReviewEnd,Entity=OnlineIdentifiers.Parse(lease)})).Status==200,
            "The owner resumes shared gameplay after applying the review.");
        await host.Snapshot();
        check(host.State.World!.Town.FindGround(ToolX,TreeZ)<0&&host.State.World.Town.FindGround(ToolX,PlantZ,2)>=0,
            "Approval removes only the reviewed tree and preserves the other shared edit.");
        await guest.Snapshot();
        check(guest.State.Pockets.Count(item=>item==16)==1,"Only the generated find reaches the guest's pockets.");

        OnlineCommand ToolCommand(int z,int item,int kind,int tool=Catalog.Shovel)=>new(){Kind=OnlineCommandKind.UseTool,
            Revision=guest.State.InventoryRevision,Entity=new OnlineId((ulong)guest.State.WorldCursor,0),A=tool,C=ToolX,D=z,E=item,F=kind};
        Task<Reply> Use(int z,int item,int kind,int tool=Catalog.Shovel)=>guest.Command(ToolCommand(z,item,kind,tool));
        static OnlineToolOutcome Outcome(Reply reply)=>reply.Status==200?(OnlineToolOutcome)new OnlinePacketReader(reply.Extra,0,reply.Extra.Length).Int():
            throw new Exception("Hosted tool operation failed: "+reply.Status+" "+reply.Error);
    }
}
