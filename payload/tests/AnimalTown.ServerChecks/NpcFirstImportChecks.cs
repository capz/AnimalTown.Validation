using System.Globalization;
using System.Reflection;
using System.Security.Cryptography;
using AnimalTown;
using AnimalTown.Jobs;
using Microsoft.AspNetCore.Http;
using Npgsql;

// Real PostgreSQL transactions and production request parsing/ownership checks.
// The generated schema contains every fixture row, including its hosted issuer.
static class NpcFirstImportChecks
{
    const BindingFlags Methods=BindingFlags.Instance|BindingFlags.Public|BindingFlags.NonPublic;
    static readonly Assembly Server=Assembly.Load("AnimalTown.Server");
    static readonly Type Database=Server.GetType("GameDatabase",true)!;
    const ulong Home=44123,Host=80155;
    static readonly long Noon=JobCalendar.At(2026,6,10,12);

    sealed class Card:ISaveStorage
    {
        readonly Dictionary<string,byte[]> records=[];
        public byte[] Read(string name)=>records.TryGetValue(name,out var bytes)?(byte[])bytes.Clone():throw new IOException("Missing record");
        public void Write(string name,byte[] bytes)=>records[name]=(byte[])bytes.Clone();
    }
    sealed record Envelope(byte[] Bytes,byte[] Commit,byte[][] Parts,string Fingerprint,string Town);

    internal static async Task Run(string connection)
    {
        string schema="npc_import_"+Guid.NewGuid().ToString("N");
        // This identifier is generated here, never supplied by a caller.
        if(schema.Length!=43||schema.Any(c=>c!='_'&&(c<'a'||c>'z')&&(c<'0'||c>'9')))
            throw new Exception("Invalid owned first-import schema");
        await using var control=new NpgsqlConnection(connection);await control.OpenAsync();
        await using(var create=new NpgsqlCommand("CREATE SCHEMA "+schema,control))await create.ExecuteNonQueryAsync();
        try
        {
            var settings=new NpgsqlConnectionStringBuilder(connection){SearchPath=schema,Timeout=15,CommandTimeout=30};
            await using var source=NpgsqlDataSource.Create(settings.ConnectionString);
            object database=Activator.CreateInstance(Database,Methods,null,new object[]{source},null)!;
            await Invoke(database,"Initialize");
            await using var c=await source.OpenConnectionAsync();
            var fixture=new Fixture(c,database);
            await fixture.Run();
        }
        finally
        {
            // Only the exact schema successfully created by this invocation is removed.
            await using var drop=new NpgsqlCommand("DROP SCHEMA "+schema+" CASCADE",control);
            await drop.ExecuteNonQueryAsync();
        }
    }

    static Task Invoke(object database,string name,params object[] args)=>(Task)(Database.GetMethod(name,Methods)
        ??throw new Exception("Missing production database method: "+name)).Invoke(database,args)!;
    static Task<object> Result(object database,string name,params object[] args)=>(Task<object>)(Database.GetMethod(name,Methods)
        ??throw new Exception("Missing production database method: "+name)).Invoke(database,args)!;
    static T Property<T>(object value,string name)=>(T)(value.GetType().GetProperty(name)?.GetValue(value)
        ??throw new Exception("Missing production receipt property: "+name));

    static GameState Town(ulong identity,int item)
    {
        var state=new GameState((int)identity){Tutorial=7};
        state.ResidentJobs.Enable(identity,Noon);
        for(int npc=0;npc<AnimalTown.Town.LocalResidentCount;npc++)
        {
            state.Town.Shop.NpcCount[npc]=1;
            state.Town.Shop.NpcItems[npc*TownShop.NpcCapacity]=item;
        }
        return state;
    }

    static Envelope Export(GameState state)
    {
        var repository=new SaveRepository(new Card());repository.Save(state);
        var saved=repository.Load()??throw new Exception("Fixture card did not load");
        using var export=repository.OpenCheckpointExport(saved);
        using var output=new MemoryStream();var page=new byte[4096];int read;
        while((read=export.Read(page,0,page.Length))!=0)output.Write(page,0,read);
        byte[] bytes=output.ToArray();
        if(bytes.Length!=export.Length)throw new Exception("Incomplete production checkpoint export");
        using var input=new BinaryReader(new MemoryStream(bytes));
        byte[] Record(){int length=input.ReadInt32();byte[] record=input.ReadBytes(length);if(record.Length!=length)throw new Exception("Truncated fixture export");return record;}
        byte[] commit=Record();var parts=new byte[SplitSaveCodec.PartCount][];
        for(int i=0;i<parts.Length;i++)parts[i]=Record();
        if(input.BaseStream.Position!=bytes.Length)throw new Exception("Trailing fixture export bytes");
        _=SplitSaveCodec.DecodeCommitted(commit,parts);
        return new(bytes,commit,parts,Convert.ToHexString(SHA256.HashData(bytes)),saved.Town.Jobs.TownId.ToString("X16",CultureInfo.InvariantCulture));
    }

    sealed class Fixture(NpgsqlConnection connection,object database)
    {
        int checks;
        void Check(bool value,string message){checks++;if(!value)throw new Exception(message);}

        async Task<Guid> Register()
        {
            string name="NI"+Guid.NewGuid().ToString("N")[..12];
            object credentials=Activator.CreateInstance(Server.GetType("Credentials",true)!,Methods,null,
                new object[]{name,"first-import-test-password"},null)!;
            return Property<Guid>(await Result(database,"Register",credentials),"id");
        }

        async Task<object> Import(Guid player,Envelope upload)
        {
            var context=new DefaultHttpContext();
            context.Request.ContentType="application/octet-stream";
            context.Request.ContentLength=upload.Bytes.Length;
            using var body=new MemoryStream(upload.Bytes,false);context.Request.Body=body;
            return await Result(database,"ImportInitialTown",player,context.Request);
        }

        async Task<string> Snapshot(Guid player)
        {
            // Compare all player columns and every root in the isolated schema.
            // No password/save bytes are printed, even when an assertion fails.
            await using var command=new NpgsqlCommand("""
                SELECT (SELECT row_to_json(p)::text FROM players p WHERE p.id=$1),
                  COALESCE((SELECT jsonb_agg(to_jsonb(i) ORDER BY i.player)::text FROM initial_town_imports i),'[]')
                """,connection);
            command.Parameters.AddWithValue(player);await using var reader=await command.ExecuteReaderAsync();
            Check(await reader.ReadAsync()&&!reader.IsDBNull(0),"First-import player remains present");
            return reader.GetString(0)+"\n"+reader.GetString(1);
        }

        async Task Reject(Guid player,Envelope upload,string reason,string label)
        {
            string before=await Snapshot(player);bool rejected=false;
            try { await Import(player,upload); }
            catch(Exception error)when(error.GetType().Name=="GameError")
            {
                Check(Property<int>(error,"Status")==409,label+" returns HTTP 409");
                Check(error.Message==reason,label+" returns the exact ownership reason");rejected=true;
            }
            // Check mutation independently, including on the vulnerable baseline.
            Check(await Snapshot(player)==before,label+" leaves every player/root byte unchanged");
            Check(rejected,label+" is rejected by the actual production import");
        }

        async Task Receipt(Guid player,Envelope upload,long revision,string label)
        {
            object receipt=await Import(player,upload);
            Check(Property<string>(receipt,"Town")==upload.Town,label+" keeps the checkpoint town identity");
            Check(Property<long>(receipt,"Revision")==revision,label+" returns the existing revision");
        }

        async Task SeedAccepted(Guid player,Envelope upload,long revision)
        {
            // Represent a root already accepted by an older server. Do not use
            // fresh admission to manufacture acceptance of an unsettled visit.
            await using var transaction=await connection.BeginTransactionAsync();
            await using(var write=new NpgsqlCommand("""
                UPDATE players SET town_data=$2,house_positions=$3,shop_states=$4,player_villager=$5,
                  player_villager2=$6,player_villager3=$7,player_villager4=$8,revision=$9 WHERE id=$1
                """,connection,transaction))
            {
                write.Parameters.AddWithValue(player);foreach(var part in upload.Parts)write.Parameters.AddWithValue(part);
                write.Parameters.AddWithValue(revision);Check(await write.ExecuteNonQueryAsync()==1,"Previously accepted player fixture is exact");
            }
            await using(var root=new NpgsqlCommand("""
                INSERT INTO initial_town_imports(player,town_identity,fingerprint,revision,save_commit,save_records)
                VALUES($1,$2,$3,$4,$5,$6)
                """,connection,transaction))
            {
                foreach(var value in new object[]{player,upload.Town,upload.Fingerprint,revision,upload.Commit,upload.Parts})root.Parameters.AddWithValue(value);
                Check(await root.ExecuteNonQueryAsync()==1,"Previously accepted root fixture is exact");
            }
            await transaction.CommitAsync();
        }

        internal async Task Run()
        {
            var homeRepository=new SaveRepository(new Card());var hostRepository=new SaveRepository(new Card());
            homeRepository.Save(Town(Home,Catalog.Pear));hostRepository.Save(Town(Host,Catalog.Apple));
            long start=Noon;int days=0;
            while(OfflineJobLedger.VisitDraw(Home,Host,(int)(start/86400))%100>=15&&days++<128)start+=86400;
            Check(days<128,"Bounded ordinary offline visit fixture finds a departure day");
            new OfflineTownTravel(homeRepository,hostRepository).ReconcileNpcVisits(Host,start);
            var outbound=homeRepository.Load()!;var inbound=hostRepository.Load()!;
            var grant=outbound.Town.Jobs.OutboundVisit;var receipt=inbound.Town.Jobs.IncomingVisit(Home);
            Check(grant!=null&&receipt!=null&&grant.Id==receipt.Id,"Ordinary two-card reconciliation persists matching visit receipts");
            outbound.LoadNpcVisits(start);inbound.LoadNpcVisits(start);
            Check(grant!.Active(start)&&receipt!.Active(start),"Active imports contain actual active grants");
            await Reject(await Register(),Export(outbound),"offline-npc-visit-unsettled","Active outbound first import");
            await Reject(await Register(),Export(inbound),"offline-npc-visit-unsettled","Active inbound first import");

            var expiredHome=homeRepository.Load()!;var expiredHost=hostRepository.Load()!;long expired=grant.ReturnAt+1;
            expiredHome.LoadNpcVisits(expired);expiredHost.LoadNpcVisits(expired);
            Check(expiredHome.Town.Jobs.OutboundVisit!=null&&expiredHost.Town.Jobs.IncomingVisit(Home)!=null&&
                !expiredHome.Town.Jobs.OutboundVisit.Active(expired)&&!expiredHost.Town.Jobs.IncomingVisit(Home)!.Active(expired),
                "Clock expiry removes activity without settling durable visit receipts");
            await Reject(await Register(),Export(expiredHome),"offline-npc-visit-unsettled","Expired outbound first import");
            await Reject(await Register(),Export(expiredHost),"offline-npc-visit-unsettled","Expired inbound first import");

            Guid healthyPlayer=await Register();var healthy=Export(Town(98321,Catalog.Apple));
            await Receipt(healthyPlayer,healthy,1,"Settled first import");
            string accepted=await Snapshot(healthyPlayer);
            await Receipt(healthyPlayer,healthy,1,"Settled exact retry");
            Check(await Snapshot(healthyPlayer)==accepted,"Settled exact retry does not mutate player/root bytes");

            Guid oldPlayer=await Register();var oldPending=Export(expiredHome);
            await SeedAccepted(oldPlayer,oldPending,7);string oldSnapshot=await Snapshot(oldPlayer);
            await Receipt(oldPlayer,oldPending,7,"Previously accepted pending exact retry");
            await Receipt(oldPlayer,oldPending,7,"Repeated pending exact retry");
            Check(await Snapshot(oldPlayer)==oldSnapshot,"Previously accepted pending retries preserve exact player/root bytes");
            expiredHome.Wallet++;
            await Reject(oldPlayer,Export(expiredHome),"town-already-imported","Changed previously accepted pending root");
            Console.WriteLine($"Real database NPC first-import boundaries: {checks} checks passed (active/expired inbound/outbound, unchanged rows, settled admission and prior-root retries).");
        }
    }
}
