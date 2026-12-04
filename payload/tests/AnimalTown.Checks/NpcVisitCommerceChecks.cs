using System.Text.Json;
using AnimalTown;
using AnimalTown.Jobs;
using AnimalTown.Online;

internal static class NpcVisitCommerceChecks
{
    private static readonly long Noon=JobCalendar.At(2026,6,10,12);

    private static (GameState Town,NpcDayVisit Visit) Fixture(bool projection,bool locked)
    {
        var town=new GameState(8173){Tutorial=7};
        town.ResidentJobs.Enable(80155,Noon);
        if(projection){
            var bytes=new byte[OnlineTownProjection.MaximumBytes];
            int count=OnlineTownProjection.Write(town,bytes);
            town=OnlineTownProjection.Read(bytes,count);
        }
        town.HostedCommerceLocked=locked;
        town.Wallet=921;town.Pockets[0]=Catalog.WritingPaper;
        town.Town.Stock[0]=Catalog.PineSapling;
        var shop=town.Town.Shop;
        shop.NpcCount[0]=1;shop.NpcItems[0]=Catalog.Apple;
        ulong serial=1;
        for(;serial<10000;serial++){
            if(OfflineJobLedger.VisitDraw(44123,serial,71)%3!=0&&
               OfflineJobLedger.VisitDraw(44123,serial,94)%3!=0)break;
        }
        if(serial==10000)throw new Exception("No deterministic two-way gift fixture");
        var visit=new NpcDayVisit{
            Id=new JobIdentity(44123,serial),Destination=80155,
            Guest=new SavedVisitor(44123,0,new JobIdentity(44123,3),"Juniper","hello",0,0),
            Personality=JobPersonality.Normal,Departure=Noon,ReturnAt=Noon+3600,
            Bells=6000,ItemCount=1
        };
        visit.Items[0]=Catalog.Pear;
        return(town,visit);
    }

    private static byte[] Snapshot(GameState town,NpcDayVisit visit)=>JsonSerializer.SerializeToUtf8Bytes(new{
        stock=town.Town.Stock,spending=town.Town.Spending,revision=town.Town.Shop.Revision,
        wallet=town.Wallet,pockets=town.Pockets,npc_wallet=town.Town.Shop.NpcWallet,
        npc_count=town.Town.Shop.NpcCount,npc_items=town.Town.Shop.NpcItems,
        npc_day=town.Town.Shop.NpcDay,npc_target=town.Town.Shop.NpcTarget,
        visit_bells=visit.Bells,visit_count=visit.ItemCount,visit_items=visit.Items,
        bought=visit.Bought,gave=visit.GaveGift,received=visit.ReceivedGift,
        gift_town=visit.GiftRecipient.Town,gift_serial=visit.GiftRecipient.Serial,gift_item=visit.GiftItem
    });

    internal static void Run(Action<bool,string> check)
    {
        var positive=Fixture(projection:false,locked:false);
        var town=positive.Town;var visit=positive.Visit;var shop=town.Town.Shop;
        int price=shop.Price(town,ShopSource.Display,0),revision=shop.Revision,spending=town.Town.Spending;
        check(price>0&&shop.BuyVisitorDisplay(town,visit,0,Catalog.PineSapling)&&
            visit.Bells==6000-price&&visit.ItemCount==2&&visit.Bought&&town.Town.Stock[0]==0&&
            shop.Revision==revision+1&&town.Town.Spending==spending+price,
            "eligible offline NPC purchases retain real stock, wallet and receipt semantics");
        shop.ExchangeVisitGifts(town,visit,0);
        check(visit.GaveGift&&visit.ReceivedGift&&visit.ItemCount+shop.NpcCount[0]==3&&
            town.Wallet==921&&town.Pockets[0]==Catalog.WritingPaper,
            "eligible offline NPCs exchange their own items while player belongings remain untouched");
        byte[] completed=Snapshot(town,visit);
        check(!shop.BuyVisitorDisplay(town,visit,0,Catalog.PineSapling),"the completed offline visit cannot buy twice");
        shop.ExchangeVisitGifts(town,visit,0);
        check(completed.SequenceEqual(Snapshot(town,visit)),"completed offline visit gifts remain idempotent");

        foreach(var flags in new[]{(Projection:false,Locked:true),(Projection:true,Locked:false),(Projection:true,Locked:true)}){
            var fixture=Fixture(flags.Projection,flags.Locked);
            town=fixture.Town;visit=fixture.Visit;shop=town.Town.Shop;
            check(town.IsOnlineProjection==flags.Projection&&town.HostedCommerceLocked==flags.Locked,
                "the commerce fixture retains its actual projection and hosted-lock capabilities");
            byte[] before=Snapshot(town,visit);
            check(!shop.BuyVisitorDisplay(town,visit,0,Catalog.PineSapling)&&before.SequenceEqual(Snapshot(town,visit)),
                "hosted lock or canonical projection refuses NPC purchase without changing stock, Bells, pockets or receipts");
            shop.ExchangeVisitGifts(town,visit,0);
            check(before.SequenceEqual(Snapshot(town,visit)),
                "hosted lock or canonical projection refuses both NPC gift directions without changing ownership or flags");
        }
        Console.WriteLine("NPC visit commerce: real public projections and hosted locks preserve all belongings; eligible offline purchases and gifts remain active.");
    }
}
