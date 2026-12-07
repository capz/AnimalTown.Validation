function Assert-PeopleCaptureHost([switch]$PublicTunnel){
    if(!$IsLinux -or !$PublicTunnel -or $env:GITHUB_ACTIONS -cne 'true'){
        throw 'People target capture requires the genuine independent Linux GitHub runner and public route'
    }
}

function Resolve-PeopleCapturePath([string]$SourceRoot,[string]$Relative){
    if([IO.Path]::IsPathRooted($Relative) -or $Relative -cnotmatch '^out/[A-Za-z0-9_./+-]+$' -or
        @($Relative.Split('/')|Where-Object {$_ -in @('','..','.')}).Count){throw 'Unsafe People capture path'}
    $root=(Resolve-Path -LiteralPath $SourceRoot).Path
    if((Get-Item -LiteralPath $root -Force).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'People source root contains a link'}
    $probe=$root
    foreach($part in $Relative.Split('/')){
        $probe=Join-Path $probe $part
        if((Test-Path -LiteralPath $probe) -and ((Get-Item -LiteralPath $probe -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){
            throw 'People capture path contains a link'
        }
    }
    $full=[IO.Path]::GetFullPath($probe)
    if(!$full.StartsWith($root+[IO.Path]::DirectorySeparatorChar,[StringComparison]::Ordinal)){throw 'People capture path escaped the source'}
    return $full
}

function Get-PeopleCapturePlan([string]$SourceRoot,[string]$Iso,[string]$OutputRoot){
    if($Iso -cnotmatch '^out/AnimalTown-[A-Za-z0-9.+-]+\.nkit\.iso$' -or
        $OutputRoot -cnotmatch '^out/people-capture/[a-f0-9]{32}/target$'){
        throw 'People capture requires an exact built ISO and a fresh explicit case path'
    }
    $root=(Resolve-Path -LiteralPath $SourceRoot).Path
    $isoPath=Resolve-PeopleCapturePath $root $Iso
    if(!(Test-Path -LiteralPath $isoPath -PathType Leaf)){throw 'The exact People capture ISO is missing'}
    $target=Resolve-PeopleCapturePath $root $OutputRoot
    if(Test-Path -LiteralPath $target){throw 'A People capture target attempt cannot be reused'}
    [pscustomobject]@{SourceRoot=$root;Iso=$Iso;IsoPath=$isoPath;Target=$OutputRoot;TargetPath=$target;Fixture="$OutputRoot/fixture";Emulator="$OutputRoot/emulator"}
}

function Invoke-PeopleCaptureTarget {
    param([Parameter(Mandatory)][string]$SourceRoot,[Parameter(Mandatory)][string]$Origin,
        [Parameter(Mandatory)][string]$Iso,[Parameter(Mandatory)][string]$OutputRoot,
        [Parameter(Mandatory)][scriptblock]$RestartBackend,[switch]$PublicTunnel)
    Assert-PeopleCaptureHost -PublicTunnel:$PublicTunnel
    $address=$null
    if(![Uri]::TryCreate($Origin,[UriKind]::Absolute,[ref]$address) -or $address.Scheme -cne 'https' -or $address.IsLoopback){throw 'People capture requires the actual public HTTPS origin'}
    $plan=Get-PeopleCapturePlan $SourceRoot $Iso $OutputRoot
    $fixture=$plan.Fixture;$emulator=$plan.Emulator;$client=$null
    New-Item -ItemType Directory -Path $plan.TargetPath,(Join-Path $plan.SourceRoot $fixture),(Join-Path $plan.SourceRoot $emulator)|Out-Null
    $taskUid=(& id -u).Trim();$taskGid=(& id -g).Trim()
    docker run --rm --user "${taskUid}:${taskGid}" --mount "type=bind,src=$($plan.SourceRoot),dst=/work" -w /work animaltown-dolphin-test python3 tools/dolphin_network.py --probe $address.DnsSafeHost
    if($LASTEXITCODE){throw 'The configured Dolphin DNS resolver is unreachable from the emulator container'}
    $template='out/jobs/template/MemoryCardA.USA.raw'
    $templatePath=Resolve-PeopleCapturePath $plan.SourceRoot $template
    if(!(Test-Path -LiteralPath $templatePath)){
        docker run --rm --init --shm-size=512m --user "${taskUid}:${taskGid}" --mount "type=bind,src=$($plan.SourceRoot),dst=/work" -w /work animaltown-dolphin-test python3 tools/iso-smoke.py $Iso out/jobs/template --jobs template --season summer --dsp-hle --component-cable
        if($LASTEXITCODE){throw 'Dolphin target template failed'}
    }
    # Keep the existing public suite and its database. The reviewed owner
    # fixture starts only after the caller renews its fully enabled process.
    & $RestartBackend
    dotnet run --project tests/AnimalTown.OnlineChecks -c Release -- --people-observer-db-checks
    if($LASTEXITCODE){throw 'People capture observer database checks failed'}
    try{
        $client=Start-Process dotnet -ArgumentList @('run','--project','tests/AnimalTown.OnlineChecks','-c','Release','--','--dolphin-fixture',$Origin,$fixture,'--people-capture') -WorkingDirectory $plan.SourceRoot -PassThru -RedirectStandardOutput (Join-Path $plan.TargetPath 'fixture.log') -RedirectStandardError (Join-Path $plan.TargetPath 'fixture-error.log')
        $deadline=[DateTime]::UtcNow.AddMinutes(3)
        while(!(Test-Path -LiteralPath (Join-Path $plan.SourceRoot "$fixture/status.json"))){
            if($client.HasExited -or [DateTime]::UtcNow -gt $deadline){throw 'Private Dolphin fixture did not initialize'}
            Start-Sleep -Milliseconds 250
        }
        python3 tools/profile-card-fixture.py $template "$fixture/card" "$emulator/MemoryCardA.USA.raw" --online-target
        if($LASTEXITCODE){throw 'Private Dolphin fixture card failed'}
        # Forward the runner's genuine marker; never manufacture one locally.
        docker run --rm --init --cap-add=SYS_PTRACE --shm-size=512m --user "${taskUid}:${taskGid}" -e GITHUB_ACTIONS --mount "type=bind,src=$($plan.SourceRoot),dst=/work" -w /work animaltown-dolphin-test python3 tools/iso-smoke.py $Iso $emulator --online-play --online-play-fixture $fixture --online-people --dsp-hle --component-cable
        if($LASTEXITCODE){throw 'Actual SDK Dolphin People controls or existing online return checks failed'}
        if(!$client.HasExited){$client.WaitForExit(10000)|Out-Null}
        if(!$client.HasExited -or $client.ExitCode){throw 'Dolphin companion fixture failed'}
        dotnet run --project tests/AnimalTown.OnlineChecks -c Release -- --dolphin-verify "$emulator/private-records" "$fixture/status.json"
        $verificationExitCode=$LASTEXITCODE
        python3 tools/online-play-smoke.py --finalize-report "$emulator/online-play-report.json" "$fixture/card-verification.json" $verificationExitCode
        $reportExitCode=$LASTEXITCODE
        if($verificationExitCode){throw 'Actual Dolphin home card did not verify'}
        if($reportExitCode){throw 'Actual Dolphin online report did not verify'}
        Write-Host 'Development People controls completed with the existing online return and private-card checks; visual review and physical acceptance remain separate.'
    }finally{
        [IO.File]::WriteAllText((Join-Path $plan.SourceRoot "$fixture/stop"),'stop')
        if($client -and !$client.HasExited){Stop-Process -Id $client.Id}
        # These exact private locations never enter the public exporter.
        foreach($relative in @("$fixture/card","$emulator/private-records","$emulator/MemoryCardA.USA.raw")){
            $private=Resolve-PeopleCapturePath $plan.SourceRoot $relative
            if(Test-Path -LiteralPath $private){Remove-Item -LiteralPath $private -Recurse -Force}
        }
    }
}
