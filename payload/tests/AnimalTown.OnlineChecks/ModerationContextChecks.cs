using AnimalTown;
using AnimalTown.Online;

static class ModerationContextChecks
{
    static readonly OnlineId Self=new(101,103),Rowan=new(107,109),Fern=new(113,127);
    public static void Run(Action<bool,string> check)
    {
        using var state=new OnlineVisitState();
        var context=new OnlineModerationContext(Self);
        Roster(state);
        check(context.CopyPeople(state)&&context.PeopleCount==3,"The current context retains at most the three existing people rows");
        context.RememberPanel(12,1,"");
        state.Humans[1].Id=Fern;state.Humans[1].Name="Reused slot";
        check(context.SelectPerson(1)&&context.Person.Same(Rowan)&&context.PersonName=="Rowan",
            "Copied account identity and name do not follow a reused roster slot");
        check(!context.SelectPerson(0),"The current self row cannot become a moderation target");
        for(int cursor=1;cursor<=5;cursor++)check(Chat(state,cursor,Rowan,"message "+cursor),"The real recipient parser accepts the received evidence");
        check(context.CopyMessages(state)&&context.MessageCount==3&&context.Messages[0].Cursor==5&&context.Messages[2].Cursor==3,
            "The current UI keeps its three newest received messages in existing order");
        check(context.SelectMessage(1),"A copied message can be selected before confirmation");
        context.RememberPanel(15,1,"");
        for(int cursor=6;cursor<=40;cursor++)check(Chat(state,cursor,Fern,"later event"),"Later accepted chat rotates the real bounded history");
        var rebuilt=context;
        check(rebuilt.Mode==15&&rebuilt.Selected==1&&rebuilt.Message.Cursor==4&&rebuilt.Message.Text=="message 4"&&state.ChatAt(0).Cursor==9,
            "A replacement presentation reads the same Cancel selection and exact evicted received message from the visit");
        context.RememberPanel(15,0,"");
        var report=context.Prepare(OnlineCommandKind.Report,Rowan,context.Message.Cursor)!;
        check(report!=null&&!context.Sent(),"A report cannot wait until the reliable sender assigns an operation ID");
        report!.Id=new(131,137);byte[] original=Encode(report);
        check(context.Sent()&&context.Waiting,"The assigned original report is retained while its receipt is uncertain");
        check(!context.CopyPeople(state)&&!context.CopyMessages(state)&&!context.SelectMessage(0)&&!context.SelectPerson(2)&&!context.Abandon()&&!context.Close(),
            "Uncertain requests cannot retarget or abandon copied person/message context");
        bool refused=false;try{context.RememberPanel(13,0,"");}catch(InvalidOperationException){refused=true;}
        check(refused,"Uncertain moderation cannot switch to another action panel");
        check(!context.ApplyReply(new(139,149),OnlineCommandKind.Report,200,"")&&!context.ApplyReply(report.Id,OnlineCommandKind.Mute,200,"")&&context.Waiting,
            "A different ID or command kind cannot satisfy the retained operation");
        check(context.ApplyReply(report.Id,OnlineCommandKind.Report,429,"too-many-reports")&&context.HasResult&&!context.Waiting&&
            ReferenceEquals(context.Operation,report),"A matching failed reply is retained independently before the transport clears Pending");
        check(!context.ApplyReply(report.Id,OnlineCommandKind.Replay,200,"")&&context.ResultKind==OnlineCommandKind.Report&&
            context.ResultStatus==429&&context.ResultError=="too-many-reports"&&context.Mode==15&&context.Selected==0,
            "Later replay/tool traffic cannot overwrite the failed report or its restored confirmation context");
        check(!context.Abandon(),"A retained result must be presented before a back action can discard its retry");
        context.ConsumeResult();context.RememberPanel(15,0,"That action could not be confirmed.");
        check(context.PanelStatus.Length>0&&ReferenceEquals(context.Prepare(OnlineCommandKind.Report,Rowan,4),report)&&Encode(report).SequenceEqual(original),
            "A visible failed-report retry keeps the original command object, ID and complete encoded body");
        check(context.Prepare(OnlineCommandKind.Report,Fern,4)==null&&context.Prepare(OnlineCommandKind.Report,Rowan,5)==null,
            "A retry cannot substitute a new sender or current global cursor");
        var id=report.Id;report.Id=new(151,157);
        check(context.Prepare(OnlineCommandKind.Report,Rowan,4)==null&&!context.Sent(),"A sent report's ID cannot be replaced during retry");
        report.Id=id;report.Text="Changed body";
        check(context.Prepare(OnlineCommandKind.Report,Rowan,4)==null&&!context.Sent(),"Extra text cannot change the originally empty report body");report.Text="";
        check(context.Sent()&&context.ApplyReply(report.Id,OnlineCommandKind.Report,200,"")&&context.Operation==null&&context.HasResult,
            "The original retry can complete only with its matching successful receipt");
        check(context.Person.Same(Rowan)&&context.Message.Sender.Same(Rowan)&&context.Message.Cursor==4&&context.ResultKind==OnlineCommandKind.Report,
            "Post-reconnect report success retains the original target for the existing Mute/Done panel");
        context.ConsumeResult();context.RememberPanel(16,0,"");
        var mute=context.Prepare(OnlineCommandKind.Mute,Rowan,value:1)!;mute.Id=new(163,167);
        check(context.Sent()&&context.ApplyReply(mute.Id,OnlineCommandKind.Mute,409,"mute-list-full"),"A mute failure retains the original optional post-report action");
        context.ConsumeResult();
        check(ReferenceEquals(context.Prepare(OnlineCommandKind.Mute,Rowan,value:1),mute)&&context.Prepare(OnlineCommandKind.Mute,Rowan,value:0)==null,
            "An error retry cannot invert the captured mute choice");
        check(context.Abandon()&&context.Operation==null&&!context.ApplyReply(mute.Id,OnlineCommandKind.Mute,200,"")&&context.Close(),
            "Explicit Back after a presented failure can abandon it; a late receipt cannot revive it");
        check(!context.Active&&new OnlineModerationContext(Self).Message.Cursor==0,"A different visit starts without another visit's message or panel");
        check(OnlineModerationContext.SettingsSelection(false,true,1)==0&&OnlineModerationContext.SettingsSelection(true,false,0)==1,
            "Restoring an Unmute selection keeps its action when authoritative mute loading changes row layout");
        check(OnlineModerationContext.SettingsSelection(false,true,0)==2&&OnlineModerationContext.SettingsSelection(false,true,2)==1&&
            OnlineModerationContext.SettingsSelection(false,true,3)==2&&OnlineModerationContext.SettingsSelection(true,false,2)==3,
            "A removed Mute choice safely becomes Back; Report and Back retain their existing meanings");

        using var resumed=new OnlineVisitState();const long watermark=(1L<<40)+17;Snapshot(resumed,watermark,check);Roster(resumed);
        check(Chat(resumed,watermark+1,Rowan,"Wide cursor"),"The production recipient accepts chat after a large snapshot watermark");
        var wide=new OnlineModerationContext(Self);wide.CopyPeople(resumed);wide.SelectPerson(1);wide.CopyMessages(resumed);wide.SelectMessage(0);wide.RememberPanel(15,1,"");
        var wideReport=wide.Prepare(OnlineCommandKind.Report,Rowan,wide.Message.Cursor)!;
        check(wideReport.Revision==watermark+1&&OnlineGameplayCodec.ReadCommand(Encode(wideReport),0,Encode(wideReport).Length).Revision==watermark+1,
            "All 64 received cursor bits survive retained context and actual command encoding");
    }
    static byte[] Encode(OnlineCommand command){var bytes=new byte[4096];int count=OnlineGameplayCodec.WriteCommand(bytes,command);return bytes[..count];}
    static void Roster(OnlineVisitState state)
    {
        var ids=new[]{Self,Rowan,Fern};var names=new[]{"You","Rowan","Fern"};
        for(int i=0;i<3;i++){state.Humans[i].Present=true;state.Humans[i].Id=ids[i];state.Humans[i].Name=names[i];}
    }
    static bool Chat(OnlineVisitState state,long cursor,OnlineId sender,string text)
    {
        var bytes=new byte[2048];var w=new OnlinePacketWriter(bytes);w.Byte(OnlineGameplayCodec.Event);w.Long(cursor);w.Int(4);w.Id(sender);w.Text("Rowan",32);w.Text(text,TownChat.MaximumLength);
        return state.Apply(new(OnlineFrameType.ReliableEvent,w.Count,7,991),bytes,0,w.Count);
    }
    static void Snapshot(OnlineVisitState state,long cursor,Action<bool,string> check)
    {
        var home=new GameState(59052){Name="Snapshot resident"};home.ResidentJobs.Enable(0x123456789abcdef,0);
        var world=new byte[OnlineTownProjection.MaximumBytes];int length=OnlineTownProjection.Write(home,world);
        var inventory=new byte[512];var personal=new OnlinePacketWriter(inventory);personal.Long(1);personal.Int(home.Capacity);personal.Int(home.Wallet);personal.Long(home.Savings);personal.Long(home.Debt);
        personal.Int(home.Species);personal.Int(home.Palette);personal.Int(home.Shirt);personal.Text(home.Name,32);foreach(int item in home.Pockets)personal.Int(item);
        var body=new byte[OnlineVisitState.SnapshotLimit];var w=new OnlinePacketWriter(body);w.Byte(1);w.Long(cursor);w.Int(length);w.Bytes(world,0,length);w.Int(personal.Count);w.Bytes(inventory,0,personal.Count);w.Int(0);
        for(int at=0;at<w.Count;){int count=Math.Min(OnlineWire.MaxPayloadSize-21,w.Count-at);var page=new byte[OnlineWire.MaxPayloadSize];var p=new OnlinePacketWriter(page);
            p.Byte(1);p.Int(1);p.Long(cursor);p.Int(w.Count);p.Int(at);p.Bytes(body,at,count);
            check(state.Apply(new(OnlineFrameType.SnapshotPage,p.Count,7,991),page,0,p.Count),"Actual bounded snapshot pages establish the retained 64-bit watermark");at+=count;}
        check(state.Cursor==cursor&&!state.NeedsSnapshot,"The large-cursor snapshot completed normally");
    }
}
