using AnimalTown;
internal static class ProfileCaptureChecks
{
    internal static void Run(Action<bool,string> check)
    {
        HandshakeObservations(check);
        var capture=new ProfileCapture(42);var packet=new int[32];var memory=new int[32];packet[16]=333;packet[28]=125;memory[7]=100;
        capture.Record(65535,33333,packet,memory);capture.Record(65536,33334,packet,memory);
        check(capture.Words[0]==65535&&capture.Words[16]==65536&&capture.Session==42,"capture preserves 32-bit identity across old video sequence wrap");
        long before=GC.GetAllocatedBytesForCurrentThread();
        for(uint i=2;i<1000;i++){memory[7]=(int)i;capture.Record(i+65535,33333,packet,memory);}
        check(GC.GetAllocatedBytesForCurrentThread()==before,"recording and overwrite accounting allocate no per-frame objects");
        check(capture.Count==240&&capture.Total==1000&&capture.Overwritten==760&&capture.MemoryPeaks[7]==999,"bounded ring retains latest frames and reports overwrite and memory peaks");
        check(capture.IntervalHistogram.Sum(x=>(long)x)==1000&&capture.PhasePeaks[12]==333,"histogram includes overwritten frames without silently dropping hitches");
        for(int i=0;i<70;i++)capture.Event(123,1,99,100);
        check(capture.EventCount==64&&capture.DroppedEvents==6,"bounded checkpoint events disclose overflow");
        int bytes=(capture.Words.Length+capture.IntervalHistogram.Length+capture.PhasePeaks.Length+capture.MemoryPeaks.Length+capture.Events.Length+capture.FineIntervalHistogram.Length+capture.Qualification.Length)*4;
        check(bytes+1024<ProfileCapture.ReservedBytes&&ProfileCapture.ReservedBytes==20*1024,"record payload retains at least a KiB for verified PPC object, block and unsplit overhead inside the 20 KiB ceiling");
        int[] words={0x3231,0x3433,0x3635,0x3837};
        check(ProfileCapture.Crc(65535,words,4)==0xa12b,"wire CRC matches CCITT little-endian bytes 12345678");
        var q=new ProfileCapture(7,1);
        q.Record(1,0,packet,memory);
        for(uint i=2;i<=301;i++)q.Record(i,250,packet,memory);
        check(q.Qualification[2]==300&&q.FineIntervalHistogram[1]==300&&q.Qualification[3]==250,"fine histogram covers overwritten intervals and excludes only the initial zero");
        check(q.TryIntervalQuantile(95,100,out uint low,out uint high)&&low==250&&high==499,"nearest-rank quantiles retain conservative sub-millisecond bounds");
        var overflow=new ProfileCapture(1);overflow.Record(1,127750,packet,memory);
        check(!overflow.TryIntervalQuantile(95,100,out low,out high)&&low==127750&&high==uint.MaxValue,"overflow percentile cannot establish a finite timing pass");
        var invalid=new ProfileCapture(1);invalid.Record(1,0,packet,memory);invalid.Record(2,0,packet,memory);
        check((invalid.Qualification[1]&ProfileCapture.InvalidClock)!=0,"a later zero interval is invalid rather than another warmup sample");
        invalid=new ProfileCapture(1);invalid.Record(1,-1,packet,memory);
        check((invalid.Qualification[1]&ProfileCapture.InvalidClock)!=0,"reversed timestamps cannot become unsigned hitches");
        q.ObserveRetraces(uint.MaxValue-1);q.ObserveRetraces(1);
        check(q.Qualification[10]==1&&q.Qualification[11]==2&&q.Qualification[12]==3,"unsigned VI wrap retains actual missed retraces relative to the declared cadence");
        q.ObserveRetraces(1);check(q.Qualification[13]==1&&(q.Qualification[1]&ProfileCapture.InvalidRetraces)!=0,"duplicate completion of one presentation invalidates VI evidence");
        var heap=Heap();check(ProfileCapture.CanAdmit(heap),"capture can use a real hole when exposed heap extent equals capacity");
        heap[6]=ProfileCapture.ReservedBytes+32767;check(!ProfileCapture.CanAdmit(heap),"total free memory cannot substitute for a usable contiguous capture block");
        heap=Heap();heap[9]=ProfileCapture.ReservedBytes+262143;check(!ProfileCapture.CanAdmit(heap),"physical headroom remains protected");
        heap=Heap();heap[1]|=0x200;check(!ProfileCapture.CanAdmit(heap),"inconsistent heap counters cannot admit a capture");
        heap=Heap();q=new ProfileCapture(8);q.ObserveHeap(heap);heap[2]+=100;heap[5]-=100;q.ObserveHeap(heap);
        check(q.Qualification[15]==1048676&&q.Qualification[16]==6291456&&q.Qualification[17]==heap[5],"occupied peaks and payload minima remain distinct from extent");
        heap[14]++;q.ObserveHeap(heap);check((q.Qualification[1]&ProfileCapture.HeapChanged)!=0,"heap reinitialization invalidates a mixed measurement window");
        q=new ProfileCapture(9);q.ObserveOnline(uint.MaxValue,0,0);q.ObserveOnline(1,0,0);
        check(q.Qualification[5]==uint.MaxValue&&(q.Qualification[1]&ProfileCapture.CounterOverflow)!=0,"saturating accumulated work is disclosed");
        q=Fixture();var frozen=(uint[])q.Qualification.Clone();uint total=q.Total;
        q.Record(999,1,packet,memory);q.Event(999,1,1,1);q.ObserveHeap(Heap());q.ObserveOnline(1,1,1);q.ObserveService(1,1);q.ObserveAllocationWindow(1,true);q.Invalidate(1);
        check(q.Frozen&&q.Total==total&&q.Qualification.SequenceEqual(frozen),"freeze makes every recording API immutable");
        var source=new uint[5];check(ProfileQualificationExport.ReadSourceIdentity(Identity,source)&&source[0]==0x01234567&&source[4]==0x01234567,"full forty-character source identity survives export");
        check(!ProfileQualificationExport.ReadSourceIdentity("ANIMALTOWN-CONTENT-1\n0123456789ab\n",source),"display commit abbreviation cannot become source provenance");
        check(source.All(word=>word==0),"invalid source identity clears stale provenance");
        var phases=new ProfileCapture(1);phases.ObservePresentationPhase(1);phases.ObservePresentationPhase(2);
        check((phases.Qualification[1]&256)!=0,"setup and gameplay frames cannot form a steady-state percentile window");
        var frames=new ProfileCapture(1,1);frames.ObservePresentation(10,10);frames.Record(1,0,packet,memory);
        frames.ObservePresentation(12,12);frames.Record(2,33333,packet,memory);frames.Freeze();
        check((frames.Qualification[1]&512)!=0&&frames.Qualification[11]==0,"extra loading presentations invalidate interval coverage without inventing missed retraces");
        frames=new ProfileCapture(1,1);frames.ObservePresentation(uint.MaxValue,uint.MaxValue);frames.Record(1,0,packet,memory);
        frames.ObservePresentation(0,0);frames.Record(2,33333,packet,memory);frames.Freeze();
        check((frames.Qualification[0]&128)!=0&&frames.Qualification[1]==0,"presentation and VI counters support unsigned wrap with full coverage");
        frames=new ProfileCapture(1,1);frames.Record(1,0,packet,memory);frames.Record(2,33333,packet,memory);frames.Freeze();
        check((frames.Qualification[0]&128)==0&&(frames.Qualification[1]&512)!=0,"unobserved presentations cannot qualify a timing window");
        ProfileQualificationExport.ReadSourceIdentity(Identity,source);heap=Heap();var network=Network();var wire=new int[16];
        int crc=ProfileQualificationExport.AggregateCrc(q,heap,memory,source,network);
        check(crc>=0&&ProfileQualificationExport.WritePacket(q,heap,memory,source,network,101,0,crc,wire)&&wire[6]==1&&wire[8]==3,"frozen export starts with its versioned aggregate receipt");
        before=GC.GetAllocatedBytesForCurrentThread();
        for(int i=0;i<ProfileQualificationExport.PacketCount;i++)ProfileQualificationExport.WritePacket(q,heap,memory,source,network,101,i,crc,wire);
        check(GC.GetAllocatedBytesForCurrentThread()==before&&wire[6]==255&&wire[15]==ProfileCapture.Crc(65535,wire,15),"all frozen packets reuse caller storage and end with a checked receipt");
        check(q.ObservationWord(3)==101&&q.ObservationWord(4)==1&&q.ObservationWord(5)==101&&(q.ObservationWord(1)&ProfileCapture.ObservationComplete)!=0&&q.ObservationWord(2)==0,
            "scene count/sequence and actual observations cover every frozen gameplay frame");
        check(q.ObservationWord(12)==1&&q.ObservationWord(30)==q.ObservationWord(31)&&q.ObservationWord(32)==3&&q.ObservationWord(35)==0,
            "room, winter/snow and actual submission all/any masks retain the full window");
        var observed=new ProfileCapture(8);observed.BeginObservationWindow(1000);SampleScene(observed,1);before=GC.GetAllocatedBytesForCurrentThread();
        for(uint i=2;i<1000;i++)SampleScene(observed,i);
        check(GC.GetAllocatedBytesForCurrentThread()==before,"scene, camera, roster and public protocol scalar rollups allocate no per-frame objects");
        var last=observed.ObservationWord(5);observed.EndObservationWindow(2000);observed.Freeze();SampleScene(observed,1001);observed.ObserveAdapterBegin(1001,3000);
        check(observed.ObservationWord(5)==last&&observed.ObservationWord(60)==0,"freeze also makes observation and adapter metadata immutable");
        observed=new ProfileCapture(1);observed.BeginObservationWindow(1000);observed.ObserveAdapterBegin(0,999);
        check((observed.ObservationWord(2)&ProfileCapture.ObservationClockInvalid)!=0,"adapter work before the capture start anchor cannot qualify initial setup");
        observed=new ProfileCapture(1);observed.ObserveScene(1,0,0,0,0,true,0,1,2,0,0,0,0,1,0);observed.ObserveScene(3,0,0,0,0,true,0,1,2,0,0,0,0,1,0);
        check((observed.ObservationWord(2)&ProfileCapture.ObservationSequenceInvalid)!=0,"missing connection observation or skipped scene sequence is disclosed");
        observed=new ProfileCapture(1);observed.ObserveScene(1,0,0,0,0,true,0,1,2,0,0,0,0,1,3);
        observed.ObserveSceneConnection(1,true,19,2,1,true,7,true,13,123,101,13,123,true,0x501,19,2);
        check(observed.ObservationWord(46)==1&&observed.ObservationWord(55)==1&&observed.ObservationWord(52)==0x501&&observed.ObservationWord(36)==7,
            "only validated public upgrade/Pong and current-connection roster evidence is recorded");
        observed.ObserveScene(2,0,0,0,0,true,0,1,2,0,0,0,0,1,3);
        observed.ObserveSceneConnection(2,true,20,2,2,false,7,false,0,0,0,0,0,false,0,0,0);
        check(observed.ObservationWord(42)==1&&observed.ObservationWord(58)==1&&observed.ObservationWord(39)==1&&(observed.ObservationWord(2)&ProfileCapture.ObservationProtocolInvalid)!=0,
            "reconnect/epoch changes and missing current roster/protocol evidence cannot look continuously steady");
        observed=new ProfileCapture(1);check(ProfileQualificationExport.WriteLivePacket(observed,7,0x90,0x00010300,unchecked((uint)(-2*65536)),3*65536,wire)&&wire[0]==0x4152&&wire[15]==ProfileCapture.Crc(65535,wire,15),
            "live waypoint packets retain session, completed sequence and signed coordinates with CRC");
        observed=new ProfileCapture(1);observed.Record(1,0,packet,memory);
        observed.ObserveScene(1,0,4,0,0,false,0,0,0,0,0,0,0,0,0);
        observed.ObserveSceneConnection(1,false,0,255,0,false,0,false,0,0,0,0,0,false,0,0,0);observed.Freeze();
        check(observed.ObservationWord(59)>>16==1&&(observed.ObservationWord(1)&ProfileCapture.ObservationComplete)!=0&&observed.ObservationWord(2)==0,
            "loading presentations preserve complete scene coverage and explicitly count their absent world camera");
        observed=new ProfileCapture(1);observed.ObserveScene(1,0,0,0,0,false,0,0,0,0,0,0,0,0,0);
        check((observed.ObservationWord(2)&ProfileCapture.ObservationCameraMissing)!=0,"a missing world camera remains invalid rather than looking like a loading sample");
    }
    const string Identity="ANIMALTOWN-CONTENT-1\n0123456789abcdef0123456789abcdef01234567\nfixture\n";
    static int[] Heap()=>new[]{2,3,1048576,6291456,6291456,5000000,4000000,1703936,1703936,16777216,8388608,0,123,4,1,2097152};
    static int[] Network()=>new[]{1,79,3,4096,8192,12288,1,2,3,0,0,0,512,4200,0,0};
    static ProfileCapture Fixture()
    {
        var q=new ProfileCapture(0x12345678,1);var packet=new int[32];var memory=new int[32];
        q.BeginObservationWindow(1000);q.ObservePresentation(100,50);q.Record(1,0,packet,memory);SampleScene(q,1);
        for(uint i=2;i<=101;i++){q.ObservePresentation(99+i,49+i);q.Record(i,33333,packet,memory);SampleScene(q,i);}
        q.ObserveHeap(Heap());q.ObserveOnline(200,0,0);q.ObserveService(10,0);q.ObserveAllocationWindow(0,true);
        q.ObserveNetworkMaximum(100);q.ObservePresentationPhase(1);q.EndObservationWindow(4000000);q.Freeze();return q;
    }
    static void SampleScene(ProfileCapture capture,uint sequence)
    {
        capture.ObserveScene(sequence,0,0,32*65536+(int)sequence,30*65536,true,32*65536,10*65536,40*65536,32*65536,0,20*65536,111,3,0);
        capture.ObserveSceneConnection(sequence,false,0,255,0,false,0,false,0,0,0,0,0,false,0,0,0);
    }
    sealed class Mask : AnimalTown.Online.IOnlineMaskSource
    {readonly uint value;internal Mask(uint value){this.value=value;}public uint NextMask()=>value;}
    static void HandshakeObservations(Action<bool,string> check)
    {
        var upgrade=new AnimalTown.Online.OnlineWebSocketUpgrade("https://town.example",new Mask(123));
        check(upgrade.RequestProtocolLength==0&&!upgrade.ResponseValidated,"configured protocol constants do not masquerade as transmitted/validated observations");
        upgrade.ObserveRequestSent();
        string request=System.Text.Encoding.ASCII.GetString(upgrade.Request);string key=request.Split("Sec-WebSocket-Key: ")[1].Split("\r\n")[0];
        string response="HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: "+AnimalTown.Online.OnlineWebSocketUpgrade.AcceptKey(key)+"\r\nSec-WebSocket-Protocol: animaltown.v1\r\n\r\n";
        byte[] bytes=System.Text.Encoding.ASCII.GetBytes(response);
        check(upgrade.ReadResponse(bytes,bytes.Length,out _)==AnimalTown.Online.OnlineFrameRead.Complete&&upgrade.ResponseValidated&&upgrade.ResponseStatus==101&&
            upgrade.RequestProtocolLength==13&&upgrade.ResponseProtocolLength==13&&upgrade.RequestProtocolHash==upgrade.ResponseProtocolHash,
            "successful actual upgrade validates and retains only public status/subprotocol observations");
        byte[] invalid=System.Text.Encoding.ASCII.GetBytes(response.Replace("animaltown.v1","other"));upgrade.ReadResponse(invalid,invalid.Length,out _);
        check(!upgrade.ResponseValidated&&upgrade.ResponseProtocolHash==0,"an invalid response cannot retain an earlier valid handshake stamp");
        var other=new AnimalTown.Online.OnlineWebSocketUpgrade("https://different.example",new Mask(456));other.ObserveRequestSent();
        check(other.RequestProtocolHash==upgrade.RequestProtocolHash,"public protocol fingerprint excludes hostname and nonce material");
        int at=System.Text.Encoding.ASCII.GetString(other.Request).IndexOf("animaltown.v1",StringComparison.Ordinal);other.Request[at]=(byte)'x';other.ObserveRequestSent();
        check(other.RequestProtocolHash!=upgrade.RequestProtocolHash,"request observation reads actual sent-buffer bytes rather than the protocol constant");
    }
    internal static void WritePackets(string path)
    {
        var q=Fixture();var heap=Heap();var memory=new int[32];var source=new uint[5];var network=Network();
        if(!ProfileQualificationExport.ReadSourceIdentity(Identity,source))throw new Exception("Fixture source identity invalid");
        int aggregate=ProfileQualificationExport.AggregateCrc(q,heap,memory,source,network);
        var packets=new int[ProfileQualificationExport.PacketCount][];
        for(int i=0;i<packets.Length;i++){packets[i]=new int[16];if(!ProfileQualificationExport.WritePacket(q,heap,memory,source,network,101,i,aggregate,packets[i]))throw new Exception("Fixture packet failed");}
        Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(path))!);
        File.WriteAllText(path,System.Text.Json.JsonSerializer.Serialize(packets));
    }
}
