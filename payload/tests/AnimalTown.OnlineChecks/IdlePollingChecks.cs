using System.Runtime.CompilerServices;
using AnimalTown.Online;

internal static class IdlePollingChecks
{
    const int Polls=10000;
    readonly record struct Sample(long Bytes,int UnexpectedReads);

    // Keep counters and the synchronous polling loop together, outside the
    // async top-level Main. No callbacks, output or setup belong in this window.
    [MethodImpl(MethodImplOptions.NoInlining)]
    static Sample Measure(IOnlinePoseStream stream,byte[] buffer)
    {
        int unexpected=0;
        long baseline=GC.GetAllocatedBytesForCurrentThread();
        for(int i=0;i<Polls;i++)if(stream.TryRead(buffer,0,buffer.Length)!=-1)unexpected++;
        return new(GC.GetAllocatedBytesForCurrentThread()-baseline,unexpected);
    }

    sealed class AllocatingWire:IOnlinePoseStream
    {
        readonly Wire inner=new(8192);object? allocation;
        public int Reads;
        public int TryRead(byte[] buffer,int offset,int count)
        {
            // A volatile escaping reference prevents the positive control's
            // deliberately allocated payload from being optimized away.
            Volatile.Write(ref allocation,new byte[8]);Reads++;
            return inner.TryRead(buffer,offset,count);
        }
        public int TryWrite(byte[] buffer,int offset,int count)=>inner.TryWrite(buffer,offset,count);
    }

    internal static void Run(Action<bool,string> check)
    {
        using var idle=new OnlineWebSocketStream(new Wire(8192),new Mask());var buffer=new byte[32];
        var allocatingWire=new AllocatingWire();using var positive=new OnlineWebSocketStream(allocatingWire,new Mask());
        // Exactly two complete warmups. Never retry until a zero sample appears.
        var first=Measure(idle,buffer);var second=Measure(idle,buffer);
        var measured=Measure(idle,buffer);var control=Measure(positive,buffer);
        Console.WriteLine($"Idle polling allocation: warmup1={first.Bytes} warmup2={second.Bytes} measured={measured.Bytes} positive={control.Bytes} polls={Polls}");
        check(measured.Bytes==0&&measured.UnexpectedReads==0,"Steady-state nonblocking WebSocket polling allocates nothing; measured bytes="+measured.Bytes);
        check(allocatingWire.Reads==Polls&&control.UnexpectedReads==0&&control.Bytes>=Polls*8L,
            "The same polling measurement detects the deliberately allocating transport; measured bytes="+control.Bytes);
        GC.KeepAlive(allocatingWire);
    }
}
