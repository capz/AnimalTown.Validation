using AnimalTown;
using Dolphin.Graphics;
using Dolphin.Timing;

namespace Dolphin.Threading.Tasks
{
    public static class Task {public static void Run(Action action)=>Scheduler.Post(action);}
    public static class Scheduler
    {
        private static readonly Queue<Action> queue=new();
        public static void Post(Action action)=>queue.Enqueue(action);
        internal static void One()=>queue.Dequeue()();
        internal static void Drain(){while(queue.Count>0)One();}
    }
}
namespace Dolphin.IO
{
    public sealed class FileStream : IDisposable
    {
        internal readonly byte[] Data;internal long ReportedLength;internal int Position,Reads,MaximumRead;internal bool Closed;internal Action? OnRead;
        internal FileStream(byte[] bytes){Data=bytes;ReportedLength=bytes.Length;}
        public long Length=>ReportedLength;
        public int Read(byte[] target,int offset,int count){Reads++;MaximumRead=Math.Max(MaximumRead,count);int n=Math.Min(count,Data.Length-Position);Array.Copy(Data,Position,target,offset,n);Position+=n;var hook=OnRead;OnRead=null;hook?.Invoke();return n;}
        public void Dispose()=>Closed=true;
    }
    public static class File
    {
        internal static Func<string,FileStream> Open=null!;
        public static bool Exists(string path)=>Open!=null;
        public static FileStream OpenRead(string path)=>Open(path);
    }
}
internal static class NativeModelTextures
{
    internal sealed class Image{internal bool Drawn,High,Resident=true;internal int Charge=81952,Applies;internal int SourceBytes=65568;}
    private static readonly Dictionary<Model,Image> images=new();
    internal static Image Register(Model model){var image=new Image();images[model]=image;return image;}
    internal static int State(Model model,float pixels,int[] info)
    {
        info[0]=info[1]=info[2]=info[3]=0;if(!images.TryGetValue(model,out var image)||!image.Resident)return -1;
        if(pixels<48)image.High=false;
        info[1]=image.High?image.Charge:0;
        if(!image.Drawn||image.High||pixels<=64)return -1;
        info[0]=image.Charge+image.SourceBytes+16384;info[2]=image.Charge;info[3]=image.SourceBytes;return 0;
    }
    internal static int Apply(Model model,int texture,byte[] source)
    {
        var image=images[model];if(texture!=0||source.Length!=image.SourceBytes||!image.Drawn||!image.Resident)throw new InvalidOperationException("Invalid mock publication");
        image.High=true;image.Applies++;return 1;
    }
}
internal static class ModelTextureResidencyChecks
{
    private sealed class Budget : IModelTextureBudget
    {
        internal int Bytes;internal bool Allow=true;
        public void DetailChanged(int slot,int delta){Bytes+=delta;}
        public bool CanAddDetail(int slot,int bytes)=>Allow;
    }
    internal static void Run(Action<bool,string> check)
    {
        var memory=new VisualMemoryPressure();memory.Observe(4*1024*1024,0,0);Clock.Timestamp=0;
        var budget=new Budget();var owner=new ModelTextureResidency{Memory=memory,ComponentBudget=budget};var model=new Model();var image=NativeModelTextures.Register(model);
        var bytes=new byte[65568];int opens=0;Dolphin.IO.FileStream? last=null;
        Dolphin.IO.File.Open=path=>{opens++;last=new Dolphin.IO.FileStream(bytes);return last;};
        owner.Demand(0,model,"fox",200);owner.Pump(0,1000,true);
        check(owner.PendingSlot<0&&opens==0,"even near arrivals must display their coarse texture before a finer read");
        image.Drawn=true;owner.Demand(0,model,"fox",24);owner.Pump(0,1000,true);
        check(owner.PendingSlot<0,"a villager passing at a distant projected size never reads its fine companion");
        long allocated=GC.GetAllocatedBytesForCurrentThread();for(int i=0;i<10000;i++)owner.Pump(i,1000000,true);
        check(GC.GetAllocatedBytesForCurrentThread()==allocated,"idle/distant texture demand adds no steady-state allocations");
        owner.Demand(0,model,"fox",200);owner.Pump(0,1000,true);
        check(owner.PendingSlot==0&&opens==0&&memory.ReservedBytes>=bytes.Length*2,"fine read starts through the executor only after its complete buffer/GPU peak is admitted");
        Dolphin.Threading.Tasks.Scheduler.Drain();check(last!.Closed&&last.MaximumRead<=4096&&!image.High,"bounded byte reads complete independently of native publication");
        Clock.Timestamp=1000;owner.Pump(1000,1000,true);check(!image.High&&owner.PendingSlot==0,"an exhausted frame grant keeps the coarse image drawable");
        Clock.Timestamp=0;owner.Pump(1001,2000,true);
        check(image.High&&image.Applies==1&&memory.ReservedBytes>0,"one completed texture publishes and retains its reservation until physical observation");
        check(budget.Bytes==81952,"native fine bytes are included in the component budget after publication");
        memory.Observe(4*1024*1024,0,1002);owner.Demand(0,model,"fox",24);owner.Pump(1002,2000,true);
        check(!image.High&&memory.ReservedBytes==0,"returning to distant size releases detail while preserving the coarse owner");
        check(budget.Bytes==0,"downgrading returns its complete detail charge to the component budget");
        budget.Allow=false;owner.Demand(0,model,"fox",200);int before=opens;owner.Pump(1002,2000,true);
        check(owner.PendingSlot<0&&opens==before,"the building component ceiling can decline optional detail before any read");budget.Allow=true;
        Dolphin.IO.File.Open=path=>last=new Dolphin.IO.FileStream(bytes){OnRead=()=>{owner.Demand(0,model,"fox",0);owner.Pump(1004,2000,true);}};
        owner.Demand(0,model,"fox",200);owner.Pump(1003,2000,true);Dolphin.Threading.Tasks.Scheduler.One();owner.Pump(1005,2000,true);
        check(owner.PendingSlot<0&&last!.Closed&&last.Reads==1&&image.Applies==1&&memory.ReservedBytes==0,"leaving view cancels after one bounded read and drains before releasing its reservation");
        Dolphin.IO.File.Open=path=>last=new Dolphin.IO.FileStream(bytes);
        owner.Demand(0,model,"fox",200);owner.Pump(1006,2000,true);Dolphin.Threading.Tasks.Scheduler.Drain();
        var replacement=new Model();var fresh=NativeModelTextures.Register(replacement);owner.Demand(0,replacement,"fox",200);model.Dispose();owner.Pump(1007,2000,true);
        check(!fresh.High&&image.Applies==1&&owner.PendingSlot<0,"an obsolete completion cannot publish into a replaced model or bypass its first coarse frame");
        fresh.Drawn=true;owner.Pump(1008,2000,false);check(owner.PendingSlot<0,"required geometry/terrain work prevents new optional reads");
        owner.Pump(1009,2000,true);Dolphin.Threading.Tasks.Scheduler.One();owner.Pump(1010,2000,false);Dolphin.Threading.Tasks.Scheduler.Drain();owner.Pump(1011,2000,false);
        check(!fresh.High&&memory.ReservedBytes==0,"new required work cancels and drains an optional read");
        memory.Observe(200000,0,1012);int reads=opens;owner.Pump(1012,2000,true);
        check(owner.PendingSlot<0&&opens==reads,"global pressure prevents high-detail I/O without blocking coarse drawing");
        owner.Dispose();
        var fallback=new ModelTextureResidency{Memory=new VisualMemoryPressure()};var bad=new Model();NativeModelTextures.Register(bad).Drawn=true;
        fallback.Memory!.Observe(4*1024*1024,0,0);
        int invalidOpens=0;
        Dolphin.IO.File.Open=_=>{invalidOpens++;return new Dolphin.IO.FileStream(bytes){ReportedLength=1000000};};
        fallback.Demand(0,bad,"fox",200);
        fallback.Pump(0,2000,true);Dolphin.Threading.Tasks.Scheduler.Drain();fallback.Pump(1,2000,true);
        for(int i=0;i<100;i++)fallback.Pump(10000000+i,100000000,true);
        check(invalidOpens==1&&fallback.PendingSlot<0,"an immutable invalid companion falls back once without repeated reads or loading waits");fallback.Dispose();
        BoundedRead(check);
        CacheReads(check);
        check(VillagerLod.TextureForView(1,0,20,128)==32&&VillagerLod.TextureForView(1,0,26,128)==64,"Short projected heights cap texture demand");
        float boundary=VillagerLod.TextureBand;
        check(VillagerLod.TextureForView(boundary-.1f,0,80,64)==64&&VillagerLod.TextureForView(boundary-.6f,0,80,64)==128,"Mip return guard avoids oscillating across camera thresholds");
    }
    private static void CacheReads(Action<bool,string> check)
    {
        Dolphin.Memory.Aram.Reset();
        int opens=0;
        Dolphin.IO.File.Open=path=>{
            opens++;
            var bytes=new byte[ModelMipCache.Mid];bytes[0]=(byte)path[0];
            return new Dolphin.IO.FileStream(bytes);
        };
        using var cache=new ModelMipCache();
        void Read(string path){
            var task=cache.Read(path,ModelMipCache.Mid,default);
            Dolphin.Threading.Tasks.Scheduler.Drain();
            check(task.GetAwaiter().GetResult()[0]==path[0],"Correct compressed mip returned");
        }
        Dolphin.Memory.Aram.FreeBytes=ModelResidency.ColdBudget+ModelResidency.AramReserve;
        Read("x");check(Dolphin.Memory.Aram.Live==null,"Protect audio and model ARAM");
        Dolphin.Memory.Aram.Reset();
        Read("a");Read("a");check(Dolphin.Memory.Aram.Live!=null&&opens==2,"Revisit uses ARAM");
        foreach(char c in "bcdefgh")Read(c.ToString());
        Read("a");Read("i");Read("b");check(opens==11&&Dolphin.Memory.Aram.Live!=null,"LRU keeps active tiles");
        Dolphin.Memory.Aram.Live!.Data[0]^=1;
        Read("a");check(opens==12&&Dolphin.Memory.Aram.Live==null,"Bad DMA data reloads from disc");
        using var failed=new ModelMipCache();
        Dolphin.Memory.AramBuffer.FailTransfer=true;
        var pending=failed.Read("z",ModelMipCache.Mid,default);
        Dolphin.Threading.Tasks.Scheduler.Drain();
        check(pending.GetAwaiter().GetResult()[0]=='z'&&Dolphin.Memory.Aram.Live==null,"Optional ARAM write failure keeps disc data");
        Dolphin.Memory.AramBuffer.FailTransfer=false;
    }
    private static void BoundedRead(Action<bool,string> check)
    {
        var file=new Dolphin.IO.FileStream(new byte[65568]){ReportedLength=1000000};Dolphin.IO.File.Open=_=>file;
        long allocated=GC.GetAllocatedBytesForCurrentThread();var task=ModelMipRead.ReadAsync("bad",65568,default);Dolphin.Threading.Tasks.Scheduler.Drain();
        check(task.IsFaulted&&file.Reads==0&&file.Closed&&GC.GetAllocatedBytesForCurrentThread()-allocated<40000,"oversized companions are rejected before pixel-buffer allocation or reads");
        var cancellation=new CancellationTokenSource();cancellation.Cancel();int opens=0;Dolphin.IO.File.Open=_=>{opens++;return file;};
        task=ModelMipRead.ReadAsync("canceled",65568,cancellation.Token);Dolphin.Threading.Tasks.Scheduler.Drain();
        check(task.IsFaulted&&opens==0,"a canceled queued texture never opens storage");
        bool rejected=false;try{ModelMipRead.ReadAsync("huge",65569,default);}catch(ArgumentOutOfRangeException){rejected=true;}
        check(rejected,"fine texture requests cannot exceed the 128px authored-chain bound");
    }
}
