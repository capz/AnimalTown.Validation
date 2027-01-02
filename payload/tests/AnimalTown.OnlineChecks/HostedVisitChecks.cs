using System.Net.WebSockets;
using System.Text.Json;
using AnimalTown;
using AnimalTown.Jobs;
using AnimalTown.Online;

static partial class HostedVisitChecks
{
    public static async Task CheckNewMembership(ClientWebSocket socket,uint epoch,Action<bool,string> check)
    {
        using var current=new Client(socket,epoch,0,2);current.StartHeartbeat();
        check((await current.Command(new(){Kind=OnlineCommandKind.Replay,Revision=0})).Status==200,"A new visit may request replay with a forged old cursor");
        long deadline=Environment.TickCount64+2200;
        while(Environment.TickCount64<deadline)await current.Receive();
        check(current.State.ChatCount==0,"A new membership cannot read chat sent before it joined, even with a forged replay cursor");
    }
    internal sealed record RestartProof(OnlineCommand Receipt,byte Winner,int Wallet,int[] Pockets,long SellerSavings);
    public static async Task<RestartProof> Run(ClientWebSocket owner,ClientWebSocket first,ClientWebSocket second,uint epoch,string firstGuestName,
        Action<bool,string> check, Func<string,bool,Task<JsonElement>> placements,
        Func<string,object?,Task<JsonElement>> groundReview)
    {
        using var host=new Client(owner,epoch,0,0);using var guest=new Client(first,epoch,1,1);using var other=new Client(second,epoch,0,2);
        host.StartHeartbeat();guest.StartHeartbeat();other.StartHeartbeat();
        foreach(var player in new[]{host,guest,other})
        {
            var result=await player.Command(new(){Kind=OnlineCommandKind.Snapshot});check(result.Status==200,"A participant can request a recipient snapshot");
            for(int i=0;i<100&&player.State.NeedsSnapshot;i++)await player.Receive();
            check(player.State.World!=null&&!player.State.NeedsSnapshot&&player.State.Wallet==4356&&player.State.Pockets[2]==AnimalTown.Catalog.WritingPaper,
                "Paged public world and selected private inventory load through the real gameplay path");
        }
        var forged=await guest.Command(new(){Kind=OnlineCommandKind.EnterRoom,A=7});
        check(forged.Status==409,"Guessed room IDs do not teleport a guest to a shop");
        var entered=await host.Command(new(){Kind=OnlineCommandKind.EnterRoom,A=7});
        check(entered.Status==200,"A nearby human enters the authoritative shop room");
        await host.WaitForRoom(TownShop.Room);
        var message=new OnlineCommand{Kind=OnlineCommandKind.Chat,Text="hello from outdoors"};
        var sent=await guest.Command(message);var resent=await guest.Command(message);
        check(sent.Status==200&&resent.Status==200&&sent.Revision==resent.Revision,"Chat commit-before-reply retry has one event identity");
        for(int i=0;i<50&&host.State.ChatCount==0;i++)await host.Receive();
        check(host.State.ChatCount==1&&host.State.ChatAt(0).Text==message.Text&&host.State.ChatAt(0).Name=="GuestA",
            "Authenticated chat crosses rooms without replaying duplicate lines");
        var speaker=guest.State.Humans[1].Id;
        check((await other.Command(new(){Kind=OnlineCommandKind.Mute,Entity=speaker,A=1})).Status==200,"A participant can mute another live human");
        var hidden=await guest.Command(new(){Kind=OnlineCommandKind.Chat,Text="muted message evidence"});
        long muteDeadline=Environment.TickCount64+8000;
        while(other.State.Cursor<hidden.Revision&&Environment.TickCount64<muteDeadline)await other.Receive();
        check(other.State.Cursor>=hidden.Revision,"Muted events retain a complete reliable replay cursor");
        check(!Enumerable.Range(0,other.State.ChatCount).Any(i=>other.State.ChatAt(i).Text=="muted message evidence"),"Muted chat advances the reliable cursor without revealing the message");
        check((await other.Command(new(){Kind=OnlineCommandKind.Mute,Entity=speaker,A=0})).Status==200,"Unmuting restores ordinary chat delivery");
        check((await other.Command(new(){Kind=OnlineCommandKind.Report,Entity=speaker,Revision=hidden.Revision})).Status==404,
            "Unmuting cannot make a previously hidden message available as report evidence");
        var delivered=host.State.ChatAt(0);
        check(delivered.Cursor==sent.Revision&&delivered.Sender.Same(speaker),"The console parser attaches the report cursor to the displayed message");
        var report=new OnlineCommand{Kind=OnlineCommandKind.Report,Entity=delivered.Sender,Revision=delivered.Cursor};
        check((await host.Command(report)).Status==200&&(await host.Command(report)).Status==200,"A report uses delivered evidence and retries the same durable operation");
        check((await host.Command(new(){Kind=OnlineCommandKind.Report,Entity=speaker,Revision=0})).Status==404,"Guessed chat evidence cannot create a report");
        var resident=guest.State.World!.Town.Jobs.Npc(0);
        Reply offered=default;
        for(int attempt=0;attempt<4;attempt++)
        {
            await WalkWithPeers(guest.WalkToResident(0),host,other);
            offered=await guest.Command(new(){Kind=OnlineCommandKind.AskJob,Entity=new(resident.Town,resident.Serial),A=0});
            // NPCs keep walking while an authenticated client approaches. A
            // sampled pose can age before the command reaches the host; retry
            // the real approach without weakening the server's reach check.
            if(offered.Status!=409||offered.Error!="resident-out-of-reach")break;
        }
        var npcPose=guest.State.World.Town.Residents[0];
        check(offered.Status==200,"Guest job offer: "+offered.Status+" "+offered.Error+"; human="+guest.Position.Room+","+guest.Position.X/65536f+","+guest.Position.Z/65536f+"; resident="+npcPose.Space+","+npcPose.PosX+","+npcPose.PosZ);
        var offerData=new OnlinePacketReader(offered.Extra,0,offered.Extra.Length);var jobId=offerData.Id();
        offerData.Int();offerData.Int();int template=offerData.Int();
        check(template==(int)AnimalTown.Jobs.JobTemplate.FavorLetter,"The offered letter favor needs only an enabled PoC action");
        var accept=new OnlineCommand{Kind=OnlineCommandKind.AcceptJob,Entity=jobId,Revision=offered.Revision};
        var accepted=await guest.Command(accept);var retryAccept=await guest.Command(accept);
        check(accepted.Status==200&&retryAccept.Status==200&&accepted.Revision==retryAccept.Revision,"A guest job acceptance is durable and idempotent");
        var stolen=await other.Command(new(){Kind=OnlineCommandKind.AcceptJob,Entity=jobId,Revision=offered.Revision});
        check(stolen.Status==404,"A second human cannot claim another guest's personal job context");
        var mail=new OnlineCommand{Kind=OnlineCommandKind.SendMail,Entity=new(resident.Town,resident.Serial),A=2,B=-1,
            Text="Hi! "+string.Concat(Enumerable.Repeat("\U0001f330",JobRulesV1.LetterMaximumScalars-4))};
        var oversized=await guest.Command(new(){Kind=OnlineCommandKind.SendMail,Entity=mail.Entity,A=2,B=-1,Text=mail.Text+"x"});
        check(oversized.Status==400,"Online mail refuses one extra scalar before consuming stationery");
        var mailed=await guest.Command(mail);var mailRetry=await guest.Command(mail);
        check(mailed.Status==200&&mailRetry.Status==200&&mailed.Revision==mailRetry.Revision,"Maximum-scalar Unicode resident mail is scheduled once across command retries");
        var attached=await guest.Command(new(){Kind=OnlineCommandKind.SendMail,Entity=mail.Entity,A=2,B=3,Text=mail.Text});
        check(attached.Status==400,"Online mail rejects attachments before consuming stationery");
        var stranger=await other.Command(new(){Kind=OnlineCommandKind.SendMail,Entity=new(7,17),A=2,B=-1,Text=mail.Text});
        check(stranger.Status==403,"Online mail rejects identities outside the visiting town");
        await HostedClockChecks.Deliver(mail.Id,jobId,check);
        await guest.Snapshot();
        await WalkWithPeers(guest.WalkToPoint(13.5f,24.7f),host,other);
        var (placeX,placeZ)=ChairSpot(guest,guest,other,host);
        check(placeX>=0,"The fixture has a reachable legal furnishing footprint: "+guest.Position.X/65536f+","+guest.Position.Z/65536f);
        var placed=await guest.Command(new(){Kind=OnlineCommandKind.Place,Revision=guest.State.InventoryRevision,A=0,B=3,C=placeX,D=placeZ,E=0,F=0});
        check(placed.Status==200,"A guest placement reserves the selected home inventory item: "+placed.Status+" "+placed.Error);
        var placementData=new OnlinePacketReader(placed.Extra,0,placed.Extra.Length);var placement=placementData.Id();int version=placementData.Int();
        var rotate=new OnlineCommand{Kind=OnlineCommandKind.MovePlacement,Entity=placement,A=version,C=placeX,D=placeZ,E=1,F=0};
        var rotated=await guest.Command(rotate);
        check(rotated.Status==200&&(await guest.Command(rotate)).Extra.SequenceEqual(rotated.Extra),"Pending placement move commits once across a receipt retry");
        var movedData=new OnlinePacketReader(rotated.Extra,0,rotated.Extra.Length);movedData.Id();version=movedData.Int();
        var review=await host.Command(new(){Kind=OnlineCommandKind.ReviewBegin});check(review.Status==200,"The owner begins durable review through the authenticated gameplay channel");
        var lease=new OnlinePacketReader(review.Extra,0,review.Extra.Length).Id();
        while(host.State.NeedsSnapshot)await host.Receive();
        var leaseBytes=new byte[16];new OnlinePacketWriter(leaseBytes).Id(lease);string leaseText=new Guid(leaseBytes).ToString();
        var ordinary=await placements(leaseText,false);
        check(!ordinary.GetProperty("entries")[0].TryGetProperty("before",out _),"The ordinary placement page preserves the original response shape");
        var preview=await placements(leaseText,true);var pending=preview.GetProperty("entries")[0];var previous=pending.GetProperty("before")[0];
        check(preview.GetProperty("entries").GetArrayLength()==1&&preview.GetProperty("next").ValueKind==JsonValueKind.Null&&
            pending.GetProperty("version").GetInt32()==version&&pending.GetProperty("rotation").GetInt32()==1&&
            previous.GetProperty("previousMove").GetBoolean()&&previous.GetProperty("item").GetInt32()==10&&
            previous.GetProperty("rotation").GetInt32()==0&&previous.GetProperty("x").GetInt32()==placeX&&
            previous.GetProperty("z").GetInt32()==placeZ&&previous.GetProperty("room").GetInt32()==0,
            "The leased one-row placement preview gives the actual former geometry after a durable move and retry");
        var moved=await guest.Command(new(){Kind=OnlineCommandKind.MovePlacement,Entity=placement,A=version,C=placeX,D=placeZ,E=2,F=0});
        check(moved.Status==409,"A forged guest edit is rejected during owner review");
        var decision=new OnlineCommand{Kind=OnlineCommandKind.ReviewDecision,Entity=placement,Revision=version,A=0,Text=leaseText};
        var kept=await host.Command(decision);var repeated=await host.Command(decision);
        check(kept.Status==200&&repeated.Status==200,"Keep commits once and retries return the same durable decision");
        check((await host.Command(new(){Kind=OnlineCommandKind.ReviewEnd,Entity=lease})).Status==200,"Ending owner review resumes the active visit");
        var purchase=await Commerce(host,guest,other,check);
        await OwnerPlacement(host,guest,other,placements,check);
        await JobFamilies(host,guest,other,check);
        await Tools(host,guest,other,firstGuestName,groundReview,check);
        check((await guest.Command(new(){Kind=OnlineCommandKind.Mute,Entity=guest.State.Humans[2].Id,A=1})).Status==200,
            "A muted player is stored for the guest's next connection.");
        await purchase.Winner.Snapshot();await host.Snapshot();
        return new(purchase.Receipt,(byte)(ReferenceEquals(purchase.Winner,guest)?1:2),purchase.Winner.State.Wallet,(int[])purchase.Winner.State.Pockets.Clone(),host.State.Savings);
    }

    // A long walk can outlast the WebSocket ping deadline. Keep reading the
    // other seats as a real client would, then yield both sockets back to the
    // next command. Cancelling an in-flight read would close that socket.
    static Task WalkWithPeers(Task walk,Client first,Client second)
    {
        async Task Follow(Client peer)
        {
            while(!walk.IsCompleted)await peer.Receive();
        }
        return Task.WhenAll(walk,Follow(first),Follow(second));
    }

    static (int X,int Z) ChairSpot(Client placing,params Client[] humans)
    {
        float currentX=placing.Position.X/65536f,currentZ=placing.Position.Z/65536f;
        BuildingWorld.Footprint(new Placement{Item=10},out int width,out int depth);
        for(int z=(int)currentZ-3;z<=(int)currentZ+3;z++)
            for(int x=(int)currentX-3;x<=(int)currentX+3;x++)
            {
                float dx=x+.5f-currentX,dz=z+.5f-currentZ;
                if(dx*dx+dz*dz>6.25f||!placing.State.World!.CanPlace(10,x,z,0,0,0))continue;
                bool occupied=humans.Any(actor=>actor.Position.Room==0&&
                    actor.Position.X/65536f>x-BuildingWorld.Radius&&actor.Position.X/65536f<x+width+BuildingWorld.Radius&&
                    actor.Position.Z/65536f>z-BuildingWorld.Radius&&actor.Position.Z/65536f<z+depth+BuildingWorld.Radius);
                if(!occupied)return (x,z);
            }
        return (-1,-1);
    }

    static async Task OwnerPlacement(Client host,Client guest,Client other,Func<string,bool,Task<JsonElement>> placements,Action<bool,string> check)
    {
        check((await host.Command(new(){Kind=OnlineCommandKind.EnterRoom,A=7})).Status==200,"The owner exits the shared shop before placing furniture");
        await host.WaitForRoom(0);
        await host.Snapshot();
        await WalkWithPeers(host.WalkToPoint(17.5f,25.5f),guest,other);
        var (x,z)=ChairSpot(host,host,guest,other);
        check(x>=0,"The host can reach an unoccupied furniture spot in their own garden");
        var placed=await host.Command(new(){Kind=OnlineCommandKind.Place,Revision=host.State.InventoryRevision,B=3,C=x,D=z});
        check(placed.Status==200,"The fenced owner can place their own reserved chair: "+placed.Error);
        var data=new OnlinePacketReader(placed.Extra,0,placed.Extra.Length);var placement=data.Id();int version=data.Int();
        check((await guest.Command(new(){Kind=OnlineCommandKind.MovePlacement,Entity=placement,A=version,C=x,D=z,E=1})).Status==404,
            "A guest cannot move a placement made by the local seat");
        var review=await host.Command(new(){Kind=OnlineCommandKind.ReviewBegin});
        check(review.Status==200,"The owner's placement appears in the same authenticated review");
        var lease=new OnlinePacketReader(review.Extra,0,review.Extra.Length).Id();string leaseText=OnlineIdentifiers.Format(lease);
        while(host.State.NeedsSnapshot)await host.Receive();
        var page=await placements(leaseText,true);var row=page.GetProperty("entries")[0];
        check(row.GetProperty("id").GetString()==OnlineIdentifiers.Format(placement)&&!row.TryGetProperty("before",out _),
            "A new local placement gets a review row with no fabricated old location");
        check((await host.Command(new(){Kind=OnlineCommandKind.ReviewDecision,Entity=placement,Revision=version,A=0,Text=leaseText})).Status==200,
            "The owner can keep their authenticated placement through review");
        check((await host.Command(new(){Kind=OnlineCommandKind.ReviewEnd,Entity=lease})).Status==200,"The owner closes placement review after keeping the item");
    }

    public static async Task AfterRestart(ClientWebSocket owner,ClientWebSocket first,ClientWebSocket second,uint epoch,RestartProof proof,Action<bool,string> check)
    {
        using var host=new Client(owner,epoch,0,0);using var guest=new Client(first,epoch,0,1);using var other=new Client(second,epoch,0,2);
        host.StartHeartbeat();guest.StartHeartbeat();other.StartHeartbeat();
        await host.Snapshot();await guest.Snapshot();await other.Snapshot();
        var winner=proof.Winner==1?guest:other;
        check(winner.State.Wallet==proof.Wallet&&winner.State.Pockets.SequenceEqual(proof.Pockets)&&host.State.Savings==proof.SellerSavings,
            "Confirmed purchases and job earnings survive a real backend process restart");
        check((await winner.Command(proof.Receipt)).Status==200,"An old confirmed purchase returns its durable receipt under the new worker epoch");
        await winner.Snapshot();await host.Snapshot();
        check(winner.State.Wallet==proof.Wallet&&winner.State.Pockets.SequenceEqual(proof.Pockets)&&host.State.Savings==proof.SellerSavings,
            "Retry after backend restart neither debits, credits nor grants the purchase twice");
    }
    internal readonly record struct Reply(int Status,long Revision,string Error,byte[] Extra);
    internal sealed class Client(ClientWebSocket socket,uint epoch,uint sequence,byte localSlot):IDisposable
    {
        public readonly OnlineVisitState State=new();readonly byte[] result=new byte[512];long sentAt;
        public OnlineActorPosition Position;
        // Optional fixture observation of frames already read by this peer.
        // It creates no receiver, participant or authority over another actor.
        internal Action<OnlineActorPosition>? ObservedPosition;
        readonly SemaphoreSlim sending=new(1);readonly CancellationTokenSource heartbeatStop=new();Task? heartbeat;
        public void StartHeartbeat()=>heartbeat=Beat();
        async Task Beat()
        {
            try
            {
                while(true)
                {
                    await Task.Delay(4000,heartbeatStop.Token);
                    var frame=new byte[12];OnlineWire.TryWriteHeader(frame,0,12,new(OnlineFrameType.Heartbeat,0,epoch,0));
                    await Send(frame,heartbeatStop.Token);
                }
            }
            catch(OperationCanceledException)when(heartbeatStop.IsCancellationRequested){}
            catch(WebSocketException){}
        }
        async Task Send(byte[] frame,CancellationToken token)
        {
            await sending.WaitAsync(token);
            try{await socket.SendAsync(frame,WebSocketMessageType.Binary,true,token);}finally{sending.Release();}
        }
        public async Task<Reply> Command(OnlineCommand command)
        {
            long wait=300-(Environment.TickCount64-sentAt);if(wait>0)await Task.Delay((int)wait);
            sentAt=Environment.TickCount64;
            if(command.Kind is OnlineCommandKind.Snapshot or OnlineCommandKind.ReviewBegin)State.ExpectSnapshot();
            if(command.Id.IsEmpty){var id=Guid.NewGuid().ToByteArray();command.Id=new OnlinePacketReader(id,0,16).Id();}
            var payload=new byte[4096];int length=OnlineGameplayCodec.WriteCommand(payload,command);
            var frame=new byte[12+length];OnlineWire.TryWriteHeader(frame,0,frame.Length,new(OnlineGameplayCodec.CommandFrame(length),length,epoch,++sequence));Array.Copy(payload,0,frame,12,length);
            using var deadline=new CancellationTokenSource(TimeSpan.FromSeconds(8));
            await Send(frame,deadline.Token);
            long replyDeadline=Environment.TickCount64+8000;
            for(int i=0;i<10000&&Environment.TickCount64<replyDeadline;i++)
            {
                await Receive();
                if(!State.TakeResult(result,out int count))continue;
                var r=new OnlinePacketReader(result,0,count);if(r.Byte()!=OnlineGameplayCodec.Result||!r.Id().Same(command.Id))throw new Exception("Command result identity mismatch");
                int status=r.Int();long revision=r.Long();string error=r.Text(128);var extra=new byte[r.Remaining];r.Bytes(extra,0,extra.Length);return new(status,revision,error,extra);
            }
            throw new Exception("Command result did not arrive");
        }
        public async Task Receive()
        {
            var bytes=new byte[4108];int at=0;
            using var deadline=new CancellationTokenSource(TimeSpan.FromSeconds(8));
            while(true)
            {
                var message=await socket.ReceiveAsync(bytes.AsMemory(at),deadline.Token);
                if(message.MessageType!=WebSocketMessageType.Binary||message.Count==0)throw new Exception("Online fixture connection closed");
                at+=message.Count;if(!message.EndOfMessage)continue;
                if(OnlineWire.ReadFrame(bytes,0,at,out var header,out int consumed)!=OnlineFrameRead.Complete||consumed!=at)throw new Exception("Invalid hosted frame");
                if(header.Type==OnlineFrameType.ActorPosition&&OnlineWire.TryReadPosition(bytes,0,at,out _,out var pose))
                {if(pose.Slot==localSlot)Position=pose;ObservedPosition?.Invoke(pose);}
                if(header.Type is OnlineFrameType.ReliableEvent or OnlineFrameType.SnapshotPage or OnlineFrameType.BulkPage)
                    if(!State.Apply(header,bytes,12,header.PayloadLength))throw new Exception("Hosted projection parser rejected a server frame");
                return;
            }
        }
        public async Task WalkToResident(int npc)
        {
            var walk=new Walk();
            while(walk.Active)
            {
                if(State.NeedsSnapshot)
                {
                    await Move(default);
                    if(!walk.Active)break;
                    await Snapshot();
                    continue;
                }
                var world=State.World!;
                var target=world.Town.Residents[npc];float x=Position.X/65536f,z=Position.Z/65536f;
                if(Position.Room!=target.Space)throw new Exception("Fixture resident left the supported approach room");
                float dx=target.PosX-x,dz=target.PosZ-z;
                if(dx*dx+dz*dz<.64f)
                {
                    await Move(default);
                    if(!walk.Active)break;
                    if(State.NeedsSnapshot)continue;
                    target=State.World!.Town.Residents[npc];
                    dx=target.PosX-Position.X/65536f;dz=target.PosZ-Position.Z/65536f;
                    if(Position.Room==target.Space&&dx*dx+dz*dz<.64f)return;
                    continue;
                }
                var step=walk.NextStep(world,x,z,target.PosX,target.PosZ,Position.Room);
                dx=step.X-x;dz=step.Z-z;float scale=MathF.Max(.0001f,MathF.Sqrt(dx*dx+dz*dz));
                await Move(new((sbyte)Math.Clamp((int)(dx/scale*127),-127,127),(sbyte)Math.Clamp((int)(dz/scale*127),-127,127),true));
            }
            throw new Exception("Authenticated movement could not reach the fixture resident");
        }
        // Reliable portal acceptance precedes the following actor-position
        // frame. Navigation must use the committed room actually received.
        public async Task WaitForRoom(int expected)
        {
            long deadline=Environment.TickCount64+8000;
            while(Position.Room!=expected)
            {
                if(Environment.TickCount64>=deadline)throw new Exception("The accepted portal did not publish its committed room pose");
                await Receive();
            }
        }
        public async Task WalkToPoint(float targetX,float targetZ,float arrivalRadius=.4f)
        {
            if(!float.IsFinite(arrivalRadius)||arrivalRadius<=0||arrivalRadius>.4f)throw new ArgumentOutOfRangeException(nameof(arrivalRadius));
            float arrivalSquared=arrivalRadius==.4f?.16f:arrivalRadius*arrivalRadius;
            var world=State.World!;var walk=new Walk();
            while(walk.Active)
            {
                float x=Position.X/65536f,z=Position.Z/65536f;
                float dx=targetX-x,dz=targetZ-z;
                if(dx*dx+dz*dz<arrivalSquared){await Move(default);return;}
                var step=walk.NextStep(world,x,z,targetX,targetZ,Position.Room);dx=step.X-x;dz=step.Z-z;
                float scale=MathF.Max(.0001f,MathF.Sqrt(dx*dx+dz*dz));
                await Move(new((sbyte)Math.Clamp((int)(dx/scale*127),-127,127),(sbyte)Math.Clamp((int)(dz/scale*127),-127,127),true));
            }
            throw new Exception("Authenticated movement could not reach the fixture point; room="+Position.Room+" position="+Position.X/65536f+","+Position.Z/65536f+" target="+targetX+","+targetZ);
        }
        public async Task Snapshot()
        {
            var reply=await Command(new(){Kind=OnlineCommandKind.Snapshot});if(reply.Status!=200)throw new Exception("Snapshot request failed");
            while(State.NeedsSnapshot)await Receive();
        }
        async Task Move(OnlineMovementInput input)
        {
            var frame=new byte[15];uint sample=++sequence;OnlineWire.TryWriteInput(frame,0,15,epoch,sample,input);
            using var deadline=new CancellationTokenSource(TimeSpan.FromSeconds(8));await Send(frame,deadline.Token);
            long sent=Environment.TickCount64,limit=sent+8000;
            for(int i=0;i<10000&&Environment.TickCount64<limit;i++)
            {
                await Receive();if(Position.AcknowledgedInput>=sample)return;
                // Review state is refreshed asynchronously. Like the console
                // pose pump, keep publishing the desired input until the host
                // resumes it; old acknowledged samples remain harmless.
                if(Environment.TickCount64-sent>=200){await Send(frame,deadline.Token);sent=Environment.TickCount64;}
            }
            throw new Exception("Authoritative movement acknowledgment did not arrive");
        }
        sealed class Walk
        {
            // Bound stalls separately from total time. Real socket acks can
            // take longer than a game tick on a loaded integration runner.
            readonly long deadline=Environment.TickCount64+180000;
            long progressDeadline=Environment.TickCount64+30000;
            float bestDistance=float.PositiveInfinity;
            readonly Stack<int> route=new();
            int goal=-1;
            public bool Active=>Environment.TickCount64<deadline&&Environment.TickCount64<progressDeadline;

            public (float X,float Z) NextStep(GameState world,float x,float z,float targetX,float targetZ,int room)
            {
                float dx=targetX-x,dz=targetZ-z,distanceSquared=dx*dx+dz*dz;
                if(distanceSquared<bestDistance){bestDistance=distanceSquared;progressDeadline=Environment.TickCount64+30000;}
                // Replan when a moving resident crosses into a different cell.
                int target=(int)targetZ*Town.Width+(int)targetX;
                if(goal!=target){route.Clear();goal=target;}
                return FindStep(world,x,z,targetX,targetZ,room,route);
            }
        }
        static (float X,float Z) FindStep(GameState world,float x,float z,float targetX,float targetZ,int room,Stack<int> route)
        {
            if(AnimalTown.BuildingWorld.Segment(world,room,x,z,targetX,targetZ))return(targetX,targetZ);
            int width=AnimalTown.Town.Width,cells=AnimalTown.Town.Cells;
            int start=(int)z*width+(int)x,goal=(int)targetZ*width+(int)targetX;
            // Guests can arrive on the far side of the island. Reuse this walk's
            // route instead of flooding the island on each 30 Hz input sample.
            // Recheck each segment as the host can change the terrain mid-walk.
            if(route.TryPeek(out int waypoint)&&waypoint==start)route.Pop();
            if(route.TryPeek(out waypoint)&&AnimalTown.BuildingWorld.Segment(world,room,x,z,waypoint%width+.5f,waypoint/width+.5f))
                return(waypoint%width+.5f,waypoint/width+.5f);
            route.Clear();
            var previous=new int[cells];Array.Fill(previous,-1);var queue=new int[cells];int read=0,write=1;queue[0]=start;previous[start]=start;
            int[] offsets={-1,1,-width,width};
            while(read<write&&previous[goal]<0)
            {
                int cell=queue[read++];
                foreach(int delta in offsets)
                {
                    int next=cell+delta;
                    if(next<0||next>=cells||previous[next]>=0||Math.Abs(next%width-cell%width)+Math.Abs(next/width-cell/width)!=1)continue;
                    if(!AnimalTown.BuildingWorld.Segment(world,room,cell%width+.5f,cell/width+.5f,next%width+.5f,next/width+.5f))continue;
                    previous[next]=cell;queue[write++]=next;
                }
            }
            if(previous[goal]<0)throw new Exception("Fixture has no legal route to its resident");
            for(int at=goal;at!=start;at=previous[at])route.Push(at);
            int nextCell=route.Count>0?route.Peek():start;
            return(nextCell%width+.5f,nextCell/width+.5f);
        }
        public void Dispose()
        {
            heartbeatStop.Cancel();try{heartbeat?.GetAwaiter().GetResult();}catch(OperationCanceledException){}
            heartbeatStop.Dispose();sending.Dispose();State.Dispose();
        }
    }
}
