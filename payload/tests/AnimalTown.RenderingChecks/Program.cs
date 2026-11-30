string[] available={"water","services","movement","ground","index","visibility","attention","dropped-item"};
if(args.Length!=0&&(args.Length!=2||args[0]!="--suites"))throw new ArgumentException("Use --suites name,name or omit for all checks");
var selected=args.Length==0?available:args[1].Split(',',StringSplitOptions.RemoveEmptyEntries);
if(selected.Length==0)throw new ArgumentException("Select at least one rendering suite");
foreach(string name in selected)if(!available.Contains(name))throw new ArgumentException("Unknown rendering suite: "+name);
bool Wants(string name)=>selected.Contains(name);
int count=0;
void Check(bool passed,string message){count++;if(!passed)throw new Exception(message);}
if(Wants("water"))WaterEffectChecks.Run(Check);
if(Wants("services")){RenderingServiceChecks.Run(Check);JobSceneChecks.Run(Check);}
if(Wants("movement"))MovementTerrainChecks.Run(Check);
if(Wants("ground")){GroundRingChecks.Run(Check);SnowEdgeGeometryChecks.Run(Check);}
if(Wants("index"))TerrainIndexChecks.Run(Check);
if(Wants("visibility")){ActorVisibilityChecks.Run(Check);VillagerLodChecks.Run(Check);}
if(Wants("attention"))AttentionGeometryChecks.Run(Check);
if(Wants("dropped-item"))DroppedItemChecks.Run(Check);
Console.WriteLine(count+" rendering service checks passed; suites: "+string.Join(",",selected));
