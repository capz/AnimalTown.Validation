using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Net.WebSockets;
using System.Security.Cryptography;
using System.Text.Json;
using AnimalTown;
using AnimalTown.Online;
using Npgsql;

static partial class DolphinTargetFixture
{
    sealed record ResourceObservation(int slot,uint epoch,int room,float x,float z,int species,bool connected,string membership_sha256);
    sealed record ResourceUpgrade(int http_status,string subprotocol,int wire_version,string type,uint epoch,uint slot,string membership_sha256,long device_generation);
    sealed class ResourceControlError(string code):Exception {internal string Code=>code;}
    sealed class ResourceCompanion(Player player,ResourceUpgrade upgrade,int species)
    {
        // Client.Command/Walk consume frames themselves. One gate owns every
        // receive, including the idle pump; commands cannot race a background read.
        readonly SemaphoreSlim ownership=new(1);readonly CancellationTokenSource stop=new();Task? reading;int stopped;
        ResourceObservation observation=new((int)upgrade.slot,upgrade.epoch,0,0,0,species,true,upgrade.membership_sha256);
        internal ResourceObservation Observation=>Volatile.Read(ref observation);
        internal ResourceUpgrade Upgrade=>upgrade;
        internal volatile string? Failure;
        void Publish(){var p=player.Client!.Position;Volatile.Write(ref observation,new((int)upgrade.slot,upgrade.epoch,p.Room,p.X/65536f,p.Z/65536f,species,player.Socket?.State==WebSocketState.Open,upgrade.membership_sha256));}
        internal void Start()
        {
            Publish();reading=Task.Run(async()=>
            {
                try
                {
                    while(!stop.IsCancellationRequested)
                    {
                        await ownership.WaitAsync(stop.Token);
                        try{await player.Client!.Receive();Publish();}finally{ownership.Release();}
                    }
                }
                catch(Exception error)when(stop.IsCancellationRequested){_ = error;}
                catch(Exception error){Failure="companion-"+error.GetType().Name;}
            });
        }
        internal async Task Act(Func<HostedVisitChecks.Client,Task> action)
        {
            using var timeout=new CancellationTokenSource(TimeSpan.FromMinutes(3));await ownership.WaitAsync(timeout.Token);
            // Abort pending IO at the overall deadline and await its unwind
            // before releasing the single receive owner. No orphan Receive.
            using var abort=timeout.Token.Register(()=>player.Socket?.Abort());
            try{if(Failure!=null)throw new ResourceControlError("companion-unavailable");await action(player.Client!);timeout.Token.ThrowIfCancellationRequested();Publish();}
            finally{ownership.Release();}
        }
        internal async Task Stop()
        {
            if(Interlocked.Exchange(ref stopped,1)!=0)return;
            try{stop.Cancel();player.Socket?.Abort();if(reading!=null)await reading;}
            finally
            {
                try{await DolphinTargetFixture.Stop(player);}
                finally{stop.Dispose();ownership.Dispose();Volatile.Write(ref observation,Observation with{connected=false});}
            }
        }
    }
    public static async Task RunResource(string origin,string prepared,string output)
    {
        if(!OnlineCardCredential.ValidOrigin(origin)||!Uri.TryCreate(origin,UriKind.Absolute,out var uri)||uri.Scheme!="https")throw new FormatException("resource-public-https-required");
        var inputs=PreparedResources.Load(prepared);
        if(File.Exists(output)||Directory.Exists(output)&&Directory.EnumerateFileSystemEntries(output).Any())throw new IOException("Resource output must be new or empty");
        Directory.CreateDirectory(output);using var api=new HttpClient{BaseAddress=uri,Timeout=TimeSpan.FromSeconds(20)};
        async Task<JsonElement> Request(HttpMethod method,string path,object? body=null,string? token=null)
        {
            using var request=new HttpRequestMessage(method,path);if(token!=null)request.Headers.Authorization=new AuthenticationHeaderValue("Bearer",token);
            if(body!=null)request.Content=JsonContent.Create(body);using var response=await api.SendAsync(request);
            if(!response.IsSuccessStatusCode)throw new ResourceControlError("resource-http-"+(int)response.StatusCode);
            using var json=JsonDocument.Parse(await response.Content.ReadAsStringAsync());return json.RootElement.Clone();
        }
        async Task<Player> Create(Disk card,bool upload)
        {
            var state=new SaveRepository(card).Load()??throw new FormatException("resource-home-missing");string town=state.Town.Jobs.TownId.ToString("X16");
            var account=await Request(HttpMethod.Post,"/v1/auth/register",new{name="RT"+Guid.NewGuid().ToString("N")[..12],password=Convert.ToHexString(RandomNumberGenerator.GetBytes(24))});
            Guid id=account.GetProperty("id").GetGuid();string browser=account.GetProperty("token").GetString()!;
            var start=await Request(HttpMethod.Post,"/v1/auth/link/start",new{town});
            await Request(HttpMethod.Post,"/v1/account/link",new{code=start.GetProperty("code").GetString()},browser);
            var linked=await Request(HttpMethod.Post,"/v1/auth/link/poll",new{secret=start.GetProperty("secret").GetString()});
            var player=new Player(id,browser,linked.GetProperty("deviceId").GetGuid(),town,card)
            {Access=linked.GetProperty("token").GetString()!,Refresh=linked.GetProperty("refreshToken").GetString()!,RenewAt=DateTime.UtcNow.AddSeconds(540)};
            if(upload)
            {
                byte[] bytes=Envelope(card);var offered=await Request(HttpMethod.Post,$"/v1/towns/{id}/checkpoint-uploads",new{length=bytes.Length,sha256=Convert.ToHexString(SHA256.HashData(bytes))},player.Access);
                for(int offset=0;offset<bytes.Length;offset+=16384)
                {
                    using var request=new HttpRequestMessage(HttpMethod.Put,$"/v1/towns/{id}/checkpoint-uploads/{offered.GetProperty("id").GetGuid()}/page?offset={offset}");
                    request.Headers.Authorization=new AuthenticationHeaderValue("Bearer",player.Access);request.Content=new ByteArrayContent(bytes.AsSpan(offset,Math.Min(16384,bytes.Length-offset)).ToArray());request.Content.Headers.ContentType=new MediaTypeHeaderValue("application/octet-stream");
                    using var response=await api.SendAsync(request);if(!response.IsSuccessStatusCode)throw new ResourceControlError("resource-upload-"+(int)response.StatusCode);
                }
            }
            return player;
        }
        var owner=await Create(inputs.Owner,false);var guests=new[]{await Create(inputs.Companions[0],true),await Create(inputs.Companions[1],true)};
        int ownerSpecies=new SaveRepository(owner.Card).Load()!.Species;
        foreach(var guest in guests){await Request(HttpMethod.Post,$"/v1/friends/{guest.Id}",new{},owner.Browser);await Request(HttpMethod.Post,$"/v1/friends/{owner.Id}",new{},guest.Browser);}
        // Both actual target runs receive the same linked owner card. Baseline
        // never opens a connection. Only these explicit public preferences opt
        // into diagnostics; no calendar, AI or rendering preview is enabled.
        new OnlineCredentialStore(owner.Card).Save(null,new(origin,owner.Town,owner.Id.ToString(),owner.Device.ToString(),owner.Refresh,1));
        var service=new byte[256];service[0]=1;service[1]=(byte)origin.Length;for(int i=0;i<origin.Length;i++)service[i+2]=(byte)origin[i];
        uint crc=SaveCodec.Crc(service,0,252);for(int i=0;i<4;i++)service[252+i]=(byte)(crc>>(i*8));owner.Card.Files["AnimalTown-Service"]=service;
        owner.Card.Files["AnimalTown-Debug"]=new DevConfig().Encode();
        owner.Card.Files["AnimalTown-Video"]=new UserOptions{ShowDebugMenus=true,Widescreen=false,Resolution=0,EdgeSmoothing=true}.Encode();
        WriteCard(owner.Card,Path.Combine(output,"baseline","card"));WriteCard(owner.Card,Path.Combine(output,"online","card"));
        string database=Environment.GetEnvironmentVariable("ANIMALTOWN_TEST_CONNECTION")??throw new Exception("Resource fixture requires its disposable database");
        await using var connection=new NpgsqlConnection(database);await connection.OpenAsync();
        var actors=new ResourceCompanion?[2];var upgrades=new List<ResourceUpgrade>();var budget=new ResourceTargetBudget();bool joined=false,seenOwnerActive=false,returned=false,fenced=false,reconnected=false,stopRequested=false;
        long activeRevision=0,lastCommand=0;string lastFingerprint="",lastFileHash="";JsonElement? lastAck=null;Guid fence=Guid.Empty,priorConnection=Guid.Empty;
        async Task<ResourceCompanion> Connect(Player guest,int index,bool renew=false)
        {
            if(renew||DateTime.UtcNow>=guest.RenewAt)
            {
                var renewed=await Request(HttpMethod.Post,"/v1/auth/device/renew",new{deviceId=guest.Device,refreshToken=guest.Refresh,rotationId=Guid.NewGuid()});
                guest.Access=renewed.GetProperty("token").GetString()!;guest.Refresh=renewed.GetProperty("refreshToken").GetString()!;guest.RenewAt=DateTime.UtcNow.AddSeconds(540);
            }
            if(guest.Visit==Guid.Empty)
            {
                // The console's card is imported only after launch.
                await TownLinks.Link(api,owner.Access,guest.Access);
                guest.Visit=(await Request(HttpMethod.Post,"/v1/online/visits",new{host=owner.Id},guest.Access)).GetProperty("id").GetGuid();
                Guid reservation=Guid.NewGuid();string fingerprint=Convert.ToHexString(SHA256.HashData(Envelope(guest.Card)));
                await Request(HttpMethod.Post,"/v1/online/reservations",new{id=reservation,host=owner.Id,visit=guest.Visit,revision=1,fingerprint,profile=0},guest.Access);
                await Request(HttpMethod.Post,$"/v1/online/reservations/{reservation}/activate",new{},guest.Access);
            }
            var ticket=await Request(HttpMethod.Post,"/v1/gameplay/tickets",new{host=owner.Id,visit=guest.Visit},guest.Access);
            var socket=new ClientWebSocket();socket.Options.AddSubProtocol("animaltown.v1");socket.Options.CollectHttpResponseDetails=true;
            using var setupDeadline=new CancellationTokenSource(TimeSpan.FromSeconds(45));
            using var setupAbort=setupDeadline.Token.Register(socket.Abort);
            try
            {
                using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(15));await socket.ConnectAsync(new UriBuilder(origin){Scheme="wss",Path="/v1/gameplay"}.Uri,timeout.Token);
                var frame=new byte[44];OnlineWire.TryWriteHeader(frame,0,frame.Length,new(OnlineFrameType.GameplayTicket,32,0,0));Convert.FromHexString(ticket.GetProperty("ticket").GetString()!).CopyTo(frame,12);
                await socket.SendAsync(frame,WebSocketMessageType.Binary,true,timeout.Token);Array.Clear(frame,0,frame.Length);
                var hello=new byte[64];int count=0;
                while(true){if(count==hello.Length)throw new ResourceControlError("resource-hello-size");var part=await socket.ReceiveAsync(hello.AsMemory(count),timeout.Token);if(part.MessageType!=WebSocketMessageType.Binary||part.Count==0)throw new ResourceControlError("resource-hello-type");count+=part.Count;if(part.EndOfMessage)break;}
                if(OnlineWire.ReadFrame(hello,0,count,out var header,out int consumed)!=OnlineFrameRead.Complete||consumed!=count||header.Type!=OnlineFrameType.Pong||header.Epoch==0||header.Sequence!=(uint)(index+1)||socket.SubProtocol!="animaltown.v1"||(int)socket.HttpStatusCode!=101)throw new ResourceControlError("resource-hello-contract");
                long deviceGeneration;
                await using(var query=new NpgsqlCommand("SELECT generation FROM devices WHERE id=$1 AND player=$2",connection))
                {query.Parameters.AddWithValue(guest.Device);query.Parameters.AddWithValue(guest.Id);deviceGeneration=(long)(await query.ExecuteScalarAsync()??throw new ResourceControlError("resource-device-missing"));}
                var upgrade=new ResourceUpgrade((int)socket.HttpStatusCode,socket.SubProtocol,hello[0],header.Type.ToString(),header.Epoch,header.Sequence,Hash(guest.Visit.ToByteArray()),deviceGeneration);
                if(!budget.TryUpgrade())throw new ResourceControlError("resource-upgrade-limit");upgrades.Add(upgrade);
                guest.Socket=socket;guest.Client=new(socket,header.Epoch,0,(byte)header.Sequence);guest.Client.StartHeartbeat();await guest.Client.Snapshot();
                long deadline=Environment.TickCount64+15000;while(guest.Client.Position.X==0){if(Environment.TickCount64>=deadline)throw new ResourceControlError("resource-pose-timeout");await guest.Client.Receive();}
                setupDeadline.Token.ThrowIfCancellationRequested();
                var actor=new ResourceCompanion(guest,upgrade,index+1);actor.Start();return actor;
            }
            catch{socket.Abort();socket.Dispose();guest.Client?.Dispose();guest.Client=null;guest.Socket=null;throw;}
        }
        async Task<int[]> LeaseSeconds()
        {
            var result=new int[2];
            for(int i=0;i<2;i++)
            {
                await using var query=new NpgsqlCommand("SELECT greatest(0,floor(extract(epoch FROM access_expires-clock_timestamp())))::int FROM devices WHERE id=$1 AND player=$2 AND revoked_at IS NULL AND expires>clock_timestamp()",connection);
                query.Parameters.AddWithValue(guests[i].Device);query.Parameters.AddWithValue(guests[i].Id);result[i]=(int?)await query.ExecuteScalarAsync()??0;
            }
            return result;
        }
        object[] Observations()=>actors.Where(a=>a!=null).Select(a=>(object)a!.Observation).ToArray();
        int[] lastPreparedSeconds=[];
        object Ack(ResourceTargetRequest request,string status,string error)=>new{schema=1,id=request.Id,operation=request.Operation,status,error,returned,companions=Observations(),prepared_access_seconds=lastPreparedSeconds};
        async Task Perform(ResourceTargetRequest request,Guid current)
        {
            if(request.Operation=="stop")
            {if(seenOwnerActive&&!returned)throw new ResourceControlError("return-pending");stopRequested=true;return;}
            if(request.Operation=="prepare")
            {
                if(!joined||returned)throw new ResourceControlError("prepare-not-active");
                if(!budget.TryPrepare())throw new ResourceControlError("resource-prepare-limit");
                var remaining=await LeaseSeconds();
                for(int i=0;i<2;i++)if(remaining[i]<request.Seconds)
                {
                    await actors[i]!.Stop();actors[i]=await Connect(guests[i],i,true);
                }
                lastPreparedSeconds=await LeaseSeconds();
                if(lastPreparedSeconds.Any(seconds=>seconds<request.Seconds))throw new ResourceControlError("prepare-insufficient-lease");
                return;
            }
            if(request.Operation=="fence")
            {
                if(!seenOwnerActive||returned||current==Guid.Empty||fenced)throw new ResourceControlError("fence-not-active");
                priorConnection=current;fence=Guid.NewGuid();await using var fault=new NpgsqlCommand("UPDATE hosted_actors SET connection=$2 WHERE host=$1 AND player=$1 AND connection=$3",connection);
                fault.Parameters.AddWithValue(owner.Id);fault.Parameters.AddWithValue(fence);fault.Parameters.AddWithValue(current);if(await fault.ExecuteNonQueryAsync()!=1)throw new ResourceControlError("fence-session-changed");fenced=true;return;
            }
            int index=request.Companion-1;var actor=actors[index]??throw new ResourceControlError("companions-not-joined");
            await actor.Act(async client=>
            {
                if(request.Operation=="stage")
                {if(client.Position.Room!=0)throw new ResourceControlError("outdoor-stage-only");foreach(var point in inputs.Staging[index])await client.WalkToPoint(point.X,point.Z);}
                else if(request.Operation=="walk")
                {var point=inputs.Route[request.Point];if(point.Room!=0||client.Position.Room!=0)throw new ResourceControlError("outdoor-walk-only");await client.WalkToPoint(point.X,point.Z);}
                else
                {
                    int building=request.Operation=="exit-room"?BuildingWorld.Building(client.Position.Room):request.Building;
                    if(request.Operation=="exit-room"&&(client.Position.Room==0||building is not (3 or 7))||request.Operation=="enter-room"&&client.Position.Room!=0)throw new ResourceControlError("portal-room-mismatch");
                    var reply=await client.Command(new(){Kind=OnlineCommandKind.EnterRoom,A=building});if(reply.Status!=200)throw new ResourceControlError("portal-rejected");
                    int expected=request.Operation=="exit-room"?0:BuildingWorld.Space(building);long deadline=Environment.TickCount64+15000;
                    while(client.Position.Room!=expected){if(Environment.TickCount64>=deadline)throw new ResourceControlError("portal-observation-timeout");await client.Receive();}
                }
            });
        }
        DateTime until=DateTime.UtcNow.AddMinutes(150);Exception? primaryFailure=null;
        try
        {
            while(DateTime.UtcNow<until&&!stopRequested&&!File.Exists(Path.Combine(output,"stop")))
            {
                bool gate,active,pending;long revision,generation;string fingerprint;Guid current=Guid.Empty;
                await using(var query=new NpgsqlCommand("""
                    SELECT EXISTS(SELECT 1 FROM gates WHERE host=$1 AND expires>clock_timestamp()),
                      EXISTS(SELECT 1 FROM online_travel WHERE player=$1 AND phase=1),
                      EXISTS(SELECT 1 FROM online_travel WHERE player=$1 AND phase<3),
                      COALESCE((SELECT revision FROM online_card_heads WHERE player=$1),0),
                      COALESCE((SELECT fingerprint FROM online_card_heads WHERE player=$1),''),
                      (SELECT generation FROM devices WHERE id=$2 AND player=$1)
                    """,connection))
                {query.Parameters.AddWithValue(owner.Id);query.Parameters.AddWithValue(owner.Device);await using var row=await query.ExecuteReaderAsync();await row.ReadAsync();gate=row.GetBoolean(0);active=row.GetBoolean(1);pending=row.GetBoolean(2);revision=row.GetInt64(3);fingerprint=row.GetString(4).ToLowerInvariant();generation=row.GetInt64(5);}
                var roster=new List<object>();bool ownerPresent=false;
                await using(var query=new NpgsqlCommand("SELECT a.player,a.slot,a.room,a.x,a.z,a.connection,h.epoch FROM hosted_actors a JOIN hosted_towns h ON h.host=a.host WHERE a.host=$1 AND a.expires>clock_timestamp() ORDER BY a.slot",connection))
                {
                    query.Parameters.AddWithValue(owner.Id);await using var rows=await query.ExecuteReaderAsync();
                    while(await rows.ReadAsync())
                    {
                        Guid id=rows.GetGuid(0);int slot=rows.GetInt32(1),index=id==owner.Id?-1:Array.FindIndex(guests,g=>g.Id==id);if(slot is <0 or >2||index<0&&id!=owner.Id)throw new ResourceControlError("resource-roster-identity");
                        if(id==owner.Id){current=rows.GetGuid(5);ownerPresent=true;}
                        roster.Add(new{slot,role=id==owner.Id?"owner":"companion-"+(index+1),species=id==owner.Id?ownerSpecies:index+1,room=rows.GetInt32(2),x=rows.GetFloat(3),z=rows.GetFloat(4),epoch=rows.GetInt64(6)});
                    }
                }
                if(gate&&!joined){for(int i=0;i<2;i++)actors[i]=await Connect(guests[i],i);joined=true;}
                if(active&&ownerPresent){if(!seenOwnerActive)activeRevision=revision;seenOwnerActive=true;}
                returned=seenOwnerActive&&!pending&&revision>activeRevision;
                reconnected|=fenced&&current!=Guid.Empty&&current!=fence&&current!=priorConnection;
                for(int i=0;i<2;i++)if(actors[i]!=null)
                {
                    if(actors[i]!.Failure!=null)throw new ResourceControlError(actors[i]!.Failure!);
                    // Replacement is an explicit between-window prepare action.
                    // Expiry during measurement remains an observable failure.
                }
                void PublishStatus()=>WriteJson(Path.Combine(output,"status.json"),new{schema=1,ready=true,kind="resource-target",physical_hardware=false,target_qualified=false,fixture_sha256=inputs.FixtureHash,canonical_sha256=inputs.CanonicalHash,checkpoint_sha256=inputs.CheckpointHash,town=owner.Town,generation,renewed=generation>1,gate,joined,seen_owner_active=seenOwnerActive,returned,revision,fingerprint,actors=roster.Count,roster,companions=Observations(),upgrades=upgrades.ToArray(),prepare_count=budget.Prepares,maximum_prepares=ResourceTargetBudget.MaximumPrepares,maximum_upgrades=ResourceTargetBudget.MaximumUpgrades,same_companion_memberships=upgrades.Select(u=>u.slot).Distinct().Count()==2&&upgrades.GroupBy(u=>u.slot).All(g=>g.Select(u=>u.membership_sha256).Distinct(StringComparer.Ordinal).Count()==1),fenced,reconnected,last_command_id=lastCommand,stop_requested=stopRequested});
                PublishStatus();
                string requestPath=Path.Combine(output,"request.json");
                if(File.Exists(requestPath))
                {
                    byte[] bytes=BoundedFile(requestPath,4096);string fileHash=Hash(bytes);
                    if(fileHash!=lastFileHash)
                    {
                        lastFileHash=fileHash;ResourceTargetRequest request;
                        try{request=ResourceTargetRequest.Parse(bytes,inputs.Route.Length);}
                        catch(Exception error)when(error is FormatException or JsonException or InvalidOperationException)
                        {WriteJson(Path.Combine(output,"ack.json"),new{schema=1,id=0,operation="invalid",status="rejected",error="request-invalid",returned,companions=Observations()});await Task.Delay(200);continue;}
                        if(request.Id<=lastCommand)
                        {
                            WriteJson(Path.Combine(output,"ack.json"),request.Id==lastCommand&&request.Fingerprint==lastFingerprint&&lastAck.HasValue?(object)lastAck.Value:Ack(request,"rejected","command-order"));
                        }
                        else
                        {
                            WriteJson(Path.Combine(output,"control-state.json"),new{schema=1,id=request.Id,fingerprint=request.Fingerprint,stage="pending"});object ack;
                            try{await Perform(request,current);ack=Ack(request,"complete","");}
                            catch(Exception error){ack=Ack(request,"rejected",error is ResourceControlError control?control.Code:"action-"+error.GetType().Name);}
                            lastCommand=request.Id;lastFingerprint=request.Fingerprint;lastAck=JsonSerializer.SerializeToElement(ack);
                            WriteJson(Path.Combine(output,"ack.json"),ack);WriteJson(Path.Combine(output,"control-state.json"),new{schema=1,id=lastCommand,fingerprint=lastFingerprint,stage="acknowledged",ack=lastAck});
                            PublishStatus();
                        }
                    }
                }
                await Task.Delay(200);
            }
            if(DateTime.UtcNow>=until)throw new TimeoutException("Resource fixture exceeded its bounded deadline");
        }
        catch(Exception error){primaryFailure=error;throw;}
        finally
        {
            Exception? cleanupFailure=null;
            for(int i=0;i<2;i++)if(actors[i]!=null)try{await actors[i]!.Stop();}catch(Exception error){cleanupFailure??=error;}
            if(cleanupFailure!=null&&primaryFailure==null)throw cleanupFailure;
        }
    }
}
