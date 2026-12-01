using System.Reflection;
using AnimalTown;
using AnimalTown.Jobs;
using Npgsql;

// Invoke the production database scheduler before HostedSimulation starts. All
// fixture data belongs to random player/message IDs and needs no CREATE DATABASE.
static class HostedMailFairnessChecks
{
    static readonly Type Database=Assembly.Load("AnimalTown.Server").GetType("GameDatabase",true)!;
    const BindingFlags Methods=BindingFlags.Instance|BindingFlags.Public|BindingFlags.NonPublic;
    const string Body="Hello! I enjoyed visiting your town and hope to see you again soon.";
    sealed record Player(Guid Id,GameState State);
    readonly record struct Attempt(bool Delivered,bool Replied,Guid? Token,long Next,long Due,DateTime? Expires);

    internal static async Task Run(string connection)
    {
        await using var source=NpgsqlDataSource.Create(connection);
        object database=Activator.CreateInstance(Database,Methods,null,new object[]{source},null)!;
        await Invoke(database,"Initialize");
        await using var c=await source.OpenConnectionAsync();
        await using(var read=new NpgsqlCommand("SELECT count(*) FROM hosted_mail",c))
            if((long)(await read.ExecuteScalarAsync())! !=0)
                throw new Exception("Mail fairness requires the empty pre-background integration fixture; existing mail was left untouched");
        var fixture=new Fixture(c,database,source);
        try { await fixture.Run(); }
        finally { await fixture.Cleanup(); }
    }

    static Task Invoke(object database,string name,params object[] args)=>(Task)(Database.GetMethod(name,Methods)
        ??throw new Exception("Missing production mail method: "+name)).Invoke(database,args)!;
    static Task<T> Invoke<T>(object database,string name,params object[] args)=>(Task<T>)(Database.GetMethod(name,Methods)
        ??throw new Exception("Missing production mail method: "+name)).Invoke(database,args)!;
    static string Key(JobIdentity id)=>id.Town.ToString("X16")+"/"+id.Serial.ToString("X16");

    sealed class Fixture(NpgsqlConnection connection,object database,NpgsqlDataSource source)
    {
        readonly List<Player> players=[];
        readonly List<Guid> messages=[];
        readonly Guid worker=Guid.NewGuid(),foreignWorker=Guid.NewGuid();
        int checks,ordinal;
        long Now=>DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        void Check(bool value,string message){checks++;if(!value)throw new Exception(message);}

        async Task Execute(string sql,params object[] values)
        {
            await using var command=new NpgsqlCommand(sql,connection);
            foreach(var value in values)command.Parameters.AddWithValue(value);
            await command.ExecuteNonQueryAsync();
        }
        async Task<Player> NewPlayer(int seed,bool full=false,bool foreign=false)
        {
            var id=Guid.NewGuid();string name="MF"+id.ToString("N")[..12];
            var state=new GameState(seed){Name=name,Wallet=337,Savings=911};
            ulong town=BitConverter.ToUInt64(id.ToByteArray());state.ResidentJobs.Enable(town==0?1:town,Now-864000);
            state.ResidentJobs.EnableOnlineAdapter(Now);
            if(full)for(int i=0;i<OfflineJobLedger.MailboxCapacity;i++)
                Check(state.ResidentJobs.DeliverOnlineText(state.Town.Jobs.Npc(0),state.Town.Jobs.Player(0),Body,Now-86400),"Fixture fills only its own inbox");
            var player=new Player(id,state);players.Add(player);var parts=SplitSaveCodec.Encode(state);
            await Execute("""
                INSERT INTO players(id,name,salt,password,town_data,house_positions,shop_states,player_villager,player_villager2,player_villager3,player_villager4)
                VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
                """,new object[]{id,name,new byte[16],new byte[32]}.Concat(parts.Cast<object>()).ToArray());
            await Execute("""
                INSERT INTO hosted_towns(host,gate,epoch,worker,expires)
                VALUES($1,$2,nextval('hosted_epoch'),$3,clock_timestamp()+interval '1 hour')
                """,id,Guid.NewGuid(),foreign?foreignWorker:worker);
            return player;
        }
        async Task Write(Player player)
        {
            var parts=SplitSaveCodec.Encode(player.State);
            await Execute("""
                UPDATE players SET town_data=$2,house_positions=$3,shop_states=$4,player_villager=$5,
                  player_villager2=$6,player_villager3=$7,player_villager4=$8,revision=revision+1 WHERE id=$1
                """,new object[]{player.Id}.Concat(parts.Cast<object>()).ToArray());
        }
        async Task<GameState> Read(Player player)
        {
            await using var command=new NpgsqlCommand("SELECT town_data,house_positions,shop_states,player_villager,player_villager2,player_villager3,player_villager4 FROM players WHERE id=$1",connection);
            command.Parameters.AddWithValue(player.Id);await using var row=await command.ExecuteReaderAsync();
            Check(await row.ReadAsync(),"Owned mail fixture player remains present");
            var parts=new byte[7][];for(int i=0;i<parts.Length;i++)parts[i]=row.GetFieldValue<byte[]>(i);
            return SplitSaveCodec.Decode(parts);
        }
        async Task<Guid> Mail(Player host,Player sender,int npc=-1,bool delivered=false,bool returned=false,long? due=null,long? next=null,string? author=null)
        {
            Guid id=Guid.NewGuid();messages.Add(id);long at=due??Now-600;
            await Execute("""
                INSERT INTO hosted_mail(id,host,sender,sender_identity,recipient_identity,recipient_profile,recipient_npc,body,due,delivered,returned,next_attempt)
                VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
                """,id,host.Id,sender.Id,author??Key(sender.State.Town.Jobs.Player(0)),
                Key(npc<0?host.State.Town.Jobs.Player(0):host.State.Town.Jobs.Npc(npc)),npc<0?0:-1,npc,Body,at,delivered,returned,next??Now-10000+ordinal++);
            return id;
        }
        async Task<Attempt> Read(Guid id)
        {
            await using var command=new NpgsqlCommand("SELECT delivered,replied,claim_token,next_attempt,due,claim_expires FROM hosted_mail WHERE id=$1",connection);
            command.Parameters.AddWithValue(id);await using var row=await command.ExecuteReaderAsync();
            Check(await row.ReadAsync(),"Owned mail fixture message remains pending or settled");
            return new(row.GetBoolean(0),row.GetBoolean(1),row.IsDBNull(2)?null:row.GetGuid(2),row.GetInt64(3),row.GetInt64(4),row.IsDBNull(5)?null:row.GetDateTime(5));
        }
        async Task<DateTime> DatabaseNow()
        {
            await using var command=new NpgsqlCommand("SELECT clock_timestamp()",connection);
            return (DateTime)(await command.ExecuteScalarAsync())!;
        }
        Task<List<Guid>> Claim(Guid token,long? now=null)=>Invoke<List<Guid>>(database,"ClaimHostedMail",worker,token,now??Now,CancellationToken.None);
        Task Deliver(Guid id,Guid token,long? now=null)=>Invoke(database,"DeliverHostedLetter",id,token,now??Now,worker,CancellationToken.None);
        Task<int> Batch()=>Invoke<int>(database,"DeliverHostedMail",worker,CancellationToken.None);
        async Task ClearMail()
        {
            if(messages.Count>0)await Execute("DELETE FROM hosted_mail WHERE id=ANY($1)",messages.ToArray());
            messages.Clear();ordinal=0;
        }

        internal async Task Run()
        {
            var full=await NewPlayer(19701,full:true);var review=await NewPlayer(19702);
            var foreign=await NewPlayer(19703,foreign:true);var first=await NewPlayer(19704);var second=await NewPlayer(19705);
            await MigrationBackfill(first,second);
            await Execute("INSERT INTO town_review_leases(host,id,device,generation,villager,expires) VALUES($1,$2,$3,1,$4,clock_timestamp()+interval '1 hour')",
                review.Id,Guid.NewGuid(),Guid.NewGuid(),Key(review.State.Town.Jobs.Player(0)));
            var waiting=new List<Guid>();long originalDue=Now-600;
            for(int i=0;i<16;i++)waiting.Add(await Mail(first,second,0,delivered:true,due:originalDue,next:originalDue+86400));
            var blocked=new List<Guid>();
            for(int i=0;i<12;i++)blocked.Add(await Mail(full,first));
            for(int i=0;i<8;i++)blocked.Add(await Mail(review,second));
            for(int i=0;i<4;i++)blocked.Add(await Mail(foreign,first));
            var ready=new List<Guid>();
            for(int i=0;i<6;i++)ready.Add(await Mail(first,second));
            for(int i=0;i<6;i++)ready.Add(await Mail(second,first));
            Check(await Batch()==0&&await Batch()==0,"Mixed blocked attempts are ordinary deferrals, not hidden scheduler errors");
            foreach(var id in ready)Check((await Read(id)).Replied,"Mail after more than sixteen mixed blocked rows progresses within two bounded batches");
            foreach(var id in blocked)Check(!(await Read(id)).Delivered,"Full inbox, review and foreign worker leave their mail retryable");
            foreach(var id in blocked.Skip(20))
            {
                var row=await Read(id);Check(row.Token==null&&row.Next<Now-1000,"Another active worker's mail is excluded from claiming, not repeatedly stolen and deferred");
            }
            foreach(var id in waiting)
            {
                var row=await Read(id);Check(row.Delivered&&!row.Replied&&row.Next==originalDue+86400&&row.Due==originalDue,"Tomorrow's NPC replies keep their original deadline without occupying a ready batch");
            }
            Check((await Read(first)).MailCount==6&&(await Read(second)).MailCount==6,"Both unblocked towns receive exactly their six messages");
            Check((await Read(full)).MailCount==128&&(await Read(review)).MailCount==0&&(await Read(foreign)).MailCount==0,"Blocked private mailboxes remain unchanged");
            while(full.State.MailCount>0)full.State.ResidentJobs.RemoveMailboxSlot(0);
            await Write(full);
            await Execute("DELETE FROM town_review_leases WHERE host=$1",review.Id);
            await Execute("UPDATE hosted_towns SET worker=$2 WHERE host=$1",foreign.Id,worker);
            await Execute("UPDATE hosted_mail SET next_attempt=$2,claim_token=NULL,claim_expires=NULL WHERE id=ANY($1)",blocked.ToArray(),Now-1);
            Check(await Batch()==0&&await Batch()==0,"Previously blocked mail resumes after its actual blockers are removed");
            foreach(var id in blocked)Check((await Read(id)).Replied,"Removing capacity, review and worker blockers settles every original message");
            Check((await Read(full)).MailCount==12&&(await Read(review)).MailCount==8&&(await Read(foreign)).MailCount==4,"Resumed delivery reaches the correct three private recipients exactly once");
            var before=new Dictionary<Guid,byte[]>();
            foreach(var player in players)before[player.Id]=SaveCodec.Encode(await Read(player));
            Check(await Batch()==0,"A completed batch does not invent retries");
            foreach(var player in players)Check(before[player.Id].SequenceEqual(SaveCodec.Encode(await Read(player))),"Repeated scheduling cannot duplicate mail or mutate settled private state");
            await ClearMail();
            await ClaimRaces(first,second);
            await IndependentClocks(first,second);
            await StageAndFailureChecks(first,second);
            Console.WriteLine($"{checks} hosted-mail fairness checks passed: bounded claims, blocked towns, competing workers, expiry, retry and exactly-once stages.");
        }

        async Task MigrationBackfill(Player first,Player second)
        {
            long due=Now+3600;
            Guid incoming=await Mail(first,second,due:due),npc=await Mail(first,second,0,delivered:true,due:due),returned=await Mail(first,second,0,returned:true,due:due);
            // The worker has not started, all hosted_mail rows are ours, and
            // Initialize restores the production constraint in the same schema
            // migration. No database or unrelated fixture is created/dropped.
            try
            {
                await Execute("ALTER TABLE hosted_mail ALTER COLUMN next_attempt DROP NOT NULL");
                await Execute("UPDATE hosted_mail SET next_attempt=NULL WHERE id=ANY($1)",messages.ToArray());
                await Invoke(database,"Initialize");
                Check((await Read(incoming)).Next==due,"Migration backfills an undelivered legacy letter from its original due");
                Check((await Read(npc)).Next==due+86400,"Migration backfills a delivered NPC letter at its original next-day reply deadline");
                Check((await Read(returned)).Next==due,"Migration does not add a reply-day delay to an already returned legacy letter");
            }
            finally
            {
                await ClearMail();
                await Execute("ALTER TABLE hosted_mail ALTER COLUMN next_attempt SET NOT NULL");
            }
        }

        async Task ClaimRaces(Player first,Player second)
        {
            var ids=new List<Guid>();for(int i=0;i<40;i++)ids.Add(await Mail(first,second));
            await using(var held=await source.OpenConnectionAsync())
            {
                await using var transaction=await held.BeginTransactionAsync();
                await using(var row=new NpgsqlCommand("SELECT id FROM hosted_mail WHERE id=$1 FOR UPDATE",held,transaction))
                {row.Parameters.AddWithValue(ids[0]);await row.ExecuteScalarAsync();}
                var skipped=await Claim(Guid.NewGuid()).WaitAsync(TimeSpan.FromSeconds(5));
                Check(skipped.Count==16&&!skipped.Contains(ids[0]),"Production SKIP LOCKED claims sixteen other messages without waiting on the locked head row");
                await transaction.RollbackAsync();
                var tokens=new[]{Guid.NewGuid(),Guid.NewGuid()};var claims=await Task.WhenAll(Claim(tokens[0]),Claim(tokens[1]));
                Check(claims.All(c=>c.Count<=16)&&claims.Sum(c=>c.Count)==24,"Concurrent claimers respect the sixteen-message cap and claim all remaining eligible rows");
                Check(skipped.Concat(claims.SelectMany(c=>c)).Distinct().Count()==40,"Concurrent production claim transactions never share a message");
            }
            await ClearMail();
            Guid message=await Mail(first,second),oldToken=Guid.NewGuid();long claimNow=Now;
            long originalNext=(await Read(message)).Next;DateTime beforeClaim=await DatabaseNow();
            Check((await Claim(oldToken,claimNow)).SequenceEqual(new[]{message}),"Owned single-message fixture obtains a real production claim");
            DateTime afterClaim=await DatabaseNow();var lease=await Read(message);
            Check(lease.Token==oldToken&&lease.Next==originalNext&&lease.Expires>=beforeClaim.AddSeconds(30)&&lease.Expires<=afterClaim.AddSeconds(30),"The thirty-second database-clock claim preserves its independent business schedule");
            await Invoke(database,"Initialize");
            Check((await Read(message))==lease,"Repeated initialization preserves the outstanding token and retry schedule");
            byte[] before=SaveCodec.Encode(await Read(first));
            await Execute("UPDATE hosted_mail SET claim_expires=clock_timestamp()-interval '1 second' WHERE id=$1",message);
            await Deliver(message,oldToken);
            Check(!(await Read(message)).Replied&&before.SequenceEqual(SaveCodec.Encode(await Read(first))),"An expired unreclaimed token cannot deliver or mutate private state");
            Guid replacement=Guid.NewGuid();Check((await Claim(replacement)).SequenceEqual(new[]{message}),"An abandoned expired claim is eligible for a new worker attempt");
            var renewed=await Read(message);await Deliver(message,oldToken);
            Check((await Read(message))==renewed&&before.SequenceEqual(SaveCodec.Encode(await Read(first))),"The stale attempt cannot deliver or reschedule the replacement claim");
            await Deliver(message,replacement);var settled=await Read(message);byte[] paid=SaveCodec.Encode(await Read(first));
            Check(settled.Replied&&settled.Token==null&&settled.Expires==null,"The current claim completes and releases its token and lease atomically");
            await Deliver(message,replacement);
            Check(paid.SequenceEqual(SaveCodec.Encode(await Read(first))),"Repeating a settled claim cannot deliver the letter twice");
            await ClearMail();
        }

        async Task IndependentClocks(Player first,Player second)
        {
            foreach(int offset in new[]{-120,120})
            {
                long due=Now-3600,applicationNow=Now+offset;Guid message=await Mail(first,second,due:due,next:due),token=Guid.NewGuid();
                int before=(await Read(first)).MailCount;
                Check((await Claim(token,applicationNow)).SequenceEqual(new[]{message}),"An overdue letter is claimed with the application clock shifted by "+offset+" seconds");
                var claim=await Read(message);
                Check(claim.Next==due&&claim.Expires>await DatabaseNow(),"A fresh database lease is valid independently of application-clock offset");
                Check((await Claim(Guid.NewGuid(),applicationNow)).Count==0,"A shifted application clock cannot steal a live database-clock claim");
                await Deliver(message,token,applicationNow);
                var settled=await Read(message);
                Check(settled.Replied&&settled.Token==null&&settled.Expires==null&&(await Read(first)).MailCount==before+1,"A fresh lease delivers exactly once despite a greater-than-thirty-second clock offset");
                byte[] after=SaveCodec.Encode(await Read(first));await Deliver(message,token,applicationNow);
                Check(after.SequenceEqual(SaveCodec.Encode(await Read(first))),"A shifted-clock retry cannot duplicate the settled message");
                await ClearMail();
            }
        }

        async Task StageAndFailureChecks(Player first,Player second)
        {
            long futureDue=Now+3600;Guid future=await Mail(first,second,due:futureDue,next:0);
            Check(await Batch()==0,"A default-zero legacy schedule is inspected without delivering early");
            var scheduled=await Read(future);
            Check(!scheduled.Delivered&&!scheduled.Replied&&scheduled.Token==null&&scheduled.Expires==null&&scheduled.Next==futureDue&&scheduled.Due==futureDue,"A default-zero schedule is repaired to its original future due time");
            long due=Now-600;Guid npc=await Mail(first,second,0,due:due);
            Check(await Batch()==0,"NPC initial delivery completes normally");
            var delivered=await Read(npc);
            Check(delivered.Delivered&&!delivered.Replied&&delivered.Token==null&&delivered.Expires==null&&delivered.Due==due&&delivered.Next==due+86400,"Initial NPC delivery schedules its reply at original due plus one day");
            Guid reply=await Mail(first,second,0,delivered:true,due:Now-86401);
            int prior=(await Read(second)).MailCount;
            Check(await Batch()==0&&(await Read(reply)).Replied&&(await Read(second)).MailCount==prior+1,"A due NPC reply reaches its original sender's home once");
            Guid returned=await Mail(first,second,0,returned:true,due:Now+86400);
            long returnDue=(await Read(returned)).Due;
            Check(await Batch()==0&&(await Read(returned)).Replied&&(await Read(returned)).Due==returnDue,"A returned letter can settle immediately without rewriting its original future due time");
            await ClearMail();
            var ready=new List<Guid>();
            Guid malformed=await Mail(first,second,author:"invalid-fixture-identity");
            for(int i=0;i<3;i++)ready.Add(await Mail(first,second));
            int before=(await Read(first)).MailCount;long retryBefore=Now;
            Check(await Batch()==1,"One failed production letter is counted without aborting its claimed batch");
            foreach(var id in ready)Check((await Read(id)).Replied,"Other messages in a batch still complete after a malformed attempt fails");
            var failed=await Read(malformed);
            Check(!failed.Delivered&&!failed.Replied&&failed.Token==null&&failed.Expires==null&&failed.Next>=retryBefore+2&&failed.Next<=Now+2,"A failed transaction yields a finite two-second application-clock retry without retaining its database lease");
            Check((await Read(first)).MailCount==before+3,"Failure isolation preserves exactly one delivery per other ready message");
            await ClearMail();
        }

        internal async Task Cleanup()
        {
            await ClearMail();var owned=players.Select(p=>p.Id).ToArray();if(owned.Length==0)return;
            await Execute("DELETE FROM hosted_events WHERE host=ANY($1)",owned);
            await Execute("DELETE FROM town_review_leases WHERE host=ANY($1)",owned);
            await Execute("DELETE FROM hosted_towns WHERE host=ANY($1)",owned);
            await Execute("DELETE FROM players WHERE id=ANY($1)",owned);
        }
    }
}
