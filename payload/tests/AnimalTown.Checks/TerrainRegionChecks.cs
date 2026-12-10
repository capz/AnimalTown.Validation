using AnimalTown;
using Dolphin.Timing;

internal static class TerrainRegionChecks
{
    internal static void Run(Action<bool,string> check)
    {
        EntryIndex(check);
        var state=new GameState(91){X=31,Z=51};var owner=new TerrainRenderer();
        var archive=new TerrainArchive{Regional=true};var strips=new FloorStrips(64);var data=Array.Empty<byte>();
        archive.Reset();
        check(archive.Ready&&NativeTerrain.AramBytes==0,"regional initialization reserves no whole-town ARAM payload");
        void Pump(bool startup=false){
            archive.Prepare(state.X,state.Z,owner.Rows);
            archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+(startup?12000:500),startup?256:64);
            archive.PrepareAsync(state.X,state.Z,owner.Rows,Clock.Timestamp+500);
        }
        for(int frame=0;frame<10000&&!archive.InitialReady;frame++){Pump(true);Clock.Timestamp+=16667;}
        check(archive.InitialReady&&archive.RegionsBuilt>0&&archive.RegionsBuilt<TerrainArchivePlan.Count/3,"initial play prepares only the view and nearby margin, not the full map");
        check(NativeTerrain.BoundViews==Math.Min(256,archive.GuardCount*2)&&NativeTerrain.CacheBytes==1024*1024,
            "the movement margin uses otherwise idle fixed view slots without increasing the one-MiB cache");
        int prepared=archive.RegionsBuilt,steps=archive.RegionWorkSteps;
        long allocated=GC.GetAllocatedBytesForCurrentThread();
        for(int i=0;i<1000;i++)Pump();
        check(archive.RegionsBuilt==prepared&&archive.RegionWorkSteps==steps&&GC.GetAllocatedBytesForCurrentThread()==allocated,"stationary regional terrain performs no construction or managed allocation");
        foreach(int delay in new[]{2,8,16}){
            NativeTerrain.PollsPerTransfer=delay;NativeTerrain.WritePolls=delay;
            for(int frame=0;frame<1200;frame++){
                int direction=(frame/120)%4;
                state.X=Math.Clamp(state.X+(direction==0?PlayerMovement.RunStep:direction==2?-PlayerMovement.RunStep:0),4,Town.Width-4);
                state.Z=Math.Clamp(state.Z+(direction==1?PlayerMovement.RunStep:direction==3?-PlayerMovement.RunStep:0),4,Town.Height-4);
                Pump();Pump();Pump();
                check(archive.Presentable,"regional preparation stays ahead of ordinary running at write/read delay "+delay+" frame "+frame);
                check(NativeTerrain.ResidentRegions<=192,"long regional travel cannot grow archive ownership past its region cap");
                Clock.Timestamp+=33333;
            }
        }
        check(archive.RegionsEvicted>0&&archive.RegionsBuilt<TerrainArchivePlan.Count,"long travel recycles cold regions without baking the whole town");
        check(NativeTerrain.BindCalls==0,"regional travel never calls blocking terrain binding");
        check(archive.Suspend()&&archive.CacheSuspended,"regional archive can release its MEM1 cache while preserving prepared regions");
        for(int frame=0;frame<10000&&!archive.InitialReady;frame++){Pump(true);Clock.Timestamp+=16667;}
        check(archive.InitialReady,"the existing regional window resumes without a whole-town bake");
        while(!archive.TryDispose()){}
        check(NativeTerrain.CacheBytes==0&&NativeTerrain.AramBytes==0,"regional teardown drains transfers and returns both memory tiers");
        NativeTerrain.PollsPerTransfer=NativeTerrain.WritePolls=2;
        MemoryAdmission(check,state,owner,strips,data);
        GuardPriority(check,owner,strips,data);
        GuardPreemption(check,false);
        GuardPreemption(check,true);
        ResidencyGrantOrder(check);
        ResidencyCallerBudget(check);
        PriorityOracle(check,owner.Rows);
        Console.WriteLine("Regional terrain: partial startup, stationary reuse, bounded archive, delayed construction/DMA running coverage and cold resume passed");
    }
    private static void ResidencyGrantOrder(Action<bool,string> check)
    {
        var state=new GameState(91){X=31,Z=51};var owner=new TerrainRenderer();
        var archive=new TerrainArchive{Regional=true};var strips=new FloorStrips(64);var data=Array.Empty<byte>();
        int previousBindCost=NativeTerrain.BindStepCostUs,previousStageCost=TerrainSection.StageCostUs;
        archive.Reset();owner.ConfigureArchiveResidency(archive,state,strips,data);
        try{
            for(int frame=0;frame<10000&&!archive.InitialReady;frame++){
                archive.Prepare(state.X,state.Z,owner.Rows);
                archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+12000,256);
                archive.PrepareAsync(state.X,state.Z,owner.Rows,Clock.Timestamp+500);Clock.Timestamp+=16667;
            }
            check(archive.InitialReady,"residency grant order starts with complete nearby terrain");
            check(archive.Suspend(),"the grant fixture starts a cold cache with retained prepared regions");
            state.X+=2;archive.Prepare(state.X,state.Z,owner.Rows);
            archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+1000,1);
            // Warm the actual owner method without doing work. Generation and
            // the pending DMA now compete for the same unchanged 500us grant.
            owner.PrepareOutdoorResidency(state.X,state.Z,Clock.Timestamp);
            NativeTerrain.BindStepCostUs=600;TerrainSection.StageCostUs=600;
            int steps=archive.RegionWorkSteps,polls=NativeTerrain.StepCalls,cache=NativeTerrain.CacheBytes,views=NativeTerrain.CreatedViews,aram=NativeTerrain.AramBytes;
            long allocated=GC.GetAllocatedBytesForCurrentThread(),start=Clock.Timestamp;
            owner.PrepareOutdoorResidency(state.X,state.Z,start+500,generationFirst:false);
            check(NativeTerrain.StepCalls==polls+1&&archive.RegionWorkSteps==steps&&Clock.Timestamp==start+600,
                "a DMA-first residency opportunity can exhaust its grant before regional generation runs");
            check(GC.GetAllocatedBytesForCurrentThread()==allocated,"the DMA-first residency opportunity allocates no managed state");
            polls=NativeTerrain.StepCalls;steps=archive.RegionWorkSteps;start=Clock.Timestamp;allocated=GC.GetAllocatedBytesForCurrentThread();
            owner.PrepareOutdoorResidency(state.X,state.Z,start+500,generationFirst:true);
            check(archive.RequiredBindingsPending&&archive.RegionWorkSteps==steps&&NativeTerrain.StepCalls==polls+1&&Clock.Timestamp==start+600,
                "the after-draw opportunity serves prepared required terrain before spending its grant on guard generation");
            check(GC.GetAllocatedBytesForCurrentThread()==allocated,"prioritizing required terrain DMA allocates no managed state");
            for(int frame=0;frame<10000&&archive.RequiredBindingsPending;frame++)archive.PrepareAsync(state.X,state.Z,owner.Rows,Clock.Timestamp+500);
            check(!archive.RequiredBindingsPending,"the required binding signal clears after all prepared draw pages bind");
            polls=NativeTerrain.StepCalls;steps=archive.RegionWorkSteps;start=Clock.Timestamp;allocated=GC.GetAllocatedBytesForCurrentThread();
            owner.PrepareOutdoorResidency(state.X,state.Z,start+500,generationFirst:true);
            check(archive.RegionWorkSteps==steps+1&&NativeTerrain.StepCalls==polls&&Clock.Timestamp==start+600,
                "without required DMA the after-draw opportunity retains the full generation grant");
            check(GC.GetAllocatedBytesForCurrentThread()==allocated,"the generation-first residency opportunity allocates no managed state");
            foreach(bool generationFirst in new[]{false,true}){
                polls=NativeTerrain.StepCalls;steps=archive.RegionWorkSteps;start=Clock.Timestamp;allocated=GC.GetAllocatedBytesForCurrentThread();
                owner.PrepareOutdoorResidency(state.X,state.Z,start,generationFirst:generationFirst);
                check(archive.RegionWorkSteps==steps&&NativeTerrain.StepCalls==polls&&Clock.Timestamp==start,
                    "expired residency grants perform neither generation nor DMA in either order");
                check(GC.GetAllocatedBytesForCurrentThread()==allocated,"an expired grant has no allocation cost");
            }
            check(NativeTerrain.CacheBytes==cache&&cache==1024*1024&&NativeTerrain.CreatedViews==views&&NativeTerrain.AramBytes==aram&&NativeTerrain.ResidentRegions<=192,
                "alternating work order preserves all fixed cache, view and regional archive bounds");
        }finally{
            NativeTerrain.BindStepCostUs=previousBindCost;TerrainSection.StageCostUs=previousStageCost;
            while(!archive.TryDispose()){}
        }
    }
    private static void ResidencyCallerBudget(Action<bool,string> check)
    {
        var state=new GameState(91){X=31,Z=51};var owner=new TerrainRenderer();
        var archive=new TerrainArchive{Regional=true};var strips=new FloorStrips(64);var data=Array.Empty<byte>();
        var flags=System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.NonPublic;
        int Read(string name)=>(int)typeof(TerrainArchive).GetField(name,flags)!.GetValue(archive)!;
        int oldStage=TerrainSection.StageCostUs,oldSlow=TerrainSection.SlowStageCostUs,oldBind=NativeTerrain.BindStepCostUs;
        int oldReadChunks=NativeTerrain.ReadChunks,oldWriteChunks=NativeTerrain.WriteChunks,oldReads=NativeTerrain.PollsPerTransfer,oldWrites=NativeTerrain.WritePolls;
        archive.Reset();owner.ConfigureArchiveResidency(archive,state,strips,data);
        try{
            for(int frame=0;frame<10000&&!archive.InitialReady;frame++){owner.PrepareArchive(state,Clock.Timestamp+12000);Clock.Timestamp+=16667;}
            check(archive.InitialReady,"the production draw helper completes its local startup window");
            for(int frame=0;frame<10000&&!archive.PrefetchComplete;frame++)owner.PrepareArchive(state,Clock.Timestamp+2000);
            state.X+=2;archive.Prepare(state.X,state.Z,owner.Rows);
            archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+500,1);
            for(int frame=0;frame<10000&&(archive.RequiredBindingsPending||Read("pendingView")>=0||!archive.PrefetchComplete);frame++)
                archive.PrepareAsync(state.X,state.Z,owner.Rows,Clock.Timestamp+500);
            check(Read("region")>=0&&!archive.RequiredBindingsPending,"the draw-budget fixture has guard generation with no required DMA");
            TerrainSection.StageCostUs=600;
            int steps=archive.RegionWorkSteps,polls=NativeTerrain.StepCalls;
            long start=Clock.Timestamp,allocated=GC.GetAllocatedBytesForCurrentThread();
            owner.PrepareOutdoorResidency(state.X,state.Z,start);
            check(archive.RegionWorkSteps==steps&&NativeTerrain.StepCalls==polls,"an exhausted shared residency credit does no optional terrain work before drawing");
            owner.PrepareArchive(state,start+2000);
            check(archive.RegionWorkSteps>=steps+3&&Clock.Timestamp<=start+2600,
                "normal draw generation uses the remaining existing two-millisecond scenery grant, allowing only its final indivisible stage to overrun");
            check(GC.GetAllocatedBytesForCurrentThread()==allocated,"borrowing existing scenery time adds no managed allocation");
            steps=archive.RegionWorkSteps;polls=NativeTerrain.StepCalls;start=Clock.Timestamp;
            owner.PrepareOutdoorResidency(state.X,state.Z,start,generationFirst:true);
            check(archive.RegionWorkSteps==steps&&NativeTerrain.StepCalls==polls&&Clock.Timestamp==start,
                "an exhausted after-draw credit creates no replacement grant");
            // A late moving caller still has to collect its actual view, even
            // though the established warm archive receives no new bake grant.
            var drawn=(TerrainArchiveView)typeof(TerrainArchive).GetField("drawSelection",flags)!.GetValue(archive)!;
            int drawRevision=drawn.Revision;state.X+=2;steps=archive.RegionWorkSteps;start=Clock.Timestamp;
            owner.PrepareArchive(state,start);
            var expected=new TerrainArchiveView();expected.Prepare(state.X,state.Z,owner.Rows);
            check(drawn.Revision>drawRevision&&drawn.Count==expected.Count&&drawn.Sections.AsSpan(0,drawn.Count).SequenceEqual(expected.Sections.AsSpan(0,expected.Count))&&archive.RegionWorkSteps==steps,
                "an expired moving draw collects the actual camera instead of retaining a falsely ready old view, without starting warm generation");
            state.X+=24;archive.Prepare(state.X,state.Z,owner.Rows);
            TerrainSection.StageCostUs=80;TerrainSection.SlowStageCostUs=600;
            NativeTerrain.ReadChunks=2;NativeTerrain.WriteChunks=3;NativeTerrain.PollsPerTransfer=4;NativeTerrain.WritePolls=3;
            int readChunks=NativeTerrain.ReadChunksCompleted,writeChunks=NativeTerrain.WriteChunksCompleted;
            // Stop the actual owner just before its last missing draw region
            // publishes; all other prepared parts must finish their own DMA.
            bool last=false;
            for(int stage=0;stage<100000&&!last;stage++){
                archive.PrepareAsync(state.X,state.Z,owner.Rows,Clock.Timestamp+500);
                last=Read("missingPreparedDrawCount")==1&&Read("regionPhase")==2&&Read("half")==2;
                if(!last)archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+2000,1);
            }
            check(last,"the production pump reaches the last required region before publishing it");
            for(int frame=0;frame<10000&&(archive.RequiredBindingsPending||Read("pendingView")>=0||!archive.PrefetchComplete);frame++)
                archive.PrepareAsync(state.X,state.Z,owner.Rows,Clock.Timestamp+500);
            check(!archive.RequiredBindingsPending&&Read("pendingView")<0,"the last-region fixture has no earlier required or speculative transfer in flight");
            int built=archive.RegionsBuilt;
            // Complete all but the final chunk without publishing the region.
            for(int chunk=0;chunk<NativeTerrain.WriteChunks*NativeTerrain.WritePolls-1;chunk++)
                archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+500,1);
            polls=NativeTerrain.StepCalls;start=Clock.Timestamp;
            owner.PrepareArchive(state,start+2000);
            check(archive.RegionsBuilt==built+1&&NativeTerrain.StepCalls>polls,
                "publishing the last required region starts its binding immediately within the same remaining grant");
            check(archive.RequiredBindingsPending&&!archive.Presentable,
                "a published multipart page remains required until every read chunk and part is bound");
            for(int frame=0;frame<10000&&!archive.InitialReady;frame++){
                owner.PrepareArchive(state,Clock.Timestamp+2000);
                owner.PrepareOutdoorResidency(state.X,state.Z,Clock.Timestamp+500,generationFirst:true);Clock.Timestamp+=33333;
            }
            check(archive.InitialReady&&!archive.RequiredBindingsPending,"chunked multipart reads and writes eventually publish the complete required view");
            check(NativeTerrain.ReadChunksCompleted>readChunks+1&&NativeTerrain.WriteChunksCompleted>writeChunks+1,
                "the scheduler fixture executes multiple read and write chunks through the real archive owner");
            check(NativeTerrain.ResidentRegions<=192&&NativeTerrain.CacheBytes==1024*1024&&NativeTerrain.BoundViews<=256,
                "scenery budget reuse preserves the regional, cache-byte and view bounds");
            check(archive.Suspend()&&!archive.RequiredBindingsPending,"suspending the archive clears required binding demand");
            while(!archive.TryReset()){}
            check(!archive.RequiredBindingsPending,"resetting the archive clears required binding demand");
        }finally{
            TerrainSection.StageCostUs=oldStage;TerrainSection.SlowStageCostUs=oldSlow;NativeTerrain.BindStepCostUs=oldBind;
            NativeTerrain.ReadChunks=oldReadChunks;NativeTerrain.WriteChunks=oldWriteChunks;NativeTerrain.PollsPerTransfer=oldReads;NativeTerrain.WritePolls=oldWrites;
            while(!archive.TryDispose()){}
        }
    }
    private static void GuardPreemption(Action<bool,string> check,bool pendingWrite)
    {
        var state=new GameState(91){X=31,Z=51};var owner=new TerrainRenderer();
        var archive=new TerrainArchive{Regional=true};var strips=new FloorStrips(64);var data=Array.Empty<byte>();
        var flags=System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.NonPublic;
        object Read(string name)=>typeof(TerrainArchive).GetField(name,flags)!.GetValue(archive)!;
        int previousWritePolls=NativeTerrain.WritePolls;NativeTerrain.WritePolls=8;
        archive.Reset();
        try{
            for(int frame=0;frame<10000&&!archive.InitialReady;frame++){
                archive.Prepare(state.X,state.Z,owner.Rows);
                archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+12000,256);
                archive.PrepareAsync(state.X,state.Z,owner.Rows,Clock.Timestamp+500);Clock.Timestamp+=16667;
            }
            check(archive.InitialReady,"guard preemption starts with complete visible and nearby terrain");
            state.X+=2;float startX=state.X,startZ=state.Z;
            archive.Prepare(state.X,state.Z,owner.Rows);
            var prepared=(bool[])Read("prepared");var drawn=new TerrainArchiveView();var requested=new TerrainArchiveView();
            var queued=(TerrainArchiveView)Read("selection");var currentDraw=(TerrainArchiveView)Read("drawSelection");
            bool found=false;float targetX=0,targetZ=0;int guard=-1,guardIndex=-1;
            bool Contains(TerrainArchiveView view,int section){for(int i=0;i<view.Count;i++)if(view.Sections[i]==section)return true;return false;}
            // Choose a valid speculative owner with a competing camera view.
            // The nearest guard can itself be the first newly drawable page,
            // which does not exercise preemption of a different queued guard.
            for(int candidate=0;candidate<queued.Count&&!found;candidate++){
                int section=queued.Sections[candidate];
                if(prepared[section]||Contains(currentDraw,section))continue;
                for(int radius=1;radius<=TerrainStream.Prefetch*2&&!found;radius++)for(int dz=-radius;dz<=radius&&!found;dz++)for(int dx=-radius;dx<=radius&&!found;dx++){
                    if(Math.Abs(dx)!=radius&&Math.Abs(dz)!=radius)continue;
                    float x=startX+dx,z=startZ+dz;
                    drawn.Prepare(x,z,owner.Rows);
                    requested.Prepare((float)Math.Floor(x/TerrainArchive.PrefetchBucket)*TerrainArchive.PrefetchBucket+TerrainArchive.PrefetchBucket*.5f,
                        (float)Math.Floor(z/TerrainArchive.PrefetchBucket)*TerrainArchive.PrefetchBucket+TerrainArchive.PrefetchBucket*.5f,owner.Rows,TerrainArchive.PrefetchGuard);
                    if(Contains(drawn,section)||!Contains(requested,section))continue;
                    for(int i=0;i<drawn.Count;i++)if(!prepared[drawn.Sections[i]]){
                        found=true;targetX=x;targetZ=z;guard=section;guardIndex=candidate;break;
                    }
                }
            }
            check(found,"the preemption fixture exposes a missing draw page while the active guard remains requested");
            // Seed only queue order, as if this guard had begun before a turn.
            // Region construction, native ownership and cancellation all run
            // through the production archive. Priority scoring has its own oracle.
            int first=queued.Sections[0];queued.Sections[0]=guard;queued.Sections[guardIndex]=first;
            archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+1000,1);
            check((int)Read("region")==guard&&!archive.DrawableRegion(guard),"the production pump begins the selected unpublished guard");
            if(pendingWrite){
                for(int step=0;step<100&&(int)Read("regionPhase")!=2;step++)
                    archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+1000,1);
                check((int)Read("regionPhase")==2,"the guard reaches its asynchronous ARAM publication stage");
                archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+1000,1);
                check((int)Read("region")==guard,"the incomplete write keeps its original region owner");
            }
            state.X=targetX;state.Z=targetZ;archive.Prepare(state.X,state.Z,owner.Rows);
            int built=archive.RegionsBuilt,regions=NativeTerrain.ResidentRegions,views=NativeTerrain.BoundViews,cache=NativeTerrain.CacheBytes,aram=NativeTerrain.AramBytes;
            int cancelled=archive.RegionCancelled,preemptions=archive.GuardPreemptions,abandoned=archive.GuardAbandoned;
            long allocated=GC.GetAllocatedBytesForCurrentThread();
            archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+1000,1);
            check(GC.GetAllocatedBytesForCurrentThread()==allocated,"preempting a guard allocates no new managed state or buffers");
            if(pendingWrite){
                check((int)Read("region")==guard&&archive.RegionsBuilt==built,"an in-flight guard cancellation waits without publishing partial terrain");
                check(archive.RegionCancelled==cancelled&&archive.GuardPreemptions==preemptions,
                    "waiting for a guard cancellation does not count an unfinished DMA poll as a cancelled build");
                // A reversal must not resume a DMA whose cancellation started.
                archive.Prepare(startX,startZ,owner.Rows);
                archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+1000,1);
            }
            check((int)Read("region")==-1&&archive.RegionsBuilt==built&&NativeTerrain.ResidentRegions==regions,
                "the required page preempts unpublished guard work, including a cancellation that spans a camera reversal");
            check(archive.RegionCancelled==cancelled+1&&archive.GuardPreemptions==preemptions+1&&archive.GuardAbandoned==abandoned,
                "guard preemption counts one successfully drained owner across repeated polls and camera reversals");
            check(NativeTerrain.CacheBytes==cache&&NativeTerrain.AramBytes==aram,
                "guard preemption preserves fixed cache and prepared archive ownership");
            if(!pendingWrite)check(NativeTerrain.BoundViews==views,"preemption never removes a published draw alias");
            state.X=targetX;state.Z=targetZ;archive.Prepare(state.X,state.Z,owner.Rows);
            archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+1000,1);
            int required=(int)Read("region");
            check(required>=0&&archive.DrawableRegion(required),"the next construction grant serves missing drawable terrain before another guard");
        }finally{
            while(!archive.TryDispose()){}
            NativeTerrain.WritePolls=previousWritePolls;
        }
    }
    private static void EntryIndex(Action<bool,string> check)
    {
        var index=new TerrainEntrySet();var expected=new System.Collections.Generic.HashSet<int>();
        var random=new Random(731);
        for(int step=0;step<20000;step++){
            int entry=random.Next(8192)*64+random.Next(8);
            if(expected.Count<128||((step&1)==0&&expected.Count<256)){index.Add(entry);expected.Add(entry);}
            else{int victim=expected.ElementAt(random.Next(expected.Count));check(index.Remove(victim),"resident entry removal survives collisions and wrapped probe clusters");expected.Remove(victim);}
            check(index.Count==expected.Count&&index.Contains(entry)==expected.Contains(entry),"bounded resident index matches an independent set through reuse");
            foreach(int live in expected)check(index.Contains(live),"removing one terrain entry preserves every colliding live alias");
        }
        index.Clear();for(int i=0;i<256;i++)index.Add(i*8192+511);
        long before=GC.GetAllocatedBytesForCurrentThread();
        for(int repeat=0;repeat<100;repeat++)for(int i=0;i<256;i++)if(!index.Contains(i*8192+511))throw new Exception("Lost terrain alias");
        check(index.Count==256&&GC.GetAllocatedBytesForCurrentThread()==before,"the full fixed resident index has no per-query allocation");
        for(int i=255;i>=0;i--)check(index.Remove(i*8192+511),"reverse full-index retirement preserves probe chains");
        check(index.Count==0&&!index.Contains(511),"all terrain index ownership clears after retirement");
    }
    private static void PriorityOracle(Action<bool,string> check,CylinderRows rows)
    {
        var archive=new TerrainArchive{Regional=true};archive.Reset();
        var flags=System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.NonPublic;
        object Read(string name)=>typeof(TerrainArchive).GetField(name,flags)!.GetValue(archive)!;
        var selection=(TerrainArchiveView)Read("selection");var drawn=(TerrainArchiveView)Read("drawSelection");
        var priorities=(float[])Read("prefetchPriority");
        foreach(bool wide in new[]{false,true}){
            RenderView.SetWidescreen(wide);
            for(int z=8;z<Town.Height;z+=29)for(int x=8;x<Town.Width;x+=31)foreach(var step in new[]{(-1,-1),(0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0)}){
                archive.Prepare(x,z,rows);archive.Prepare(x+step.Item1*.7f,z+step.Item2*.7f,rows);
                float leadX=(float)Read("leadX"),leadZ=(float)Read("leadZ"),focusX=(float)Read("focusX"),focusZ=(float)Read("focusZ");
                for(int i=0;i<selection.Count;i++){
                    int section=selection.Sections[i];float sx=TerrainArchivePlan.X(section),sz=TerrainArchivePlan.Z(section),nearest=float.MaxValue;
                    for(int j=0;j<drawn.Count;j++){
                        int current=drawn.Sections[j];float dx=sx-TerrainArchivePlan.X(current),dz=sz-TerrainArchivePlan.Z(current);
                        nearest=Math.Min(nearest,dx*dx+dz*dz-(dx*leadX+dz*leadZ)*TerrainStream.Width*2);
                    }
                    float fx=sx+TerrainStream.Width*.5f-focusX,fz=sz+TerrainArchivePlan.Height*.5f-focusZ;
                    check(Math.Abs(priorities[i]-(nearest+(fx*fx+fz*fz)*.001f))<.001f,
                        "row-interval priority matches the exhaustive all-page oracle across aspect, position and eight-way motion");
                }
            }
        }
        RenderView.SetWidescreen(false);while(!archive.TryDispose()){}
    }
    private static void GuardPriority(Action<bool,string> check,TerrainRenderer owner,FloorStrips strips,byte[] data)
    {
        var state=new GameState(91){X=31,Z=51};
        var memory=new VisualMemoryPressure();memory.Observe(4*1024*1024,0,0,Clock.Timestamp);
        var archive=new TerrainArchive{Regional=true,Memory=memory};archive.Reset();
        for(int frame=0;frame<10000&&!archive.InitialReady;frame++){
            memory.Observe(3*1024*1024,0,0,Clock.Timestamp);
            archive.Prepare(state.X,state.Z,owner.Rows);
            archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+12000,256);Clock.Timestamp+=16667;
        }
        check(archive.InitialReady,"guard priority fixture finishes its initial local window");
        state.X+=2;archive.Prepare(state.X,state.Z,owner.Rows);
        memory.Observe(VisualMemoryPressure.SafetyBytes+32*1024,0,0,Clock.Timestamp);
        check(!memory.TryReserve(1024*1024,Clock.Timestamp,true,out _),"a larger model may wait while a warm movement margin needs only metadata");
        int built=archive.RegionsBuilt;
        for(int frame=0;frame<200;frame++){
            memory.Observe(VisualMemoryPressure.SafetyBytes+32*1024,0,0,Clock.Timestamp);
            memory.TryReserve(1024*1024,Clock.Timestamp,true,out _);
            archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+500,64);
            archive.PrepareAsync(state.X,state.Z,owner.Rows,Clock.Timestamp+500);Clock.Timestamp+=16667;
        }
        check(archive.RegionsBuilt>built&&archive.InitialPrepared,"warm guard construction continues under larger waiting demand without reopening the startup budget");
        while(!archive.TryDispose()){}
    }
    private static void MemoryAdmission(Action<bool,string> check,GameState state,TerrainRenderer owner,FloorStrips strips,byte[] data)
    {
        var memory=new VisualMemoryPressure();memory.Observe(4*1024*1024,0,0,Clock.Timestamp);
        var archive=new TerrainArchive{Regional=true,Memory=memory};archive.Reset();
        memory.Observe(3*1024*1024,0,0,Clock.Timestamp);
        archive.Prepare(state.X,state.Z,owner.Rows);
        archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+1000,1);
        check(memory.ReservedBytes==TerrainArchive.RegionPeakBytes,"first regional construction reserves its entire reusable native workspace before allocation");
        state.X=state.X<Town.Width*.5f?Town.Width:0;state.Z=state.Z<Town.Height*.5f?Town.Height:0;
        archive.Prepare(state.X,state.Z,owner.Rows);
        archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+1000,1);
        check(memory.ReservedBytes==TerrainArchive.RegionPeakBytes,"canceling a build retains debt for its reusable workspace until physical observation");
        memory.Observe(VisualMemoryPressure.SafetyBytes+16*1024,0,0,Clock.Timestamp);
        archive.PumpRegions(state,owner,strips,data,Clock.Timestamp+1000,1);
        check(memory.ReservedBytes==TerrainArchive.AllocationGuardBytes,"a warm regional builder reserves only metadata headroom, avoiding a false low-memory stall");
        while(!archive.TryDispose()){}
        memory.Observe(4*1024*1024,0,0,Clock.Timestamp);
        check(memory.ReservedBytes==0,"completed regional cancellation and teardown leave no memory reservation");
    }
}
