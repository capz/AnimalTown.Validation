using System.Security.Cryptography;
using AnimalTown;
using AnimalTown.Online;

// Private fixture state, built from the original card and confirmed commands.
// This does not emit a console proof or replace the card/publication checks.
internal sealed class GuestGameplayReturnOracle
{
    internal readonly record struct Offer(ShopSource Source,int Slot,long Revision,int Item,int Price);
    readonly GameState expected;
    readonly string run;
    readonly int destinationSeed;
    readonly ulong destinationTown;
    readonly Dictionary<(ulong,ulong),string> receipts=new();
    internal int ReceiptCount=>receipts.Count;

    internal GuestGameplayReturnOracle(string run,GameState home,int destinationSeed,ulong destinationTown)
    {
        if(!Guid.TryParseExact(run,"N",out _)||home.ActiveProfile!=1||home.IsOnlineProjection||home.Visiting||
            home.Town.Seed==destinationSeed||home.Town.Jobs.TownId==destinationTown||home.Town.Jobs.TownId==0)
            throw new InvalidOperationException("gameplay-original-home-required");
        this.run=run;this.destinationSeed=destinationSeed;this.destinationTown=destinationTown;
        expected=Copy(home);
    }

    internal static GameState Copy(GameState state)=>SplitSaveCodec.Decode(SplitSaveCodec.Encode(state));

    internal void Purchase(OnlineCommand command,int status,Offer offer)
    {
        if(command.Kind!=OnlineCommandKind.Buy||command.A!=(int)offer.Source||command.B!=offer.Slot||command.Revision!=offer.Revision||
            offer.Source is not (ShopSource.Display or ShopSource.Cabinet or ShopSource.Consignment)||offer.Slot<0||offer.Revision<0||
            !Catalog.Valid(offer.Item)||offer.Price is <1 or >GameState.WalletLimit)
            throw new InvalidOperationException("gameplay-purchase-offer-mismatch");
        string effect=$"buy:{(int)offer.Source}:{offer.Slot}:{offer.Revision}:{offer.Item}:{offer.Price}";
        string fingerprint=Fingerprint(command,effect);
        if(Repeated(command,status,fingerprint))return;
        int pocket=-1;for(int i=0;i<expected.Capacity;i++)if(expected.Pockets[i]==0){pocket=i;break;}
        if(pocket<0||expected.Wallet<offer.Price)throw new InvalidOperationException("gameplay-purchase-impossible");
        // Expected effects are simple fixture arithmetic, independent of Buy,
        // Receive, hosted settlement and the returned inventory snapshot.
        expected.Wallet-=offer.Price;expected.Pockets[pocket]=offer.Item;expected.Owned[offer.Item]=1;
        Record(command,fingerprint);
    }

    internal void TextMail(OnlineCommand command,int status)
    {
        if(command.Kind!=OnlineCommandKind.SendMail||command.Entity.IsEmpty||command.B!=-1||command.C!=0||
            !AnimalTown.Jobs.JobLetterGrader.TryGrade(command.Text,false,out _))
            throw new InvalidOperationException("gameplay-text-mail-required");
        string fingerprint=Fingerprint(command,"text-mail");
        if(Repeated(command,status,fingerprint))return;
        if((uint)command.A>=expected.Capacity||!Catalog.Has(expected.Pockets[command.A],ItemFlags.Stationery))
            throw new InvalidOperationException("gameplay-mail-stationery-required");
        expected.Pockets[command.A]=0;Record(command,fingerprint);
    }

    bool Repeated(OnlineCommand command,int status,string fingerprint)
    {
        if(status!=200||command.Id.IsEmpty)throw new InvalidOperationException("gameplay-confirmed-receipt-required");
        if(receipts.TryGetValue((command.Id.First,command.Id.Second),out var prior))
        {
            if(prior!=fingerprint)throw new InvalidOperationException("gameplay-receipt-changed");
            return true;
        }
        if(receipts.Count>=128)throw new InvalidOperationException("gameplay-receipt-limit");
        return false;
    }

    static string Fingerprint(OnlineCommand command,string effect)
    {
        var buffer=new byte[OnlineWire.MaxPayloadSize];int count=OnlineGameplayCodec.WriteCommand(buffer,command);
        return Convert.ToHexString(SHA256.HashData(buffer.AsSpan(0,count)))+":"+effect;
    }
    void Record(OnlineCommand command,string fingerprint)=>receipts.Add((command.Id.First,command.Id.Second),fingerprint);

    internal void Verify(string run,GameState returned)
    {
        if(run!=this.run||returned.ActiveProfile!=1||returned.IsOnlineProjection||returned.Visiting||
            returned.Town.Seed!=expected.Town.Seed||returned.Town.Jobs.TownId!=expected.Town.Jobs.TownId||
            returned.Town.Seed==destinationSeed||returned.Town.Jobs.TownId==destinationTown)
            throw new InvalidOperationException("gameplay-return-home-identity");
        var actual=Copy(returned);expected.CaptureProfile();actual.CaptureProfile();
        for(int p=0;p<GameState.ProfileCount;p++)
        {
            var a=expected.Profiles[p];var b=actual.Profiles[p];
            if(a.Created!=b.Created||a.Name!=b.Name||a.Catchphrase!=b.Catchphrase||a.Species!=b.Species||a.Palette!=b.Palette||a.Shirt!=b.Shirt||
                a.BackpackTier!=b.BackpackTier||a.Wallet!=b.Wallet||a.Savings!=b.Savings||a.Debt!=b.Debt||
                !a.Pockets.SequenceEqual(b.Pockets)||!a.Owned.SequenceEqual(b.Owned)||a.MailCount!=b.MailCount||!a.Mail.SequenceEqual(b.Mail)||
                expected.Town.Jobs.Player(p)!=actual.Town.Jobs.Player(p))
                throw new InvalidOperationException("gameplay-return-private-profile");
        }
        for(int n=0;n<Town.SavedVillagerCount;n++)if(expected.Town.Jobs.Npc(n)!=actual.Town.Jobs.Npc(n))
            throw new InvalidOperationException("gameplay-return-resident-identity");
    }
}
