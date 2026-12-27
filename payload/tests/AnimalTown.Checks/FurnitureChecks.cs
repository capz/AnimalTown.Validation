using AnimalTown;
using Dolphin.Input;

internal sealed partial class TownGame
{
    internal static void CheckFurniture(Action<bool,string> check)
    {
        GameState Room()
        {
            var s=new GameState(73);
            check(s.PlaceHouse(12,22,false),"Room plot");
            s.HouseTier=2;s.Space=1;s.X=3.5f;s.Z=4.5f;
            Array.Clear(s.Pockets);
            return s;
        }
        void Place(GameState s,int id,int x,int z,int rotation=0)
        {
            s.Pockets[0]=id;
            check(PocketMenu.Perform(s,0,PocketAction.Place,x,z,rotation,s.Space)&&s.Pockets[0]==0,$"Place {id} at {x},{z}");
        }
        // The near cell must remain reachable even for the bedroll's far end.
        var all=Room();
        foreach(var def in Catalog.Items.Where(i=>(i.Flags&ItemFlags.Place)!=0))
        for(int r=0;r<4;r++)
        foreach(var (dx,dz) in new[]{(0,-1),(-1,0),(1,0),(0,1)}){
            all.X=3.5f;all.Z=dz==1?2.5f:3.5f;
            Furniture.Ahead(all,def.Id,r,dx,dz,out int x,out int z);
            Place(all,def.Id,x,z,r);
            check(Furniture.Covers(all.Town.Placed[0],(int)all.X+dx,(int)all.Z+dz)&&
                Furniture.DistanceSquared(def.Id,r,x,z,all.X,all.Z)==1&&Furniture.Facing(all,dx,dz,false)==0,"Grab nearest occupied cell");
            check(Furniture.PickUp(all,dx,dz,out _)&&all.Town.PlacedCount==0&&all.Pockets[0]==def.Id,"B returns the same item");
        }
        var a=Room();
        Place(a,Catalog.BraidedRug,3,3);
        check(BuildingWorld.CanStand(a,1,3.5f,3.5f)&&!a.CanPlace(Catalog.BraidedRug,4,4,0,1,0),"Walk on a rug without stacking rugs");
        Place(a,Furniture.Table,3,3);
        Place(a,Furniture.Lamp,3,3);
        Place(a,Catalog.CampLantern,4,3);
        check(!a.CanPlace(Furniture.Chair,3,3,0,1,0)&&!a.CanPlace(Furniture.Chime,4,3,0,1,0),"Only one small object per surface cell");
        var table=a.Town.Placed[1];var lamp=a.Town.Placed[2];var lantern=a.Town.Placed[3];
        check(Furniture.Adjust(a,0,-1,1,0)&&table.Z==2&&a.Z==3.5f&&lamp.Z==2&&lantern.Z==2,"Push table with both items");
        check(Furniture.Adjust(a,0,-1,-1,0)&&table.Z==3&&a.Z==4.5f&&lamp.Z==3&&lantern.Z==3,"Pull both items back across rug");
        check(Furniture.Adjust(a,0,-1,0,1)&&table.Rotation==1&&table.Z==2&&lamp.Z==2&&lantern.Z==3&&lantern.X==3&&lamp.Rotation==1,"Turn table toward free floor with contents");
        Array.Reverse(a.Town.Placed,0,4);
        foreach(var saved in new[]{SplitSaveCodec.Decode(SplitSaveCodec.Encode(a)),SaveCodec.Decode(SaveCodec.Encode(a))}){
            check(Furniture.SupportHeight(saved.Town,saved.Town.Placed[0])>0&&Furniture.Facing(saved,0,-1,false)==2,"Load surface after its contents");
            check(Furniture.PickUp(saved,0,-1,out _)&&saved.Find(Catalog.CampLantern)>=0,"Take near item first");
            check(Furniture.PickUp(saved,0,-1,out _)&&saved.Find(Furniture.Lamp)>=0,"No floating far item");
            check(Furniture.PickUp(saved,0,-1,out _)&&saved.Find(Furniture.Table)>=0,"Take base after contents");
            check(Furniture.PickUp(saved,0,-1,out _)&&saved.Find(Catalog.BraidedRug)>=0&&saved.Town.PlacedCount==0,"Rug last");
        }
        var b=Room();
        Place(b,Catalog.CampCrate,3,3);Place(b,Furniture.Chime,3,3);
        Place(b,Furniture.Stall,3,2);
        check(!Furniture.Adjust(b,0,-1,1,0)&&b.Z==4.5f&&b.Town.Placed[1].Z==3,"Occupied push is atomic");
        Array.Fill(b.Pockets,1);
        check(!Furniture.PickUp(b,0,-1,out bool full)&&full&&b.Town.PlacedCount==3,"Full pockets leave stack intact");
        Array.Clear(b.Pockets);
        check(Furniture.Adjust(b,0,-1,-1,0)&&b.Town.Placed[1].Z==4&&b.Town.Placed[0].Z==4,"Crate carries chime");
        check(Furniture.PickUp(b,0,-1,out _)&&b.Find(Furniture.Chime)>=0,"Take chime first");
        b.Town.Placed[0].Owner=7;
        check(!Furniture.PickUp(b,0,-1,out _)&&!Furniture.Adjust(b,0,-1,0,1),"Other resident's placement is protected");
        var c=Room();
        Place(c,Furniture.Chair,3,3);
        var npc=c.Town.Residents[0];npc.Space=1;npc.PosX=3.5f;npc.PosZ=2.5f;
        check(!Furniture.Adjust(c,0,-1,1,0),"Do not push onto a neighbour");
        npc.PosZ=5.5f;
        check(!Furniture.Adjust(c,0,-1,-1,0),"Do not pull through a neighbour");
        c.Pockets[0]=Furniture.Chair;
        check(!c.Place(0,3,4,0,1)&&!c.Place(0,3,5,0,1)&&!c.Place(0,3,7,0,1)&&c.Pockets[0]!=0,"Placement protects player, neighbours and door");
        c.X=3.5f;c.Z=1.5f;Place(c,Furniture.Table,3,0);
        check(!Furniture.Adjust(c,0,-1,1,0)&&!Furniture.Adjust(c,0,-1,0,1),"Wall rejects push and turn");
        var g=Room();g.Space=0;g.GardenTier=1;g.Town.GroundCount=0;g.X=13.5f;g.Z=27.5f;
        Place(g,Furniture.Chair,13,26);
        check(!Furniture.Adjust(g,0,-1,1,0)&&Furniture.PickUp(g,0,-1,out _),"Garden fence and mailbox stay clear");
        check(PocketMenu.Perform(g,0,PocketAction.Drop,13,26,0,0)&&g.Pickup(13,26)&&g.Town.GroundCount==0&&!g.Pickup(13,26),"Player drop is never duplicated as a wild find");
        var blocked=Room();
        Place(blocked,Furniture.Table,3,3);
        Place(blocked,Furniture.Chime,4,3);
        Place(blocked,Furniture.Chair,3,5);
        int objectVersion=blocked.Town.ObjectVersion;
        check(!Furniture.Adjust(blocked,0,-1,-1,0)&&blocked.Town.ObjectVersion==objectVersion&&
            blocked.Z==4.5f&&blocked.Town.Placed[0].Z==3&&blocked.Town.Placed[1].Z==3,"Blocked retreat preserves both objects and player");
        var edge=Room();edge.X=7.5f;
        Furniture.Ahead(edge,Furniture.Table,0,0,-1,out int ex,out int ez);
        check(ex==6&&ez==3,"Side-wall placement keeps the near cell in front");
        Place(edge,Furniture.Table,ex,ez);
        check(Furniture.Facing(edge,0,-1,true)==0,"Grab the far end of a table along the wall");
        var play=Room();Place(play,Furniture.Table,3,3);
        var game=new TownGame(play);
        ControllerState Pad(float x,float y)=>new ControllerState(1,(int)ControllerButton.A,0,0,new StickState(x,y),default,0,0);
        check(game.GrabFurniture(),"A grabs table");
        game.Step(Pad(0,1));
        check(play.Z==3.5f&&game.slideTicks>0&&play.Town.Placed[0].Z==2,"Forward slides player and table");
        for(int i=0;i<8;i++)game.Step(Pad(0,0));
        for(int i=0;i<30;i++)game.Step(Pad(1,0));
        check(play.Town.Placed[0].Rotation==1,"Sideways hold turns once until neutral");
        game.Step(Pad(0,0));game.Step(Pad(-1,0));
        check(play.Town.Placed[0].Rotation==0,"Opposite nudge reverses turn");
        game.Step(default);
        check(game.heldFurniture==null,"Release A to let go");
    }
}
