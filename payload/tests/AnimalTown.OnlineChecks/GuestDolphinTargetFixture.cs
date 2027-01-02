using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Net.WebSockets;
using System.Security.Cryptography;
using System.Text.Json;
using AnimalTown;
using AnimalTown.Online;
using Npgsql;

internal sealed record GuestTargetRequest(long Id,string Run,string Op,int Companion=-1,string Point="",int Building=-1)
{
    internal string Fingerprint=>DolphinTargetFixture.Hash(JsonSerializer.SerializeToUtf8Bytes(this));
    internal static GuestTargetRequest Parse(byte[] bytes,string run,IReadOnlyCollection<string> points)
    {
        if(bytes.Length is <1 or >4096)throw new FormatException("guest-request-size");
        using var document=JsonDocument.Parse(bytes);var root=document.RootElement;
        if(root.ValueKind!=JsonValueKind.Object)throw new FormatException("guest-request-object");
        var properties=root.EnumerateObject().ToArray();
        if(properties.Select(p=>p.Name).Distinct(StringComparer.Ordinal).Count()!=properties.Length)throw new FormatException("guest-request-duplicate");
        if(root.GetProperty("schema").GetInt32()!=1||!root.GetProperty("id").TryGetInt64(out long id)||id is <1 or >1000000||root.GetProperty("run_id").GetString()!=run)throw new FormatException("guest-request-identity");
        string op=root.GetProperty("op").GetString()!;var allowed=new HashSet<string>(StringComparer.Ordinal){"schema","id","run_id","op"};
        int companion=-1,building=-1;string point="";
        if(op is "stage" or "walk" or "enter-room" or "exit-room")
        {allowed.Add("companion");if(!root.GetProperty("companion").TryGetInt32(out companion)||companion is <0 or >1)throw new FormatException("guest-request-companion");}
        if(op=="walk"){allowed.Add("point");point=root.GetProperty("point").GetString()!;if(!points.Contains(point,StringComparer.Ordinal))throw new FormatException("guest-request-point");}
        else if(op=="enter-room"){allowed.Add("building");if(!root.GetProperty("building").TryGetInt32(out building)||building is not (0 or 7))throw new FormatException("guest-request-building");}
        else if(op is not ("stage" or "exit-room" or "fence" or "stop"))throw new FormatException("guest-request-operation");
        if(properties.Any(p=>!allowed.Contains(p.Name)))throw new FormatException("guest-request-field");
        return new(id,run,op,companion,point,building);
    }
}

static partial class DolphinTargetFixture
{
    sealed record GuestPose(uint acknowledged_input,int room,float x,float z);
    internal static object GuestPublicInputs(string run,string cardSlot,Disk home,Disk destination,GuestPoint[] points)
    {
        var stored=new SaveRepository(home).Load()??throw new Exception("guest-private-home-missing");
        var target=new SaveRepository(destination).Load()??throw new Exception("guest-destination-missing");
        if(stored.ActiveProfile!=1||stored.Town.Seed==target.Town.Seed||stored.Town.Jobs.TownId==target.Town.Jobs.TownId)throw new FormatException("guest-distinct-home-required");
        return new{schema=1,kind="console-guest",run_id=run,physical_hardware=false,target_qualified=false,distinct_destination=true,selected_card_slot=cardSlot,selected_profile=1,expected_local_slot=2,friend_choice_index=0,
            picker_initial_profile=stored.ActiveProfile,route=points,companions=new[]{new{slot=0,species=0},new{slot=1,species=1}}};
    }
    internal static GuestPoint[] GuestPoints(GameState destination)
    {
        var points=new List<GuestPoint>{new("outdoor-stage",0,destination.Town.Helipad.CenterX+.5f,destination.Town.Helipad.Z+HelipadSite.Depth+3.5f,-1)};
        foreach(var entry in new[]{(0,"house"),(7,"shop")})
        {
            if(!BuildingWorld.Exists(destination,entry.Item1))throw new FormatException("guest-portal-unavailable");
            BuildingWorld.Entrance(destination,entry.Item1,out float x,out float z);points.Add(new(entry.Item2+"-approach",0,x,z+.5f,entry.Item1));
            int room=BuildingWorld.Space(entry.Item1);BuildingWorld.InsideDoor(destination,room,out x,out z);
            points.Add(new(entry.Item2+"-inside",room,x,z-.7f,entry.Item1));points.Add(new(entry.Item2+"-exit",room,x,z-.4f,entry.Item1));
        }
        // The same three distinct actor goals in both actual interiors allow
        // their original camera projections to be compared without relocating actors.
        const float row=ShopLayout.CounterFront+.45f,aisleX=1.1f;
        foreach(var entry in new[]{(0,"house"),(7,"shop")})
            foreach(var role in new[]{("owner",.75f),("console",2f),("guest",3.25f)})
                points.Add(new(entry.Item2+"-visible-"+role.Item1,BuildingWorld.Space(entry.Item1),role.Item2,row,entry.Item1));
        // Turn at the exit row in each shop size, then walk between
        // the consignment stands and the nearest display island.
        BuildingWorld.InsideDoor(destination,TownShop.Room,out _,out float doorZ);
        points.Add(new("shop-aisle-south",TownShop.Room,aisleX,doorZ-.4f,7));
        points.Add(new("shop-aisle-north",TownShop.Room,aisleX,row,7));
        foreach(var point in points)if(!BuildingWorld.CanStand(destination,point.room,point.x,point.z,0,false))throw new FormatException($"guest-route-point-blocked: {point.name} in room {point.room} at ({point.x}, {point.z})");
        return points.ToArray();
    }
    public static async Task RunGuest(string origin,string output,string cardSlot,bool prepareOnly)
    {
        if(cardSlot is not ("A" or "B")||!Uri.TryCreate(origin,UriKind.Absolute,out var uri)||!OnlineCardCredential.ValidOrigin(origin)&&!(prepareOnly&&uri.IsLoopback&&uri.Scheme=="http"))throw new FormatException("guest-origin-or-slot");
        if(File.Exists(output)||Directory.Exists(output)&&Directory.EnumerateFileSystemEntries(output).Any())throw new IOException("Guest output must be new or empty");
        Directory.CreateDirectory(output);string run=Guid.NewGuid().ToString("N"),cardOrigin=uri.Scheme=="https"?origin:"https://fixture-only.invalid";
        using var api=new HttpClient{BaseAddress=uri,Timeout=TimeSpan.FromSeconds(20)};
        async Task<JsonElement> Request(HttpMethod method,string path,object? body=null,string? token=null)
        {
            using var request=new HttpRequestMessage(method,path);if(token!=null)request.Headers.Authorization=new AuthenticationHeaderValue("Bearer",token);
            if(body!=null)request.Content=JsonContent.Create(body);using var response=await api.SendAsync(request);
            if(!response.IsSuccessStatusCode)throw new Exception("Guest fixture HTTP "+(int)response.StatusCode);
            using var document=JsonDocument.Parse(await response.Content.ReadAsStringAsync());return document.RootElement.Clone();
        }
        ulong Identity(){ulong value;do{value=BitConverter.ToUInt64(RandomNumberGenerator.GetBytes(8));}while(value==0);return value;}
        async Task<Player> Create(Disk card,bool upload)
        {
            var state=new SaveRepository(card).Load()!;string town=state.Town.Jobs.TownId.ToString("X16");
            var account=await Request(HttpMethod.Post,"/v1/auth/register",new{name="GT"+Guid.NewGuid().ToString("N")[..12],password=Convert.ToHexString(RandomNumberGenerator.GetBytes(24))});
            Guid id=account.GetProperty("id").GetGuid();string browser=account.GetProperty("token").GetString()!;
            var start=await Request(HttpMethod.Post,"/v1/auth/link/start",new{town});await Request(HttpMethod.Post,"/v1/account/link",new{code=start.GetProperty("code").GetString()},browser);
            var linked=await Request(HttpMethod.Post,"/v1/auth/link/poll",new{secret=start.GetProperty("secret").GetString()});
            var player=new Player(id,browser,linked.GetProperty("deviceId").GetGuid(),town,card){Access=linked.GetProperty("token").GetString()!,Refresh=linked.GetProperty("refreshToken").GetString()!,RenewAt=DateTime.UtcNow.AddSeconds(540)};
            if(upload)
            {
                byte[] bytes=Envelope(card);var offered=await Request(HttpMethod.Post,$"/v1/towns/{id}/checkpoint-uploads",new{length=bytes.Length,sha256=Convert.ToHexString(SHA256.HashData(bytes))},player.Access);
                for(int offset=0;offset<bytes.Length;offset+=16384)
                {
                    using var request=new HttpRequestMessage(HttpMethod.Put,$"/v1/towns/{id}/checkpoint-uploads/{offered.GetProperty("id").GetGuid()}/page?offset={offset}");request.Headers.Authorization=new AuthenticationHeaderValue("Bearer",player.Access);
                    request.Content=new ByteArrayContent(bytes.AsSpan(offset,Math.Min(16384,bytes.Length-offset)).ToArray());request.Content.Headers.ContentType=new MediaTypeHeaderValue("application/octet-stream");
                    using var response=await api.SendAsync(request);if(!response.IsSuccessStatusCode)throw new Exception("Guest fixture import HTTP "+(int)response.StatusCode);
                }
            }
            return player;
        }
        var home=await Create(GuestCard(1838,Identity(),"ConsoleGuest",1,2,4356,10),false);
        var owner=await Create(GuestCard(1860,Identity(),"Destination",0,0,8217,11),true);
        var guest=await Create(GuestCard(1861,Identity(),"Companion",0,1,6271,12),true);
        var other=GuestCard(1901,Identity(),"Untouched",0,3,9187,13);var destination=new SaveRepository(owner.Card).Load()!;var points=GuestPoints(destination);
        foreach(var visitor in new[]{home,guest}){await Request(HttpMethod.Post,$"/v1/friends/{visitor.Id}",new{},owner.Browser);await Request(HttpMethod.Post,$"/v1/friends/{owner.Id}",new{},visitor.Browser);}
        new OnlineCredentialStore(home.Card).Save(null,new(cardOrigin,home.Town,home.Id.ToString(),home.Device.ToString(),home.Refresh,1));
        var service=new byte[256];service[0]=1;service[1]=(byte)cardOrigin.Length;for(int i=0;i<cardOrigin.Length;i++)service[i+2]=(byte)cardOrigin[i];uint crc=SaveCodec.Crc(service,0,252);for(int i=0;i<4;i++)service[252+i]=(byte)(crc>>(i*8));home.Card.Files["AnimalTown-Service"]=service;
        home.Card.Files["AnimalTown-Debug"]=new DevConfig().Encode();home.Card.Files["AnimalTown-Video"]=new UserOptions{ShowDebugMenus=true,Widescreen=false,Resolution=0,EdgeSmoothing=true}.Encode();
        GuestInputs(output,run,cardSlot,home.Card,other,owner.Card,cardOrigin,home.Id.ToString(),home.Device.ToString());
        WriteJson(Path.Combine(output,"fixture-public.json"),GuestPublicInputs(run,cardSlot,home.Card,owner.Card,points));
        await Request(HttpMethod.Post,"/v1/online/gate/open",new{},owner.Access);
        string database=Environment.GetEnvironmentVariable("ANIMALTOWN_TEST_CONNECTION")??throw new Exception("Guest fixture requires its disposable database");
        await using var connection=new NpgsqlConnection(database);await connection.OpenAsync();
        var companions=new ResourceCompanion?[2];var reservations=new Dictionary<Guid,Guid>();GuestPose? consolePose=null;bool seen=false,fenced=false,reconnected=false,returned=false;Guid prior=Guid.Empty,fence=Guid.Empty;long activeRevision=0,lastCommand=0;string visitHash="",reservationHash="",lastRequest="";JsonElement? lastAck=null;
        async Task<ResourceCompanion> Connect(Player player,int slot)
        {
            if(DateTime.UtcNow>=player.RenewAt)
            {
                var renewal=await Request(HttpMethod.Post,"/v1/auth/device/renew",new{deviceId=player.Device,refreshToken=player.Refresh,rotationId=Guid.NewGuid()});
                player.Access=renewal.GetProperty("token").GetString()!;player.Refresh=renewal.GetProperty("refreshToken").GetString()!;player.RenewAt=DateTime.UtcNow.AddSeconds(540);
            }
            if(!reservations.ContainsKey(player.Id))
            {
                if(player!=owner)player.Visit=(await Request(HttpMethod.Post,"/v1/online/visits",new{host=owner.Id},player.Access)).GetProperty("id").GetGuid();
                Guid reservation=Guid.NewGuid();await Request(HttpMethod.Post,"/v1/online/reservations",new{id=reservation,host=owner.Id,visit=player.Visit,revision=1,fingerprint=Hash(Envelope(player.Card)),profile=0},player.Access);await Request(HttpMethod.Post,$"/v1/online/reservations/{reservation}/activate",new{},player.Access);reservations.Add(player.Id,reservation);
            }
            var ticket=await Request(HttpMethod.Post,"/v1/gameplay/tickets",new{host=owner.Id,visit=player.Visit},player.Access);
            var socket=new ClientWebSocket();socket.Options.AddSubProtocol("animaltown.v1");socket.Options.CollectHttpResponseDetails=true;
            try
            {
                using var stop=new CancellationTokenSource(TimeSpan.FromSeconds(45));await socket.ConnectAsync(new UriBuilder(origin){Scheme=uri.Scheme=="https"?"wss":"ws",Path="/v1/gameplay"}.Uri,stop.Token);
                var frame=new byte[44];OnlineWire.TryWriteHeader(frame,0,44,new(OnlineFrameType.GameplayTicket,32,0,0));Convert.FromHexString(ticket.GetProperty("ticket").GetString()!).CopyTo(frame,12);await socket.SendAsync(frame,WebSocketMessageType.Binary,true,stop.Token);Array.Clear(frame);
                var hello=new byte[64];int count=0;while(true){if(count==hello.Length)throw new Exception("guest-peer-hello-size");var part=await socket.ReceiveAsync(hello.AsMemory(count),stop.Token);if(part.MessageType!=WebSocketMessageType.Binary||part.Count==0)throw new Exception("guest-peer-hello-type");count+=part.Count;if(part.EndOfMessage)break;}
                if(OnlineWire.ReadFrame(hello,0,count,out var header,out int consumed)!=OnlineFrameRead.Complete||consumed!=count||header.Type!=OnlineFrameType.Pong||header.Epoch==0||header.Sequence!=(uint)slot||socket.SubProtocol!="animaltown.v1"||(int)socket.HttpStatusCode!=101)throw new Exception("guest-peer-hello-contract");
                player.Socket=socket;player.Client=new(socket,header.Epoch,0,(byte)slot);player.Client.ObservedPosition=p=>{if(p.Slot==2)Volatile.Write(ref consolePose,new(p.AcknowledgedInput,p.Room,p.X/65536f,p.Z/65536f));};player.Client.StartHeartbeat();await player.Client.Snapshot();
                while(player.Client.Position.X==0){stop.Token.ThrowIfCancellationRequested();await player.Client.Receive();}
                await player.Client.WalkToPoint(destination.Town.Helipad.CenterX+(slot==0?-1.5f:2.5f),destination.Town.Helipad.Z+HelipadSite.Depth+3.5f);
                var actor=new ResourceCompanion(player,new((int)socket.HttpStatusCode,socket.SubProtocol,hello[0],header.Type.ToString(),header.Epoch,header.Sequence,Hash(player.Visit.ToByteArray()),1),slot);actor.Start();return actor;
            }
            catch{socket.Abort();socket.Dispose();player.Client?.Dispose();player.Client=null;player.Socket=null;throw;}
        }
        object[] Observations()=>companions.Where(c=>c!=null).Select(c=>(object)new{slot=c!.Observation.slot,epoch=c.Observation.epoch,room=c.Observation.room,x=c.Observation.x,z=c.Observation.z,species=c.Observation.species,connected=c.Observation.connected,observer_cursor=(c.Observation.slot==0?owner:guest).Client!.State.Cursor}).ToArray();
        Exception? primaryFailure=null;
        try
        {
            companions[0]=await Connect(owner,0);companions[1]=await Connect(guest,1);
            DateTime until=DateTime.UtcNow.AddMinutes(25);
            while(DateTime.UtcNow<until)
            {
                for(int index=0;index<companions.Length;index++)
                {
                    var player=index==0?owner:guest;
                    if(DateTime.UtcNow>=player.RenewAt){await companions[index]!.Stop();companions[index]=await Connect(player,index);}
                    else if(companions[index]!.Failure!=null)throw new Exception("guest-peer-failed");
                }
                long generation,revision;string fingerprint;bool pending,gate;int actors;Guid current=Guid.Empty,visit=Guid.Empty,reservation=Guid.Empty;int slot=-1,profile=-1,room=0;float x=0,z=0;uint epoch=0;
                await using(var query=new NpgsqlCommand("SELECT d.generation,COALESCE(h.revision,0),COALESCE(h.fingerprint,''),EXISTS(SELECT 1 FROM online_travel WHERE player=$1 AND phase<3),EXISTS(SELECT 1 FROM gates WHERE host=$2 AND expires>clock_timestamp()),(SELECT count(*) FROM hosted_actors WHERE host=$2 AND expires>clock_timestamp()) FROM devices d LEFT JOIN online_card_heads h ON h.player=d.player WHERE d.player=$1 AND d.id=$3",connection))
                {query.Parameters.AddWithValue(home.Id);query.Parameters.AddWithValue(owner.Id);query.Parameters.AddWithValue(home.Device);await using var row=await query.ExecuteReaderAsync();if(!await row.ReadAsync())throw new Exception("guest-device-missing");generation=row.GetInt64(0);revision=row.GetInt64(1);fingerprint=row.GetString(2);pending=row.GetBoolean(3);gate=row.GetBoolean(4);actors=(int)row.GetInt64(5);}
                await using(var query=new NpgsqlCommand("SELECT a.slot,a.room,a.x,a.z,a.connection,a.visit,h.epoch,t.id,t.profile FROM hosted_actors a JOIN hosted_towns h ON h.host=a.host JOIN online_travel t ON t.player=a.player AND t.host=a.host AND t.visit=a.visit AND t.phase<3 WHERE a.host=$1 AND a.player=$2 AND a.expires>clock_timestamp()",connection))
                {query.Parameters.AddWithValue(owner.Id);query.Parameters.AddWithValue(home.Id);await using var row=await query.ExecuteReaderAsync();if(await row.ReadAsync()){slot=row.GetInt32(0);room=row.GetInt32(1);x=row.GetFloat(2);z=row.GetFloat(3);current=row.GetGuid(4);visit=row.GetGuid(5);epoch=(uint)row.GetInt64(6);reservation=row.GetGuid(7);profile=row.GetInt32(8);}}
                if(current!=Guid.Empty&&!seen){if(slot!=2||profile!=1)throw new Exception("guest-console-role-mismatch");seen=true;activeRevision=revision;visitHash=Hash(visit.ToByteArray());reservationHash=Hash(reservation.ToByteArray());}
                if(current!=Guid.Empty&&seen&&(slot!=2||profile!=1||Hash(visit.ToByteArray())!=visitHash||Hash(reservation.ToByteArray())!=reservationHash))throw new Exception("guest-console-membership-changed");
                reconnected|=fenced&&current!=Guid.Empty&&current!=prior&&current!=fence;returned=seen&&!pending&&revision>activeRevision;
                var pose=Volatile.Read(ref consolePose);
                var status=new{schema=1,kind="console-guest",run_id=run,physical_hardware=false,target_qualified=false,distinct_destination=true,ready=true,prepareOnly,selected_card_slot=cardSlot,selected_profile=1,expected_local_slot=2,renewed=generation>1,gate,joined=seen,seen_console_active=seen,actors,fenced,reconnected,returned,revision,active_revision=activeRevision,fingerprint,console=new{slot,room,x,z,epoch,selected_profile=profile,connection_sha256=current==Guid.Empty?"":Hash(current.ToByteArray()),visit_sha256=visitHash,reservation_sha256=reservationHash,acknowledged_input=pose?.acknowledged_input,observed_pose=pose,replay_cursor=(long?)null},companions=Observations()};
                WriteJson(Path.Combine(output,"status.json"),status);
                if(prepareOnly){Console.WriteLine("Guest private inputs and two real managed peers prepared; no console or target qualification.");return;}
                string control=Path.Combine(output,"control.json");
                if(File.Exists(control))
                {
                    var request=GuestTargetRequest.Parse(BoundedFile(control,4096),run,points.Select(p=>p.name).ToArray());
                    if(request.Id==lastCommand&&request.Fingerprint==lastRequest&&lastAck.HasValue)WriteJson(Path.Combine(output,"ack.json"),lastAck.Value);
                    else
                    {
                        if(request.Id!=lastCommand+1)throw new FormatException("guest-request-order");
                        if(request.Op=="stop"){if(seen&&!returned)throw new Exception("guest-return-pending");}
                        else if(request.Op=="fence")
                        {
                            if(!seen||returned||fenced||current==Guid.Empty)throw new Exception("guest-fence-not-active");prior=current;fence=Guid.NewGuid();
                            await using var change=new NpgsqlCommand("UPDATE hosted_actors SET connection=$3 WHERE host=$1 AND player=$2 AND connection=$4 AND slot=2",connection);change.Parameters.AddWithValue(owner.Id);change.Parameters.AddWithValue(home.Id);change.Parameters.AddWithValue(fence);change.Parameters.AddWithValue(current);if(await change.ExecuteNonQueryAsync()!=1)throw new Exception("guest-fence-session-changed");fenced=true;
                        }
                        else await companions[request.Companion]!.Act(async client=>
                        {
                            if(request.Op is "stage" or "walk")
                            {
                                var point=points.Single(p=>p.name==(request.Op=="stage"?"outdoor-stage":request.Point));
                                if(client.Position.Room!=point.room)throw new Exception("guest-walk-room-mismatch");await client.WalkToPoint(point.x+(request.Op=="stage"?(request.Companion==0?-2:2):0),point.z,.24f);
                            }
                            else
                            {
                                int building=request.Op=="exit-room"?BuildingWorld.Building(client.Position.Room):request.Building;
                                if(building is not (0 or 7)||request.Op=="enter-room"&&client.Position.Room!=0||request.Op=="exit-room"&&client.Position.Room==0)throw new Exception("guest-portal-room-mismatch");
                                if((await client.Command(new(){Kind=OnlineCommandKind.EnterRoom,A=building})).Status!=200)throw new Exception("guest-portal-rejected");
                                int expected=request.Op=="exit-room"?0:BuildingWorld.Space(building);long deadline=Environment.TickCount64+15000;
                                while(client.Position.Room!=expected){if(Environment.TickCount64>=deadline)throw new Exception("guest-portal-observation-timeout");await client.Receive();}
                            }
                        });
                        var ack=JsonSerializer.SerializeToElement(new{schema=1,kind="console-guest-control-ack",run_id=run,id=request.Id,op=request.Op,accepted=true,companions=Observations(),console=status.console});
                        WriteJson(Path.Combine(output,"ack.json"),ack);lastCommand=request.Id;lastRequest=request.Fingerprint;lastAck=ack;
                        if(request.Op=="stop")return;
                    }
                }
                await Task.Delay(200);
            }
            throw new Exception("Guest fixture exceeded its bounded deadline");
        }
        catch(Exception error){primaryFailure=error;throw;}
        finally
        {
            Exception? cleanupFailure=null;
            for(int i=0;i<companions.Length;i++)if(companions[i]!=null)try{await companions[i]!.Stop();}catch(Exception error){cleanupFailure??=error;}
            if(primaryFailure==null&&cleanupFailure!=null)throw cleanupFailure;
        }
    }
}
