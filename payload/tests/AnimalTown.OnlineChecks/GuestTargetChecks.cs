using System.Text.Json;
using AnimalTown;
using AnimalTown.Online;

internal static class GuestTargetChecks
{
    internal static void Run(Action<bool,string> check)
    {
        string run=Guid.NewGuid().ToString("N"),name="animaltown-guest-record-check-"+run,root=Path.Combine(Path.GetTempPath(),name);
        Directory.CreateDirectory(root);
        try
        {
            var home=DolphinTargetFixture.GuestCard(1838,0x4755455354484F4D,"ConsoleGuest",1,2,4356,10);
            var destination=DolphinTargetFixture.GuestCard(1860,0x44455354494E4154,"Destination",0,0,8217,11);
            var other=DolphinTargetFixture.GuestCard(1901,0x4F54484552434152,"Untouched",0,3,9187,13);
            var before=new SaveRepository(home).Load()!;var target=new SaveRepository(destination).Load()!;
            check(before.ActiveProfile==1&&before.Profiles.All(p=>p.Created)&&before.Town.Seed!=target.Town.Seed&&before.Town.Jobs.TownId!=target.Town.Jobs.TownId,"Guest fixture selects an existing nonzero profile in a separate private home");
            var points=DolphinTargetFixture.GuestPoints(target);
            CheckRoute(target,points,check);
            // Exercise the same entry, overlap and exit paths in both shop
            // expansions without changing the saved destination used below.
            var expanded=new SaveRepository(destination).Load()!;
            foreach(int stock in new[]{9,12})
            {
                expanded.Town.StockCount=stock;
                CheckRoute(expanded,DolphinTargetFixture.GuestPoints(expanded),check);
            }
            var description=JsonSerializer.SerializeToElement(DolphinTargetFixture.GuestPublicInputs(run,"B",home,destination,points));
            check(description.GetProperty("picker_initial_profile").GetInt32()==before.ActiveProfile&&description.GetProperty("picker_initial_profile").GetInt32()==1,"The public picker contract derives profile 1 from the actual stored home; A confirms without moving to profile 2");
            string account=Guid.NewGuid().ToString(),device=Guid.NewGuid().ToString(),reservation=Guid.NewGuid().ToString(),origin="https://guest.example";
            new OnlineCredentialStore(home).Save(null,new(origin,before.Town.Jobs.TownId.ToString("X16"),account,device,"r2_"+new string('a',64),1));
            DolphinTargetFixture.GuestInputs(root,run,"B",home,other,destination,origin,account,device);
            string selected=Path.Combine(root,"selected-final"),untouched=Path.Combine(root,"other-final"),status=Path.Combine(root,"status.json"),receipt=Path.Combine(root,"receipt.json");
            void SaveDisk(DolphinTargetFixture.Disk disk,string directory){Directory.CreateDirectory(directory);foreach(var row in disk.Files)File.WriteAllBytes(Path.Combine(directory,row.Key),row.Value);}
            var after=new DolphinTargetFixture.Disk();foreach(var row in home.Files)after.Files.Add(row.Key,(byte[])row.Value.Clone());
            var repository=new SaveRepository(after);var state=repository.Load()!;
            var publication=SplitSaveCodec.Decode(SplitSaveCodec.Encode(state));publication.Sequence=state.Sequence+1;
            var records=SplitSaveCodec.Encode(publication);repository.PublishOnlineCheckpoint(state,SplitSaveCodec.EncodeCommit(publication,records),records);
            string hash=DolphinTargetFixture.Hash(Checkpoint(after));
            new OnlineTravelStore(after).Save(null,new(origin,before.Town.Jobs.TownId.ToString("X16"),account,reservation,2,1,OnlineTravelPhase.Ready,hash));
            void Status(string id= "",bool returned=true,string? fingerprint=null,string? reservationHash=null,bool omitReservation=false)=>File.WriteAllBytes(status,JsonSerializer.SerializeToUtf8Bytes(new{schema=1,kind="console-guest",run_id=id.Length==0?run:id,physical_hardware=false,target_qualified=false,distinct_destination=true,returned,seen_console_active=true,selected_profile=1,expected_local_slot=2,selected_card_slot="B",revision=2,active_revision=1,fingerprint=fingerprint??hash,
                console=omitReservation?new Dictionary<string,string>():new Dictionary<string,string>{{"reservation_sha256",reservationHash??DolphinTargetFixture.Hash(Guid.Parse(reservation).ToByteArray())}}}));
            SaveDisk(after,selected);SaveDisk(other,untouched);Status();
            DolphinTargetFixture.VerifyGuest(selected,untouched,root,status,receipt);
            using(var proof=JsonDocument.Parse(File.ReadAllBytes(receipt)))check(proof.RootElement.GetProperty("passed").GetBoolean()&&proof.RootElement.GetProperty("untouched_other_card").GetBoolean()&&!proof.RootElement.GetProperty("target_qualified").GetBoolean(),"Real card decoding verifies a complete synthetic home return without claiming target qualification");
            void Refuse(Action action,string reason)
            {
                File.WriteAllText(receipt,"stale success");bool refused=false;try{action();}catch(Exception error)when(error is not OutOfMemoryException){refused=true;}
                check(refused&&!File.Exists(receipt),reason);
            }
            void Verify()=>DolphinTargetFixture.VerifyGuest(selected,untouched,root,status,receipt);
            Status(Guid.NewGuid().ToString("N"));Refuse(Verify,"A status from another actual run cannot authorize this home");Status();
            Status(returned:false);Refuse(Verify,"Unacknowledged progress cannot emit a return proof");Status();
            Status(fingerprint:new string('f',64));Refuse(Verify,"A changed server fingerprint cannot authorize returned bytes");Status();
            SaveDisk(destination,selected);Refuse(Verify,"The distinct destination cannot satisfy the original-home oracle");
            // Replace the entire directory: no stale bank is allowed to hide a
            // changed canonical save selected by the real repository.
            void Replace(DolphinTargetFixture.Disk disk){foreach(string path in Directory.GetFiles(selected))File.Delete(path);SaveDisk(disk,selected);}
            Replace(after);
            foreach(int profile in Enumerable.Range(0,GameState.ProfileCount))foreach(string field in new[]{"wallet","pockets","mail"})
            {
                var changed=new DolphinTargetFixture.Disk();foreach(var row in after.Files)changed.Files.Add(row.Key,(byte[])row.Value.Clone());
                var wrong=new SaveRepository(changed).Load()!;wrong.SelectProfile(profile);
                if(field=="wallet")wrong.Wallet++;else if(field=="pockets")wrong.Pockets[3]=wrong.Pockets[3]==10?11:10;else{wrong.Mail[0]=10;wrong.MailCount=1;}
                wrong.SelectProfile(1);new SaveRepository(changed).Save(wrong);Replace(changed);
                Refuse(Verify,"Changing private "+field+"/profile "+profile+" cannot pass the original-home oracle");
            }
            Replace(after);string otherFile=Directory.GetFiles(untouched).First();var original=File.ReadAllBytes(otherFile);var damaged=(byte[])original.Clone();damaged[^1]^=1;File.WriteAllBytes(otherFile,damaged);Refuse(Verify,"Slot B return cannot conceal any change to the untouched Slot A card");File.WriteAllBytes(otherFile,original);
            var badJournal=new DolphinTargetFixture.Disk();foreach(var row in after.Files)if(row.Key is not (OnlineTravelStore.Bank0 or OnlineTravelStore.Bank1))badJournal.Files.Add(row.Key,(byte[])row.Value.Clone());
            new OnlineTravelStore(badJournal).Save(null,new(origin,before.Town.Jobs.TownId.ToString("X16"),account,reservation,2,0,OnlineTravelPhase.Ready,hash));Replace(badJournal);Refuse(Verify,"A Ready journal for another profile cannot authorize the selected resident");Replace(after);
            var otherReservation=new DolphinTargetFixture.Disk();foreach(var row in after.Files)if(row.Key is not (OnlineTravelStore.Bank0 or OnlineTravelStore.Bank1))otherReservation.Files.Add(row.Key,(byte[])row.Value.Clone());
            new OnlineTravelStore(otherReservation).Save(null,new(origin,before.Town.Jobs.TownId.ToString("X16"),account,Guid.NewGuid().ToString(),2,1,OnlineTravelPhase.Ready,hash));Replace(otherReservation);Refuse(Verify,"A Ready journal for another reservation cannot authorize the observed visit");Replace(after);
            Status(omitReservation:true);Refuse(Verify,"A missing observed reservation cannot authorize a Ready journal");Status();
            Status(reservationHash:new string('f',64));Refuse(Verify,"A changed observed reservation cannot authorize a Ready journal");Status();
            var route=points.Select(p=>p.name).ToArray();
            var request=GuestTargetRequest.Parse(JsonSerializer.SerializeToUtf8Bytes(new{schema=1,id=1,run_id=run,op="walk",companion=0,point="house-approach"}),run,route);
            check(request.Companion==0&&request.Point=="house-approach","The guest controller can direct the existing owner peer in slot zero");
            foreach(var value in new object[]{new{schema=1,id=1,run_id="old",op="fence"},new{schema=1,id=1,run_id=run,op="walk",companion=2,point="house-approach"},new{schema=1,id=1,run_id=run,op="walk",companion=0,point="unknown"},new{schema=1,id=1,run_id=run,op="enter-room",companion=1,building=12},new{schema=1,id=1,run_id=run,op="fence",x=1}})
            {bool refused=false;try{GuestTargetRequest.Parse(JsonSerializer.SerializeToUtf8Bytes(value),run,route);}catch(Exception){refused=true;}check(refused,"The bounded guest controller rejects stale runs, unknown routes, roles or fields");}
            string slotA=Path.Combine(root,"slot-a");DolphinTargetFixture.GuestInputs(slotA,run,"A",home,other,destination,origin,account,device);
            using(var statusDocument=JsonDocument.Parse(File.ReadAllBytes(status)))
            {
                var values=statusDocument.RootElement.EnumerateObject().ToDictionary(p=>p.Name,p=>(object)p.Value.Clone());values["selected_card_slot"]="A";string aStatus=Path.Combine(slotA,"status.json"),aReceipt=Path.Combine(slotA,"receipt.json");File.WriteAllBytes(aStatus,JsonSerializer.SerializeToUtf8Bytes(values));
                DolphinTargetFixture.VerifyGuest(selected,untouched,slotA,aStatus,aReceipt);check(File.Exists(aReceipt),"The same independent home oracle supports an explicit Slot A return");
            }
            Console.WriteLine("Guest input/oracle checks: selected profile, distinct home, actual portals, all private profiles, untouched card and run-bound controls; host evidence only.");
        }
        finally
        {
            string resolved=Path.GetFullPath(root),temporary=Path.GetFullPath(Path.GetTempPath()).TrimEnd(Path.DirectorySeparatorChar,Path.AltDirectorySeparatorChar);var comparison=OperatingSystem.IsWindows()?StringComparison.OrdinalIgnoreCase:StringComparison.Ordinal;
            if(!string.Equals(Path.GetDirectoryName(resolved),temporary,comparison)||Path.GetFileName(resolved)!=name)throw new InvalidOperationException("Unsafe guest fixture cleanup path");Directory.Delete(resolved,true);
        }
    }
    static void CheckRoute(GameState target,DolphinTargetFixture.GuestPoint[] points,Action<bool,string> check)
    {
        check(points.Select(p=>p.name).Distinct().Count()==15&&points.Any(p=>p.building==0&&p.room!=0)&&points.Any(p=>p.building==7&&p.room==TownShop.Room),"Guest route uses actual house and shop portal geometry");
        DolphinTargetFixture.GuestPoint Point(string name)=>points.Single(p=>p.name==name);
        foreach(var role in new[]{"owner","console","guest"})
        {
            var house=Point("house-visible-"+role);var shop=Point("shop-visible-"+role);
            check(house.room==1&&shop.room==24&&house.building==0&&shop.building==7&&house.x==shop.x&&house.z==shop.z,
                "Each human has exactly the same named overlap goal across the real house and shop rooms");
            check(BuildingWorld.CanStand(target,house.room,house.x,house.z)&&BuildingWorld.CanStand(target,shop.room,shop.x,shop.z),
                "Both actual room layouts admit the overlap goal for "+role);
            foreach(string otherRole in new[]{"owner","console","guest"}.Where(candidate=>candidate!=role))
            {
                var otherGoal=Point("house-visible-"+otherRole);
                check(Math.Abs(house.x-otherGoal.x)>2*BuildingWorld.Radius,"Overlap goals keep distinct humans separated");
            }
            foreach(var room in new[]{"house","shop"})
            {
                var traversal=room=="house"?new[]{Point("house-inside"),house,Point("house-exit")}:
                    new[]{Point("shop-inside"),Point("shop-aisle-south"),Point("shop-aisle-north"),shop,Point("shop-aisle-north"),Point("shop-aisle-south"),Point("shop-exit")};
                for(int i=1;i<traversal.Length;i++)
                    check(BuildingWorld.Segment(target,traversal[i].room,traversal[i-1].x,traversal[i-1].z,traversal[i].x,traversal[i].z),
                        "Ordinary "+room+" movement reaches and returns from the overlap goal without crossing fixtures");
                float walkX=traversal[0].x,walkZ=traversal[0].z;
                foreach(var goal in traversal.Skip(1))
                {
                    for(int tick=0;tick<256;tick++)
                    {
                        float dx=goal.x-walkX,dz=goal.z-walkZ,length=MathF.Sqrt(dx*dx+dz*dz);if(length<.24f)break;
                        var input=new OnlineMovementInput((sbyte)(dx/length*127),(sbyte)(dz/length*127),true);
                        OnlineMovementRules.Move(target,goal.room,input,.1f,ref walkX,ref walkZ,out _);
                    }
                    check(MathF.Sqrt((goal.x-walkX)*(goal.x-walkX)+(goal.z-walkZ)*(goal.z-walkZ))<.24f,
                        "Production movement ticks can follow the "+room+" aisle route at the tighter guest arrival bound");
                }
            }
        }
        var shopDoor=Point("shop-inside");var shopConsole=Point("shop-visible-console");
        check(!BuildingWorld.Segment(target,TownShop.Room,shopDoor.x,shopDoor.z,shopConsole.x,shopConsole.z),
            "The actual shop display island rejects a direct shortcut; named aisle movement is necessary");
    }
    static byte[] Checkpoint(DolphinTargetFixture.Disk disk)
    {
        var repository=new SaveRepository(disk);using var export=repository.OpenCheckpointExport(repository.Load()!);using var stream=new MemoryStream();var page=new byte[16384];int count;while((count=export.Read(page,0,page.Length))>0)stream.Write(page,0,count);return stream.ToArray();
    }
}
