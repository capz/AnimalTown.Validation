$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$false
$sourceRoot=Split-Path $PSScriptRoot -Parent
$originalLocation=Get-Location
$fixture=Join-Path ([IO.Path]::GetTempPath()) ('animaltown-selection-'+[Guid]::NewGuid().ToString('N'))
function Assert($condition,[string]$message){if(!$condition){throw $message}}
function Invoke-FixtureGit([string[]]$arguments){
    $result=& git -C $fixture @arguments
    if($LASTEXITCODE){throw "Fixture git failed: $($arguments -join ' ')"}
    return $result
}
try{
    New-Item -ItemType Directory -Force -Path "$fixture/tools","$fixture/game/AnimalTown.GameCube","$fixture/docs"|Out-Null
    foreach($file in @('select-validation.ps1','validation-plan.ps1','version.ps1','test-changes.ps1')){
        Copy-Item (Join-Path $sourceRoot "tools/$file") "$fixture/tools/$file"
    }
    Invoke-FixtureGit @('init','-q','-b','main')|Out-Null
    Invoke-FixtureGit @('config','user.name','Validation fixture')
    Invoke-FixtureGit @('config','user.email','validation@example.invalid')
    Invoke-FixtureGit @('config','commit.gpgsign','false')
    Set-Content "$fixture/.gitignore" 'out/'
    Set-Content "$fixture/game/AnimalTown.GameCube/MenuNavigation.cs" '// original'
    Invoke-FixtureGit @('add','.')
    Invoke-FixtureGit @('commit','-qm','base')
    $base=(Invoke-FixtureGit @('rev-parse','HEAD')).Trim()
    Invoke-FixtureGit @('switch','-qc','feature')
    Set-Content "$fixture/game/AnimalTown.GameCube/MenuNavigation.cs" '// menu change'
    Invoke-FixtureGit @('commit','-qam','first change')
    Set-Content "$fixture/game/AnimalTown.GameCube/WrappedText.cs" '// text change'
    Invoke-FixtureGit @('add','.')
    Invoke-FixtureGit @('commit','-qm','second change')
    & "$fixture/tools/select-validation.ps1" -BaseRef $base
    $plan=Get-Content "$fixture/out/validation-plan.json" -Raw|ConvertFrom-Json
    Assert (($plan.managed -join ',') -eq 'menu,text') 'Selection lost an earlier commit in the change set'
    Assert ($plan.baseRef -eq $base -and $plan.commit -eq (Invoke-FixtureGit @('rev-parse','HEAD'))) 'Plan identity must record the actual comparison'
    Assert ($plan.schema -eq 4 -and $null -ne $plan.PSObject.Properties['resources']) 'Serialized plan must include resource selection'

    # Both sides of a rename must contribute dependencies.
    Invoke-FixtureGit @('mv','game/AnimalTown.GameCube/MenuNavigation.cs','game/AnimalTown.GameCube/UiShapePlan.cs')
    & "$fixture/tools/select-validation.ps1" -BaseRef HEAD -WorkingTree
    $plan=Get-Content "$fixture/out/validation-plan.json" -Raw|ConvertFrom-Json
    Assert (($plan.managed -join ',') -eq 'ui,menu') 'Staged rename must include old and new dependencies'
    Invoke-FixtureGit @('reset','--hard','-q','HEAD')

    Set-Content "$fixture/game/AnimalTown.GameCube/WaterMaterial.cs" '// untracked material'
    & "$fixture/tools/select-validation.ps1" -BaseRef HEAD -WorkingTree
    $plan=Get-Content "$fixture/out/validation-plan.json" -Raw|ConvertFrom-Json
    Assert (($plan.managed -join ',') -eq 'terrain,core' -and ($plan.rendering -join ',') -eq 'water') 'Local selection must include untracked production files'
    Remove-Item "$fixture/game/AnimalTown.GameCube/WaterMaterial.cs"

    & "$fixture/tools/select-validation.ps1" -BaseRef HEAD -WorkingTree
    $plan=Get-Content "$fixture/out/validation-plan.json" -Raw|ConvertFrom-Json
    Assert (!$plan.release -and !$plan.full -and !$plan.paths.Count -and !$plan.managed.Count -and
        !$plan.rendering.Count -and !$plan.native.Count -and !$plan.tooling.Count -and !$plan.backend -and
        !$plan.resources.Count) 'An empty working-tree comparison must schedule no component checks'
    $plan.schema=3
    $oldPlan="$fixture/out/obsolete-validation-plan.json"
    Set-Content -LiteralPath $oldPlan ($plan|ConvertTo-Json -Depth 5)
    $rejected=$false
    try{& "$fixture/tools/test-changes.ps1" -ValidationPlan $oldPlan -PlanOnly}
    catch{if($_.ToString() -notmatch 'plan|schema'){throw};$rejected=$true}
    Assert $rejected 'An older validation plan must be rejected'

    Set-Content "$fixture/game/AnimalTown.GameCube/TownGame.MailUi.cs" '// untracked mail feature'
    & "$fixture/tools/select-validation.ps1" -BaseRef HEAD -WorkingTree
    $plan=Get-Content "$fixture/out/validation-plan.json" -Raw|ConvertFrom-Json
    Assert ($plan.release -and 'menu' -in $plan.managed -and !$plan.full) 'Working-tree selection must retain focused mail UI coverage'
    Remove-Item "$fixture/game/AnimalTown.GameCube/TownGame.MailUi.cs"

    # Record dispatch without running component suites. Selected dispatch still
    # performs the real pinned installer and its receipt/hash verification.
    $originalDotnet=Get-Command dotnet
    & {
        $ValidationRecordedCommands=[Collections.Generic.List[string]]::new()
        function dotnet {
            $ValidationRecordedCommands.Add(($args -join '|'))
            $global:LASTEXITCODE=0
        }
        Set-Content "$fixture/docs/notes.md" 'Documentation only'
        & "$fixture/tools/test-changes.ps1" -BaseRef HEAD
        Assert ($ValidationRecordedCommands.Count -eq 0) 'Docs-only validation must not restore the game SDK or run dotnet'
        Assert (!(Test-Path "$fixture/tools/restore-validation.ps1") -and !(Test-Path "$fixture/tests") -and !(Test-Path "$fixture/out/validation")) 'A no-op must need no bootstrap helper, installation or checkout'
        $previousProtocols=$env:GIT_ALLOW_PROTOCOL
        try{
            # Only local Git transport is allowed in this fixture. A missing or
            # wrong pinned checkout cannot silently fall back to network fetch.
            $env:GIT_ALLOW_PROTOCOL='file'
            $pin=Get-Content (Join-Path $sourceRoot 'validation.lock.json') -Raw|ConvertFrom-Json
            $localHarness=Join-Path $sourceRoot 'out/validation/repository'
            $localHead=(& git -C $localHarness rev-parse HEAD).Trim()
            Assert ($LASTEXITCODE -eq 0 -and $pin.repository -ceq 'capz/AnimalTown.Validation' -and $localHead -ceq $pin.commit) 'Selected dispatch requires the actual locally available source-pinned harness'
            Assert (!(& git -C $localHarness status --porcelain --untracked-files=normal)) 'The local harness must be clean'
            $manifest=Get-Content (Join-Path $localHarness 'payload.json') -Raw|ConvertFrom-Json
            $localCheckout=Join-Path $fixture 'out/validation/repository'
            & git clone --quiet --no-checkout --no-hardlinks -c core.autocrlf=false $localHarness $localCheckout
            Assert ($LASTEXITCODE -eq 0) 'The fixture must clone its pinned harness locally'
            & git -C $localCheckout checkout --quiet --detach $pin.commit
            Assert ($LASTEXITCODE -eq 0) 'The local fixture checkout must select the actual pin'
            & git -C $localCheckout remote set-url origin 'https://github.com/capz/AnimalTown.Validation.git'
            Assert ($LASTEXITCODE -eq 0) 'The local fixture keeps the normal pinned repository identity'
            Copy-Item (Join-Path $sourceRoot 'tools/restore-validation.ps1') "$fixture/tools/restore-validation.ps1"
            [IO.File]::WriteAllText((Join-Path $fixture 'validation.lock.json'),($pin|ConvertTo-Json)+"`n")
            [IO.File]::WriteAllText((Join-Path $fixture '.gitignore'),"/out/`n"+(($manifest.files.path|ForEach-Object{'/'+$_})-join "`n")+"`n")
            Invoke-FixtureGit @('add','.gitignore','validation.lock.json','tools/restore-validation.ps1')
            Invoke-FixtureGit @('commit','-qm','Seed the actual local pinned installer fixture')
            Set-Content "$fixture/game/AnimalTown.GameCube/MenuNavigation.cs" '// local menu change'
            & "$fixture/tools/test-changes.ps1" -BaseRef HEAD
            Assert ($ValidationRecordedCommands.Count -eq 1 -and $ValidationRecordedCommands[0] -eq 'run|--project|tests/AnimalTown.Checks|-c|Release|--|--suites|menu') 'Menu validation must verify its real payload before dispatching only its managed suite'
            $receipt=Get-Content "$fixture/out/validation/validation-harness.json" -Raw|ConvertFrom-Json
            Assert ($receipt.sourceCommit -ceq (Invoke-FixtureGit @('rev-parse','HEAD')).Trim() -and $receipt.validationCommit -ceq $pin.commit -and $receipt.files -eq $manifest.files.Count) 'Selected dispatch must create the real source-bound installer receipt'
            $ValidationRecordedCommands.Clear()
            $sentinel=Join-Path $localCheckout 'payload/tests/AnimalTown.Checks/OnlinePosePumpChecks.cs'
            $originalBytes=[IO.File]::ReadAllBytes($sentinel)
            try{
                [IO.File]::AppendAllText($sentinel,"`n// fixture-only unverified payload`n")
                & "$fixture/tools/test-changes.ps1" -BaseRef HEAD -PlanOnly
                Assert ($ValidationRecordedCommands.Count -eq 0) 'PlanOnly must not install or execute even when the pinned payload cannot verify'
                $rejected=$false
                try{& "$fixture/tools/test-changes.ps1" -BaseRef HEAD}
                catch{if($_.ToString() -notmatch 'validation|pinned|checksum'){throw};$rejected=$true}
                Assert ($rejected -and $ValidationRecordedCommands.Count -eq 0) 'A selected suite must stop before dotnet when real pinned verification fails'
            }finally{[IO.File]::WriteAllBytes($sentinel,$originalBytes)}
            Invoke-FixtureGit @('restore','game/AnimalTown.GameCube/MenuNavigation.cs')
            $resourcePlan=& {
                . "$fixture/tools/validation-plan.ps1"
                Get-ValidationPlan -ChangedPaths @('tests/AnimalTown.MemoryChecks/Program.cs') -Commit (Invoke-FixtureGit @('rev-parse','HEAD')).Trim()
            }
            Assert ($resourcePlan.schema -eq 4 -and ($resourcePlan.resources -join ',') -ceq 'memory') 'Resource dispatch uses an explicit current-schema plan'
            $resourcePath=Join-Path $fixture 'out/resource-dispatch-plan.json'
            [IO.File]::WriteAllText($resourcePath,($resourcePlan|ConvertTo-Json -Depth 5)+"`n")
            & "$fixture/tools/test-changes.ps1" -ValidationPlan $resourcePath
            Assert ($ValidationRecordedCommands.Count -eq 1 -and $ValidationRecordedCommands[0] -eq 'run|--project|tests/AnimalTown.MemoryChecks|-c|Release') 'An explicit resource plan must dispatch only its verified resource suite'
            Assert (!$resourcePlan.release) 'A resource-only fixture must publish no build'
        }finally{$env:GIT_ALLOW_PROTOCOL=$previousProtocols}
    }
    $restoredDotnet=Get-Command dotnet
    Assert ($restoredDotnet.CommandType -eq $originalDotnet.CommandType -and $restoredDotnet.Definition -eq $originalDotnet.Definition) 'Selection fixture must restore the real dotnet command before subsequent checks'
    Write-Host 'Validation selection integration checks passed.'
}finally{
    Set-Location $originalLocation
    Remove-Item -LiteralPath $fixture -Recurse -Force -ErrorAction SilentlyContinue
}
