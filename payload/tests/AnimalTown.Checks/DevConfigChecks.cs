using AnimalTown;
internal static class DevConfigChecks
{
    internal static void Run(Action<bool,string> check)
    {
        TexturePreload(check);
        check(!DevConfig.IsSetting(DevConfig.RetiredFullResolutionAaIndex)&&new DevConfig().LegacyEdgeSmoothing==null,"edge smoothing is no longer a debug setting");
        var oldV3=new DevConfig();
        byte[] v3=oldV3.Encode().Take(40).ToArray();v3[3]=3;uint checksum=2166136261;
        for(int i=0;i<36;i++)checksum=unchecked((checksum^v3[i])*16777619);
        for(int i=0;i<4;i++)v3[36+i]=(byte)(checksum>>(i*8));
        check(DevConfig.Decode(v3).LegacyEdgeSmoothing==null,"pre-AA debug versions cannot override the new enabled default");
        var retired=new DevConfig();retired.Values[DevConfig.RetiredFullResolutionAaIndex]=1;
        check(retired.Encode()[4+DevConfig.RetiredFullResolutionAaIndex]==0&&DevConfig.Decode(retired.Encode()).LegacyEdgeSmoothing==null,"new debug records never persist edge smoothing");
        var defaults=new DevConfig(7);check(defaults.RuntimeMode==7,"dev defaults preserve disc runtime profile");
        check(defaults.Values[DevConfig.GroundMipBandsIndex]==0,"terrain mip bands are opt-in");
        check(!DevConfig.IsSetting(DevConfig.RetiredTerrainCacheIndex)&&!DevConfig.IsSetting(DevConfig.RetiredWarmTerrainPrefetchIndex),"automatic indoor terrain reclamation has no debug setting");
        // A record written before the terrain option existed. Keep accepting
        // the original checksum and preserve the previous startup options.
        var legacy=DevConfig.Decode(Convert.FromHexString("4154440100010000010101010200000000000000000000006400010000000000BFA20D87"));
        check(legacy.Values[1]==1&&legacy.Values[8]==2&&legacy.Values[20]==100&&legacy.Values[22]==1,"version-one dev config remains readable");
        check(legacy.Values[DevConfig.RetiredTerrainCacheIndex]==0,"legacy terrain preference remains readable as a retired byte");
        var previous=DevConfig.Decode(Convert.FromHexString("4154440200010000010101010200000000000000000000006400010000000016070000003360CDB9"));
        check(previous.Values[DevConfig.TreeNoiseStrength]==22&&previous.Values[DevConfig.TreeNoiseScale]==7,"published version-two tree settings remain readable");
        check(previous.Values[DevConfig.RetiredTerrainCacheIndex]==0,"version-two files preserve the retired terrain padding");
        for(int row=0;row<DevConfig.Count;row++)if(DevConfig.IsSetting(row))defaults.Adjust(row,1);
        var encoded=defaults.Encode();var restored=DevConfig.Decode(encoded);
        check(encoded[3]==10&&encoded.Length==48&&restored.Values[DevConfig.RetiredTerrainCacheIndex]==0&&restored.Values[DevConfig.GroundMipBandsIndex]==1&&restored.Values[DevConfig.RetiredWarmTerrainPrefetchIndex]==0,"active diagnostics persist while retired toggles stay unselectable");
        check(new DevConfig().Values[DevConfig.RetiredWarmTerrainPrefetchIndex]==0&&legacy.Values[DevConfig.RetiredWarmTerrainPrefetchIndex]==0,"retired warm-prefetch byte stays readable on new and migrated cards");
        check(defaults.ProfilingMode==3&&restored.ProfilingMode==2&&encoded[4+DevConfig.ProfilingModeIndex]==0,"capture mode is session only; historic overlay preference still loads");
        check(defaults.Values.SequenceEqual(restored.Values),"all dev options survive their own save record");
        check(defaults.SdkPerformanceOverlay&&!restored.SdkPerformanceOverlay&&encoded[4+DevConfig.SdkPerformanceIndex]==0,"SDK overlay never enters a newly saved record");
        check(!SplitSaveCodec.IsFile("dev_config"),"dev config cannot be counted as a damaged town save");
        check(!DevConfig.IsSetting(14)&&!DevConfig.IsSetting(15),"teleport actions are not startup configuration");
        check(Enumerable.Range(0,DevConfig.Count).Count(DevConfig.IsSetting)==DevConfig.SettingCount,"title debug rows contain every remaining setting exactly once");
        encoded[10]^=1;bool rejected=false;try{DevConfig.Decode(encoded);}catch(IOException){rejected=true;}check(rejected,"damaged dev config rejected before application");
        var sliders=new DevConfig();for(int i=0;i<100;i++){sliders.Adjust(20,-1);sliders.Adjust(23,1);}
        check(sliders.Values[20]==100&&sliders.Values[23]==RenderDebugOptions.MaximumGroundMipDistance,"dev sliders remain bounded");
        sliders.Adjust(8,-1);sliders.Adjust(7,-1);check(sliders.Values[8]==2&&sliders.Values[7]==1&&!DevConfig.IsSetting(7)&&!DevConfig.IsSetting(8),"retired shadow toggles cannot be selected or adjusted");
        sliders.Values[20]=1;rejected=false;try{sliders.Encode();}catch(InvalidOperationException){rejected=true;}check(rejected,"invalid rim increments cannot create an un-restorable config");
        var original=DevConfig.Decode(Convert.FromBase64String("QVREAQEBAAABAQEBAgAAAAAAAAAAAAIAfQABBAAAAADlXYtQ"));
        check(original.Values[0]==1&&original.Values[20]==125&&original.Values[23]==4&&original.Values[18]==2,"v1 debug file keeps existing options during migration");
        var fixedDefaults=new DevConfig();
        check(fixedDefaults.RuntimeMode==6,"productive waits and trust frame clear stay enabled");
        foreach(int option in new[]{1,4,5,6,9,10,12,13,14,15,20,27,28,29,30,32}){
            int beforeOption=fixedDefaults.Values[option];
            fixedDefaults.Adjust(option,1);fixedDefaults.Reset(option);
            check(!DevConfig.IsSetting(option)&&fixedDefaults.Values[option]==beforeOption,"retired settings cannot be selected or changed");
        }
        for(int mode=0;mode<8;mode++){
            var old=new DevConfig(mode);
            old.Values[12]=(mode>>1)&1;old.Values[13]=(mode>>2)&1;
            var loaded=DevConfig.Decode(old.Encode());
            check(loaded.RuntimeMode==((mode&1)|6),"legacy saved runtime toggles cannot disable permanent features");
            check(loaded.Values[12]==old.Values[12]&&loaded.Values[13]==old.Values[13],"retired runtime bytes remain readable without changing the saved format");
            loaded.Adjust(11,1);
            check(loaded.RuntimeMode==(((mode&1)^1)|6),"frame pacing remains independently adjustable");
        }
        byte[] off=LowPolyTree.DetailTexture(0),normal=LowPolyTree.DetailTexture(),strong=LowPolyTree.DetailTexture(300);
        TexturePixels.Validate(off);TexturePixels.Validate(strong);
        check(off.Skip(32).All(v=>v==255),"zero strength is an identity modulation at every mip level");
        check(normal.Length==strong.Length&&strong.Length==1472&&TexturePixels.Int(strong,24)==6,"stronger noise keeps the same tiny native mip budget");
        long ordinary=0,pronounced=0;for(int y=0;y<32;y++)for(int x=0;x<32;x++){ordinary+=TexturePixels.Pixel(normal,x,y)>>24;pronounced+=TexturePixels.Pixel(strong,x,y)>>24;}
        check(pronounced<ordinary&&strong.Skip(32).Min()>0,"higher strength increases detail without clipping to black");
        check(Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(normal))=="68E634A7F48038AEA7F92E05FBAFEF4E4B62C09D058C5A29629A3CB9DFE43EE5","default tree detail stays byte-identical to the approved texture");
        rejected=false;try{LowPolyTree.DetailTexture(301);}catch(ArgumentOutOfRangeException){rejected=true;}check(rejected,"unsupported runtime noise strength is rejected");
        UniformUiGrain(check);
        // Valid checksums cannot turn reserved legacy bytes into new settings.
        var snow=new DevConfig();
        for(int i=0;i<100;i++){snow.Adjust(DevConfig.SnowDarknessIndex,1);snow.Adjust(DevConfig.SnowRimStrengthIndex,1);}
        var savedSnow=DevConfig.Decode(snow.Encode());
        check(savedSnow.Values[34]==50&&savedSnow.Values[35]==20,"snow sliders clamp and persist their full tuning range");
        for(int i=0;i<100;i++){snow.Adjust(34,-1);snow.Adjust(35,-1);}
        check(snow.Values[34]==0&&snow.Values[35]==0,"snow sliders stop at off");
        snow.Reset(34);snow.Reset(35);check(snow.Values[34]==11&&snow.Values[35]==4,"snow reset restores approved defaults");
        foreach(int version in new[]{6,7}){
            var oldSnow=snow.Encode().Take(44).ToArray();oldSnow[3]=(byte)version;oldSnow[38]=oldSnow[39]=0;Rehash(oldSnow,40);
            var loadedSnow=DevConfig.Decode(oldSnow);check(loadedSnow.Values[34]==11&&loadedSnow.Values[35]==4,"old cards gain snow defaults without growing the record");
        }
        var sdkOn=new DevConfig().Encode();sdkOn[4+DevConfig.SdkPerformanceIndex]=1;Rehash(sdkOn,44);
        check(!DevConfig.Decode(sdkOn).SdkPerformanceOverlay,"old cards cannot enable the SDK overlay at process start");
        var reserved=Convert.FromHexString("4154440200010000010101010200000000000000000000006400010000000016070000003360CDB9");reserved[33]=1;Rehash(reserved,36);
        rejected=false;try{DevConfig.Decode(reserved);}catch(IOException){rejected=true;}check(rejected,"v2 padding cannot enable the new terrain option");
        var current=new DevConfig().Encode().Take(40).ToArray();current[3]=3;current[34]=1;Rehash(current,36);
        rejected=false;try{DevConfig.Decode(current);}catch(IOException){rejected=true;}check(rejected,"v3 retains strict zero padding");
        var v4=new DevConfig().Encode().Take(40).ToArray();v4[3]=4;v4[35]=1;Rehash(v4,36);
        rejected=false;try{DevConfig.Decode(v4);}catch(IOException){rejected=true;}check(rejected,"v4 retains strict zero padding after the AA byte");
        v4[35]=0;v4[34]=1;Rehash(v4,36);
        var fromV4=DevConfig.Decode(v4);
        check(fromV4.LegacyEdgeSmoothing==true&&fromV4.Values[DevConfig.RetiredFullResolutionAaIndex]==0&&fromV4.Values[DevConfig.GroundMipBandsIndex]==0,"v4 exposes old AA only as migration input and defaults the new mip diagnostic off");
        v4[35]=0;v4[34]=2;Rehash(v4,36);
        rejected=false;try{DevConfig.Decode(v4);}catch(IOException){rejected=true;}check(rejected,"AA setting rejects unsupported modes even with a valid checksum");
        var v5=new DevConfig().Encode().Take(40).ToArray();v5[3]=5;v5[35]=2;Rehash(v5,36);
        rejected=false;try{DevConfig.Decode(v5);}catch(IOException){rejected=true;}check(rejected,"mip band toggle rejects unsupported modes with a valid checksum");
        v5[35]=1;Rehash(v5,36);check(DevConfig.Decode(v5).Values[DevConfig.RetiredWarmTerrainPrefetchIndex]==0,"published v5 settings preserve the retired warm-prefetch byte");
        foreach(int version in new[]{4,5,6})foreach(bool enabled in new[]{false,true}){
            byte[] old=new DevConfig().Encode();Array.Resize(ref old,version<6?40:44);if(version>=6)old[38]=old[39]=0;old[3]=(byte)version;old[34]=(byte)(enabled?1:0);Rehash(old,version<6?36:40);
            var imported=DevConfig.Decode(old);check(imported.LegacyEdgeSmoothing==enabled,"every published AA-bearing debug version preserves both explicit choices for migration");
            check(imported.Encode()[34]==0&&DevConfig.Decode(imported.Encode()).LegacyEdgeSmoothing==null,"resaved diagnostics retire the migrated AA field");
        }
        var newReserved=new DevConfig().Encode();newReserved[34]=1;Rehash(newReserved,44);
        rejected=false;try{DevConfig.Decode(newReserved);}catch(IOException){rejected=true;}check(rejected,"retired AA byte cannot reactivate a debug setting in current records");
        rejected=false;try{DevConfig.Decode(new byte[8]);}catch(IOException){rejected=true;}check(rejected,"truncated dev config rejected");
        check(new DevConfig().Values[DevConfig.SnowRimSpreadIndex]==4&&new RenderDebugOptions().SnowRimSpread==4,"snow spread defaults to the unchanged hundred-percent curve");
        check(DevConfig.IsSetting(DevConfig.SnowRimSpreadIndex)&&DevConfig.IsSnowSlider(DevConfig.SnowRimSpreadIndex),"snow spread is a separate persistent slider");
        var spread=new DevConfig();for(int i=0;i<100;i++)spread.Adjust(DevConfig.SnowRimSpreadIndex,1);
        check(spread.Values[36]==20&&DevConfig.Decode(spread.Encode()).Values[36]==20,"spread clamps and round-trips at five hundred percent");
        for(int i=0;i<100;i++)spread.Adjust(DevConfig.SnowRimSpreadIndex,-1);
        check(spread.Values[36]==0&&DevConfig.Decode(spread.Encode()).Values[36]==0,"spread stops at off without wrapping");
        spread.Reset(36);check(spread.Values[36]==4&&spread.Values[34]==11&&spread.Values[35]==4,"spread reset leaves darkness and strength unchanged");
        foreach(int version in Enumerable.Range(1,8)){
            int count=version==1?27:version==2?29:version==3?30:version==4?31:version==5?32:version<8?34:36;
            int end=version==1?32:version<6?36:40;
            var old=new byte[end+4];old[0]=65;old[1]=84;old[2]=68;old[3]=(byte)version;
            Array.Copy(new DevConfig().Encode(),4,old,4,count);Rehash(old,end);
            var loaded=DevConfig.Decode(old);
            check(loaded.Values[36]==4&&loaded.Values.Take(count).SequenceEqual(new DevConfig().Values.Take(count)),"every published debug version gains default spread without consuming its checksum");
        }
        foreach(int value in new[]{21,255}){
            var invalid=spread.Encode();invalid[40]=(byte)value;Rehash(invalid,44);
            rejected=false;try{DevConfig.Decode(invalid);}catch(IOException){rejected=true;}check(rejected,"valid checksums cannot admit out-of-range snow spread");
        }
        foreach(int padding in new[]{41,42,43}){
            var invalid=spread.Encode();invalid[3]=9;invalid[41]=0;invalid[padding]=1;Rehash(invalid,44);
            rejected=false;try{DevConfig.Decode(invalid);}catch(IOException){rejected=true;}check(rejected,"version-nine padding stays strictly reserved");
        }
        var v9=spread.Encode();v9[3]=9;v9[40]=0;v9[41]=0;Rehash(v9,44);
        var master=DevConfig.Decode(v9);
        check(master.SnowEnabled&&master.Values[36]==0,"old cards enable snow without resetting spread");
        master.Adjust(DevConfig.SnowEnabledIndex,1);
        check(!DevConfig.Decode(master.Encode()).SnowEnabled,"snow off survives a debug card round trip");
        foreach(int offset in new[]{41,42,43}){
            var invalid=master.Encode();invalid[offset]=(byte)(offset==41?2:1);Rehash(invalid,44);
            rejected=false;try{DevConfig.Decode(invalid);}catch(IOException){rejected=true;}check(rejected,"reject invalid snow flags and reserved bytes");
        }
        var traffic=new TileTraffic();traffic.UpdateSnow(true,true);
        var owner=traffic.Snow;
        traffic.UpdateSnow(true,false);
        check(!traffic.Winter&&owner!=null&&traffic.Snow==owner,"snow off suspends existing winter wear");
        traffic.UpdateSnow(true,true);
        check(traffic.Winter&&traffic.Snow==owner,"snow on resumes the same winter");
        traffic.UpdateSnow(false,false);
        check(traffic.Snow==null,"season changes still retire suspended winter wear");
        spread.Values[36]=-1;rejected=false;try{spread.Encode();}catch(InvalidOperationException){rejected=true;}check(rejected,"negative spread cannot be saved");
    }
    private static void Rehash(byte[] data,int end){uint h=2166136261;for(int i=0;i<end;i++)h=unchecked((h^data[i])*16777619);for(int i=0;i<4;i++)data[end+i]=(byte)(h>>(i*8));}
    private static void TexturePreload(Action<bool,string> check)
    {
        var options=new DevConfig{TextureFreeTrees=true,TextureFreeBuildings=true,EnableCliffVisibility=true};
        options.Adjust(DevConfig.SdkPerformanceIndex,1);
        var legacy=options.Encode();
        check(legacy[3]==13&&DevConfig.Decode(legacy).TexturePreloadKiB==0,"older cards keep the full GX cache");
        foreach(int budget in new[]{128,256,512,0}){
            options.Adjust(DevConfig.TexturePreloadOption,1);
            byte[] data=options.Encode();
            var loaded=DevConfig.Decode(data);
            check(loaded.TexturePreloadKiB==budget&&data.Length==52&&data[3]==(budget==0?13:14),"preload budget round-trips and wraps to Off");
            check(loaded.TextureFreeTrees&&loaded.TextureFreeBuildings&&loaded.EnableCliffVisibility&&!loaded.SdkPerformanceOverlay,"preload preserves prior flags without persisting the overlay");
            if(budget==0)check(data.SequenceEqual(legacy),"Off restores the old record format");
        }
        options.Adjust(DevConfig.TexturePreloadOption,-1);
        check(options.TexturePreloadKiB==512,"Left from Off wraps to High");
        foreach(var pair in new[]{(13,45,1),(14,45,4),(14,46,1),(14,47,1)}){
            var invalid=options.Encode();
            invalid[3]=(byte)pair.Item1;invalid[pair.Item2]=(byte)pair.Item3;Rehash(invalid,48);
            bool rejected=false;
            try{DevConfig.Decode(invalid);}catch(IOException){rejected=true;}
            check(rejected,"preload range and padding validated even for checksummed records");
        }
    }

    private static void UniformUiGrain(Action<bool,string> check)
    {
        byte[] texture=LowPolyTree.DetailTexture(UiNoiseSettings.DefaultPercent,uniform:true);
        TexturePixels.Validate(texture);
        check(texture.Length==1472&&TexturePixels.Int(texture,24)==6&&TexturePixels.Int(texture,8)==1,"uniform UI grain retains the 1440-byte opaque I8 mip budget");
        check(texture.SequenceEqual(LowPolyTree.DetailTexture(UiNoiseSettings.DefaultPercent,uniform:true)),"UI grain remains fixed across preparations");
        var samples=new int[1024];var histogram=new int[11];double mean=0;
        for(int y=0;y<32;y++)for(int x=0;x<32;x++){
            uint pixel=TexturePixels.Pixel(texture,x,y);int dark=255-(int)(pixel>>24);
            check((pixel&255)==255&&dark>=0&&dark<=10,"ten-percent UI grain preserves alpha and limits darkening to ten levels");
            samples[y*32+x]=dark;histogram[dark]++;mean+=dark/1024.0;
        }
        double expected=1024.0/11,chiSquared=0,variance=0;
        foreach(int count in histogram)chiSquared+=(count-expected)*(count-expected)/expected;
        foreach(int value in samples)variance+=(value-mean)*(value-mean)/1024;
        check(histogram.All(count=>count>0)&&Math.Abs(mean-5)<.5&&chiSquared<35,"UI texels fill the uniform intensity range without the old central concentration");
        // Include tile seams and the old coarse-grid spacing, not just a histogram:
        // spatially sorted uniform values would still produce visible clumps.
        foreach(var lag in new[]{(1,0),(0,1),(1,1),(8,0),(0,8)}){
            double covariance=0;
            for(int y=0;y<32;y++)for(int x=0;x<32;x++)covariance+=(samples[y*32+x]-mean)*(samples[((y+lag.Item2)%32)*32+(x+lag.Item1)%32]-mean)/1024;
            check(Math.Abs(covariance/variance)<.1,"uniform UI grain has no coherent neighbouring or coarse-grid mottling");
        }
        int offset=32;var previous=samples.Select(value=>255-value).ToArray();
        for(int edge=32;edge>=1;edge/=2){
            var decoded=new int[edge*edge];
            for(int y=0;y<edge;y++)for(int x=0;x<edge;x++)decoded[y*edge+x]=texture[offset+((y/4)*((edge+7)/8)+x/8)*32+y%4*8+x%8];
            check(decoded.SequenceEqual(previous),"every uniform UI mip averages its parent without changing GX tile addressing");
            offset+=(edge+7)/8*((edge+3)/4)*32;
            if(edge==1)break;
            int next=edge/2;previous=new int[next*next];
            for(int y=0;y<next;y++)for(int x=0;x<next;x++){int at=y*2*edge+x*2;previous[y*next+x]=(decoded[at]+decoded[at+1]+decoded[at+edge]+decoded[at+edge+1]+2)/4;}
        }
        check(offset==texture.Length,"uniform mip payload contains no missing or extra blocks");
        check(LowPolyTree.DetailTexture(0,uniform:true).Skip(32).All(value=>value==255),"disabled uniform grain is an identity at every mip");
        foreach(int strength in new[]{5,30,35,100,300}){
            byte[] level=LowPolyTree.DetailTexture(strength,uniform:true);TexturePixels.Validate(level);
            int darkest=255,brightest=0;
            for(int y=0;y<32;y++)for(int x=0;x<32;x++){int value=(int)(TexturePixels.Pixel(level,x,y)>>24);darkest=Math.Min(darkest,value);brightest=Math.Max(brightest,value);}
            check(brightest==255&&darkest==255-Math.Min(255,(95*strength+50)/100),"UI slider widens the uniform range without clipping or integer wrap");
        }
        foreach(int strength in new[]{-1,301}){
            bool rejected=false;try{LowPolyTree.DetailTexture(strength,uniform:true);}catch(ArgumentOutOfRangeException){rejected=true;}
            check(rejected,"uniform UI grain rejects unsupported strengths");
        }
    }
}
