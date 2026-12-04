$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot '../tools/validation-plan.ps1')
function Assert($value,[string]$message){if(!$value){throw $message}}
function Assert-Emulator($plan,[string[]]$scenarios,[string]$message){
    Assert (($plan.emulator -join ',') -ceq ($scenarios -join ',')) $message
}
$p=Get-ValidationPlan -ChangedPaths @('docs/concepts/cliff-kit.png','README.md');Assert (!$p.release -and !$p.backend -and !$p.managed.Count) 'Art/docs should not trigger builds/tests'
$p=Get-ValidationPlan -ChangedPaths @('game/AnimalTown.GameCube/MenuNavigation.cs');Assert (($p.managed -join ',') -eq 'menu' -and !$p.backend -and !$p.tooling.Count) 'Menu routing too broad'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/TownChat.cs','game/AnimalTown.GameCube/TownGame.Chat.cs','tests/AnimalTown.Checks/TownChatChecks.cs');Assert (($p.managed -join ',') -eq 'menu,text,dialogue' -and !$p.backend -and !$p.full) 'Local chat needs bounded input, layout and command checks'
$p=Get-ValidationPlan -ChangedPaths @('tools/native-uv-debug.inc','tools/native-uv-topology.h');Assert (($p.native -join ',') -eq 'uv' -and !$p.managed.Count -and !$p.backend) 'UV native routing too broad'
$p=Get-ValidationPlan -ChangedPaths @('tests/AnimalTown.CardChecks/Program.cs');Assert (($p.native -join ',') -eq 'card' -and !$p.managed.Count -and !$p.backend -and !$p.full -and !$p.release -and !$p.emulator.Count) 'Card adapter fixture-only edits must run native card checks'
$p=Get-ValidationPlan -ChangedPaths @('server/AnimalTown.Server/Program.cs');Assert ($p.backend -and !$p.managed.Count -and !$p.native.Count -and !$p.resources.Count -and !$p.emulator.Count) 'Backend should not schedule console suites or captures'
$p=Get-ValidationPlan -ChangedPaths @('assets/models/villagers/fox.glb');Assert ($p.release -and !$p.managed.Count -and !$p.backend) 'Model imports should use import/build audits'
$p=Get-ValidationPlan -ChangedPaths @('assets/textures/environment/ground/test.png');Assert (($p.tooling -join ',') -eq 'terrain' -and ($p.managed -join ',') -eq 'core' -and !$p.backend) 'Ground routing incorrect'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/GameState.cs');Assert ($p.backend -and $p.managed.Count -eq 13 -and !$p.tooling.Count) 'Shared gameplay must cover backend and all managed dependencies'
$p=Get-ValidationPlan -ChangedPaths @('game/AnimalTown.GameCube/Program.cs');Assert (($p.managed -join ',') -eq 'ui,menu,saves,core' -and !$p.backend -and !$p.full) 'Game entry point needs focused UI, save and core checks'
Assert (($p.emulator -join ',') -eq 'save-and-quit') 'Game entry point needs the end-to-end save and reload smoke'
$p=Get-ValidationPlan -ChangedPaths @('tools/AnimalTown.Tools/TextureRepackerChecks.cs');Assert (($p.tooling -join ',') -eq 'repack' -and !$p.backend) 'Repacker routing incorrect'
$p=Get-ValidationPlan -ChangedPaths @('tools/release-bundle.py','tests/release-bundle.py');Assert (($p.native -join ',') -eq 'release-bundle' -and !$p.backend -and !$p.full) 'Release bundle edits must run only their Python fixture'
$p=Get-ValidationPlan -ChangedPaths @('tests/water-optics-smoke.py');Assert (($p.native -join ',') -eq 'water-smoke' -and !$p.release -and !$p.emulator.Count) 'A water smoke fixture edit must run only its host test'
foreach($path in @('tools/dolphin_network.py','tests/dolphin-network.py')){
    $p=Get-ValidationPlan -ChangedPaths @($path)
    Assert (($p.native -join ',') -eq 'dolphin-network' -and !$p.full -and !$p.backend) 'Dolphin DNS changes need their bounded host checks'
    Assert (('online-play' -in $p.emulator) -eq ($path -like 'tools/*')) 'Only production DNS setup changes need the actual console scenario'
}
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/NewDependency.cs');Assert ($p.managed.Count -eq 13 -and $p.backend) 'Unknown domain must be conservative'
$p=Get-ValidationPlan -ChangedPaths @('new-production/file.xyz');Assert ($p.full -and $p.release -and $p.backend -and (('jobs','helipad','release-bundle','water-smoke','frame-profile' | Where-Object {$_ -notin $p.native}).Count -eq 0) -and 'helipad' -in $p.native -and 'water' -in $p.tooling -and $p.emulator.Count -eq 15 -and $p.resources.Count -eq 4) 'Unknown production paths must fall back to all checks including native, emulator and resource fixtures'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/Jobs/VillagerJobService.cs');Assert (!$p.full -and $p.backend -and ($p.managed -join ',') -eq 'life,saves' -and ($p.native -join ',') -eq 'jobs') 'Job rules need live/domain/save/backend and actual native service coverage'
$p=Get-ValidationPlan -ChangedPaths @('tools/native-shadow-union.h','tests/native-shadow-union.c');Assert (($p.native -join ',') -eq 'shadows' -and ($p.managed -join ',') -eq 'terrain' -and !$p.backend) 'Shadow union must include the native rasterizer checks'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/CliffShadowMap.cs');Assert (($p.native -join ',') -eq 'shadows' -and ($p.managed -join ',') -eq 'terrain' -and $p.rendering.Count -eq 8 -and !$p.backend -and !$p.full) 'Cliff-mask changes need managed/GX/native layout coverage without database checks'
$p=Get-ValidationPlan -ChangedPaths @('tests/AnimalTown.Checks/CliffShadowChecks.cs');Assert (($p.managed -join ',') -eq 'terrain' -and !$p.native.Count -and !$p.rendering.Count -and !$p.backend -and !$p.full) 'Cliff-mask fixture-only edits need their managed terrain suite'
$p=Get-ValidationPlan -ChangedPaths @('.github/workflows/build-release.yml');Assert ($p.full -and $p.policy) 'Workflow changes must exercise gates'
$p=Get-ValidationPlan -Full;Assert ($p.full -and $p.release -and $p.managed.Count -eq 13 -and $p.tooling.Count -eq 8 -and 'path' -in $p.tooling -and 'nkit' -in $p.tooling -and 'depot' -in $p.tooling -and 'water' -in $p.tooling) 'Manual full validation incomplete'
$p=Get-ValidationPlan -ChangedPaths @('game/AnimalTown.GameCube/MenuNavigation.cs','game/AnimalTown.GameCube/MenuNavigation.cs','game/AnimalTown.GameCube/WrappedText.cs');Assert (($p.managed -join ',') -eq 'menu,text') 'Union/deduplication incorrect'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/WaterSurface.cs','tests/AnimalTown.Checks/WaterSurfaceChecks.cs');Assert (($p.managed -join ',') -eq 'terrain' -and !$p.backend) 'Water rules use terrain checks'
$p=Get-ValidationPlan -ChangedPaths @('game/AnimalTown.GameCube/WaterMaterial.cs','game/AnimalTown.GameCube/WaterRenderer.cs');Assert (($p.managed -join ',') -eq 'terrain,core' -and !$p.backend) 'Water rendering needs terrain and core checks'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/PortalSystem.cs','assets/definitions/buildings/cottage_small.json');Assert ('buildings' -in $p.managed -and 'building' -in $p.tooling -and !$p.full) 'Building logic/assets need bounded component checks'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/RiverBankGeometry.cs','tests/AnimalTown.Checks/RiverBankChecks.cs');Assert (($p.managed -join ',') -eq 'terrain,movement,generation,life' -and !$p.backend -and !$p.full) 'River banks need geometry, movement and route checks'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/TerrainStream.cs');Assert (($p.managed -join ',') -eq 'terrain,movement,generation,life,core' -and !$p.backend -and !$p.full) 'Terrain streaming must exercise visibility, movement and generation checks'
$p=Get-ValidationPlan -ChangedPaths @('docs/versioning.md') -ForceRelease;Assert ($p.release -and !$p.full -and !$p.managed.Count -and !$p.backend) 'Every merged PR can publish without forcing unrelated test suites'
$p=Get-ValidationPlan -ChangedPaths @('game/AnimalTown.GameCube/TitleArt.cs','game/AnimalTown.GameCube/TitleBackdrop.cs','game/AnimalTown.GameCube/LoadingScreen.cs');Assert (($p.managed -join ',') -eq 'ui,menu,saves' -and !$p.backend -and !$p.full) 'Independent title/loading UI needs UI, navigation and save checks'
$p=Get-ValidationPlan -ChangedPaths @('game/AnimalTown.GameCube/ProfilePicker.cs','game/AnimalTown.GameCube/TownSession.cs');Assert (($p.managed -join ',') -eq 'ui,menu,saves' -and !$p.backend -and !$p.full) 'Profile selection must exercise UI, navigation and save loading'
# Rendering fixture edits exercise only that fixture; production edits include dependents.
$fixtures=@{WaterEffect='water';ShallowWaterMaterial='water';RenderingService='services';MovementTerrain='movement';GroundRing='ground';TerrainIndex='index';ActorVisibility='visibility';AttentionGeometry='attention';DroppedItem='dropped-item'}
foreach($fixture in $fixtures.Keys){
    $p=Get-ValidationPlan -ChangedPaths @("tests/AnimalTown.RenderingChecks/$($fixture)Checks.cs")
    Assert (($p.rendering -join ',') -eq $fixtures[$fixture] -and !$p.managed.Count -and !$p.backend -and !$p.full -and !$p.release -and !$p.emulator.Count) "Rendering fixture routing incorrect: $fixture"
}
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/WindWakerWaterPattern.cs');Assert (($p.managed -join ',') -eq 'terrain,core' -and ($p.rendering -join ',') -eq 'water' -and !$p.backend -and !$p.full) 'Water materials must not start backend/importer tests'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/WaterSurface.cs');Assert (($p.rendering -join ',') -eq 'water,movement') 'Water geometry must exercise the depth cache and cylinder movement checks'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/WaterTerrain.cs');Assert (($p.managed -join ',') -eq 'terrain,movement,generation,life,core' -and $p.rendering.Count -eq 8 -and !$p.backend) 'Water terrain topology needs geometry, navigation and generation coverage'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/WindWakerWaterPattern.cs','shared/AnimalTown.Domain/RenderView.cs');Assert ($p.rendering.Count -eq 8) 'Mixed water and camera changes must retain all camera dependents'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/RenderView.cs','shared/AnimalTown.Domain/WindWakerWaterPattern.cs');Assert ($p.rendering.Count -eq 8) 'Selection must not depend on changed-path order'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/GroundRingPlan.cs','tests/AnimalTown.RenderingChecks/WaterEffectChecks.cs');Assert (($p.rendering -join ',') -eq 'water,ground') 'Rendering selections must union across components'
$p=Get-ValidationPlan -ChangedPaths @('game/AnimalTown.GameCube/GeometryStaging.cs');Assert (($p.rendering -join ',') -eq 'services' -and !$p.backend) 'Geometry staging must run rendering service checks'
$p=Get-ValidationPlan -ChangedPaths @('game/AnimalTown.GameCube/TerrainIndexBuffer.cs');Assert (($p.rendering -join ',') -eq 'index') 'Index buffers must run index topology checks'
$p=Get-ValidationPlan -ChangedPaths @('game/AnimalTown.GameCube/VillagerAttentionRenderer.cs');Assert (($p.rendering -join ',') -eq 'attention') 'Attention renderer must run geometry checks'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/ActorFrameVisibility.cs');Assert (($p.rendering -join ',') -eq 'movement,visibility' -and !$p.backend) 'Actor visibility must exercise animation and frustum checks'
$p=Get-ValidationPlan -ChangedPaths @('tools/native-terrain-archive.inc','tests/native-terrain-archive.c');Assert (($p.native -join ',') -eq 'patched' -and ($p.managed -join ',') -eq 'terrain,core' -and !$p.full -and !$p.backend) 'Archive changes need native patch fixtures, not backend/importer checks'
Assert-Emulator $p @('terrain-materials') 'Native terrain cache changes must exercise renderer restoration in Dolphin'
$p=Get-ValidationPlan -ChangedPaths @('tests/native-terrain-reset.c');Assert (($p.native -join ',') -eq 'patched' -and ($p.managed -join ',') -eq 'terrain,core' -and !$p.backend -and !$p.full) 'Reset fault injection needs the production native fixtures'
$p=Get-ValidationPlan -ChangedPaths @('game/AnimalTown.GameCube/TerrainRenderer.Streaming.cs');Assert (($p.managed -join ',') -eq 'terrain,core' -and ($p.native -join ',') -eq 'patched' -and $p.rendering.Count -eq 8 -and !$p.tooling.Count -and !$p.backend -and !$p.full) 'Streaming admission and bake-loop changes need source-linked terrain/core and fresh native bridge checks without unrelated backend/importers'
$p=Get-ValidationPlan -ChangedPaths @('tests/AnimalTown.Checks/WaterSurfaceChecks.cs');Assert (($p.managed -join ',') -eq 'terrain' -and !$p.rendering.Count) 'Managed test-only edits must not rerun rendering fixtures'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/RunningMinimap.cs');Assert (($p.managed -join ',') -eq 'ui' -and !$p.backend) 'Minimap geometry must use its UI fixture'
$p=Get-ValidationPlan -ChangedPaths @('shared\AnimalTown.Domain\WindWakerWaterPattern.cs','shared/AnimalTown.Domain/WindWakerWaterPattern.cs');Assert (($p.rendering -join ',') -eq 'water') 'Windows path normalization and deduplication must preserve narrow checks'
$p=Get-ValidationPlan -ChangedPaths @('tests/AnimalTown.RenderingChecks/NewChecks.cs');Assert ($p.full -and $p.rendering.Count -eq 8 -and $p.backend) 'Unknown rendering fixtures must be conservative'
$p=Get-ValidationPlan -Full;Assert ($p.schema -eq 3 -and $p.rendering.Count -eq 8 -and 'patched' -in $p.native) 'Full validation must cover rendering and native patch fixtures with the current plan schema'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/DroppedItemPlan.cs','game/AnimalTown.GameCube/DroppedItemRenderer.cs');Assert (($p.managed -join ',') -eq 'terrain,core' -and ($p.rendering -join ',') -eq 'dropped-item' -and !$p.backend -and !$p.full) 'Dropped sprites need visibility and actual quad geometry checks'
$p=Get-ValidationPlan -ChangedPaths @('assets/textures/items/dropped-item.dndtex','tools/AnimalTown.Tools/DroppedItemAssets.cs');Assert (($p.tooling -join ',') -eq 'dropped-item' -and ($p.rendering -join ',') -eq 'dropped-item' -and 'terrain' -in $p.managed -and !$p.full -and !$p.backend) 'Dropped item sources and native assets must exercise their cooker and geometry checks'
$p=Get-ValidationPlan -Full;Assert ('dropped-item' -in $p.tooling -and 'dropped-item' -in $p.rendering) 'Full validation must include sprite source/native round trips and geometry'
$p=Get-ValidationPlan -ChangedPaths @('game/AnimalTown.GameCube/WaterMaterial.cs','game/AnimalTown.GameCube/DroppedItemRenderer.cs');Assert (($p.rendering -join ',') -eq 'water,dropped-item') 'Mixed water and sprite changes must preserve both rendering groups'
$p=Get-ValidationPlan -ChangedPaths @('game/AnimalTown.GameCube/DroppedItemRenderer.cs','game/AnimalTown.GameCube/WaterMaterial.cs');Assert (($p.rendering -join ',') -eq 'water,dropped-item') 'Sprite and water routing must not depend on path order'
foreach($path in @('shared/AnimalTown.Domain/BuildingPrompt.cs','tests/AnimalTown.Checks/BuildingEntryChecks.cs')){
    $p=Get-ValidationPlan -ChangedPaths @($path)
    Assert (($p.managed -join ',') -eq 'movement,life,saves,buildings' -and !$p.backend -and !$p.full -and !$p.rendering.Count) "Building entry routing must retain component coverage: $path"
}
foreach($path in @('shared/AnimalTown.Domain/ContentPaths.cs','shared/AnimalTown.Domain/ContentIdentity.cs','game/AnimalTown.GameCube/ContentBootstrap.cs','tests/AnimalTown.Checks/ContentChecks.cs')){
    $p=Get-ValidationPlan -ChangedPaths @($path)
    Assert (($p.managed -join ',') -eq 'content' -and 'content' -in $p.native -and !$p.backend -and !$p.full) "Content startup routing must retain actual AOT/filesystem coverage: $path"
}
$p=Get-ValidationPlan -ChangedPaths @('tools/AnimalTown.Tools/DepotPackage.cs');Assert (($p.tooling -join ',') -eq 'depot' -and !$p.backend) 'Depot packaging must exercise archive validation'
$p=Get-ValidationPlan -Full;Assert ('depot' -in $p.tooling -and 'water' -in $p.tooling -and 'content' -in $p.managed -and 'content' -in $p.native) 'Full checks must include standalone startup, packaging and water artwork'
foreach($name in @('SaveCards','CardArchive','VillagerCardFiles','CardSettingsStorage','CardSaveStorage','CardSaveError','TownDataStorage','UserOptionsStorage','DevConfigStorage','TownSession','TitleScreen.Cards')){
    $p=Get-ValidationPlan -ChangedPaths @("game/AnimalTown.GameCube/$name.cs")
    Assert ('card' -in $p.native -and 'saves' -in $p.managed -and !$p.backend -and !$p.full) "Card persistence changes must exercise the production adapter and slot-selection checks: $name"
}
$p=Get-ValidationPlan -ChangedPaths @('game/AnimalTown.GameCube/TitleScreen.Cards.cs');Assert (($p.managed -join ',') -eq 'ui,menu,saves') 'Card chooser changes need UI, menu and save coverage'
foreach($path in @('shared/AnimalTown.Domain/WorldLighting.cs','game/AnimalTown.GameCube/CloudShadows.cs','game/AnimalTown.GameCube/NativeShadows.cs','game/AnimalTown.GameCube/TownLights.cs','tests/AnimalTown.Checks/WorldLightingChecks.cs')){
    $p=Get-ValidationPlan -ChangedPaths @($path)
    Assert ('core' -in $p.managed -and 'shadows' -in $p.native -and !$p.backend -and !$p.full) "Lighting changes must cover clock policy and the actual GX shadow/light shader: $path"
}
$p=Get-ValidationPlan -ChangedPaths @('game/AnimalTown.GameCube/NativeShadows.cs');Assert ('patched' -in $p.native) 'Shadow bridge changes must exercise fresh AOT bindings'
foreach($path in @('shared/AnimalTown.Domain/ShallowWaterPattern.cs','shared/AnimalTown.Domain/WaterBedGeometry.cs','game/AnimalTown.GameCube/WaterBedRenderer.cs')){
    $p=Get-ValidationPlan -ChangedPaths @($path)
    Assert (($p.managed -join ',') -eq 'terrain,core' -and 'water' -in $p.rendering -and !$p.backend -and !$p.full) "Shallow-water rendering must retain bounded component coverage: $path"
}
foreach($path in @('shared/AnimalTown.Domain/WaterTextureCatalog.cs','game/AnimalTown.GameCube/WaterTextureAssets.cs','tools/AnimalTown.Tools/WaterTextureArt.cs','tools/AnimalTown.Tools/WaterTextureArtChecks.cs','assets/textures/environment/water/riverbed-color.png')){
    $p=Get-ValidationPlan -ChangedPaths @($path)
    Assert (($p.tooling -join ',') -eq 'depot,water' -and ($p.rendering -join ',') -eq 'water' -and !$p.backend -and !$p.full) "Optional water art must check conversion, deployment and material use: $path"
}
$p=Get-ValidationPlan -ChangedPaths @('tests/AnimalTown.Checks/WaterBedChecks.cs');Assert (($p.managed -join ',') -eq 'terrain' -and !$p.rendering.Count -and !$p.backend -and !$p.full) 'Bed topology checks belong to the managed terrain suite'
$jobCaptures=@{
    'game/AnimalTown.GameCube/TownGame.JobsUi.cs'='job-delivery'
    'game/AnimalTown.GameCube/TownGame.MailUi.cs'='job-mail'
    'game/AnimalTown.GameCube/TownGame.TravelUi.cs'='job-helipad'
    'shared/AnimalTown.Domain/HelipadFlight.cs'='job-helipad'
}
foreach($path in $jobCaptures.Keys){
    $p=Get-ValidationPlan -ChangedPaths @($path)
    Assert-Emulator $p @($jobCaptures[$path]) "Wrong controller capture for $path"
    Assert (!$p.full -and $p.release) "Feature path must retain release eligibility without full selection: $path"
}
foreach($fixture in @('OfflineJob','JobLetter','JobMail','JobTravel','JobWorld')){
    $p=Get-ValidationPlan -ChangedPaths @("tests/AnimalTown.Checks/${fixture}Checks.cs")
    Assert (($p.managed -join ',') -eq 'life' -and !$p.emulator.Count -and !$p.backend -and !$p.native.Count -and !$p.release -and !$p.full) "Job fixture must run the life suite that invokes it: $fixture"
}
$p=Get-ValidationPlan -ChangedPaths @('tests/AnimalTown.Checks/VillagerJobIdentityChecks.cs')
Assert (($p.managed -join ',') -eq 'saves' -and !$p.release -and !$p.emulator.Count) 'Job identity fixture is invoked by the save suite'
$p=Get-ValidationPlan -ChangedPaths @('tests/AnimalTown.Checks/JobFixture.cs')
Assert-Emulator $p @('job-delivery','job-mail','job-helipad','job-online-review') 'The shared controller fixture needs each job and review scenario'
Assert (!$p.full -and !$p.backend) 'The controller fixture must avoid unrelated build and backend tests'
$p=Get-ValidationPlan -ChangedPaths @('assets/models/helipad/deck.svg')
Assert-Emulator $p @('job-helipad') 'Helipad geometry changes need a single helipad capture'
Assert (($p.native -join ',') -eq 'helipad' -and !$p.backend -and !$p.full) 'Helipad art must verify native generated geometry without unrelated checks'
$p=Get-ValidationPlan -ChangedPaths @('shared/AnimalTown.Domain/Jobs/VillagerJobService.cs')
Assert-Emulator $p @('job-delivery','job-mail','job-helipad') 'Shared job rules must keep all job controllers covered'
$paths=@('game/AnimalTown.GameCube/TownGame.MailUi.cs','game/AnimalTown.GameCube/TownGame.TravelUi.cs','game/AnimalTown.GameCube/TownGame.MailUi.cs','game/AnimalTown.GameCube/TitleArt.cs','shared/AnimalTown.Domain/WorldLighting.cs')
$expected=@('title-logo','daylight','job-mail','job-helipad')
Assert-Emulator (Get-ValidationPlan -ChangedPaths $paths) $expected 'Mixed features must union and deduplicate their captures'
[array]::Reverse($paths)
Assert-Emulator (Get-ValidationPlan -ChangedPaths $paths) $expected 'Capture selection must remain stable across change order'
$p=Get-ValidationPlan -ChangedPaths @('tests/AnimalTown.MemoryChecks/Program.cs')
Assert (($p.resources -join ',') -eq 'memory' -and !$p.managed.Count -and !$p.native.Count -and !$p.rendering.Count -and !$p.emulator.Count -and !$p.backend -and !$p.full -and !$p.release) 'A memory fixture must run only its resource suite'
$p=Get-ValidationPlan -ChangedPaths @('version.json')
Assert ($p.policy -and !$p.release -and !$p.full -and !$p.managed.Count -and !$p.rendering.Count -and !$p.native.Count -and !$p.tooling.Count -and !$p.resources.Count -and !$p.emulator.Count -and !$p.backend) 'Version metadata must validate policy without unrelated component checks'
$p=Get-ValidationPlan -ChangedPaths @('version.json') -ForceRelease
Assert ($p.policy -and $p.release -and !$p.full -and !$p.emulator.Count) 'Forced publication must preserve focused version-metadata routing'
$p=Get-ValidationPlan -Full
Assert-Emulator $p @('title-logo','video-options','save-and-quit','terrain-materials','card-slot-b','card-choose-b','card-without-saving','card-no-card','daylight','job-delivery','job-mail','job-helipad','job-online-review','villager-visuals','online-play') 'Full validation must retain every emulator scenario'
foreach($path in @('game/AnimalTown.GameCube/TitleScreen.cs','game/AnimalTown.GameCube/VideoOptions.cs','game/AnimalTown.GameCube/UserOptionsStorage.cs','shared/AnimalTown.Domain/UserOptions.cs')){
    $p=Get-ValidationPlan -ChangedPaths @($path)
    Assert ('video-options' -in $p.emulator) "Video UI/settings changes must exercise the actual title controls: $path"
}
Assert (($p.resources -join ',') -eq 'memory,floor,snow,visual') 'Full validation must retain every resource suite'
$cloudPaths=@('.github/actions/release-tests/action.yml','tools/iso-smoke.py','tools/patch-native.ps1','tools/publish-release.ps1','game/AnimalTown.GameCube/Program.cs','game/AnimalTown.GameCube/CloudShadows.cs','game/AnimalTown.GameCube/NativeShadows.cs','game/AnimalTown.GameCube/TerrainRenderer.cs')
$p=Get-ValidationPlan -ChangedPaths $cloudPaths
Assert-Emulator $p @('save-and-quit','terrain-materials','daylight') 'Cloud release changes must run the affected outdoor and save flows only'
Assert (!$p.full -and !$p.backend -and $p.policy -and 'depot' -in $p.tooling -and 'patched' -in $p.native -and 'shadows' -in $p.native) 'Keep native, packaging and policy checks without an unrelated full run'
Assert (($p.rendering -join ',') -eq 'water,movement,ground,index,visibility') 'Terrain renderer changes must run the geometry groups it owns'
$p=Get-ValidationPlan -ChangedPaths ($cloudPaths+@('tools/online-review-smoke.py','tools/online-play-smoke.py'))
Assert-Emulator $p @('save-and-quit','terrain-materials','daylight','job-online-review','online-play') 'Mixed cloud and online controls must retain both existing online scenarios'
Assert (!$p.full -and $p.backend -and 'dolphin-network' -in $p.native -and 'shadows' -in $p.native -and 'patched' -in $p.native) 'Focused cloud routing must preserve the online helper native and backend dependencies'
$p=Get-ValidationPlan -ChangedPaths @('tools/online-review-smoke.py')
Assert-Emulator $p @('job-online-review') 'The closure preview controller must run its actual split-screen scenario'
Assert (!$p.full -and !$p.backend -and ($p.managed -join ',') -eq 'saves') 'Review controller routing must preserve focused card-state coverage'
$p=Get-ValidationPlan -ChangedPaths @('tools/online-play-smoke.py')
Assert-Emulator $p @('online-play') 'Actual SDK transport controls must run through Dolphin and the public route'
Assert (!$p.full -and $p.backend) 'Online target controls require their backend, without unrelated rendering suites'
foreach($path in @('tools/publish-release.ps1','tools/invoke-resource-guard.ps1')){
    $p=Get-ValidationPlan -ChangedPaths @($path)
    Assert ($p.policy -and ($p.tooling -join ',') -eq 'depot' -and !$p.full -and !$p.emulator.Count) 'Release authorization code must select actual policy and Depot checks'
}
Write-Host 'Validation routing checks passed.'
