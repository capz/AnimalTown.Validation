using AnimalTown;

internal static class SnowEdgeAllocationChecks
{
    internal static void Run(Action<bool,string> check)
    {
        var state=new GameState(831);var town=state.Town;
        Array.Fill(town.Tiles,(byte)Terrain.Grass);Array.Clear(town.Elevation);town.Paths.Clear();
        town.Traffic.SetWinter(true);
        // Every alternate cell is bare ground: exercise four ramp sides and
        // their corner caps within one ordinary 8 m archive page.
        for(int z=32;z<40;z++)for(int x=32;x<40;x++)if((x+z)%2==0)town.Tiles[z*Town.Width+x]=(byte)Terrain.Camp;
        var floor=new byte[FloorStrips.Records];
        void Put(int at,int value){for(int b=0;b<4;b++)floor[at+b]=(byte)((uint)value>>(b*8));}
        for(int surface=0;surface<TerrainTiles.SurfaceCount;surface++){Put(20+surface*20,1);Put(24+surface*20,surface);}
        var coverage=new SnowEdges();coverage.Prepare(state,floor,1);
        var memory=new VisualMemoryPressure();memory.Observe(8*1024*1024,0,0,0);
        Action<int> completed=memory.Complete;
        var edges=new SnowEdgeRenderer();edges.Begin();edges.Include(32,32,8);
        check(edges.Prepare(state,coverage,memory,completed)&&edges.HasGeometry&&GraphicsMemory.Bytes>0,
            "a checkerboard page fits the bounded ramp and corner staging/index budgets");
        memory.Observe(8*1024*1024-GraphicsMemory.Bytes,0,0,1);
        int uploads=NativeFrame.Uploads,allocations=GraphicsMemory.Allocations;long before=GC.GetAllocatedBytesForCurrentThread();
        for(int i=0;i<100;i++){edges.Begin();edges.Include(32,32,8);check(edges.Prepare(state,coverage,memory,completed)&&edges.HasGeometry,"cached ramp pages keep their mask demand on stationary frames");}
        check(NativeFrame.Uploads==uploads&&GraphicsMemory.Allocations==allocations&&GC.GetAllocatedBytesForCurrentThread()==before,
            "stationary ramp pages neither rebuild nor allocate managed/native storage");
        town.Tiles[70*Town.Width+70]=(byte)Terrain.Camp;town.NotifyTerrainChanged();coverage.Prepare(state,floor,1);
        check(edges.Prepare(state,coverage,memory,completed)&&NativeFrame.Uploads==uploads,
            "a coverage edit outside the page preserves its unchanged indexed mesh");
        town.Tiles[34*Town.Width+34]=(byte)Terrain.Grass;town.NotifyTerrainChanged();coverage.Prepare(state,floor,1);
        check(edges.Prepare(state,coverage,memory,completed)&&NativeFrame.Uploads>uploads,
            "a local coverage edit refreshes the ramp mesh");
        memory.Observe(8*1024*1024-GraphicsMemory.Bytes,0,0,2);
        edges.Begin();check(edges.Prepare(state,coverage,memory,completed)&&!edges.HasGeometry&&GraphicsMemory.Bytes==0,
            "departed ramp pages release their meshes before admitting replacements");
        edges.Dispose();check(GraphicsMemory.Bytes==0,"winter ramp teardown returns every native allocation once");
        Guard(check,state,floor,memory);
        LookupReuse(check,state,floor,memory);
    }
    private static void LookupReuse(Action<bool,string> check,GameState state,byte[] floor,VisualMemoryPressure memory)
    {
        var coverage=new SnowEdges();coverage.Prepare(state,floor,1);
        var edges=new SnowEdgeRenderer();Action<int> completed=memory.Complete;
        int columns=Town.Width/8,pages=columns*(Town.Height/8),count=Math.Min(256,pages*2);
        void Include(int offset,bool reverse){
            edges.Begin();
            for(int i=0;i<count;i++){
                int n=(offset+(reverse?count-1-i:i))%(pages*2),page=n/2;
                edges.Include(page%columns*8,page/columns*8,(n&1)==0?8:4,false,i+1);
            }
        }
        memory.Observe(0,0,0,Dolphin.Timing.Clock.Timestamp);
        for(int phase=0;phase<8;phase++){
            Include(phase*37,false);check(edges.Prepare(state,coverage,memory,completed),"unadmitted snow page replacement leaves current terrain ready");
            long before=GC.GetAllocatedBytesForCurrentThread();
            for(int repeat=0;repeat<20;repeat++){Include(phase*37,(repeat&1)!=0);edges.Prepare(state,coverage,memory,completed);}
            check(GC.GetAllocatedBytesForCurrentThread()==before&&GraphicsMemory.Bytes==0,
                "the full snow page index reuses collided/mixed-height pages through sorting and retirement without allocation");
        }
        edges.Dispose();check(GraphicsMemory.Bytes==0,"snow lookup teardown retains no native page ownership");
    }
    private static void Guard(Action<bool,string> check,GameState state,byte[] floor,VisualMemoryPressure memory)
    {
        var town=state.Town;
        for(int z=32;z<80;z++)for(int x=32;x<80;x++)town.Tiles[z*Town.Width+x]=(byte)((x+z)%2==0?Terrain.Camp:Terrain.Grass);
        town.NotifyTerrainChanged();var coverage=new SnowEdges();coverage.Prepare(state,floor,1);
        var edges=new SnowEdgeRenderer();edges.Begin();edges.Include(32,32,8,false,1);
        Action<int> completed=memory.Complete;
        memory.Observe(0,0,0,Dolphin.Timing.Clock.Timestamp);
        check(edges.Prepare(state,coverage,memory,completed)&&GraphicsMemory.Bytes==0&&!edges.HasGeometry,
            "unadmitted snow lookahead never blocks current terrain or creates a native owner");
        memory.Observe(8*1024*1024,0,0,Dolphin.Timing.Clock.Timestamp);
        check(edges.Prepare(state,coverage,memory,completed,Dolphin.Timing.Clock.Timestamp)&&GraphicsMemory.Bytes==0,
            "an expired shared deadline starts no snow guard stage");
        int firstUploads=NativeFrame.Uploads;
        check(edges.Prepare(state,coverage,memory,completed,Dolphin.Timing.Clock.Timestamp,200)&&NativeFrame.Uploads==firstUploads+1&&!edges.HasGeometry,
            "a dedicated snow guard grant survives exhausted earlier work and prewarms one offscreen mesh");
        for(int frame=0;frame<50;frame++){
            edges.Begin();int priority=1;
            for(int z=32;z<80;z+=8)for(int x=32;x<80;x+=8)edges.Include(x,z,8,false,priority++);
            memory.Observe(8*1024*1024-GraphicsMemory.Bytes,0,0,Dolphin.Timing.Clock.Timestamp);
            int uploads=NativeFrame.Uploads;
            check(edges.Prepare(state,coverage,memory,completed)&&NativeFrame.Uploads-uploads<=1,
                "snow guard uploads at most one mesh per opportunity");
            check(GraphicsMemory.Bytes<=SnowEdgeRenderer.GuardBytes&&!edges.HasGeometry,
                "dense snow lookahead stays within 64 KiB without requesting a visible mask");
            var renderer=new Dolphin.Graphics.Renderer();edges.Draw(renderer,new Dolphin.Graphics.Transform());
            check(renderer.Draws==0,"prepared offscreen snow edges issue no draw calls");
        }
        int allocations=GraphicsMemory.Allocations,updates=NativeFrame.Uploads;
        edges.Begin();edges.Include(32,32,8);
        memory.Observe(0,0,0,Dolphin.Timing.Clock.Timestamp);
        check(edges.Prepare(state,coverage,memory,completed)&&edges.HasGeometry&&NativeFrame.Uploads==updates&&GraphicsMemory.Allocations==allocations,
            "entering a prewarmed snow page needs no allocation even with zero free headroom");
        var visible=new Dolphin.Graphics.Renderer();edges.Draw(visible,new Dolphin.Graphics.Transform());
        check(visible.Draws==1,"the prepared page draws exactly when it becomes visible");
        edges.Dispose();check(GraphicsMemory.Bytes==0,"guard retirement returns every derived native mesh");
    }
}
