internal static class FrameProfile
{
    internal static readonly Hypercube.RenderCounters Counters=new Hypercube.RenderCounters();
    internal static long Start()=>0;
    internal static void SlowUpdate(string scope,long start,int tick=0,int threshold=5000){}
}
