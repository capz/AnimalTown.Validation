using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Net.WebSockets;
using System.Security.Cryptography;
using System.Text.Json;
using AnimalTown;
using AnimalTown.Online;

// Real HTTP admission and recipient gameplay clients. This supplements the
// reconnect/gate-generation checks in VisitChecks without advancing DB clocks.
static class UnattendedVisitChecks
{
    sealed record Player(string Id,string Account,string Device,string Fingerprint);
    public static async Task Run(string origin,Action<bool,string> check)
    {
        var uri=new Uri(origin,UriKind.Absolute);
        if(uri.Scheme!="https"&&!(uri.Scheme=="http"&&uri.IsLoopback))throw new ArgumentException("Public unattended checks require HTTPS/WSS");
        using var api=new HttpClient{BaseAddress=uri,Timeout=TimeSpan.FromSeconds(15)};
        // The aggregate's earlier 480s parent deadline remains authoritative.
        // This same upper bound also cancels standalone HTTP work and backoff.
        using var httpDeadline=new CancellationTokenSource(TimeSpan.FromMinutes(8));
        string suffix=Guid.NewGuid().ToString("N")[..7];
        async Task<JsonElement> Request(HttpMethod method,string path,object? body=null,string? token=null,int status=200,string? error=null)
        {
            using var request=new HttpRequestMessage(method,path);
            if(token!=null)request.Headers.Authorization=new AuthenticationHeaderValue("Bearer",token);
            if(body!=null)request.Content=JsonContent.Create(body);
            using var response=await FixtureHttp.SendAsync(api,request,httpDeadline.Token);
            check((int)response.StatusCode==status,$"Unattended fixture HTTP status: expected {status}, got {(int)response.StatusCode}");
            using var json=JsonDocument.Parse(await response.Content.ReadAsStringAsync(httpDeadline.Token));var result=json.RootElement.Clone();
            if(error!=null)check(result.GetProperty("error").GetString()==error,"Admission refusal retains its expected public reason");
            return result;
        }
        async Task<Player> Create(string name,int seed,bool host=false)
        {
            var registered=await Request(HttpMethod.Post,"/v1/auth/register",new{name=name+suffix,password=Convert.ToHexString(RandomNumberGenerator.GetBytes(24))});
            string id=registered.GetProperty("id").GetString()!,account=registered.GetProperty("token").GetString()!;
            ulong town=BitConverter.ToUInt64(RandomNumberGenerator.GetBytes(8));if(town==0)town=1;
            var state=new GameState(seed){Name=name,Sequence=11,Wallet=4356,Savings=9021,Tutorial=7};
            state.ResidentJobs.Enable(town,DateTimeOffset.UtcNow.ToUnixTimeSeconds());
            state.Rollover((int)(DateTimeOffset.UtcNow.ToUnixTimeSeconds()/86400),DateTime.UtcNow.Year*12+DateTime.UtcNow.Month-1);
            state.Pockets[2]=Catalog.WritingPaper;
            if(host)
            {
                if(!state.PlaceHouse(12,22,false,true))throw new Exception("Unattended fixture home plot blocked");
                state.X=32.5f;state.Z=28.5f;
                if(!HelipadSite.TryArrival(state,out _,out _))throw new Exception("Unattended fixture arrival blocked");
            }
            var start=await Request(HttpMethod.Post,"/v1/auth/link/start",new{town=town.ToString("X16")});
            await Request(HttpMethod.Post,"/v1/account/link",new{code=start.GetProperty("code").GetString()},account);
            var linked=await Request(HttpMethod.Post,"/v1/auth/link/poll",new{secret=start.GetProperty("secret").GetString()});
            string device=linked.GetProperty("token").GetString()!;
            using var stream=new MemoryStream();
            using(var writer=new BinaryWriter(stream,System.Text.Encoding.UTF8,true))
            {
                var records=SplitSaveCodec.Encode(state);byte[] commit=SplitSaveCodec.EncodeCommit(state,records);
                writer.Write(commit.Length);writer.Write(commit);foreach(var record in records){writer.Write(record.Length);writer.Write(record);}
            }
            byte[] bytes=stream.ToArray();string fingerprint=Convert.ToHexString(SHA256.HashData(bytes));
            var offer=await Request(HttpMethod.Post,$"/v1/towns/{id}/checkpoint-uploads",new{length=bytes.Length,sha256=fingerprint},device);
            for(int offset=0;offset<bytes.Length;offset+=16384)
            {
                using var upload=new HttpRequestMessage(HttpMethod.Put,$"/v1/towns/{id}/checkpoint-uploads/{offer.GetProperty("id").GetString()}/page?offset={offset}");
                upload.Headers.Authorization=new AuthenticationHeaderValue("Bearer",device);
                upload.Content=new ByteArrayContent(bytes.AsSpan(offset,Math.Min(16384,bytes.Length-offset)).ToArray());
                upload.Content.Headers.ContentType=new MediaTypeHeaderValue("application/octet-stream");
                using var response=await FixtureHttp.SendAsync(api,upload,httpDeadline.Token);check(response.IsSuccessStatusCode,"Unattended participant imports actual split-save pages");
            }
            var card=await Request(HttpMethod.Get,"/v1/online/card",token:device);
            check(card.GetProperty("revision").GetInt64()==1&&card.GetProperty("sha256").GetString()==fingerprint,"Unattended participant has an acknowledged card lineage");
            return new(id,account,device,fingerprint);
        }
        Player owner=await Create("AwayHost",1838,true),first=await Create("AwayA",1860),second=await Create("AwayB",1861),third=await Create("AwayC",1862);
        async Task Befriend(Player guest)
        {
            await Request(HttpMethod.Post,$"/v1/friends/{guest.Id}",new{},owner.Account);
            await Request(HttpMethod.Post,$"/v1/friends/{owner.Id}",new{},guest.Account);
            await TownLinks.Link(api,owner.Device,guest.Device);
        }
        foreach(var guest in new[]{first,second,third})await Befriend(guest);
        async Task<string> Visit(Player player)=>(await Request(HttpMethod.Post,"/v1/online/visits",new{host=owner.Id},player.Device)).GetProperty("id").GetString()!;
        async Task Reserve(Player player,string visit)
        {
            string reservation=Guid.NewGuid().ToString();
            await Request(HttpMethod.Post,"/v1/online/reservations",new{id=reservation,host=owner.Id,visit,revision=1,fingerprint=player.Fingerprint,profile=0},player.Device);
            await Request(HttpMethod.Post,$"/v1/online/reservations/{reservation}/activate",new{},player.Device);
        }
        async Task<Peer> Join(Player player,string visit)
        {
            var ticket=await Request(HttpMethod.Post,"/v1/gameplay/tickets",new{host=owner.Id,visit},player.Device);
            var socket=new ClientWebSocket();socket.Options.AddSubProtocol("animaltown.v1");Peer? peer=null;
            try
            {
                using var deadline=new CancellationTokenSource(TimeSpan.FromSeconds(10));
                await socket.ConnectAsync(new UriBuilder(uri){Scheme=uri.Scheme=="https"?"wss":"ws",Path="/v1/gameplay"}.Uri,deadline.Token);
                check(socket.SubProtocol=="animaltown.v1","Unattended peer negotiates the real gameplay subprotocol");
                var frame=new byte[44];OnlineWire.TryWriteHeader(frame,0,44,new(OnlineFrameType.GameplayTicket,32,0,0));Convert.FromHexString(ticket.GetProperty("ticket").GetString()!).CopyTo(frame,12);
                await socket.SendAsync(frame,WebSocketMessageType.Binary,true,deadline.Token);
                byte[] hello=new byte[12];int at=0;
                do
                {
                    var part=await socket.ReceiveAsync(hello.AsMemory(at),deadline.Token);
                    if(part.MessageType!=WebSocketMessageType.Binary||part.Count==0)throw new Exception("Unattended peer closed before hello");
                    at+=part.Count;if(part.EndOfMessage)break;if(at==hello.Length)throw new Exception("Unattended peer hello exceeded its bound");
                }while(true);
                if(OnlineWire.ReadFrame(hello,0,at,out var header,out int consumed)!=OnlineFrameRead.Complete||consumed!=at||header.Type!=OnlineFrameType.Pong||header.Sequence>2)
                    throw new Exception("Unattended peer received an invalid seat");
                peer=new Peer(socket,header);await peer.Act(client=>client.Snapshot());return peer;
            }
            catch{if(peer!=null)await peer.DisposeAsync();else{socket.Abort();socket.Dispose();}throw;}
        }
        async Task Gate(params string[] visits)
        {
            var gate=await Request(HttpMethod.Get,"/v1/online/gate",token:owner.Device);
            var actual=gate.GetProperty("guests").EnumerateArray().Select(g=>g.GetProperty("id").GetString()!).Order().ToArray();
            check(gate.GetProperty("open").GetBoolean()&&actual.SequenceEqual(visits.Order()),"Owner absence or one guest's retirement leaves precisely the intended open-gate memberships");
        }
        async Task Live(Peer peer)
        {
            await peer.Act(async client=>
            {
                await client.Snapshot();
                check(client.State.World!=null&&!client.State.NeedsSnapshot&&client.State.Wallet==4356&&client.State.Pockets[2]==Catalog.WritingPaper,
                    "An unaffected guest still receives its real world and selected private inventory");
                check(client.State.Humans[peer.Slot].Present&&client.State.Humans[peer.Slot].Id.Same(peer.Identity),"A retained guest keeps its authenticated seat identity");
            });
        }
        async Task Portal(Peer peer)
        {
            await peer.Act(async client=>
            {
                var before=client.Position;
                BuildingWorld.Entrance(client.State.World!,7,out float x,out float z);
                await client.WalkToPoint(x,z+.5f);
                check(client.Position.AcknowledgedInput>before.AcknowledgedInput&&client.Position.Room==0&&
                    (Math.Abs(client.Position.X-before.X)>65536||Math.Abs(client.Position.Z-before.Z)>65536),"A guest moves through the authoritative world after owner actor expiry");
                async Task Change(int room)
                {
                    check((await client.Command(new(){Kind=OnlineCommandKind.EnterRoom,A=7})).Status==200,"A guest uses the real nearby portal while the owner is absent");
                    long until=Environment.TickCount64+8000;
                    while(client.Position.Room!=room&&Environment.TickCount64<until)await client.Receive();
                    check(client.Position.Room==room,"The server publishes the committed guest room pose");
                }
                await Change(BuildingWorld.Space(7));await Change(0);
            });
        }
        await Request(HttpMethod.Post,"/v1/online/gate/open",new{},owner.Device);
        string a=await Visit(first),b=await Visit(second);
        await Reserve(owner,Guid.Empty.ToString());await Reserve(first,a);await Reserve(second,b);
        await using var hosted=await Join(owner,Guid.Empty.ToString());
        await using var guestA=await Join(first,a);await using var guestB=await Join(second,b);
        check(hosted.Slot==0&&guestA.Slot==1&&guestB.Slot==2&&hosted.Epoch==guestA.Epoch&&hosted.Epoch==guestB.Epoch,"Owner and two guests occupy one real three-human session");
        await Gate(a,b);
        await Request(HttpMethod.Post,"/v1/online/visits",new{host=owner.Id},third.Device,409,"town-full");
        await Live(guestA);await Live(guestB);await Gate(a,b);
        await hosted.DisposeAsync();long away=Environment.TickCount64;
        Console.WriteLine("Unattended visits: owner socket and heartbeat stopped; both guests remain connected.");
        // Production hosted_actors expiry is 60s. Keep both guests actively
        // receiving/heartbeating across the full real interval; no SQL expiry edit.
        while(Environment.TickCount64-away<65000)
        {
            await Live(guestA);await Live(guestB);
            await Task.Delay((int)Math.Min(5000,Math.Max(1,65000-(Environment.TickCount64-away))));
        }
        check(Environment.TickCount64-away>=65000,"Owner socket and heartbeat remain stopped beyond the real 60-second actor lifetime");
        string? database=Environment.GetEnvironmentVariable("ANIMALTOWN_TEST_CONNECTION");
        if(!string.IsNullOrEmpty(database))
        {
            await using var connection=new Npgsql.NpgsqlConnection(database);await connection.OpenAsync();
            await using var query=new Npgsql.NpgsqlCommand("SELECT NOT EXISTS(SELECT 1 FROM hosted_actors WHERE host=$1 AND player=$1 AND expires>clock_timestamp())",connection);
            query.Parameters.AddWithValue(Guid.Parse(owner.Id));
            check(await query.ExecuteScalarAsync() is true,"The original owner has no unexpired stored actor after its real lifetime");
        }
        await Gate(a,b);await Portal(guestA);await Portal(guestB);await Live(guestA);await Live(guestB);
        Console.WriteLine("Unattended visits: both guests moved and changed rooms after the owner-away interval.");
        await guestA.Act(client=>{check(!client.State.Humans[0].Present,"The absent owner is not retained as a live human");return Task.CompletedTask;});
        await Request(HttpMethod.Post,"/v1/online/visits",new{host=owner.Id},third.Device,409,"town-full");await Gate(a,b);

        await Request(HttpMethod.Post,$"/v1/online/visits/{a}/end",new{},owner.Device);
        check(await guestA.Ended(),"Owner removal closes precisely the selected live guest socket");
        await Request(HttpMethod.Post,"/v1/online/visits",new{host=owner.Id},first.Device,403,"gate-or-friendship-required");
        await Request(HttpMethod.Post,"/v1/gameplay/tickets",new{host=owner.Id,visit=a},first.Device,403,"active-visit-required");
        string c=await Visit(third);await Reserve(third,c);await using var guestC=await Join(third,c);
        check(guestC.Slot==guestA.Slot&&guestC.Epoch==guestB.Epoch,"A fresh authorized guest immediately reuses only the kicked seat");
        await Request(HttpMethod.Post,$"/v1/online/visits/{a}/end",new{},first.Device);
        await Live(guestC);await Live(guestB);await Gate(b,c);
        Console.WriteLine("Unattended visits: kick, denied reentry and safe seat reuse acknowledged.");

        await Request(HttpMethod.Post,$"/v1/blocks/{third.Id}",new{},status:401,error:"authentication-required");
        await Request(HttpMethod.Post,$"/v1/blocks/{third.Id}",new{},owner.Device,401,"authentication-required");
        await Live(guestC);await Gate(b,c);
        await Request(HttpMethod.Post,$"/v1/blocks/{third.Id}",new{},owner.Account);
        check(await guestC.Ended(),"An authenticated account block closes the selected guest socket");
        await Request(HttpMethod.Post,"/v1/online/visits",new{host=owner.Id},third.Device,403,"gate-or-friendship-required");
        await Request(HttpMethod.Post,"/v1/gameplay/tickets",new{host=owner.Id,visit=c},third.Device,403,"active-visit-required");
        var fourth=await Create("AwayD",1863);await Befriend(fourth);
        string d=await Visit(fourth);await Reserve(fourth,d);await using var guestD=await Join(fourth,d);
        check(guestD.Slot==guestC.Slot&&guestD.Epoch==guestB.Epoch,"A fresh authorized guest reuses only the blocked seat");
        await Live(guestD);await Live(guestB);await Gate(b,d);
        Console.WriteLine("Unattended visits: account block, denied reentry and safe seat reuse acknowledged.");
        await Request(HttpMethod.Delete,"/v1/online/gate",token:owner.Device);
        check(await guestB.Ended()&&await guestD.Ended(),"Gate closure revokes both live guest sockets");
        foreach(var player in new[]{second,fourth})await Request(HttpMethod.Post,"/v1/online/visits",new{host=owner.Id},player.Device,403,"gate-or-friendship-required");
        await Request(HttpMethod.Post,"/v1/gameplay/tickets",new{host=owner.Id,visit=b},second.Device,403,"gate-closed");
        var closed=await Request(HttpMethod.Get,"/v1/online/gate",token:owner.Device);
        check(!closed.GetProperty("open").GetBoolean()&&closed.GetProperty("guests").GetArrayLength()==0,"Closed gate retains no admitted guest memberships");
        Console.WriteLine("Unattended visits: gate closure revoked both guests and denied subsequent entry.");
    }

    // Commands and walking consume their own replies; a single receive gate
    // prevents the idle pump from racing them. Other peers keep draining frames.
    sealed class Peer:IAsyncDisposable
    {
        readonly ClientWebSocket socket;readonly HostedVisitChecks.Client client;
        readonly SemaphoreSlim ownership=new(1);readonly CancellationTokenSource stop=new();readonly Task reading;
        Exception? failure;int disposed;
        public readonly byte Slot;public readonly uint Epoch;public OnlineId Identity;
        public Peer(ClientWebSocket socket,OnlineFrameHeader hello)
        {
            this.socket=socket;Slot=(byte)hello.Sequence;Epoch=hello.Epoch;
            client=new(socket,Epoch,0,Slot);client.StartHeartbeat();reading=Read();
        }
        async Task Read()
        {
            try
            {
                while(!stop.IsCancellationRequested)
                {
                    await ownership.WaitAsync(stop.Token);
                    try{await client.Receive();}finally{ownership.Release();}
                }
            }
            catch(Exception)when(stop.IsCancellationRequested){}
            catch(Exception error){Volatile.Write(ref failure,error);}
        }
        public async Task Act(Func<HostedVisitChecks.Client,Task> action)
        {
            using var deadline=new CancellationTokenSource(TimeSpan.FromSeconds(45));
            await ownership.WaitAsync(deadline.Token);using var abort=deadline.Token.Register(socket.Abort);
            try
            {
                if(Volatile.Read(ref failure)!=null)throw new Exception("Unattended peer is no longer live");
                await action(client);deadline.Token.ThrowIfCancellationRequested();
                if(Identity.IsEmpty&&client.State.Humans[Slot].Present)Identity=client.State.Humans[Slot].Id;
            }
            finally{ownership.Release();}
        }
        public async Task<bool> Ended()
        {
            long until=Environment.TickCount64+5000;
            while(Environment.TickCount64<until)
            {
                var error=Volatile.Read(ref failure);
                if(error!=null)
                {
                    // A parser failure or receive timeout is not proof of revocation.
                    if(error is WebSocketException||error.GetType()==typeof(Exception)&&error.Message=="Online fixture connection closed")return true;
                    throw new Exception("Unattended peer failed without a transport close",error);
                }
                await Task.Delay(20);
            }
            return false;
        }
        public async ValueTask DisposeAsync()
        {
            if(Interlocked.Exchange(ref disposed,1)!=0)return;
            stop.Cancel();socket.Abort();
            try{await reading;}finally{try{client.Dispose();}finally{socket.Dispose();ownership.Dispose();stop.Dispose();}}
        }
    }
}
