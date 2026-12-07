$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'PeopleCaptureTarget.ps1')
$checks=0
function Check($value,[string]$message){$script:checks++;if(!$value){throw $message}}
function Refuse([scriptblock]$action,[string]$message){$refused=$false;try{& $action|Out-Null}catch{$refused=$true};Check $refused $message}
$root=Join-Path ([IO.Path]::GetTempPath()) ('people-bridge-'+[Guid]::NewGuid().ToString('N'))
try{
    New-Item -ItemType Directory -Path (Join-Path $root 'out')|Out-Null
    $iso='out/AnimalTown-0.1.0+fixture.nkit.iso'
    [IO.File]::WriteAllBytes((Join-Path $root $iso),[byte[]](1,2,3))
    $target='out/people-capture/'+[Guid]::NewGuid().ToString('N')+'/target'
    $plan=Get-PeopleCapturePlan $root $iso $target
    Check ($plan.Iso -ceq $iso -and $plan.Target -ceq $target) 'The exact selected paths must be retained'
    Check ($plan.Fixture -ceq "$target/fixture" -and $plan.Emulator -ceq "$target/emulator") 'Only this private owner fixture may be selected'
    Check (!(Test-Path -LiteralPath $plan.TargetPath)) 'Planning must not pre-create or reuse the target attempt'
    foreach($invalid in @('../outside','out/../outside','out//x','out/./x',"out\x",'out/x:other','/out/x')){
        Refuse {Resolve-PeopleCapturePath $root $invalid} 'A malformed path cannot select capture files'
    }
    foreach($invalid in @('out/AnimalTown-missing.nkit.iso','out/other.iso',"$iso/../../elsewhere")){
        Refuse {Get-PeopleCapturePlan $root $invalid $target} 'Only the explicitly built ISO may run'
    }
    foreach($invalid in @('out/people-capture/not-a-run/target',"$target/extra",'out/people-capture/'+('A'*32)+'/target')){
        Refuse {Get-PeopleCapturePlan $root $iso $invalid} 'The private target must have a fresh exact case identity'
    }
    New-Item -ItemType Directory -Path $plan.TargetPath|Out-Null
    Refuse {Get-PeopleCapturePlan $root $iso $target} 'An existing attempt must never be reused'
    Refuse {Assert-PeopleCaptureHost} 'Local or nonpublic calls cannot select the actual target'
    if(!$IsLinux -or $env:GITHUB_ACTIONS -cne 'true'){
        Refuse {Assert-PeopleCaptureHost -PublicTunnel} 'Only a genuine independent Linux runner may capture'
    }
    if($IsLinux){
        $linked=Join-Path $root 'out/link'
        New-Item -ItemType SymbolicLink -Path $linked -Target (Join-Path $root 'out')|Out-Null
        Refuse {Resolve-PeopleCapturePath $root 'out/link/anything'} 'A link cannot redirect capture or cleanup'
    }
    $server=Join-Path $PSScriptRoot 'server-integration.ps1'
    foreach($arguments in @(
        @{DolphinIso=$iso},
        @{DolphinPeopleCapture=$true},
        @{DolphinPeopleOutputRoot=$target},
        @{DolphinIso=$iso;DolphinPeopleCapture=$true;DolphinPeopleOutputRoot=$target;OnlineOnly=$true},
        @{DolphinResources=$true},
        @{ResourceOutputRoot='out/resource-dolphin/'+('a'*32)},
        @{DolphinOnlineScenario='guest-return'},
        @{DolphinGuestCardSlot='B'},
        @{DolphinGuestOutputRoot='out/online-dolphin-guest-return-A/'+('a'*32)},
        @{DolphinPrepareOnly=$true;PublicTunnel=$true},
        @{DolphinPrepareOnly=$true;OnlineOnly=$true},
        @{DolphinPeopleCapture=$true;DolphinResources=$true;DolphinIso=$iso;DolphinPeopleOutputRoot=$target}
    )){
        Refuse {& $server @arguments} 'Incomplete or focused-only capture inputs must reject before backend setup'
    }
    foreach($file in @($server,(Join-Path $PSScriptRoot 'PeopleCaptureTarget.ps1'),(Join-Path $PSScriptRoot 'DolphinTarget.ps1'))){
        $tokens=$null;$errors=$null
        $null=[Management.Automation.Language.Parser]::ParseFile($file,[ref]$tokens,[ref]$errors)
        Check (!$errors.Count) 'The actual bridge scripts must parse on this platform'
    }
    $scriptAst=[Management.Automation.Language.Parser]::ParseFile($server,[ref]$null,[ref]$null)
    $parameters=@($scriptAst.ParamBlock.Parameters|ForEach-Object {$_.Name.VariablePath.UserPath})
    foreach($name in @('DolphinIso','DolphinPrepareOnly','DolphinResources','ResourceProfile','ResourceOutputRoot','DolphinOnlineScenario','DolphinGuestCardSlot','DolphinGuestOutputRoot','DolphinPeopleCapture','DolphinPeopleOutputRoot')){
        Check ($name -cin $parameters) 'All retained caller parameters must bind before any backend launches'
    }
    $dispatch=@($scriptAst.FindAll({param($n) $n -is [Management.Automation.Language.IfStatementAst] -and $n.Extent.Text.StartsWith('if($DolphinPeopleCapture){Invoke-PeopleCaptureTarget')},$true))
    Check ($dispatch.Count -eq 1) 'The public route must have one explicit target dispatcher'
    $dispatchBlock=[scriptblock]::Create($dispatch[0].Extent.Text)
    function RunDolphinResources([string]$origin){$script:called=@('resources',$origin,$ResourceProfile,$ResourceOutputRoot)}
    function RunDolphinTarget([string]$origin){$script:called=@($DolphinOnlineScenario,$origin,$DolphinGuestCardSlot,$DolphinGuestOutputRoot)}
    function Invoke-PeopleCaptureTarget {param($SourceRoot,$Origin,$Iso,$OutputRoot,[switch]$PublicTunnel,[scriptblock]$RestartBackend);$script:called=@('people',$Origin,$Iso,$OutputRoot,$PublicTunnel.IsPresent)}
    $origin='https://ordinary-public.example';$serverRoot=$root
    $DolphinIso=$iso;$DolphinPeopleCapture=$false;$DolphinResources=$true
    $ResourceProfile='development';$ResourceOutputRoot='out/resource-dolphin/'+('b'*32)
    & $dispatchBlock
    Check (($called -join '|') -ceq "resources|$origin|development|$ResourceOutputRoot") 'Resource collection retains its explicit profile and owning context'
    $DolphinResources=$false;$DolphinOnlineScenario='guest-rooms';$DolphinGuestCardSlot='B';$DolphinGuestOutputRoot='out/online-dolphin-guest-rooms-B/'+('c'*32)
    & $dispatchBlock
    Check (($called -join '|') -ceq "guest-rooms|$origin|B|$DolphinGuestOutputRoot") 'Guest mode, selected card and owned output must reach the original bridge'
    $DolphinPeopleCapture=$true;$DolphinPeopleOutputRoot=$target
    & $dispatchBlock
    Check (($called -join '|') -ceq "people|$origin|$iso|$target|True") 'People capture uses only its explicit original owner target'
    $called=$null;$DolphinPeopleCapture=$false;$DolphinIso=''
    & $dispatchBlock
    Check ($null -eq $called) 'Default backend validation must not launch any target'
    Write-Host "$checks People bridge input/ownership checks passed"
}finally{
    $resolved=[IO.Path]::GetFullPath($root)
    $temp=[IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd([IO.Path]::DirectorySeparatorChar)+[IO.Path]::DirectorySeparatorChar
    if(!$resolved.StartsWith($temp,[StringComparison]::OrdinalIgnoreCase) -or [IO.Path]::GetFileName($resolved) -cnotmatch '^people-bridge-[a-f0-9]{32}$'){throw 'Unexpected People bridge test cleanup path'}
    if(Test-Path -LiteralPath $resolved){Remove-Item -LiteralPath $resolved -Recurse -Force}
}
