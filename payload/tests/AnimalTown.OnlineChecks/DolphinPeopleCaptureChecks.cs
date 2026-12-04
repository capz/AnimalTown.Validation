using System.Security.Cryptography;
using System.Text.Json;
using AnimalTown.Online;
using Npgsql;

static class DolphinPeopleCaptureChecks
{
    static readonly Guid Host=new("c1111111-1111-1111-1111-111111111111"),Target=new("c2222222-2222-2222-2222-222222222222"),
        Visit=new("c3333333-3333-3333-3333-333333333333"),Operation=new("c4444444-4444-4444-4444-444444444444");
    const long Cursor=(1L<<40)+21;

    static byte[] Reply(Guid id,int status=200,int trailing=0)
    {
        var buffer=new byte[512];var w=new OnlinePacketWriter(buffer);w.Byte(OnlineGameplayCodec.Result);
        w.Id(DolphinTargetFixture.PeopleWireId(id));w.Int(status);w.Long(0);w.Text("",128);
        if(trailing!=0)w.Byte((byte)trailing);return buffer[..w.Count];
    }
    static void Refuse(Action action,Action<bool,string> check,string message)
    {bool refused=false;try{action();}catch(Exception){refused=true;}check(refused,message);}

    public static void Run(Action<bool,string> check)
    {
        var command=DolphinTargetFixture.PeopleCaptureCommand(Operation,Target,OnlineCommandKind.Report,Cursor);
        string fingerprint=DolphinTargetFixture.PeopleFingerprint(Host,Visit,command);
        byte[] wire=Reply(Operation);string encoded=Convert.ToBase64String(wire);
        check(DolphinTargetFixture.MatchPeopleReceipt(Host,Visit,command,fingerprint,encoded)==Convert.ToHexString(SHA256.HashData(wire)).ToLowerInvariant(),
            "An exact complete successful received-message receipt exports only its original-byte hash");
        foreach(var changed in new[]{DolphinTargetFixture.PeopleCaptureCommand(Operation,Guid.NewGuid(),OnlineCommandKind.Report,Cursor),
            DolphinTargetFixture.PeopleCaptureCommand(Operation,Target,OnlineCommandKind.Report,Cursor+1),
            DolphinTargetFixture.PeopleCaptureCommand(Guid.NewGuid(),Target,OnlineCommandKind.Report,Cursor),
            DolphinTargetFixture.PeopleCaptureCommand(Operation,Target,OnlineCommandKind.Mute,mute:1)})
            check(DolphinTargetFixture.MatchPeopleReceipt(Host,Visit,changed,fingerprint,encoded)==null,
                "A changed target, full-width received cursor, operation ID or command body cannot match another receipt");
        check(DolphinTargetFixture.MatchPeopleReceipt(Guid.NewGuid(),Visit,command,fingerprint,encoded)==null&&
            DolphinTargetFixture.MatchPeopleReceipt(Host,Guid.NewGuid(),command,fingerprint,encoded)==null,
            "The receipt is bound to the exact disposable host and visit");
        Refuse(()=>DolphinTargetFixture.MatchPeopleReceipt(Host,Visit,command,fingerprint,Convert.ToBase64String(Reply(Guid.NewGuid()))),check,"A successful receipt for another operation cannot count");
        Refuse(()=>DolphinTargetFixture.MatchPeopleReceipt(Host,Visit,command,fingerprint,Convert.ToBase64String(Reply(Operation,409))),check,"An error receipt cannot confirm the action");
        Refuse(()=>DolphinTargetFixture.MatchPeopleReceipt(Host,Visit,command,fingerprint,Convert.ToBase64String(Reply(Operation,trailing:1))),check,"Trailing receipt bytes cannot confirm the action");
        Refuse(()=>DolphinTargetFixture.MatchPeopleReceipt(Host,Visit,command,fingerprint,Convert.ToBase64String(wire[..^1])),check,"An incomplete receipt cannot confirm the action");
        Refuse(()=>DolphinTargetFixture.MatchPeopleReceipt(Host,Visit,command,fingerprint,"not a base64 receipt"),check,"A malformed receipt cannot confirm the action");
        Refuse(()=>DolphinTargetFixture.MatchPeopleReceipt(Host,Visit,command,fingerprint,new string('A',685)),check,"The persisted receipt reader remains bounded");
        var mute=DolphinTargetFixture.PeopleCaptureCommand(Operation,Target,OnlineCommandKind.Mute,mute:1);
        var unmute=DolphinTargetFixture.PeopleCaptureCommand(Operation,Target,OnlineCommandKind.Mute);
        check(DolphinTargetFixture.PeopleFingerprint(Host,Visit,mute)!=DolphinTargetFixture.PeopleFingerprint(Host,Visit,unmute),"Mute and unmute cannot share a body confirmation");
        check(command.Revision==Cursor&&Cursor>uint.MaxValue,"Observer report identity retains all received cursor bits");
    }

    public static async Task RunDatabase(string connectionString,Action<bool,string> check)
    {
        // This is an isolated observer-I/O fixture, not a hosted-gameplay claim.
        // The real target later supplies the production server's committed rows.
        string schema="people_capture_"+Guid.NewGuid().ToString("N");
        await using var control=new NpgsqlConnection(connectionString);await control.OpenAsync();
        await using(var create=new NpgsqlCommand("CREATE SCHEMA "+schema,control))await create.ExecuteNonQueryAsync();
        try
        {
            var settings=new NpgsqlConnectionStringBuilder(connectionString){SearchPath=schema,CommandTimeout=15};
            await using var db=new NpgsqlConnection(settings.ConnectionString);await db.OpenAsync();
            await using var observer=new NpgsqlConnection(settings.ConnectionString);await observer.OpenAsync();
            await using(var readOnly=new NpgsqlCommand("SET default_transaction_read_only=on",observer))await readOnly.ExecuteNonQueryAsync();
            async Task Sql(string sql,params object[] values)
            {await using var query=new NpgsqlCommand(sql,db);foreach(var value in values)query.Parameters.AddWithValue(value);await query.ExecuteNonQueryAsync();}
            async Task Reject(Func<Task> action,string reason)
            {bool refused=false;try{await action();}catch(InvalidOperationException){refused=true;}check(refused,reason);}
            async Task Add(OnlineCommand command)
            {
                var bytes=new byte[16];new OnlinePacketWriter(bytes).Id(command.Id);Guid id=new(bytes);
                await Sql("INSERT INTO operations VALUES($1,$2,$3,$4::jsonb)",Host,id,DolphinTargetFixture.PeopleFingerprint(Host,Visit,command),
                    JsonSerializer.Serialize(new{wire=Convert.ToBase64String(Reply(id))}));
            }
            await Sql("""
                CREATE TABLE hosted_actors(host uuid,player uuid,slot integer,visit uuid,joined_cursor bigint,expires timestamptz);
                CREATE TABLE hosted_chat_evidence(host uuid,cursor bigint,actor uuid,text text,created timestamptz DEFAULT clock_timestamp());
                CREATE TABLE operations(player uuid,id uuid,fingerprint text,result jsonb);
                CREATE TABLE hosted_mutes(player uuid,muted uuid);
                CREATE TABLE reports(id uuid,reporter uuid,reported uuid,lines jsonb);
                """);
            check(await DolphinTargetFixture.ObservePeople(observer,Host,Target)==null,"Missing actual actor rows are not ready");
            await Sql("INSERT INTO hosted_actors VALUES($1,$1,0,$3,7,clock_timestamp()+interval '1 hour'),($1,$2,1,$3,7,clock_timestamp()+interval '1 hour')",Host,Target,Visit);
            check(await DolphinTargetFixture.ObservePeople(observer,Host,Target)==null,"A connected actor without selected received evidence is not ready");
            await Sql("INSERT INTO hosted_chat_evidence(host,cursor,actor,text) VALUES($1,$2,$3,$4)",Host,Cursor,Target,DolphinTargetFixture.PeopleCaptureText);
            var initial=(await DolphinTargetFixture.ObservePeople(observer,Host,Target))!;
            check(initial.ready&&!initial.muted&&initial.selected_cursor==Cursor&&initial.report_success_count==0&&initial.mute_receipt_sha256==null,"Actual SQL observations begin with the exact unmuted received message and no receipt");
            // Same-looking operations owned by another run are outside every read.
            await Add(DolphinTargetFixture.PeopleCaptureCommand(Guid.NewGuid(),Guid.NewGuid(),OnlineCommandKind.Mute,mute:1));
            check((await DolphinTargetFixture.ObservePeople(observer,Host,Target))!.mute_success_count==0,"A different account's mute body cannot satisfy this capture");
            Guid muteId=Guid.NewGuid();await Add(DolphinTargetFixture.PeopleCaptureCommand(muteId,Target,OnlineCommandKind.Mute,mute:1));
            await Sql("INSERT INTO hosted_mutes VALUES($1,$2)",Host,Target);
            var muted=(await DolphinTargetFixture.ObservePeople(observer,Host,Target))!;
            check(muted.muted&&muted.mute_success_count==1&&muted.mute_receipt_sha256!=null&&muted.report_success_count==0,"The SQL snapshot joins the exact mute receipt and persisted target membership");
            await Sql("INSERT INTO operations SELECT $1,id,fingerprint,result FROM operations",Guid.NewGuid());
            Guid reportId=Guid.NewGuid();await Add(DolphinTargetFixture.PeopleCaptureCommand(reportId,Target,OnlineCommandKind.Report,Cursor));
            await Sql("INSERT INTO reports VALUES($1,$2,$3,$4::jsonb)",reportId,Host,Target,JsonSerializer.Serialize(new[]{DolphinTargetFixture.PeopleCaptureText}));
            var report=(await DolphinTargetFixture.ObservePeople(observer,Host,Target))!;
            check(report.report_success_count==1&&report.report_exact_selected_message&&report.report_receipt_sha256!=null,"The exact command ID and single selected message are joined in actual SQL rows");
            await Sql("UPDATE reports SET lines='[\"Different message\"]'::jsonb");
            await Reject(async()=>{await DolphinTargetFixture.ObservePeople(observer,Host,Target);},"A different stored report body cannot confirm the selected received message");
            await Sql("UPDATE reports SET lines=$1::jsonb",JsonSerializer.Serialize(new[]{DolphinTargetFixture.PeopleCaptureText}));
            await Sql("UPDATE reports SET id=$1",Guid.NewGuid());
            await Reject(async()=>{await DolphinTargetFixture.ObservePeople(observer,Host,Target);},"A report under another operation ID cannot confirm the command");
            await Sql("UPDATE reports SET id=$1",reportId);
            await Add(DolphinTargetFixture.PeopleCaptureCommand(Guid.NewGuid(),Target,OnlineCommandKind.Mute));await Sql("DELETE FROM hosted_mutes WHERE player=$1 AND muted=$2",Host,Target);
            var unmuted=(await DolphinTargetFixture.ObservePeople(observer,Host,Target))!;
            check(!unmuted.muted&&unmuted.mute_success_count==1&&unmuted.unmute_success_count==1&&unmuted.report_success_count==1,"Both distinct successful mute choices and the selected-message report remain observable");
            await Sql("INSERT INTO hosted_chat_evidence(host,cursor,actor,text) VALUES($1,$2,$3,$4)",Host,Cursor+1,Target,DolphinTargetFixture.PeopleCaptureText);
            await Reject(async()=>{await DolphinTargetFixture.ObservePeople(observer,Host,Target);},"Two candidate received messages reject instead of choosing a latest attempt");
            await Sql("DELETE FROM hosted_chat_evidence WHERE cursor=$1",Cursor+1);
            await Sql("UPDATE hosted_actors SET slot=2 WHERE player=$1",Target);
            await Reject(async()=>{await DolphinTargetFixture.ObservePeople(observer,Host,Target);},"A reused or different companion slot rejects the capture");
            await Sql("UPDATE hosted_actors SET slot=1 WHERE player=$1",Target);
            await Sql("UPDATE hosted_actors SET joined_cursor=$1 WHERE player=$2",Cursor,Host);
            check(await DolphinTargetFixture.ObservePeople(observer,Host,Target)==null,"Evidence before this actual membership cannot be selected");
            await Sql("UPDATE hosted_actors SET joined_cursor=7 WHERE player=$1",Host);
            await Sql("UPDATE hosted_actors SET expires=clock_timestamp()-interval '1 second' WHERE player=$1",Target);
            check(await DolphinTargetFixture.ObservePeople(observer,Host,Target)==null,"An expired companion is not a live capture witness");
            await Sql("UPDATE hosted_actors SET expires=clock_timestamp()+interval '1 hour' WHERE player=$1",Target);
            await Sql("INSERT INTO operations SELECT $1,gen_random_uuid(),repeat('A',64),jsonb_build_object('wire',$2) FROM generate_series(1,65)",Host,Convert.ToBase64String(Reply(Operation)));
            await Reject(async()=>{await DolphinTargetFixture.ObservePeople(observer,Host,Target);},"An oversized operation inventory rejects without an unbounded or latest-only scan");
        }
        finally
        {await using var drop=new NpgsqlCommand("DROP SCHEMA "+schema+" CASCADE",control);await drop.ExecuteNonQueryAsync();}
    }
}
