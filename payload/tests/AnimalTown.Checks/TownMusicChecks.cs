using System.Buffers.Binary;
using Dolphin.Audio;
using Dolphin.Memory;
using File=Dolphin.IO.File;
using FileStream=Dolphin.IO.FileStream;

internal static class LoadingScreen
{
    internal static void Pulse(){}
}

namespace Dolphin.Memory
{
    public static partial class Aram
    {
        internal static AramBuffer? Live;
        public static bool TryAllocate(int bytes,out AramBuffer buffer)
        {
            if(Live!=null)throw new InvalidOperationException("Multiple banks allocated");
            Live=buffer=new AramBuffer(bytes);
            return true;
        }
    }

    public sealed class AramBuffer(int size) : IDisposable
    {
        internal readonly byte[] Data=new byte[size];
        internal static bool FailTransfer;
        public Task ReadAsync(int from,byte[] destination,int to,int count)
        {
            if(FailTransfer)throw new IOException("ARAM read failed");
            Array.Copy(Data,from,destination,to,count);
            return Task.CompletedTask;
        }
        public Task WriteAsync(byte[] source,int from,int to,int count)
        {
            if(FailTransfer)throw new IOException("ARAM write failed");
            Array.Copy(source,from,Data,to,count);
            return Task.CompletedTask;
        }
        public void Dispose()
        {
            if(Aram.Live!=this||AramMusic.Playing)throw new InvalidOperationException("Invalid audio bank release");
            Aram.Live=null;
        }
    }
}

namespace Dolphin.Audio
{
    internal enum AramMusicFormat { Mono16,Stereo16 }

    internal static class AramMusic
    {
        internal static bool Playing,Fail;
        internal static int Starts;
        internal static (int,AramMusicFormat,int,int,int,int) Last;
        internal static bool TryPlayLoopAt(AramBuffer bank,int offset,AramMusicFormat format,int frames,int rate,int start,int end,float volume)
        {
            if(Playing||bank!=Aram.Live)throw new InvalidOperationException("Invalid music voice");
            if(Fail)return false;
            Last=(offset,format,frames,rate,start,end);
            Starts++;
            return Playing=true;
        }
        internal static void Stop()=>Playing=false;
    }
}

internal static class TownMusicChecks
{
    private static void Put(byte[] bytes,int at,int word)=>BinaryPrimitives.WriteInt32BigEndian(bytes.AsSpan(at),word);

    private static void Track(byte[] data,int entry,int at,int frames,int channels,int loop)
    {
        int length=32+((frames*channels*2+31)&~31);
        Put(data,entry,at);Put(data,entry+4,length);
        Put(data,at,0x41544d32);Put(data,at+4,1);Put(data,at+8,24000);Put(data,at+12,channels);
        Put(data,at+16,frames);Put(data,at+20,length-32);Put(data,at+28,loop);
        Array.Fill(data,(byte)entry,at+32,frames*channels*2);
        uint hash=2166136261;
        for(int i=0;i<length;i++)if(i<24||i>=28)hash=unchecked((hash^data[at+i])*16777619);
        Put(data,at+24,unchecked((int)hash));
    }

    internal static void Run(Action<bool,string> check)
    {
        var open=File.Open;
        Aram.Reset();
        var data=new byte[24+32+8224+32+2048];
        Put(data,0,0x41544231);Put(data,4,2);
        Track(data,8,24,2049,2,127);
        Track(data,16,24+32+8224,1024,1,16);
        var stream=new FileStream(data);
        try{
            File.Open=null!;
            TownMusic.Start(0);
            check(Aram.Live==null&&!AramMusic.Playing,"no bank is silent");
            File.Open=_=>stream=new FileStream(data);
            TownMusic.Start(0);
            var bank=Aram.Live;
            check(stream.Closed&&stream.MaximumRead<=4096&&stream.Position==data.Length,"bounded reads and close after preload");
            check(bank!=null&&bank.Data.Length==8224+2048&&bank.Data.AsSpan(0,8224).SequenceEqual(data.AsSpan(56,8224))&&
                  bank.Data.AsSpan(8224).SequenceEqual(data.AsSpan(88+8224)),"both tracks resident including alignment padding");
            check(AramMusic.Last==(0,AramMusicFormat.Stereo16,2049,24000,127,2049),"first track preserves exact loop");
            int reads=stream.Reads,starts=AramMusic.Starts;
            TownMusic.SelectDay(2);
            check(AramMusic.Starts==starts,"same selection keeps playing");
            TownMusic.SelectDay(-1);
            check(AramMusic.Last==(8224,AramMusicFormat.Mono16,1024,24000,16,1024)&&AramMusic.Starts==starts+1&&
                  bank==Aram.Live&&stream.Reads==reads,"day rollover switches ranges without IO");
            TownMusic.Stop();TownMusic.Stop();
            check(!AramMusic.Playing&&Aram.Live==null,"stop retires the voice before releasing the bank");
            data[^1]^=1;
            TownMusic.Start(0);
            check(Aram.Live==null&&stream.Closed&&!AramMusic.Playing,"corrupt unselected track releases the whole bank");
            data[^1]^=1;
            AramBuffer.FailTransfer=true;
            TownMusic.Start(0);
            check(Aram.Live==null&&stream.Closed,"failed upload cleans up");
            AramBuffer.FailTransfer=false;
            AramMusic.Fail=true;
            TownMusic.Start(0);
            check(Aram.Live==null&&stream.Closed&&!AramMusic.Playing,"failed playback cleans up");
            AramMusic.Fail=false;
            Aram.FreeBytes=ModelResidency.AramReserve+ModelResidency.ColdBudget;
            TownMusic.Start(0);
            check(Aram.Live==null&&stream.Position==24,"preserve model budget before uploading audio");
            Aram.Reset();
            Put(data,16,24);
            TownMusic.Start(0);
            check(Aram.Live==null&&stream.Position==24,"overlapping tracks rejected before upload");
        }finally{
            TownMusic.Stop();File.Open=open;AramMusic.Fail=AramBuffer.FailTransfer=false;Aram.Reset();
        }
    }
}
