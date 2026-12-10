using AnimalTown;
using Dolphin.Input;

internal static class AutomaticRunChecks
{
    private static ControllerState Pad(float x=1,float y=0,int buttons=0)=>new ControllerState(1,buttons,0,0,new StickState(x,y),default,0,0);
    private static TownGame Game(int space=0)
    {
        var state=new GameState(7319){X=60.5f,Z=80.5f,HousePlaced=true,Space=space};
        Array.Fill(state.Town.Tiles,(byte)Terrain.Grass);Array.Clear(state.Town.Elevation);state.Town.GroundCount=state.Town.PlacedCount=0;
        for(int i=0;i<Town.NpcActorCount;i++)if(state.NpcPresent(i)){var v=state.Town.NpcAt(i);v.Space=TownShop.Room;v.JourneyPhase=3;v.Dwell=36000;}
        if(space!=0){state.X=1.5f;state.Z=1.5f;}
        return new TownGame(state);
    }
    private static void Warm(TownGame game){for(int i=0;i<90;i++)game.Step(Pad());}
    internal static void Run(Action<bool,string> check)
    {
        check(TownGame.AutomaticRunTicks==90,"three seconds is ninety 30 Hz movement updates");
        var game=Game();float first=game.state.X;
        for(int tick=0;tick<90;tick++){
            game.Step(Pad());check(!game.playerRunning&&game.moveClip==0,"the complete first three seconds use walking speed and animation");
        }
        check(Math.Abs(game.state.X-first-90*PlayerMovement.WalkStep)<.0006f,"three seconds of walking travel the existing walking distance");
        float before=game.state.X;game.Step(Pad());
        check(game.playerRunning&&game.moveClip==1&&game.animationClock.Clip(0)==1&&Math.Abs(game.state.X-before-PlayerMovement.RunStep)<.00001f,"the following movement step uses B-run speed, animation and running state");
        for(int tick=0;tick<30;tick++){before=game.state.X;game.Step(Pad(-1));check(game.playerRunning&&Math.Abs(before-game.state.X-PlayerMovement.RunStep)<.00001f,"direction changes preserve uninterrupted running");}
        game.Step(default);before=game.state.X;game.Step(Pad());
        check(!game.playerRunning&&Math.Abs(game.state.X-before-PlayerMovement.WalkStep)<.00001f,"releasing movement resets to walking");
        game=Game();before=game.state.X;game.Step(Pad(buttons:(int)ControllerButton.B));
        check(game.playerRunning&&Math.Abs(game.state.X-before-PlayerMovement.RunStep)<.00001f,"manual B runs immediately before the automatic threshold");
        game.Step(Pad());check(!game.playerRunning,"releasing an early manual B run restores walking before the threshold");
        game=Game();for(int i=0;i<90;i++)game.Step(Pad(.5f));before=game.state.X;game.Step(Pad(.5f));
        check(game.playerRunning&&Math.Abs(game.state.X-before-PlayerMovement.RunStep*.5f)<.00001f,"automatic running preserves proportional analog speed");
        foreach(string screen in new[]{"menu","dialogue","map",ChatEntry.Screen}){
            game=Game();Warm(game);game.screen=screen;game.Step(Pad());game.screen="world";game.Step(Pad());
            check(!game.playerRunning&&game.moveClip==0,"UI focus resets the continuous movement timer: "+screen);
        }
        game=Game();Warm(game);game.resourcesReady=false;game.Step(Pad());game.resourcesReady=true;game.Step(Pad());
        check(!game.playerRunning,"initial/resource loading resets automatic running");
        game=Game();Warm(game);game.terrain.Ready=false;game.Step(Pad());game.terrain.Ready=true;game.Step(Pad());
        check(!game.playerRunning,"terrain loading resets automatic running");
        game=Game();Warm(game);game.Step(Pad(buttons:(int)(ControllerButton.L|ControllerButton.R)));game.Step(Pad());
        check(!game.playerRunning,"debug chords do not charge or preserve the walking timer");
        game=Game();Warm(game);game.state.X=30.99f;game.state.Z=80.5f;game.state.Town.SetTerrain(31,80,Terrain.Water);game.Step(Pad());
        check(!game.playerRunning,"fully blocked input does not count as continued movement");
        game.state.Town.SetTerrain(31,80,Terrain.Grass);before=game.state.X;game.Step(Pad());
        check(!game.playerRunning&&Math.Abs(game.state.X-before-PlayerMovement.WalkStep)<.00001f,"clearing an obstruction starts a fresh walk");
        game=Game(1);int[] directions={2,4,1,8};
        for(int tick=0;tick<90;tick++)game.Step(Pad(0,0,directions[tick/20%4]));
        before=game.state.X;game.Step(Pad(0,0,2));
        check(game.playerRunning&&game.moveClip==1&&Math.Abs(game.state.X-before-PlayerMovement.RunStep)<.00001f,"indoor D-pad movement and turns share the three-second transition");
        game=Game();Warm(game);BuildingWorld.Entrance(game.state,1,out game.state.X,out game.state.Z);
        check(game.villagers.Doors.Request(game.state,0,1),"automatic-run doorway fixture queues a valid transition");
        for(int i=0;i<PortalSystem.Duration+2;i++)game.Step(default);
        game.Step(Pad(-1));check(!game.playerRunning,"scripted doorway movement does not carry an automatic running streak into the next room");
    }
}
