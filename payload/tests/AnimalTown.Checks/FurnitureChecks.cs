using AnimalTown;
using Dolphin.Input;

internal sealed partial class TownGame
{
    private sealed class DecorCard:ISaveStorage
    {
        private readonly Dictionary<string,byte[]> files=new();
        public byte[] Read(string name)=>files[name].ToArray();
        public void Write(string name,byte[] bytes)=>files[name]=bytes.ToArray();
    }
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
            check(s.Place(0,x,z,rotation,s.Space)&&s.Pockets[0]==0,$"Place {id} at {x},{z}");
        }
        var editor=new Decoration();
        var all=Room();
        foreach(var def in Catalog.Items.Where(i=>(i.Flags&ItemFlags.Place)!=0))
        for(int r=0;r<4;r++){
            all.X=3.5f;all.Z=4.5f;all.Pockets[0]=def.Id;
            check(!PocketMenu.HasAction(all,0,1,PocketAction.Place),"No duplicate placement in the local pocket menu");
            check(editor.Begin(all,0,-1)&&editor.Choose(all,0),"Choose furniture");
            for(int i=0;i<r;i++)editor.Turn();
            check(editor.Commit(all)&&all.Town.Placed[0].Rotation==r&&all.Pockets[0]==0,$"Place {def.Id} turn {r} from backpack {editor.Block(all)} count {all.Town.PlacedCount}, rotation {all.Town.Placed[0].Rotation}, pocket {all.Pockets[0]}");
            check(editor.Pack(all)&&all.Town.PlacedCount==0&&all.Pockets[0]==def.Id,"Pack same item");
        }
        // Hosted proposals keep the whole-cell, nearest-edge calculation.
        foreach(var def in Catalog.Items.Where(i=>(i.Flags&ItemFlags.Place)!=0))
        for(int r=0;r<4;r++)
        foreach(var (dx,dz) in new[]{(0,-1),(-1,0),(1,0),(0,1)}){
            all.X=3.5f;all.Z=dz==1?2.5f:3.5f;
            Furniture.Ahead(all,def.Id,r,dx,dz,out int x,out int z);
            Place(all,def.Id,x,z,r);
            check(Furniture.Covers(all.Town.Placed[0],(int)all.X+dx,(int)all.Z+dz)&&
                Furniture.DistanceSquared(def.Id,r,x,z,all.X,all.Z)==1,"Nearest occupied cell");
            check(editor.Begin(all,dx,dz)&&editor.Pack(all),"Pack from any occupied cell");
        }
        var a=Room();
        Place(a,Catalog.BraidedRug,3,3);
        check(BuildingWorld.CanStand(a,1,3.5f,3.5f)&&!a.CanPlace(Catalog.BraidedRug,4,4,0,1,0),"Walk on rug without stacking rugs");
        Place(a,Furniture.Table,3,3);
        Place(a,Furniture.Lamp,3,3);
        Place(a,Catalog.CampLantern,4,3);
        var table=a.Town.Placed[1];var lamp=a.Town.Placed[2];var lantern=a.Town.Placed[3];
        check(editor.Begin(a,0,-1)&&editor.Selected(a)==table,"Front of a stack selects the base");
        editor.Move(0,-1);
        check(editor.Selected(a)==lamp,"Rear half selects the item on top");
        editor.Move(0,1);
        check(editor.Lift(a),"Lift loaded table");
        editor.Move(1,0);
        check(editor.Preview.Left==3.5f&&table.Left==3&&lamp.Left==3,"Moving a draft cannot change town data");
        editor.ToggleGrid();editor.Move(1,0);
        check(editor.Preview.Left==4.5f,"Grid switch changes step without rounding");
        editor.Cancel();
        check(table.Left==3&&lamp.Left==3&&lantern.Left==4&&a.Town.PlacedCount==4,"Cancel retains stack");
        editor.ToggleGrid();editor.Lift(a);editor.Move(1,0);
        check(editor.Commit(a)&&lamp.Left==3.5f&&lantern.Left==4.5f&&a.Town.Placed[0].Left==3,"Move both lamps over a stationary rug");
        for(int i=0;i<4;i++){
            check(editor.Lift(a),"Reselect loaded base");editor.Turn();
            check(editor.Commit(a)&&Furniture.On(lamp,table)&&Furniture.On(lantern,table),"Rotate loaded table");
        }
        check(table.Left==3.5f&&table.Back==3&&lamp.Left==3.5f&&lantern.Left==4.5f&&lamp.Rotation==0,"Four turns restore original offsets");
        check(!BuildingWorld.CanStand(a,1,5.25f,3.5f)&&BuildingWorld.CanStand(a,1,3,3.5f),"Collision follows half tile");
        Decoration.ToggleLight(a);check(Decoration.Dark(a),"Room light turned off");
        a.Space=16;check(!Decoration.Dark(a)&&!editor.Begin(a,0,0),"No editing or light leakage into neighbour's house");
        a.Space=1;
        Array.Reverse(a.Town.Placed,0,4);
        foreach(var saved in new[]{SplitSaveCodec.Decode(SplitSaveCodec.Encode(a)),SaveCodec.Decode(SaveCodec.Encode(a))}){
            check(Decoration.Dark(saved)&&saved.Town.Placed[2].Left==3.5f&&Furniture.SupportHeight(saved.Town,saved.Town.Placed[0])>0,"Load half-tile stack after contents and preserve light");
            check(editor.Begin(saved,0,-1)&&editor.Pack(saved)&&saved.Find(Catalog.CampLantern)>=0,"Take first tabletop item");
            check(editor.Pack(saved)&&saved.Find(Furniture.Lamp)>=0,"No floating far item");
            check(editor.Pack(saved)&&saved.Find(Furniture.Table)>=0,"Take base after contents");
            check(editor.Pack(saved)&&saved.Find(Catalog.BraidedRug)>=0&&saved.Town.PlacedCount==0,"Rug last");
        }
        var card=new DecorCard();var repo=new SaveRepository(card);
        repo.Save(a);Decoration.ToggleLight(a);repo.Save(a);
        var loaded=new SaveRepository(card).Load()!;
        check(!Decoration.Dark(loaded)&&loaded.Town.Placed[2].Left==3.5f,"Incremental save clears the lighting override and keeps the offset");
        Decoration.ToggleLight(loaded);repo.Save(loaded);
        check(Decoration.Dark(new SaveRepository(card).Load()!),"Incremental save of light alone persists");
        var b=Room();
        Place(b,Catalog.CampCrate,3,3);Place(b,Furniture.Chime,3,3);Place(b,Furniture.Stall,3,2);
        editor.Begin(b,0,-1);editor.Lift(b);editor.Move(0,-1);
        check(!editor.Commit(b)&&editor.Carrying&&b.Town.Placed[1].Z==3,"Blocked half step retains draft and leaves stack intact");
        editor.Cancel();Array.Fill(b.Pockets,1);
        check(!editor.Pack(b)&&b.Town.PlacedCount==3,"Full pockets leave stack intact");
        Array.Clear(b.Pockets);editor.Lift(b);editor.Move(1,0);
        check(editor.Commit(b)&&b.Town.Placed[1].Left==3.5f,"Crate carries chime");
        check(editor.Pack(b)&&b.Find(Furniture.Chime)>=0,"Take chime first");
        b.Town.Placed[0].Owner=7;
        check(!editor.Pack(b)&&!editor.Lift(b),"Other resident's placement is protected");
        var c=Room();
        Place(c,Furniture.Chair,3,3);
        var npc=c.Town.Residents[0];npc.Space=1;npc.PosX=3.5f;npc.PosZ=2.5f;
        editor.Begin(c,0,-1);editor.Lift(c);editor.Move(0,-1);
        check(!editor.Commit(c),"Do not place on a neighbour");
        for(int i=0;i<12;i++)editor.Move(0,1);
        check(!editor.Commit(c)&&editor.Block(c)!.Contains("doorway"),"Keep exit clear");
        editor.Cancel();c.Pockets[0]=Furniture.Chair;
        check(editor.Choose(c,0),"Draft a new chair");c.Pockets[0]=Furniture.Table;
        check(!editor.Commit(c)&&c.Town.PlacedCount==1&&c.Pockets[0]==Furniture.Table,"Stale pocket cannot duplicate furniture");
        var garden=Room();garden.Space=0;garden.X=13.5f;garden.Z=23.5f;garden.Pockets[0]=Catalog.CampCrate;garden.Pockets[1]=Furniture.Chair;
        check(editor.Begin(garden,0,1)&&!editor.Choose(garden,0)&&editor.Choose(garden,1)&&editor.Commit(garden),"Garden accepts only outdoor furniture");
        Decoration.ToggleLight(garden);check(!Decoration.Dark(garden),"No garden light override");
        garden.X=1;check(!editor.Begin(garden,0,0),"No remote editing outside plot");

        var play=Room();Place(play,Furniture.Table,3,3);
        var game=new TownGame(play){screen="decorate"};
        check(game.decor.Begin(play,0,-1),"Enter decoration mode");
        void Pad(ControllerButton key=0,float x=0,float y=0,bool held=false)
        {
            game.DecorationInput(new ControllerState(1,(int)key,held?0:(int)key,0,new StickState(x,y),default,0,0));
        }
        Pad(ControllerButton.A);Pad();
        check(play.Town.Placed[0].Rotation==1,"Tap A turns once");
        Pad(ControllerButton.A);Pad(ControllerButton.A,1,0,true);Pad();
        check(play.Town.Placed[0].Left==4&&!game.decor.Carrying,"Drag and release moves half a tile");
        Pad(ControllerButton.DPadLeft);Pad(ControllerButton.A);Pad(ControllerButton.A,1,0,true);Pad(ControllerButton.R|ControllerButton.A);Pad(ControllerButton.B);
        check(!game.decor.HalfTiles&&play.Town.Placed[0].Left==4&&play.Town.Placed[0].Rotation==1,"Cancel also discards rotation");
        Pad(ControllerButton.DPadRight);Pad(ControllerButton.DPadUp);Pad(ControllerButton.Y);
        check(game.decor.HalfTiles&&Decoration.Dark(play)&&play.Town.PlacedCount==0,"Grid, light and pack buttons");
        Pad(ControllerButton.X);Pad(ControllerButton.A);Pad(ControllerButton.A);
        check(!game.decorStock&&play.Town.PlacedCount==1,"Pick and confirm from filtered stock");
        Pad(ControllerButton.DPadDown);
        check(game.screen=="world"&&Decoration.Dark(play),"Done returns to normal play without resetting light");
    }
}
