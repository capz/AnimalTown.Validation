using AnimalTown;
using AnimalTown.Online;

internal static class GuestGameplayReturnChecks
{
    internal static void Run(Action<bool,string> check)
    {
        string run=Guid.NewGuid().ToString("N");
        var card=DolphinTargetFixture.GuestCard(1838,0x47414D45504C4159,"GameplayGuest",1,2,4356,10);
        var home=new SaveRepository(card).Load()!;
        var ledger=new GuestGameplayReturnOracle(run,home,1860,0x44455354494E4154);
        var bought=new OnlineCommand{Kind=OnlineCommandKind.Buy,Id=new(17,19),A=(int)ShopSource.Cabinet,B=1,Revision=73};
        var offer=new GuestGameplayReturnOracle.Offer(ShopSource.Cabinet,1,73,2,80);
        var mail=new OnlineCommand{Kind=OnlineCommandKind.SendMail,Id=new(23,29),Entity=new(31,37),A=2,B=-1,Text="Hello! I hope you have a lovely day in town."};
        ledger.Purchase(bought,200,offer);ledger.TextMail(mail,200);
        ledger.Purchase(bought,200,offer);ledger.TextMail(mail,200);
        check(ledger.ReceiptCount==2,"Lost-reply retries preserve exactly two confirmed gameplay effects");
        // Construct the expected returned card independently, without using
        // the oracle's private state or production commerce/merge operations.
        var returned=GuestGameplayReturnOracle.Copy(home);
        int pocket=Array.FindIndex(returned.Pockets,0,returned.Capacity,item=>item==0);
        returned.Wallet=4276;returned.Pockets[pocket]=2;returned.Owned[2]=1;returned.Pockets[2]=0;
        returned.Sequence++;
        ledger.Verify(run,returned);check(true,"Exactly one purchase and consumed stationery survive independent card decoding");
        void Refuse(Action action,string reason)
        {bool refused=false;try{action();}catch(InvalidOperationException){refused=true;}check(refused,reason);}
        Refuse(()=>ledger.Verify(run,home),"Returning the untouched pre-purchase home loses confirmed effects");
        bool phase2Refused=false;
        try{DolphinTargetFixture.GuestHome(home,returned,1860,"44455354494E4154");}
        catch(Exception error)when(error.Message=="guest-private-profile-or-identity"){phase2Refused=true;}
        check(phase2Refused,"The Phase 2 unchanged-home oracle still rejects gameplay inventory changes");
        Refuse(()=>ledger.Verify(Guid.NewGuid().ToString("N"),returned),"Another run cannot borrow this private expectation");
        foreach(int profile in Enumerable.Range(0,GameState.ProfileCount))
        foreach(string field in new[]{"wallet","savings","debt","pocket","owned","mail","name","capacity"})
        {
            var changed=GuestGameplayReturnOracle.Copy(returned);changed.SelectProfile(profile);
            switch(field)
            {
                case "wallet":changed.Wallet++;break;
                case "savings":changed.Savings++;break;
                case "debt":changed.Debt++;break;
                case "pocket":changed.Pockets[9]=Catalog.Apple;break;
                case "owned":changed.Owned[Catalog.Apple]^=1;break;
                case "mail":changed.Mail[0]=10;changed.MailCount=1;break;
                case "name":changed.Name="Wrong resident";break;
                case "capacity":changed.BackpackTier=changed.BackpackTier==0?1:0;break;
            }
            changed.SelectProfile(1);
            Refuse(()=>ledger.Verify(run,changed),"Unreceipted "+field+" changes in private profile "+profile+" are rejected");
        }
        var duplicate=GuestGameplayReturnOracle.Copy(returned);duplicate.Wallet-=80;
        Refuse(()=>ledger.Verify(run,duplicate),"A duplicate purchase debit cannot hide behind an idempotent retry");
        duplicate=GuestGameplayReturnOracle.Copy(returned);duplicate.Pockets[9]=2;
        Refuse(()=>ledger.Verify(run,duplicate),"A duplicate purchased item cannot hide in another pocket");
        var wrongProfile=GuestGameplayReturnOracle.Copy(returned);wrongProfile.SelectProfile(0);
        Refuse(()=>ledger.Verify(run,wrongProfile),"A different selected resident cannot receive the returned value");
        var destination=new SaveRepository(DolphinTargetFixture.GuestCard(1860,0x44455354494E4154,"Destination",1,2,4276,10)).Load()!;
        Refuse(()=>ledger.Verify(run,destination),"The visited town cannot stand in for the private home");
        Refuse(()=>ledger.Purchase(bought,409,offer),"An unsuccessful receipt cannot confirm an effect, even for an old operation");
        Refuse(()=>ledger.Purchase(bought,200,offer with{Price=81}),"A receipt cannot be replayed with a changed observed price");
        bought.Revision++;
        Refuse(()=>ledger.Purchase(bought,200,offer),"A different shop revision cannot borrow the previous offer");bought.Revision--;
        mail.Text="Changed message";
        Refuse(()=>ledger.TextMail(mail,200),"An operation ID cannot authorize a different text-mail command");
        mail.Text="Hello! I hope you have a lovely day in town.";mail.B=3;
        Refuse(()=>ledger.TextMail(mail,200),"A text-mail receipt never authorizes an attachment");mail.B=-1;
        var failed=new GuestGameplayReturnOracle(run,home,1860,0x44455354494E4154);
        bought.Id=new(0,0);Refuse(()=>failed.Purchase(bought,200,offer),"A command without a durable ID cannot authorize a purchase");
        check(failed.ReceiptCount==0,"Rejected receipts leave the private expectation unchanged");failed.Verify(run,home);
        Console.WriteLine("Gameplay return oracle checks: confirmed purchase/text-mail effects, retry identity and all private profiles; host-only foundation.");
    }
}
