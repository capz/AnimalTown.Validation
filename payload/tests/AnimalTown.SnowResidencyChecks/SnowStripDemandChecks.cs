using AnimalTown;
using Dolphin.Timing;

internal static class SnowStripDemandChecks
{
    internal static void Run(Action<bool,string> check)
    {
        NativeShadows.Reset();var town=new Town(3);
        Array.Fill(town.Tiles,(byte)Terrain.Grass);Array.Clear(town.Elevation);
        town.Traffic.SetWinter(true);Array.Fill(town.Traffic.Snow!.Packed,(byte)0xff);
        var renderer=new TerrainRenderer(town);var memory=renderer.Memory!;
        var rows=new CylinderRows();var view=new TerrainArchiveView();
        int largest=0,samples=0;
        foreach(bool widescreen in new[]{false,true}){
            RenderView.SetWidescreen(widescreen);
            foreach(int x in new[]{0,64,Town.Width-1})for(int step=0;step<=Town.Height*2;step++){
                view.Prepare(x,step*.5f,rows);
                int first=Town.Height,past=0;
                for(int i=0;i<view.Count;i++){
                    int section=view.Sections[i],left=TerrainArchivePlan.X(section);
                    if(left>=Town.Width||left+TerrainStream.Width<=0)continue;
                    int top=TerrainArchivePlan.Z(section);
                    first=Math.Min(first,top);past=Math.Max(past,top+TerrainArchivePlan.Height);
                }
                first=Math.Max(0,first);past=Math.Min(Town.Height,past);
                largest=Math.Max(largest,past+1-Math.Max(0,first-1));samples++;
                memory.Observe(8*1024*1024,0,0,Clock.Timestamp);
                check(renderer.PrepareRows(town,first,past)&&NativeShadows.Bytes==136*1024,
                    "sampled normal terrain envelope fits the same 136 KiB strip at "+x+","+step*.5f+" wide "+widescreen);
            }
        }
        RenderView.SetWidescreen(false);
        check(samples==1446&&largest==66,"sampled current camera envelopes reach 66 guarded rows, including both town ends and aspect ratios");
        check(NativeShadows.Allocations==1,"normal terrain row-boundary travel keeps one mask allocation across narrow and wide selections");
        memory.Observe(VisualMemoryPressure.SafetyBytes+1,0,0,Clock.Timestamp);
        check(renderer.PrepareRows(town,24,88)&&NativeShadows.Bytes==136*1024&&NativeShadows.Allocations==1&&memory.ReservedBytes==0,
            "a warm 66-row strip remains usable under genuine memory pressure without growth or reservation");
        int calls=NativeShadows.Calls;
        check(!renderer.PrepareRows(town,24,90)&&NativeShadows.Calls==calls&&NativeShadows.Bytes==136*1024,
            "a truly wider 68-row demand still requires admitted fallback growth");
        memory.Observe(8*1024*1024,0,0,Clock.Timestamp);
        check(renderer.PrepareRows(town,24,90)&&NativeShadows.Bytes==256*1024&&NativeShadows.Allocations==2,
            "the original whole-town fallback still admits wider coverage");
        check(renderer.Suspend()&&NativeShadows.Bytes==0,"strip demand replay retires its complete native mask ownership");
    }
}
