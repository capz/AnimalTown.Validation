using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using AnimalTown.Online;
using Npgsql;

static partial class DolphinTargetFixture
{
    internal sealed record PeopleCaptureObservation(int schema,bool ready,string target_name,int target_slot,
        string selected_text,long selected_cursor,bool muted,int mute_success_count,int unmute_success_count,
        int report_success_count,string? mute_receipt_sha256,string? unmute_receipt_sha256,string? report_receipt_sha256,
        bool report_exact_selected_message);

    internal const string PeopleCaptureText="Hello from GuestA";
    internal static OnlineId PeopleWireId(Guid value)
    {var bytes=value.ToByteArray();return new OnlinePacketReader(bytes,0,bytes.Length).Id();}

    internal static OnlineCommand PeopleCaptureCommand(Guid id,Guid target,OnlineCommandKind kind,long cursor=0,int mute=0)
        =>new(){Id=PeopleWireId(id),Entity=PeopleWireId(target),Kind=kind,Revision=cursor,A=mute};

    internal static string PeopleFingerprint(Guid host,Guid visit,OnlineCommand command)
    {
        var bytes=new byte[4096];int count=OnlineGameplayCodec.WriteCommand(bytes,command);
        string body="hosted:"+host+":"+visit+":"+Convert.ToHexString(SHA256.HashData(bytes.AsSpan(0,count)));
        return Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(body)));
    }

    // The fingerprint binds all command fields using the real wire codec. Only
    // a matching persisted success with the exact ID and complete reply counts.
    internal static string? MatchPeopleReceipt(Guid host,Guid visit,OnlineCommand expected,string fingerprint,string encoded)
    {
        if(!string.Equals(PeopleFingerprint(host,visit,expected),fingerprint,StringComparison.Ordinal))return null;
        if(expected.Id.IsEmpty||expected.Entity.IsEmpty)throw new InvalidOperationException("People receipt has no command identity");
        if(encoded.Length>684)throw new InvalidOperationException("People receipt exceeds its bound");
        var bytes=Convert.FromBase64String(encoded);
        if(bytes.Length>512)throw new InvalidOperationException("People receipt exceeds its bound");
        var r=new OnlinePacketReader(bytes,0,bytes.Length);
        if(r.Byte()!=OnlineGameplayCodec.Result||!r.Id().Same(expected.Id)||r.Int()!=200||r.Long()!=0||r.Text(128)!="")
            throw new InvalidOperationException("People receipt is not the exact successful command result");
        r.End();return Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    }

    // Observation only: one consistent read snapshot, bounded rows and bounded
    // text, scoped to this disposable owner and its known first companion.
    internal static async Task<PeopleCaptureObservation?> ObservePeople(NpgsqlConnection connection,Guid owner,Guid target)
    {
        if(owner==Guid.Empty||target==Guid.Empty||owner==target)throw new ArgumentException("People capture requires distinct owned actors");
        await using var transaction=await connection.BeginTransactionAsync(System.Data.IsolationLevel.RepeatableRead);
        Guid visit;long joined;
        await using(var query=new NpgsqlCommand("""
            SELECT a.visit,a.joined_cursor,g.slot FROM hosted_actors a JOIN hosted_actors g ON g.host=a.host AND g.player=$2
            WHERE a.host=$1 AND a.player=$1 AND a.slot=0 AND a.expires>clock_timestamp() AND g.expires>clock_timestamp()
            """,connection,transaction))
        {
            query.Parameters.AddWithValue(owner);query.Parameters.AddWithValue(target);
            await using var rows=await query.ExecuteReaderAsync();if(!await rows.ReadAsync())return null;
            visit=rows.GetGuid(0);joined=rows.GetInt64(1);
            if(rows.GetInt32(2)!=1||await rows.ReadAsync())throw new InvalidOperationException("People capture actor identity changed");
        }
        long cursor;
        await using(var query=new NpgsqlCommand("""
            SELECT cursor FROM hosted_chat_evidence WHERE host=$1 AND actor=$2 AND text=$3 AND cursor>$4
            AND created>clock_timestamp()-interval '1 day' LIMIT 2
            """,connection,transaction))
        {
            query.Parameters.AddWithValue(owner);query.Parameters.AddWithValue(target);query.Parameters.AddWithValue(PeopleCaptureText);query.Parameters.AddWithValue(joined);
            await using var rows=await query.ExecuteReaderAsync();if(!await rows.ReadAsync())return null;
            cursor=rows.GetInt64(0);if(cursor<=0||await rows.ReadAsync())throw new InvalidOperationException("People capture has ambiguous received evidence");
        }
        int muteCount=0,unmuteCount=0,reportCount=0;string? muteHash=null,unmuteHash=null,reportHash=null;Guid reportCommand=Guid.Empty;
        await using(var query=new NpgsqlCommand("""
            SELECT id,left(fingerprint,65),left(result->>'wire',685),char_length(fingerprint),char_length(result->>'wire')
            FROM operations WHERE player=$1 AND result ? 'wire' LIMIT 65
            """,connection,transaction))
        {
            query.Parameters.AddWithValue(owner);await using var rows=await query.ExecuteReaderAsync();int count=0;
            while(await rows.ReadAsync())
            {
                if(++count>64||rows.IsDBNull(2)||rows.GetInt32(3)!=64||rows.GetInt32(4)>684)
                    throw new InvalidOperationException("People capture operation inventory exceeds its bound");
                Guid id=rows.GetGuid(0);string fingerprint=rows.GetString(1),wire=rows.GetString(2);
                string? hash=MatchPeopleReceipt(owner,visit,PeopleCaptureCommand(id,target,OnlineCommandKind.Mute,mute:1),fingerprint,wire);
                if(hash!=null){if(++muteCount>1)throw new InvalidOperationException("People capture repeated the mute");muteHash=hash;continue;}
                hash=MatchPeopleReceipt(owner,visit,PeopleCaptureCommand(id,target,OnlineCommandKind.Mute),fingerprint,wire);
                if(hash!=null){if(++unmuteCount>1)throw new InvalidOperationException("People capture repeated the unmute");unmuteHash=hash;continue;}
                hash=MatchPeopleReceipt(owner,visit,PeopleCaptureCommand(id,target,OnlineCommandKind.Report,cursor),fingerprint,wire);
                if(hash!=null){if(++reportCount>1)throw new InvalidOperationException("People capture repeated the report");reportHash=hash;reportCommand=id;}
            }
        }
        bool muted;
        await using(var query=new NpgsqlCommand("SELECT EXISTS(SELECT 1 FROM hosted_mutes WHERE player=$1 AND muted=$2)",connection,transaction))
        {query.Parameters.AddWithValue(owner);query.Parameters.AddWithValue(target);muted=await query.ExecuteScalarAsync() is true;}
        bool exactReport=false;
        await using(var query=new NpgsqlCommand("SELECT id,left(lines::text,1025),octet_length(lines::text) FROM reports WHERE reporter=$1 AND reported=$2 LIMIT 2",connection,transaction))
        {
            query.Parameters.AddWithValue(owner);query.Parameters.AddWithValue(target);await using var rows=await query.ExecuteReaderAsync();
            if(await rows.ReadAsync())
            {
                if(rows.GetInt32(2)>1024)throw new InvalidOperationException("People capture report exceeds its bound");
                Guid id=rows.GetGuid(0);using var json=JsonDocument.Parse(rows.GetString(1));var lines=json.RootElement;
                exactReport=reportCount==1&&id==reportCommand&&lines.ValueKind==JsonValueKind.Array&&lines.GetArrayLength()==1&&
                    lines[0].ValueKind==JsonValueKind.String&&lines[0].GetString()==PeopleCaptureText;
                if(!exactReport||await rows.ReadAsync())throw new InvalidOperationException("People capture report is not the exact selected message");
            }
            else if(reportCount!=0)throw new InvalidOperationException("People capture report receipt has no matching report");
        }
        await transaction.CommitAsync();
        return new(1,true,"GuestA",1,PeopleCaptureText,cursor,muted,muteCount,unmuteCount,reportCount,muteHash,unmuteHash,reportHash,exactReport);
    }
}
