using System.Text;
using System.Security.Cryptography;
using AnimalTown.Online;

if(args.Length>0){int resourceArguments=args[0] switch{"--dolphin-resource-fixture"=>4,"--dolphin-resource-baseline-verify"=>4,"--dolphin-resource-verify"=>5,_=>0};if(resourceArguments!=0&&args.Length!=resourceArguments)throw new ArgumentException("Invalid resource fixture argument count");}

if(args.Length>0&&args[0]=="--dolphin-fixture"){await DolphinTargetFixture.Run(args[1],args[2],args.Contains("--prepare-only"),args.Contains("--people-capture"));return;}
if(args.Length>0&&args[0]=="--dolphin-verify"){DolphinTargetFixture.Verify(args[1],args[2]);return;}
if(args.Length>0&&args[0]=="--dolphin-guest-fixture")
{
    if(args.Length is not (4 or 5)||args.Length==5&&args[4]!="--prepare-only"||args[3] is not ("A" or "B"))throw new ArgumentException("Invalid console guest fixture arguments");
    await DolphinTargetFixture.RunGuest(args[1],args[2],args[3],args.Length==5);return;
}
if(args.Length>0&&args[0]=="--dolphin-guest-verify")
{
    if(args.Length!=6)throw new ArgumentException("Guest verification requires selected records, other records, initial fixture, status and receipt");
    DolphinTargetFixture.VerifyGuest(args[1],args[2],args[3],args[4],args[5]);return;
}
if(args.Length==4&&args[0]=="--dolphin-resource-fixture"){await DolphinTargetFixture.RunResource(args[1],args[2],args[3]);return;}
if(args.Length==4&&args[0]=="--dolphin-resource-baseline-verify"){DolphinTargetFixture.VerifyResourceBaseline(args[1],args[2],args[3]);return;}
if(args.Length==5&&args[0]=="--dolphin-resource-verify"){DolphinTargetFixture.VerifyResource(args[1],args[2],args[3],args[4]);return;}
if(args.Length>0&&args[0]=="--http-rate-limit"){await RateLimitChecks.Run(args[1]);return;}

int checks = 0;
void Check(bool condition, string reason) { checks++; if (!condition) throw new Exception(reason); }
if(args.Length>0&&args[0]=="--fixture-http-checks")
{
    if(args.Length!=1)throw new ArgumentException("Fixture HTTP checks require no extra arguments");
    await FixtureHttpChecks.Run(Check);Console.WriteLine($"{checks} fixture HTTP retry checks passed.");return;
}
if(args.Length>0&&args[0]=="--moderation-context-checks")
{
    if(args.Length!=1)throw new ArgumentException("Moderation context checks require no extra arguments");
    ModerationContextChecks.Run(Check);Console.WriteLine($"{checks} moderation context checks passed.");return;
}
if(args.Length>0&&args[0]=="--people-observer-checks")
{
    if(args.Length!=1)throw new ArgumentException("People observer checks require no extra arguments");
    DolphinPeopleCaptureChecks.Run(Check);Console.WriteLine($"{checks} People receipt observer checks passed.");return;
}
if(args.Length>0&&args[0]=="--people-observer-db-checks")
{
    if(args.Length!=1)throw new ArgumentException("People observer database checks require no extra arguments");
    DolphinPeopleCaptureChecks.Run(Check);
    await DolphinPeopleCaptureChecks.RunDatabase(Environment.GetEnvironmentVariable("ANIMALTOWN_TEST_CONNECTION")??throw new Exception("A disposable test database is required"),Check);
    Console.WriteLine($"{checks} People receipt/database observer checks passed.");return;
}
if(args.Length>0&&args[0]=="--gameplay-settlement")
{
    if(args.Length!=2)throw new ArgumentException("Managed gameplay settlement requires one disposable HTTPS backend origin");
    await GuestGameplaySettlementChecks.Run(args[1],Check);Console.WriteLine($"{checks} managed gameplay settlement checks passed.");return;
}
if(args.Length>0&&args[0]=="--gameplay-return-checks")
{
    if(args.Length!=1)throw new ArgumentException("Gameplay return checks require no extra arguments");
    GuestGameplayReturnChecks.Run(Check);Console.WriteLine($"{checks} gameplay return oracle checks passed.");return;
}
if(args.Length>0&&args[0]=="--chat-identity-checks")
{
    if(args.Length!=1)throw new ArgumentException("Chat identity checks require no extra arguments");
    ChatIdentityChecks.Run(Check);Console.WriteLine($"{checks} received chat identity checks passed.");return;
}
if(args.Length>0&&args[0]=="--unattended-visits")
{
    if(args.Length!=2)throw new ArgumentException("Unattended visit checks require one disposable backend origin");
    await UnattendedVisitChecks.Run(args[1],Check);Console.WriteLine($"{checks} unattended visit checks passed.");return;
}
if(args.Length>0&&args[0]=="--idle-poll-checks")
{
    if(args.Length!=1)throw new ArgumentException("Idle polling checks require no extra arguments");
    IdlePollingChecks.Run(Check);Console.WriteLine($"{checks} idle polling checks passed.");return;
}
ResourceTargetChecks.Run(Check);
if(args.Length==1&&args[0]=="--resource-target-checks"){Console.WriteLine($"{checks} resource target input/control checks passed.");return;}
GuestTargetChecks.Run(Check);
if(args.Length==1&&args[0]=="--guest-target-checks"){Console.WriteLine($"{checks} guest target fixture/oracle checks passed.");return;}
await FixtureHttpChecks.Run(Check);
DolphinPeopleCaptureChecks.Run(Check);
ModerationContextChecks.Run(Check);
PairingFailureChecks.Run(Check);
Check(OnlineWebSocketUpgrade.AcceptKey("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=", "RFC 6455 published handshake vector");
var random = new Mask();
var handshake = new OnlineWebSocketUpgrade("https://town.example", random);
string request = Encoding.ASCII.GetString(handshake.Request);
string key = request.Split("Sec-WebSocket-Key: ")[1].Split("\r\n")[0];
Check(Convert.FromBase64String(key).Length == 16, "Fresh upgrade nonce is 16 bytes");
string response = "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: keep-alive, Upgrade\r\nSec-WebSocket-Accept: " + OnlineWebSocketUpgrade.AcceptKey(key) + "\r\nSec-WebSocket-Protocol: animaltown.v1\r\n\r\n";
byte[] accepted = Encoding.ASCII.GetBytes(response + "extra");
Check(handshake.ReadResponse(accepted, accepted.Length, out int consumed) == OnlineFrameRead.Complete && consumed == accepted.Length - 5, "Upgrade preserves coalesced first gameplay bytes");
for (int i = 0; i < consumed; i++) Check(handshake.ReadResponse(accepted, i, out _) == OnlineFrameRead.Incomplete, "Every fragmented upgrade prefix stays incomplete");
foreach (string invalid in new[]{response.Replace("101 Switching Protocols", "200 OK"), response.Replace("websocket\r\n", "websocket, other\r\n"), response.Replace("animaltown.v1", "other"), response.Replace("keep-alive, Upgrade", "keep-alive"), response.Replace(OnlineWebSocketUpgrade.AcceptKey(key), "wrong"), response.Replace("\r\n\r\n", "\r\nSec-WebSocket-Accept: duplicate\r\n\r\n"), response.Replace("\r\n\r\n", "\r\nSec-WebSocket-Extensions: permessage-deflate\r\n\r\n"), response.Replace("\r\n\r\n", "\r\nTransfer-Encoding: chunked\r\n\r\n")})
    Check(handshake.ReadResponse(Encoding.ASCII.GetBytes(invalid), invalid.Length, out _) == OnlineFrameRead.Invalid, "Reject invalid upgrade/extension/protocol/framing");
Check(handshake.ReadResponse(new byte[8192],8192,out _) == OnlineFrameRead.Invalid,"Upgrade headers are bounded");

foreach(int quantum in new[]{1,3,127,8192})
{
    var wire = new Wire(quantum); var masks = new Mask(); var socket = new OnlineWebSocketStream(wire,masks);
    byte[] body = Enumerable.Range(0,300).Select(i=>(byte)i).ToArray();
    // Interleaved control frames must not alter a fragmented binary message.
    wire.Feed(Frame(2, body[..100], false).Concat(Frame(9,new byte[]{7,8,9})).Concat(Frame(0,body[100..])).ToArray());
    var read = new byte[300];int count=0;
    for(int i=0;i<10000&&count<read.Length;i++) { int n=socket.TryRead(read,count,read.Length-count);if(n>0)count+=n;else Check(n==-1,"Fragmented stream does not produce premature EOF"); }
    Check(count==body.Length&&read.SequenceEqual(body),"Fragmentation/control frames preserve the binary byte stream");
    for(int i=0;i<1000;i++)socket.TryRead(read,0,1);
    byte[] pong=wire.Take();Check(pong.Length==9&&pong[0]==138&&(pong[1]&128)!=0,"Pong is final, masked and has exact length");
    for(int i=0;i<3;i++)Check((byte)(pong[6+i]^pong[2+(i&3)])==7+i,"Pong echoes the ping payload");
    wire.BlockWrites=true;
    Check(socket.TryWrite(body,0,body.Length)==body.Length,"Writes can be accepted into bounded owned staging");
    int calls=masks.Calls;Check(socket.TryWrite(body,0,1)==-1&&masks.Calls==calls,"Backpressure preserves the pending frame and mask");
    wire.BlockWrites=false;
    for(int i=0;i<1000;i++)socket.TryRead(read,0,1);
    byte[] sent=wire.Take();Check(sent.Length==308&&sent[0]==130&&sent[1]==254&&sent[2]==1&&sent[3]==44,"Client extended-length binary framing follows RFC 6455");
    for(int i=0;i<body.Length;i++)Check((byte)(sent[8+i]^sent[4+(i&3)])==body[i],"Masking preserves every payload byte across short writes");
    byte[] close=Frame(8,new byte[]{3,232});wire.Feed(close);
    for(int i=0;i<1000&&!socket.Closed;i++)socket.TryRead(read,0,1);
    Check(socket.Closed&&!socket.ProtocolError,"Valid close finishes without a protocol error");
    byte[] echoed=wire.Take();Check(echoed.Length==8&&echoed[0]==136,"Client sends a close reply before closing");
}
foreach(byte[] invalid in new[]{new byte[]{0x81,0},new byte[]{0xc2,0},new byte[]{0x82,0x80},new byte[]{0x82,127},new byte[]{0x82,126,0,1},new byte[]{0x00,0},new byte[]{0x09,0},new byte[]{0x8b,0},Frame(8,new byte[]{1}),Frame(8,new byte[]{3,237}),Frame(8,new byte[]{3,232,0xc0,0x80}),Frame(2,new byte[3000],false).Concat(Frame(0,new byte[2000])).ToArray()})
{
    var wire=new Wire(8192);wire.Feed(invalid);var socket=new OnlineWebSocketStream(wire,new Mask());var bytes=new byte[8192];
    for(int i=0;i<50&&!socket.Closed;i++)socket.TryRead(bytes,0,bytes.Length);
    Check(socket.Closed&&socket.ProtocolError,"Invalid opcodes, masking, lengths, fragmentation and close reasons fail closed");
}
IdlePollingChecks.Run(Check);
CodecChecks.Run(Check);
ChatIdentityChecks.Run(Check);
GuestGameplayReturnChecks.Run(Check);
ReconnectChecks.Run(Check);
foreach(string? invalid in new string?[]{null,"","0","61","99999999999999999","-1","1.5","1e2","tomorrow","60\r\n"," 1","１"})
{
    var retry=new OnlineHttpRetry();Check(!retry.TryWait(429,invalid,out _),"Malformed or unbounded HTTP retry delays are rejected");
    Check(retry.TryWait(429,"60",out int delay)&&delay==60000,"Rejected headers do not spend the request retry budget");
}
var requestRetry=new OnlineHttpRetry();
Check(!requestRetry.TryWait(503,"1",out _),"Only explicit HTTP request throttling can replay a control request");
Check(requestRetry.TryWait(429,"1",out int wait)&&wait==1000&&requestRetry.TryWait(429,"60",out wait)&&wait==60000&&!requestRetry.TryWait(429,"1",out _),"Each request has at most two bounded retry waits");
CardAndProjectionChecks.Run(Check);
ReceiptMergeChecks.Run(Check);
ResidentMergeChecks.Run(Check);
foreach(var id in new[]{Guid.Empty,Guid.NewGuid(),Guid.Parse("00112233-4455-6677-8899-aabbccddeeff")})
{
    var wire=new OnlinePacketReader(id.ToByteArray(),0,16).Id();
    Check(OnlineIdentifiers.Parse(id.ToString()).Same(wire)&&OnlineIdentifiers.Format(wire)==id.ToString(),"Console IDs preserve Guid mixed endianness across HTTP and binary gameplay");
}
foreach(int length in new[]{0,1,55,56,63,64,65,16384,131073})
{
    var bytes=new byte[length];new Random(length).NextBytes(bytes);
    foreach(int quantum in new[]{1,31,16384})
    {
        using var hash=new OnlineCheckpointHash();
        for(int at=0;at<length;at+=quantum)hash.Append(bytes,at,Math.Min(quantum,length-at));
        Check(hash.Complete()==Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes)),"Bounded console checkpoint hashing matches SHA-256 across padding/page boundaries");
    }
}
if(args.Length>0){await VisitChecks.Run(args[0],Check);await UnattendedVisitChecks.Run(args[0],Check);await ResidentReviewChecks.Run(args[0],Check);}
Console.WriteLine($"{checks} online checks passed.");

static byte[] Frame(int opcode,byte[] payload,bool final=true)
{
    int header=payload.Length<126?2:4;var bytes=new byte[header+payload.Length];bytes[0]=(byte)(opcode|(final?128:0));
    if(header==2)bytes[1]=(byte)payload.Length;else {bytes[1]=126;bytes[2]=(byte)(payload.Length>>8);bytes[3]=(byte)payload.Length;}
    payload.CopyTo(bytes,header);return bytes;
}
sealed class Mask:IOnlineMaskSource {public int Calls;public uint NextMask()=>unchecked((uint)(0x10203040+Calls++));}
sealed class Wire(int quantum):IOnlinePoseStream
{
    readonly byte[] input=new byte[16384],output=new byte[16384];int position,length,written;
    public bool BlockWrites;
    public void Feed(byte[] bytes){bytes.CopyTo(input,0);position=0;length=bytes.Length;}
    public byte[] Take(){var result=output[..written];written=0;return result;}
    public int TryRead(byte[] buffer,int offset,int count){if(position==length)return -1;int take=Math.Min(Math.Min(count,quantum),length-position);Array.Copy(input,position,buffer,offset,take);position+=take;return take;}
    public int TryWrite(byte[] buffer,int offset,int count){if(BlockWrites)return -1;int take=Math.Min(count,quantum);Array.Copy(buffer,offset,output,written,take);written+=take;return take;}
}
