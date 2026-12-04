using AnimalTown;
using AnimalTown.Online;

static class ChatIdentityChecks
{
    static readonly OnlineId Speaker=new(17,23);

    public static void Run(Action<bool,string> check)
    {
        using var state=new OnlineVisitState();
        check(state.ChatCount==0&&state.Cursor==0,"A new visit has no received messages or event history");
        check(Chat(state,1,Speaker,"Rowan","Hello from the shop!"),"The existing received-chat packet is accepted");
        var selected=state.ChatAt(0);
        check(selected.Cursor==1&&selected.Sender.Same(Speaker)&&selected.Name=="Rowan"&&selected.Text=="Hello from the shop!",
            "Received chat keeps its exact payload cursor, authenticated speaker and unchanged text");
        check(Event(state,2,0,w=>w.Byte(0))&&Event(state,3,1,w=>w.Byte(1)),"Later hidden and world events keep their existing behavior");
        check(state.Cursor==3&&state.ChatCount==1&&state.ChatAt(0).Cursor==1&&selected.Cursor==1,
            "Later global cursor advancement does not relabel an earlier received message");
        check(Chat(state,4,Speaker,"Rowan","Hello from the shop!")&&state.ChatCount==2&&state.ChatAt(1).Cursor==4,
            "Equal chat text in different reliable events retains distinct received identities");
        check(Chat(state,1,new(99,101),"Changed replay","Replacement")&&Chat(state,4,Speaker,"Rowan","Hello from the shop!"),
            "Already represented chat events remain harmless replay duplicates");
        check(state.Cursor==4&&state.ChatCount==2&&state.ChatAt(0).Cursor==1&&state.ChatAt(0).Text==selected.Text,
            "Replayed or relabelled payloads cannot replace the original received message");

        using var ring=new OnlineVisitState();
        check(Chat(ring,1,Speaker,"Rowan","Repeated text"),"The first ring entry is received normally");
        var retained=ring.ChatAt(0);
        for(int cursor=2;cursor<=40;cursor++)check(Chat(ring,cursor,Speaker,"Rowan","Repeated text"),"Distinct reliable chat enters the bounded history");
        check(ring.ChatCount==32&&ring.Cursor==40,"Received chat keeps its existing 32-message bound");
        for(int index=0;index<32;index++)check(ring.ChatAt(index).Cursor==index+9&&ring.ChatAt(index).Sender.Same(Speaker)&&ring.ChatAt(index).Text=="Repeated text",
            "Ring wrap retains ordered original cursors even when every message has equal text");
        check(retained.Cursor==1&&retained.Name=="Rowan"&&retained.Text=="Repeated text"&&ring.ChatAt(0).Cursor!=retained.Cursor,
            "A selected message value stays stable after its history slot is reused");
        check(!Chat(ring,41,new(53,59),"Rejected sender","Rejected trailing bytes",true),
            "A valid chat prefix with trailing bytes is rejected");
        check(ring.ChatCount==32&&ring.Cursor==40&&ring.ChatAt(0).Cursor==9&&ring.ChatAt(31).Cursor==40&&retained.Cursor==1,
            "Rejected trailing chat must not evict accepted history or change message/global/selected cursors");
        for(int index=0;index<32;index++)check(ring.ChatAt(index).Cursor==index+9&&ring.ChatAt(index).Sender.Same(Speaker)&&ring.ChatAt(index).Text=="Repeated text",
            "Every full-ring message remains unchanged after rejected trailing chat");
        check(Chat(ring,1,new(5,7),"Old replay","Old replay")&&ring.ChatCount==32&&ring.ChatAt(0).Cursor==9,
            "Replaying an evicted cursor does not insert it into the current history again");
        foreach(int invalid in new[]{-1,32})
        {
            bool refused=false;try{ring.ChatAt(invalid);}catch(ArgumentOutOfRangeException){refused=true;}
            check(refused,"History bounds still reject unavailable message indices");
        }
        using var rejected=new OnlineVisitState();
        check(!Chat(rejected,1,Speaker,"Rowan","Rejected prefix",true)&&rejected.ChatCount==0&&rejected.Cursor==0,
            "Rejected trailing chat leaves an empty received history and cursor unchanged");
        check(Chat(rejected,1,Speaker,"Rowan","Accepted complete message")&&rejected.ChatCount==1&&rejected.ChatAt(0).Cursor==1&&
            rejected.ChatAt(0).Text=="Accepted complete message","A later complete event with the same cursor remains the only accepted message");

        using var resumed=new OnlineVisitState();
        const long watermark=(1L<<40)+7;
        Snapshot(resumed,watermark,1,check);
        check(Chat(resumed,watermark+1,Speaker,"Rowan",new string('x',TownChat.MaximumLength)),
            "Chat after a large snapshot watermark is accepted without changing the existing payload");
        var original=resumed.ChatAt(0);
        check(original.Cursor==watermark+1&&original.Text.Length==TownChat.MaximumLength,
            "A received identity preserves all 64 cursor bits and maximum supported chat text");
        check(Event(resumed,watermark+2,0,w=>w.Byte(0))&&original.Cursor!=resumed.Cursor,
            "A message cursor is independent of later recipient replay progress");
        Snapshot(resumed,watermark+7,2,check);
        check(resumed.Cursor==watermark+7&&resumed.ChatCount==1&&resumed.ChatAt(0).Cursor==watermark+1&&original.Cursor==watermark+1,
            "A later complete snapshot preserves existing received-message identity and selected value");
        check(Chat(resumed,watermark+1,Speaker,"Rowan","Stale replay")&&Chat(resumed,watermark+8,new(31,37),"Fern","New message"),
            "Replay after a snapshot skips old messages and accepts the next fresh event");
        check(resumed.ChatCount==2&&resumed.ChatAt(0).Text==original.Text&&resumed.ChatAt(1).Cursor==watermark+8,
            "Snapshot/replay continuation does not duplicate or change the earlier chat entry");
        var command=new OnlineCommand{Kind=OnlineCommandKind.Report,Id=new(41,43),Entity=original.Sender,Revision=original.Cursor};
        var encoded=new byte[4096];int length=OnlineGameplayCodec.WriteCommand(encoded,command);
        var decoded=OnlineGameplayCodec.ReadCommand(encoded,0,length);
        check(decoded.Kind==OnlineCommandKind.Report&&decoded.Entity.Same(Speaker)&&decoded.Revision==watermark+1&&decoded.Revision!=resumed.Cursor,
            "The existing report command can identify the selected received event rather than current global progress");
        ring.Dispose();check(retained.Cursor==1&&retained.Text=="Repeated text","Clearing visit history cannot mutate a previously selected value");
    }

    static bool Chat(OnlineVisitState state,long cursor,OnlineId speaker,string name,string text,bool trailing=false)
        =>Event(state,cursor,4,w=>{w.Id(speaker);w.Text(name,32);w.Text(text,TownChat.MaximumLength);},trailing);

    static bool Event(OnlineVisitState state,long cursor,int kind,Action<OnlinePacketWriter> payload,bool trailing=false)
    {
        var bytes=new byte[OnlineWire.MaxPayloadSize];var writer=new OnlinePacketWriter(bytes);
        writer.Byte(OnlineGameplayCodec.Event);writer.Long(cursor);writer.Int(kind);payload(writer);
        if(trailing)writer.Byte(0x7f);
        // The frame sequence is deliberately unrelated to the 64-bit durable
        // event cursor. Received identity must come from the payload itself.
        return state.Apply(new(OnlineFrameType.ReliableEvent,writer.Count,73,991),bytes,0,writer.Count);
    }

    static void Snapshot(OnlineVisitState state,long cursor,int id,Action<bool,string> check)
    {
        var home=new GameState(59052){Name="Snapshot resident",Wallet=123};home.ResidentJobs.Enable(0x123456789abcdef,0);
        var world=new byte[OnlineTownProjection.MaximumBytes];int worldLength=OnlineTownProjection.Write(home,world);
        var inventory=new byte[512];var personal=new OnlinePacketWriter(inventory);
        personal.Long(1);personal.Int(home.Capacity);personal.Int(home.Wallet);personal.Long(home.Savings);personal.Long(home.Debt);
        personal.Int(home.Species);personal.Int(home.Palette);personal.Int(home.Shirt);personal.Text(home.Name,32);
        foreach(int item in home.Pockets)personal.Int(item);
        var body=new byte[OnlineVisitState.SnapshotLimit];var writer=new OnlinePacketWriter(body);
        writer.Byte(1);writer.Long(cursor);writer.Int(worldLength);writer.Bytes(world,0,worldLength);
        writer.Int(personal.Count);writer.Bytes(inventory,0,personal.Count);writer.Int(0);
        for(int offset=0;offset<writer.Count;)
        {
            int count=Math.Min(OnlineWire.MaxPayloadSize-21,writer.Count-offset);
            var page=new byte[OnlineWire.MaxPayloadSize];var header=new OnlinePacketWriter(page);
            header.Byte(1);header.Int(id);header.Long(cursor);header.Int(writer.Count);header.Int(offset);header.Bytes(body,offset,count);
            check(state.Apply(new(OnlineFrameType.SnapshotPage,header.Count,73,123),page,0,header.Count),"The production paged snapshot parser accepts each bounded page");
            offset+=count;
        }
        check(state.Cursor==cursor&&!state.NeedsSnapshot,"A complete production snapshot establishes the expected durable watermark");
    }
}
