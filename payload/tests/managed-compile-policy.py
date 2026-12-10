"""Exercise the production generated-C size policy without touching native files."""
import ast
from pathlib import Path
import re

root=Path(__file__).resolve().parents[1]
script=root/'tools/patch-managed-allocator.py'
tree=ast.parse(script.read_text())
generated=next(node for node in tree.body if isinstance(node,ast.If)
    and isinstance(node.test,ast.Call) and isinstance(node.test.func,ast.Attribute)
    and node.test.func.attr=='exists' and isinstance(node.test.func.value,ast.Name)
    and node.test.func.value.id=='generated')
rules=[]
names={'persistence','compact_count','custody','custody_count','paths','path_count'}
for node in generated.body:
    if isinstance(node,ast.Assign) and any(isinstance(part,ast.Name) and part.id in names
        for target in node.targets for part in ast.walk(target)):
        rules.append(node)
assert len(rules)==6, 'Generated-C compact policy boundaries changed'

domain='dnd_value_AnimalTown_Domain_AnimalTown_'
game='dnd_value_AnimalTown_GameCube_'
hot=[domain+'KobanSite_'+method+'_abc123' for method in ('Contains','get_X','get_Z','get_Enabled')]
hot+=[domain+'TownPaths_'+method+'_abc123' for method in ('At','Surface','Painted','Any')]
cold=[domain+owner+'_'+method+'_abc123' for owner,method in (
    ('SaveCodec','Encode'),('SplitSaveCodec','Decode'),('ProfileCodec','Encode'),
    ('SaveRepository','Save'),('IncrementalSaveCodec','Encode'),
    ('KobanSite','Migrate'),('KobanSite','Restore'),('KobanSite','Clear'),('KobanSite','Validate'),
    ('TownItemActions','Take'),('TownItemActor','CanTake'),('TownLostAndFound','Claim'),('TownRecoveryRecord','Encode'),
    ('TownPaths','Set'),('TownPaths','Clear'),('TownPaths','Validate'),
    ('TownPathPlanner','Route'),('TownPathPlanner','Build'),('PathShape','Tessellate'),
    # Prefix similarities must not widen the live-method exemption.
    ('KobanSite','ContainsStored'),('KobanSite','get_XOffset'),('TownPaths','AtRoad'),('TownPaths','AnyRoute'))]
cold+=[game+method+'_abc123' for method in ('TerrainSection_AppendPath','TerrainSection__AppendPath','PathProfile_Record','PathProfile_Flush')]
unrelated=[domain+'Town_At_abc123',domain+'TileTraffic_Refresh_abc123',domain+'VillagerNavigation_Tick_abc123']

def definition(name):return 'intptr_t '+name+'(intptr_t a0) {\n    return a0;\n}\n'

prototype='intptr_t '+domain+'KobanSite_Migrate_def456(intptr_t a0);\n'
source=prototype+''.join(definition(name) for name in hot+cold+unrelated)
scope={'re':re,'text':source}
exec(compile(ast.Module(body=rules,type_ignores=[]),str(script),'exec'),scope)
result=scope['text']
attribute='__attribute__((noinline,optimize("Os"))) '
for name in hot+unrelated:
    assert definition(name) in result and attribute+definition(name) not in result, 'Live query became cold: '+name
for name in cold:
    assert attribute+definition(name) in result, 'Cold transaction/planner lost its compact policy: '+name
assert result.startswith(prototype), 'Function declarations must not receive definition attributes'
assert result.count(attribute)==len(cold), 'Unexpected functions received compact attributes'
print('Managed compile policy: eight live Koban/path queries retain gameplay optimization; save, migration, custody, routing and tessellation stay compact')
