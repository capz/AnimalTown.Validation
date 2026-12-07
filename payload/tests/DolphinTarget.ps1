# Opt-in bridge restored from the reviewed fdf owner/resource/guest harness.
# The caller supplies its current backend, restart helper and existing settings.
function RunDolphinResources([string]$Origin){
    # A new GUID directory retains every prior attempt. Both processes receive
    # the same ISO, formatted-card template, owner records and public settings.
    $target=if($ResourceOutputRoot){$ResourceOutputRoot}else{'out/resource-dolphin/'+[Guid]::NewGuid().ToString('N')}
    if($target -cnotmatch '^out/resource-dolphin/[a-f0-9]{32}$'){throw 'Invalid explicit resource output'}
    $prepared="$target/prepared";$fixture="$target/fixture"
    $targetAbsolute=[IO.Path]::GetFullPath((Join-Path $serverRoot $target))
    $parentAbsolute=[IO.Path]::GetFullPath((Join-Path $serverRoot 'out/resource-dolphin'))+[IO.Path]::DirectorySeparatorChar
    if(!$targetAbsolute.StartsWith($parentAbsolute,[StringComparison]::OrdinalIgnoreCase) -or [IO.Path]::GetFileName($targetAbsolute) -cnotmatch '^[a-f0-9]{32}$'){throw 'Invalid resource output ownership'}
    if($ResourceOutputRoot){
        $resourceCursor=$targetAbsolute
        while($resourceCursor -and $resourceCursor -cne $serverRoot){
            if((Test-Path -LiteralPath $resourceCursor) -and ((Get-Item -LiteralPath $resourceCursor -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Explicit resource output contains a link'}
            $resourceCursor=Split-Path $resourceCursor -Parent
        }
        if(!(Test-Path -LiteralPath "$target/context.json" -PathType Leaf)){throw 'Explicit resource output lacks its owning pilot context'}
        foreach($used in @('prepared','fixture','baseline','online','resource-pair.json','resource-build.json')){
            if(Test-Path -LiteralPath (Join-Path $targetAbsolute $used)){throw 'An explicit resource attempt cannot be reused'}
        }
    }else{New-Item -ItemType Directory -Path $target|Out-Null}
    $taskUid=(& id -u).Trim();$taskGid=(& id -g).Trim()
    docker run --rm --user "${taskUid}:${taskGid}" --mount "type=bind,src=$serverRoot,dst=/work" -w /work animaltown-dolphin-test python3 tools/dolphin_network.py --probe ([Uri]$Origin).DnsSafeHost
    if($LASTEXITCODE){throw 'Resource target DNS resolver is unreachable'}
    # The fixture calendar uses today's valid UTC date. The emulator retains
    # the real certificate clock; the builder refuses non-winter months.
    $instant=[DateTime]::UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'",[Globalization.CultureInfo]::InvariantCulture)
    dotnet run --project tests/AnimalTown.Checks -c Release -- --resource-fixture $prepared $instant
    if($LASTEXITCODE){throw 'Matched winter input preparation failed'}
    $template='out/jobs/template/MemoryCardA.USA.raw'
    if(!(Test-Path -LiteralPath $template)){
        docker run --rm --init --shm-size=512m --user "${taskUid}:${taskGid}" --mount "type=bind,src=$serverRoot,dst=/work" -w /work animaltown-dolphin-test python3 tools/iso-smoke.py $DolphinIso out/jobs/template --jobs template --dsp-hle --component-cable
        if($LASTEXITCODE){throw 'Resource target formatted-card template failed'}
    }
    $identity=Get-Content out/version.json -Raw|ConvertFrom-Json
    $buildReceipt="$target/resource-build.json"
    @{schema=1;commit=$identity.commit;version=$identity.version;tag=$identity.tag;isoName=[IO.Path]::GetFileName($DolphinIso);isoSha256=(Get-FileHash -LiteralPath $DolphinIso -Algorithm SHA256).Hash.ToLowerInvariant()}|ConvertTo-Json|Set-Content $buildReceipt
    RestartBackend 'Resource target backend did not become ready'
    $resourceLaunch=@{FilePath='dotnet';ArgumentList=@('run','--project','tests/AnimalTown.OnlineChecks','-c','Release','--','--dolphin-resource-fixture',$Origin,$prepared,$fixture);PassThru=$true;RedirectStandardOutput="$target/fixture.log";RedirectStandardError="$target/fixture-error.log"}
    if($IsWindows){$resourceLaunch.WindowStyle='Hidden'}
    $client=Start-Process @resourceLaunch
    $resourceFailure=$null
    try{
        $deadline=[DateTime]::UtcNow.AddMinutes(3)
        while(!(Test-Path -LiteralPath "$fixture/status.json")){
            if($client.HasExited -or [DateTime]::UtcNow -gt $deadline){throw 'Matched private target fixture did not initialize'}
            Start-Sleep -Milliseconds 250
        }
        foreach($role in @('baseline','online')){
            $emulator="$target/$role";New-Item -ItemType Directory -Path $emulator|Out-Null
            python3 tools/profile-card-fixture.py $template "$fixture/$role/card" "$emulator/MemoryCardA.USA.raw" --online-target --resource-target
            if($LASTEXITCODE){throw "Matched $role card materialization failed"}
            docker run --rm --init --shm-size=512m --user "${taskUid}:${taskGid}" -e GITHUB_ACTIONS --mount "type=bind,src=$serverRoot,dst=/work" -w /work animaltown-dolphin-test python3 tools/iso-smoke.py $DolphinIso $emulator --resource-play --resource-role $role --resource-profile $ResourceProfile --resource-fixture $fixture --resource-prepared $prepared --resource-build-receipt $buildReceipt --dsp-hle --component-cable
            $collectionExitCode=$LASTEXITCODE
            $proof="$target/$role-card-verification.json"
            if($role -eq 'baseline'){
                dotnet run --project tests/AnimalTown.OnlineChecks -c Release -- --dolphin-resource-baseline-verify "$emulator/private-records" "$fixture/$role/card" $proof
            }else{
                dotnet run --project tests/AnimalTown.OnlineChecks -c Release -- --dolphin-resource-verify "$emulator/private-records" "$fixture/$role/card" "$fixture/status.json" $proof
            }
            $verificationExitCode=$LASTEXITCODE
            python3 tools/resource-target-smoke.py --finalize "$emulator/resource-run.json" $proof $verificationExitCode
            $finalizeExitCode=$LASTEXITCODE
            if($collectionExitCode -or $verificationExitCode -or $finalizeExitCode){throw "Actual $role resource collection or canonical card proof failed"}
        }
        # Collection success is deliberately not resource acceptance. The
        # strict pair verifier must independently decode the original AVIs.
        @{schema=1;profile=$ResourceProfile;baseline="$target/baseline/resource-run.json";online="$target/online/resource-run.json";qualification_decision='not-evaluated'}|ConvertTo-Json|Set-Content "$target/resource-pair.json"
        Write-Host "Matched resource collection and independent cards complete: $target; strict resource qualification remains required."
    }catch{$resourceFailure=$_;throw}
    finally{
        $resourceCleanupFailure=$null
        try{
            if(Test-Path -LiteralPath $fixture){[IO.File]::WriteAllText((Join-Path $serverRoot "$fixture/stop"),'stop')}
            if(!$client.HasExited){$client.WaitForExit(10000)|Out-Null}
            if(!$client.HasExited){Stop-Process -Id $client.Id;throw 'The resource companion fixture did not stop cleanly'}
            if($client.ExitCode){throw 'The resource companion fixture failed'}
        }catch{$resourceCleanupFailure=$_}
        foreach($log in @("$target/fixture.log","$target/fixture-error.log")){if(Test-Path -LiteralPath $log){Get-Content -LiteralPath $log -Tail 80|Write-Host}}
        # Delete only the three named generated private record directories;
        # original packet logs, videos, actions and failed attempts remain.
        foreach($relative in @('fixture/baseline/card','fixture/online/card','baseline/private-records','online/private-records','baseline/MemoryCardA.USA.raw','baseline/MemoryCardB.USA.raw','online/MemoryCardA.USA.raw','online/MemoryCardB.USA.raw')){
            $private=[IO.Path]::GetFullPath((Join-Path $targetAbsolute $relative))
            if(!$private.StartsWith($targetAbsolute+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)){throw 'Private resource cleanup escaped its owned run'}
            try{if(Test-Path -LiteralPath $private){Remove-Item -LiteralPath $private -Recurse -Force}}
            catch{if(!$resourceCleanupFailure){$resourceCleanupFailure=$_}}
        }
        if($resourceCleanupFailure){if($resourceFailure){Write-Host 'Resource cleanup failed; the original collection failure is preserved.'}else{throw $resourceCleanupFailure}}
    }
}

function GuestBuildContext([string]$Run,[string]$Slot){
    # Freeze owning Git/version/lock identities before launch. The run/report
    # cannot select its own source, main snapshot or validation implementation.
    & ./tools/restore-validation.ps1 -VerifyOnly
    if($LASTEXITCODE){throw 'Guest checks require the exact installed immutable payload'}
    . ./tools/version.ps1
    $cached=Get-Content out/version.json -Raw|ConvertFrom-Json
    if($cached.mainCommit -cnotmatch '^[a-f0-9]{40}$'){throw 'Guest build lacks a frozen owning main snapshot'}
    $identity=Get-BuildVersion $serverRoot -MainRef $cached.mainCommit -RequireCachedHistory
    foreach($name in @('schema','commit','mainCommit','version','tag','dirty')){
        if($cached.$name -cne $identity.$name){throw 'Guest build version differs from owning Git'}
    }
    if($identity.dirty -or $Run -cnotmatch '^[a-f0-9]{32}$'){throw 'Guest collection requires a clean source and fresh fixture identity'}
    $expectedIso=Join-Path $serverRoot "out/AnimalTown-$($identity.version).nkit.iso"
    if([IO.Path]::GetFullPath($DolphinIso) -cne [IO.Path]::GetFullPath($expectedIso)){throw 'Guest checks require the owning packaged ISO'}
    $pin=Get-Content validation.lock.json -Raw|ConvertFrom-Json
    @{schema=1;commit=$identity.commit;mainCommit=$identity.mainCommit;harnessCommit=$pin.commit;
      harnessManifestSha256=(Get-FileHash out/validation/repository/payload.json -Algorithm SHA256).Hash.ToLowerInvariant();
      version=$identity.version;tag=$identity.tag;isoName=[IO.Path]::GetFileName($DolphinIso);
      isoSha256=(Get-FileHash -LiteralPath $DolphinIso -Algorithm SHA256).Hash.ToLowerInvariant();
      onlineMode=$DolphinOnlineScenario;selectedCardSlot=$Slot;fixtureRunId=$Run}
}

function RunDolphinTarget([string]$Origin){
    if($env:GITHUB_ACTIONS -cne 'true' -or !$PublicTunnel){throw 'Actual public Dolphin qualification runs only on the independent GitHub runner'}
    $guest=$DolphinOnlineScenario -ne 'owner'
    $target=if($guest){if($DolphinGuestOutputRoot){$DolphinGuestOutputRoot}else{"out/online-dolphin-$DolphinOnlineScenario-$DolphinGuestCardSlot/"+[Guid]::NewGuid().ToString('N')}}else{'out/online-dolphin'}
    $fixture="$target/fixture";$emulator="$target/emulator"
    if($guest){
        $pattern='^out/online-dolphin-'+[regex]::Escape($DolphinOnlineScenario+'-'+$DolphinGuestCardSlot)+'/[a-f0-9]{32}$'
        if($target -cnotmatch $pattern){throw 'Guest output must be an explicit fresh case/GUID path'}
        $probe=[IO.Path]::GetFullPath((Join-Path $serverRoot $target))
        while($probe -and $probe -cne $serverRoot){
            if((Test-Path -LiteralPath $probe) -and ((Get-Item -LiteralPath $probe -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Guest output contains a link'}
            $probe=Split-Path $probe -Parent
        }
        if(Test-Path -LiteralPath $target){throw 'A guest target attempt cannot be reused'}
    }elseif(Test-Path -LiteralPath $target){
        $owned=[IO.Path]::GetFullPath((Join-Path $serverRoot $target))
        $expected=Join-Path ([IO.Path]::GetFullPath($serverRoot)) 'out/online-dolphin'
        if($owned -cne $expected -or (Get-Item -LiteralPath $owned -Force).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'Unexpected owner target cleanup path'}
        Remove-Item -LiteralPath $owned -Recurse -Force
    }
    New-Item -ItemType Directory -Force -Path $target,$fixture,$emulator|Out-Null
    $taskUid=(& id -u).Trim();$taskGid=(& id -g).Trim()
    docker run --rm --user "${taskUid}:${taskGid}" --mount "type=bind,src=$serverRoot,dst=/work" -w /work animaltown-dolphin-test python3 tools/dolphin_network.py --probe ([Uri]$Origin).DnsSafeHost
    if($LASTEXITCODE){throw 'The configured Dolphin DNS resolver is unreachable from the emulator container'}
    $template='out/jobs/template/MemoryCardA.USA.raw'
    if(!(Test-Path -LiteralPath $template)){
        docker run --rm --init --shm-size=512m --user "${taskUid}:${taskGid}" --mount "type=bind,src=$serverRoot,dst=/work" -w /work animaltown-dolphin-test python3 tools/iso-smoke.py $DolphinIso out/jobs/template --jobs template --season summer --dsp-hle --component-cable
        if($LASTEXITCODE){throw 'Dolphin target template failed'}
    }
    # The preceding public suite shares this address and can leave fewer
    # permits than a three-card import needs. Retain the database and tunnel,
    # but give this independent target fixture a fresh, fully enabled limiter.
    RestartBackend 'Dolphin target backend did not become ready'
    if($DolphinPeopleCapture){
        dotnet run --project tests/AnimalTown.OnlineChecks -c Release -- --people-observer-db-checks
        if($LASTEXITCODE){throw 'People capture observer database checks failed'}
    }
    $fixtureArguments=if($guest){@('--dolphin-guest-fixture',$Origin,$fixture,$DolphinGuestCardSlot)}else{@('--dolphin-fixture',$Origin,$fixture)}
    if($DolphinPeopleCapture){$fixtureArguments+=@('--people-capture')}
    $client=Start-Process dotnet -ArgumentList (@('run','--project','tests/AnimalTown.OnlineChecks','-c','Release','--')+$fixtureArguments) -PassThru -RedirectStandardOutput "$target/fixture.log" -RedirectStandardError "$target/fixture-error.log"
    try{
        $deadline=[DateTime]::UtcNow.AddMinutes(3)
        while(!(Test-Path "$fixture/status.json")){
            if($client.HasExited -or [DateTime]::UtcNow -gt $deadline){throw 'Private Dolphin fixture did not initialize'}
            Start-Sleep -Milliseconds 250
        }
        $selectedSlot=if($guest){$DolphinGuestCardSlot}else{'A'}
        $preferences=if($guest){@('--resource-target')}else{@()}
        python3 tools/profile-card-fixture.py $template "$fixture/card" "$emulator/MemoryCard$selectedSlot.USA.raw" --online-target @preferences
        if($LASTEXITCODE){throw 'Private Dolphin fixture card failed'}
        $onlineArguments=@('--online-play','--online-play-fixture',$fixture)
        if($DolphinPeopleCapture){$onlineArguments+=@('--online-people')}
        if($guest){
            $otherSlot=if($selectedSlot -eq 'A'){'B'}else{'A'}
            python3 tools/profile-card-fixture.py $template "$fixture/other-card" "$emulator/MemoryCard$otherSlot.USA.raw"
            if($LASTEXITCODE){throw 'Unselected Dolphin fixture card failed'}
            $onlineArguments+=@('--online-play-mode',$DolphinOnlineScenario,'--online-play-card-slot',$selectedSlot)
            $public=Get-Content "$fixture/fixture-public.json" -Raw|ConvertFrom-Json
            $frozenBuild=GuestBuildContext $public.run_id $selectedSlot
            $buildReceipt="$target/online-play-build.json"
            $frozenBuild|ConvertTo-Json|Set-Content -LiteralPath $buildReceipt
            $onlineArguments+=@('--online-play-build-receipt',$buildReceipt)
        }
        docker run --rm --init --cap-add=SYS_PTRACE --shm-size=512m --user "${taskUid}:${taskGid}" -e GITHUB_ACTIONS --mount "type=bind,src=$serverRoot,dst=/work" -w /work animaltown-dolphin-test python3 tools/iso-smoke.py $DolphinIso $emulator @onlineArguments --dsp-hle --component-cable
        if($LASTEXITCODE){throw 'Actual SDK Dolphin online controls failed'}
        if(!$client.HasExited){$client.WaitForExit(10000)|Out-Null}
        if(!$client.HasExited -or $client.ExitCode){throw 'Dolphin companion fixture failed'}
        if($guest){
            dotnet run --project tests/AnimalTown.OnlineChecks -c Release -- --dolphin-guest-verify "$emulator/private-records" "$emulator/private-other-records" $fixture "$fixture/status.json" "$fixture/card-verification.json"
        }else{dotnet run --project tests/AnimalTown.OnlineChecks -c Release -- --dolphin-verify "$emulator/private-records" "$fixture/status.json"}
        $verificationExitCode=$LASTEXITCODE
        python3 tools/online-play-smoke.py --finalize-report "$emulator/online-play-report.json" "$fixture/card-verification.json" $verificationExitCode
        $reportExitCode=$LASTEXITCODE
        if($verificationExitCode){throw 'Actual Dolphin home card did not verify'}
        if($reportExitCode){throw 'Actual Dolphin qualification report did not verify'}
        if($guest){
            $currentBuild=GuestBuildContext $public.run_id $selectedSlot
            foreach($name in $frozenBuild.Keys){if($currentBuild[$name] -cne $frozenBuild[$name]){throw 'Owning guest build changed during collection'}}
            python3 tools/online-play-smoke.py --write-guest-run $emulator $fixture $buildReceipt
            if($LASTEXITCODE){throw 'Guest original evidence graph did not assemble'}
        }else{
            $identity=Get-Content out/version.json -Raw|ConvertFrom-Json
            @{schema=1;commit=$identity.commit;version=$identity.version;tag=$identity.tag;isoName=[IO.Path]::GetFileName($DolphinIso);isoSha256=(Get-FileHash -LiteralPath $DolphinIso -Algorithm SHA256).Hash.ToLowerInvariant();onlineMode=$DolphinOnlineScenario;selectedCardSlot=$selectedSlot}|ConvertTo-Json|Set-Content "$target/online-play-build.json"
        }
        Copy-Item "$fixture/card-verification.json" "$target/card-verification.json"
        if($guest){Write-Host "Actual console guest $DolphinOnlineScenario on Slot $selectedSlot passed three-human visit, accepted movement, clean exit and independent original-home/both-card verification; physical DOL-015 remains unqualified."}
        else{Write-Host 'Actual GameCube SDK HTTPS/WSS, three humans, movement, chat, reconnect and verified home-card return passed on Dolphin; physical DOL-015 remains unqualified.'}
    }finally{
        [IO.File]::WriteAllText((Join-Path $serverRoot "$fixture/stop"),'stop')
        if(!$client.HasExited){Stop-Process -Id $client.Id}
        # Keep bounded setup diagnostics in the job log as well as artifacts.
        # The fixture prints paths/status codes, never credentials or card data.
        foreach($log in @("$target/fixture.log","$target/fixture-error.log")){
            if(Test-Path -LiteralPath $log){Get-Content -LiteralPath $log -Tail 80|Write-Host}
        }
        # Credentials and raw cards are deliberately excluded from evidence.
        # Resolve each named cleanup target inside this fixture before removal.
        $ownedRoot=[IO.Path]::GetFullPath((Join-Path $serverRoot $target))
        $privateNames=@('fixture/card','emulator/private-records')
        if($guest){$privateNames+=@('fixture/other-card','fixture/initial-home','fixture/initial-other','emulator/private-other-records','emulator/private-inputs','fixture/private-home.json','emulator/MemoryCardA.USA.raw','emulator/MemoryCardB.USA.raw')}
        foreach($relative in $privateNames){
            $private=[IO.Path]::GetFullPath((Join-Path $ownedRoot $relative))
            if(!$private.StartsWith($ownedRoot+[IO.Path]::DirectorySeparatorChar,[StringComparison]::Ordinal)){throw 'Private target cleanup escaped its owned run'}
            Remove-Item -LiteralPath $private -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}
