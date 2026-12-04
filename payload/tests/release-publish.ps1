$ErrorActionPreference='Stop'
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot '../tools/publish-release.ps1'),[ref]$tokens,[ref]$errors)
if($errors){throw 'Publisher syntax is invalid'}
foreach($name in @('InvokeGh','Read-ReleaseMetadata','Assert-BinaryArchive','Assert-ReleaseVersionMetadata','Assert-ReleaseAsset','Assert-ReleaseAssetSet','Copy-DaylightEvidence','Copy-VideoEvidence','Copy-VillagerVisualEvidence','Copy-WinterMemoryEvidence','Copy-JobEvidence','Copy-OnlineEvidence','Get-ReleaseNotes','Get-PreparedReleaseReceipt','Assert-PreparedRelease')){
    $function=$ast.Find({param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $name},$true)
    . ([scriptblock]::Create($function.Extent.Text))
}
$Repository='capz/AnimalTown';$Gh='Invoke-MockGh';$calls=[Collections.Generic.List[string]]::new()
$apiUrl='https://api.github.com/repos/capz/AnimalTown/releases/12345'
$response='{"draft":true,"assets":[]}'
function Invoke-MockGh {
    $calls.Add(($args -join '|'));$global:LASTEXITCODE=0
    if($args[0] -eq 'release'){return $apiUrl}
    if($args[0] -eq 'api' -and $args[1] -ceq $apiUrl){return $response}
    throw 'Unexpected GitHub command'
}
# These existing metadata/asset unit checks isolate their GitHub formatter.
# Full acceptance and pre-GitHub failure paths run in resource-release-publish.py.
function Assert-ResourceReleaseBytes {}
$checks=0
function Assert($condition,[string]$message){$script:checks++;if(!$condition){throw $message}}
function Reject([scriptblock]$action,[string]$message){$refused=$false;try{& $action}catch{$refused=$true};Assert $refused $message}
$names=@('AnimalTown-1.2.3.nkit.iso','AnimalTown-1.2.3-depot.zip','AnimalTown-server-1.2.3.zip','AnimalTown-tools-1.2.3.zip','update.json')
function Release([string[]]$Names){return [pscustomobject]@{assets=@($Names | ForEach-Object {[pscustomobject]@{name=$_}})}}
Assert-ReleaseAssetSet (Release $names) $names
Assert-ReleaseAssetSet (Release $names[0..3]) $names -AllowMissingUpdateFeed
Reject {Assert-ReleaseAssetSet (Release $names[0..3]) $names} 'New releases must include the compact update feed'
Reject {Assert-ReleaseAssetSet (Release $names[1..4]) $names -AllowMissingUpdateFeed} 'Feed restoration must not excuse a missing ISO'
Reject {Assert-ReleaseAssetSet (Release ($names+@('version.json'))) $names} 'Other loose JSON remains forbidden'
Reject {Assert-ReleaseAssetSet (Release ($names+@('AnimalTown-cliff-kit-1.2.3.zip'))) $names} 'A separate cliff authoring kit must not enter the release asset set'
Reject {Assert-ReleaseAssetSet (Release ($names+@('update.json'))) $names} 'Duplicate update feeds must fail'
foreach($path in @('/release/update.json','AnimalTown-1.2.3.nkit.iso')){Assert-ReleaseAsset $path}
foreach($path in @('version.json','UPDATE.JSON','source.tar.gz','animal-town-updater.dol')){
    Reject {Assert-ReleaseAsset $path} 'The compact update feed is the only non-ZIP/ISO release asset'
}
Assert ((Read-ReleaseMetadata 'v1.2.3+abcdef123456') -ceq $response) 'Draft metadata was not returned'
Assert ($calls[0] -ceq 'release|view|v1.2.3+abcdef123456|--repo|capz/AnimalTown|--json|apiUrl|--jq|.apiUrl') 'Draft must use gh draft-aware lookup'
Assert ($calls[1] -ceq 'api|https://api.github.com/repos/capz/AnimalTown/releases/12345') 'Draft must use its numeric REST URL, not a nonexistent tag endpoint'
foreach($url in @('https://api.github.com/repos/evil/other/releases/12345','https://example.com/repos/capz/AnimalTown/releases/12345','https://api.github.com/repos/capz/AnimalTown/releases/RE_node_id')){
    $apiUrl=$url;Reject {Read-ReleaseMetadata 'v1.2.3'} 'Foreign or GraphQL release URL must fail'
}
$apiUrl='https://api.github.com/repos/capz/AnimalTown/releases/12345'
$response='x'*32769;Reject {Read-ReleaseMetadata 'v1.2.3'} 'Oversized metadata must fail before publication'
$response=[string][char]0xE9;$response=$response*16385;Reject {Read-ReleaseMetadata 'v1.2.3'} 'Metadata budget must count UTF-8 bytes'
$directory=Join-Path ([IO.Path]::GetTempPath()) ('release-publish-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $directory | Out-Null
try{
    $identity=[pscustomobject]@{schema=2;version='1.2.3';commit=('a'*40);mainCommit=('b'*40);dirty=$false;changes=@([pscustomobject]@{number=112;commit=('c'*40)})}
    $versionPath=Join-Path $directory 'version.json'
    # Equivalent JSON with a different key order must be verified, never rewritten.
    $saved=@{changes=@(@{commit=('c'*40);number=112});dirty=$false;mainCommit=('b'*40);commit=('a'*40);version='1.2.3';schema=2}
    [IO.File]::WriteAllText($versionPath,($saved | ConvertTo-Json -Depth 5)+"`n`n")
    $original=(Get-FileHash -LiteralPath $versionPath).Hash
    Assert-ReleaseVersionMetadata $identity $versionPath
    Assert ((Get-FileHash -LiteralPath $versionPath).Hash -ceq $original) 'Publication must retain embedded version metadata byte-for-byte'
    foreach($field in @('commit','mainCommit','version','dirty')){
        $changed=$saved.Clone();$changed[$field]=if($field -eq 'dirty'){$true}else{'wrong'}
        [IO.File]::WriteAllText($versionPath,($changed | ConvertTo-Json -Depth 5))
        Reject {Assert-ReleaseVersionMetadata $identity $versionPath} "Stale built identity must fail: $field"
    }
    $changed=$saved.Clone();$changed.changes=@(@{number=113;commit=('d'*40)})
    [IO.File]::WriteAllText($versionPath,($changed | ConvertTo-Json -Depth 5))
    Reject {Assert-ReleaseVersionMetadata $identity $versionPath} 'Changed integration history must fail'
    $identity|Add-Member -NotePropertyName summary -NotePropertyValue 'See the latest changes.'
    $identity|Add-Member -NotePropertyName requestSummaries -NotePropertyValue @([pscustomobject]@{id='latest';lines=@($identity.summary,'First detail.','Second detail.','Third detail.')})
    $saved.summary=$identity.summary;$saved.requestSummaries=@([ordered]@{lines=$identity.requestSummaries[0].lines;id='latest'})
    [IO.File]::WriteAllText($versionPath,($saved | ConvertTo-Json -Depth 5))
    Assert-ReleaseVersionMetadata $identity $versionPath
    $saved.requestSummaries[0].lines=@($identity.summary,'Different detail.','Second detail.','Third detail.')
    [IO.File]::WriteAllText($versionPath,($saved | ConvertTo-Json -Depth 5))
    Reject {Assert-ReleaseVersionMetadata $identity $versionPath} 'Changed request details must fail publication'
    $notes=Get-ReleaseNotes $identity
    Assert ($notes.Contains("## What's new`n`nSee the latest changes.`n`n") -and [Text.Encoding]::UTF8.GetByteCount($notes) -le 1024) 'Release notes carry the bounded updater section'
    $identity.summary=''
    Assert (!(Get-ReleaseNotes $identity).Contains("## What's new")) 'Older identities omit an empty updater section'
    foreach($name in @('program.dll','source.cs','provision.py','model.glb','source.tar.gz','source.zip')){
        $zip=Join-Path $directory 'fixture.zip'
        $archive=[IO.Compression.ZipFile]::Open($zip,[IO.Compression.ZipArchiveMode]::Create)
        try{$stream=$archive.CreateEntry($name).Open();$stream.Dispose()}finally{$archive.Dispose()}
        if($name -eq 'program.dll'){Assert-BinaryArchive $zip;Assert $true 'Compiled output allowed'}
        else{Reject {Assert-BinaryArchive $zip} "Source file must fail: $name"}
        Remove-Item -LiteralPath $zip
    }
    $capture=Join-Path $directory 'daylight';$reports=Join-Path $directory 'reports'
    New-Item -ItemType Directory -Path $capture,$reports|Out-Null
    Copy-DaylightEvidence $capture $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)
    $preparedFiles=@((Join-Path $directory 'prepared.iso'),(Join-Path $directory 'prepared.zip'))
    foreach($file in $preparedFiles){[IO.File]::WriteAllText($file,'built bytes')}
    $receiptPath=Join-Path $directory 'prepared-release.json'
    Reject {Assert-PreparedRelease $identity $preparedFiles $receiptPath} 'Publication requires a prepared package receipt'
    $receipt=Get-PreparedReleaseReceipt $identity $preparedFiles
    [IO.File]::WriteAllText($receiptPath,(ConvertTo-Json -InputObject $receipt -Depth 4))
    Assert-PreparedRelease $identity $preparedFiles $receiptPath
    Assert $true 'Release accepts the exact files that Build prepared'
    [IO.File]::AppendAllText($preparedFiles[1],'unexpected bytes')
    Reject {Assert-PreparedRelease $identity $preparedFiles $receiptPath} 'Publication refuses a modified build asset'

    Assert (@(Get-ChildItem $reports).Count -eq 0) 'Unselected daylight captures remain optional'
    $evidence=@{schema=1;commit=('a'*40);version='1.2.3';tag='v1.2.3';isoName='AnimalTown-1.2.3.nkit.iso';isoSha256=('b'*64)}
    $build=Join-Path $capture 'daylight-build.json';$evidence|ConvertTo-Json|Set-Content $build
    foreach($entry in ([ordered]@{noon='12:00';dawn='06:30';dusk='18:00';night='20:00'}).GetEnumerator()){
        $folder=Join-Path $capture $entry.Key;New-Item -ItemType Directory -Path $folder|Out-Null
        @{passed=$true;requested_clock=$entry.Value}|ConvertTo-Json|Set-Content (Join-Path $folder 'daylight-report.json')
        foreach($shot in @('a','b')){[IO.File]::WriteAllBytes((Join-Path $folder "daylight-$shot.png"),[byte[]]@(137,80,78,71,13,10,26,10))}
    }
    Copy-DaylightEvidence $capture $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)
    Assert (@(Get-ChildItem $reports).Count -eq 13) 'All four phase reports/screenshots and their source identity are included in release reports'
    Reject {Copy-DaylightEvidence $capture $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('c'*64)} 'Captures from another ISO must not ship'
    @{passed=$false;requested_clock='20:00'}|ConvertTo-Json|Set-Content (Join-Path $capture 'night/daylight-report.json')
    Reject {Copy-DaylightEvidence $capture $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)} 'Failed night captures must not ship'
    @{passed=$true;requested_clock='12:00'}|ConvertTo-Json|Set-Content (Join-Path $capture 'night/daylight-report.json')
    Reject {Copy-DaylightEvidence $capture $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)} 'A mislabeled phase must not ship'
    $visuals=Join-Path $directory 'villager-visuals';New-Item -ItemType Directory -Path $visuals|Out-Null
    $evidence|ConvertTo-Json|Set-Content (Join-Path $visuals 'villager-visuals-build.json')
    $swaps=@(6..21|ForEach-Object{@{actor=0;appearance=$_}})+@(@{actor=1;appearance=6})
    $visualReport=@{scenario='villager-visuals';passed=$true;committed_records_unchanged=$true;swaps=$swaps}
    $visualReport|ConvertTo-Json -Depth 4|Set-Content (Join-Path $visuals 'villager-visuals-report.json')
    foreach($swap in $swaps){foreach($stage in @('selected','applied','world')){
        [IO.File]::WriteAllBytes((Join-Path $visuals "visuals-$stage-$($swap.actor)-$($swap.appearance).png"),[byte[]]@(137,80,78,71,13,10,26,10))
    }}
    Copy-VillagerVisualEvidence $visuals $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64) 22
    Assert (@(Get-ChildItem (Join-Path $reports 'scenarios/villager-visuals') -File).Count -eq 53) 'All sixteen additional appearances, NPC swap, unchanged-save report and exact build identity ship together'
    $visualReport.swaps=@($swaps|Where-Object{$_.appearance -lt 18})
    $visualReport|ConvertTo-Json -Depth 4|Set-Content (Join-Path $visuals 'villager-visuals-report.json')
    Reject {Copy-VillagerVisualEvidence $visuals $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64) 22} 'Old reports cannot omit the four newest additions'
    $visualReport.swaps=@($swaps|ForEach-Object{if($_.appearance -eq 21){@{actor=0;appearance=20}}else{$_}})
    $visualReport|ConvertTo-Json -Depth 4|Set-Content (Join-Path $visuals 'villager-visuals-report.json')
    Reject {Copy-VillagerVisualEvidence $visuals $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64) 22} 'A duplicated wolf capture cannot stand in for the horse'
    $visualReport.swaps=$swaps
    $visualReport|ConvertTo-Json -Depth 4|Set-Content (Join-Path $visuals 'villager-visuals-report.json')
    Reject {Copy-VillagerVisualEvidence $visuals $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('c'*64) 22} 'Stale visual captures from another executable must not ship'
    $visualReport.committed_records_unchanged=$false
    $visualReport|ConvertTo-Json -Depth 4|Set-Content (Join-Path $visuals 'villager-visuals-report.json')
    Reject {Copy-VillagerVisualEvidence $visuals $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64) 22} 'Visual evidence that changed committed records must not ship'
    $winter=Join-Path $directory 'winter';New-Item -ItemType Directory -Path $winter|Out-Null
    $evidence|ConvertTo-Json|Set-Content (Join-Path $winter 'winter-memory-build.json')
    $samples=@(foreach($cycle in 0..2){foreach($state in @('on','off','restored')){
        $enabled=if($state -eq 'off'){0}else{1};$bytes=36864*$enabled
        @{enabled=$enabled;winter=1;cloud_bytes=$bytes;before_free=(5000000-36864*(1-$enabled));after_free=5000000;libc_free=4000000;arena_free=1000000;stage="clouds-$state-$cycle"}
    }})
    $winterReport=@{passed=$true;season='winter';cloud_storage_bytes=36864;sampled_minimum_free_bytes=4000000;samples=$samples}
    $winterReport|ConvertTo-Json -Depth 5|Set-Content (Join-Path $winter 'winter-memory.json')
    foreach($sample in $samples){[IO.File]::WriteAllBytes((Join-Path $winter ('winter-'+$sample.stage+'.png')),[byte[]]@(137,80,78,71,13,10,26,10))}
    Copy-WinterMemoryEvidence $winter $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)
    Assert (@(Get-ChildItem (Join-Path $reports 'scenarios/winter-memory') -File).Count -eq 11) 'Winter memory measurements, nine paired-state captures and exact tested identity ship together'
    Reject {Copy-WinterMemoryEvidence $winter $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('c'*64)} 'Memory measurements from another executable cannot ship'
    $winterReport.samples=@($samples[0..7])+@($samples[7])
    $winterReport|ConvertTo-Json -Depth 5|Set-Content (Join-Path $winter 'winter-memory.json')
    Reject {Copy-WinterMemoryEvidence $winter $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)} 'Nine rows with a duplicated stage cannot replace a missing winter capture'
    $winterReport.samples=@($samples[0..7])
    $winterReport|ConvertTo-Json -Depth 5|Set-Content (Join-Path $winter 'winter-memory.json')
    Reject {Copy-WinterMemoryEvidence $winter $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)} 'An incomplete winter toggle cycle cannot ship'
    $winterReport.samples=$samples;$samples[1].enabled=1;$samples[1].cloud_bytes=36864
    $winterReport|ConvertTo-Json -Depth 5|Set-Content (Join-Path $winter 'winter-memory.json')
    Reject {Copy-WinterMemoryEvidence $winter $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)} 'A cloud-off capture cannot report enabled cloud storage'
    $samples[1].enabled=0;$samples[1].cloud_bytes=0;$samples[0].enabled=$true
    $winterReport|ConvertTo-Json -Depth 5|Set-Content (Join-Path $winter 'winter-memory.json')
    Reject {Copy-WinterMemoryEvidence $winter $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)} 'Winter resource state must retain the actual numeric producer field'
    $samples[0].enabled=1
    $samples[1].before_free=5000000
    $winterReport|ConvertTo-Json -Depth 5|Set-Content (Join-Path $winter 'winter-memory.json')
    Reject {Copy-WinterMemoryEvidence $winter $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)} 'Cloud-off evidence must demonstrate physical allocator reclamation'
    $video=Join-Path $directory 'video';$videoReports=Join-Path $directory 'video-reports'
    New-Item -ItemType Directory -Path $video,$videoReports|Out-Null
    foreach($group in @('smoothing','options','unsupported')){New-Item -ItemType Directory -Path (Join-Path $video $group)|Out-Null}
    $evidence|ConvertTo-Json|Set-Content (Join-Path $video 'video-options-build.json')
    @{passed=$true;restoredAfterRestart=$true;townUnchanged=$true}|ConvertTo-Json|Set-Content (Join-Path $video 'smoothing/aa-option.json')
    foreach($name in @('options/title-options.json','options/title-options-load.json','unsupported/title-options-unsupported.json')){
        '{"passed":true}'|Set-Content (Join-Path $video $name)
    }
    foreach($name in @('smoothing/aa-initial-home.png','smoothing/aa-menu-on.png','smoothing/aa-menu-off.png','smoothing/aa-menu-restored.png','smoothing/aa-576p-rejected.png','options/options-restored.png','options/options-delete-default.png','unsupported/options-unsupported.png')){
        [IO.File]::WriteAllBytes((Join-Path $video $name),[byte[]]@(137,80,78,71,13,10,26,10))
    }
    Copy-VideoEvidence $video $videoReports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)
    Assert (@(Get-ChildItem $videoReports -File).Count -eq 13) 'Video reports, screenshots and build identity are copied together'
    # Exercise the real publisher output through the actual bundle writer.
    $videoZip=Join-Path $directory 'video-depot.zip';$runtimeBytes=[Text.Encoding]::UTF8.GetBytes('compiled fixture executable')
    $runtimeHash=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($runtimeBytes)).ToLowerInvariant()
    $appManifest=@{Schema=1;Profile='sd-app';Commit=('a'*40);Version='1.2.3';Files=@{'default.dol'=$runtimeHash}}
    $archive=[IO.Compression.ZipFile]::Open($videoZip,[IO.Compression.ZipArchiveMode]::Create)
    try{
        $stream=$archive.CreateEntry('apps/animaltown/default.dol').Open();try{$stream.Write($runtimeBytes)}finally{$stream.Dispose()}
        $stream=$archive.CreateEntry('apps/animaltown/depot-package.json').Open();try{$stream.Write([Text.Encoding]::UTF8.GetBytes(($appManifest|ConvertTo-Json -Depth 4)))}finally{$stream.Dispose()}
    }finally{$archive.Dispose()}
    & python3 (Join-Path $PSScriptRoot '../tools/release-bundle.py') attach $videoZip $videoReports
    Assert ($LASTEXITCODE -eq 0) 'The release bundle must accept every file emitted by the video publisher'
    & python3 (Join-Path $PSScriptRoot '../tools/release-bundle.py') verify $videoZip
    Assert ($LASTEXITCODE -eq 0) 'Video evidence bundle hashes and unchanged app payload verify'
    & python3 (Join-Path $PSScriptRoot '../tools/release-bundle.py') attach $videoZip $reports
    Assert ($LASTEXITCODE -eq 0) 'The bundle must accept the actual winter publisher paths with existing scenario evidence'
    & python3 (Join-Path $PSScriptRoot '../tools/release-bundle.py') verify $videoZip
    Assert ($LASTEXITCODE -eq 0) 'Winter evidence attachment preserves hashes and the immutable app payload'
    Reject {Copy-VideoEvidence $video $videoReports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('c'*64)} 'Video evidence from another ISO must not ship'
    @{passed=$false;restoredAfterRestart=$true;townUnchanged=$true}|ConvertTo-Json|Set-Content (Join-Path $video 'smoothing/aa-option.json')
    Reject {Copy-VideoEvidence $video $videoReports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)} 'Failed video checks must not ship'
    $jobs=Join-Path $directory 'jobs';New-Item -ItemType Directory -Path $jobs|Out-Null
    Copy-JobEvidence $jobs $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)
    $evidence|ConvertTo-Json|Set-Content (Join-Path $jobs 'jobs-build.json')
    foreach($mode in @('delivery','mail')){
        $folder=Join-Path $jobs $mode;New-Item -ItemType Directory -Path $folder|Out-Null
        @{scenario='offline-jobs';mode=$mode;controls_completed=$true;screenshots=@("jobs-$mode-result.png")}|ConvertTo-Json|Set-Content (Join-Path $folder 'jobs-report.json')
        @{mode=$mode;passed=$true}|ConvertTo-Json|Set-Content (Join-Path $folder 'jobs-state.json')
        [IO.File]::WriteAllBytes((Join-Path $folder "jobs-$mode-result.png"),[byte[]]@(137,80,78,71,13,10,26,10))
    }
    Copy-JobEvidence $jobs $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)
    Assert (@(Get-ChildItem (Join-Path $reports 'scenarios/jobs') -File).Count -eq 7) 'Job captures, independently verified save state and exact build identity ship together'
    Reject {Copy-JobEvidence $jobs $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('c'*64)} 'Job evidence from another executable image must not ship'
    @{mode='delivery';passed=$false}|ConvertTo-Json|Set-Content (Join-Path $jobs 'delivery/jobs-state.json')
    Reject {Copy-JobEvidence $jobs $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)} 'Screenshots without a completed real saved errand must not ship'
    $review=Join-Path $jobs 'online-review';New-Item -ItemType Directory -Path $review|Out-Null
    $reviewReport=@{scenario='online-review';passed=$true;committed_records_unchanged=$true;current_world_left=$true;review_ui_right=$true;cancelled_before_networking=$true;online_or_physical_transport_qualification=$false;card_sequence_before=2;card_sequence_after=2}
    $reviewReport|ConvertTo-Json|Set-Content (Join-Path $review 'online-review-report.json')
    foreach($name in @('online-review-current-town.png','online-review-camera-inspection.png','online-review-cancelled.png')){
        [IO.File]::WriteAllBytes((Join-Path $review $name),[byte[]]@(137,80,78,71,13,10,26,10))
    }
    $reviewReports=Join-Path $directory 'review-reports'
    Copy-JobEvidence $jobs $reviewReports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64) @('online-review')
    Assert (@(Get-ChildItem (Join-Path $reviewReports 'scenarios/jobs') -File).Count -eq 5) 'A focused review capture ships its three actual views, unchanged-card report and exact ISO identity without requiring unselected job scenarios'
    Reject {Copy-JobEvidence $jobs $reviewReports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('c'*64) @('online-review')} 'Review captures from a different console image must not ship'
    $reviewReport.card_sequence_after=3;$reviewReport|ConvertTo-Json|Set-Content (Join-Path $review 'online-review-report.json')
    Reject {Copy-JobEvidence $jobs $reviewReports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64) @('online-review')} 'Cancelling review must not change the committed card'
    $reviewReport.card_sequence_after=2;$reviewReport.online_or_physical_transport_qualification=$true;$reviewReport|ConvertTo-Json|Set-Content (Join-Path $review 'online-review-report.json')
    Reject {Copy-JobEvidence $jobs $reviewReports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64) @('online-review')} 'A preview cannot claim online or physical transport qualification'
    $online=Join-Path $directory 'online';New-Item -ItemType Directory -Path (Join-Path $online 'emulator') -Force|Out-Null
    $evidence|ConvertTo-Json|Set-Content (Join-Path $online 'online-play-build.json')
    $onlineReport=@{scenario='online-play';physical_hardware=$false;screenshots=@('online-play-three-humans.png')}
    foreach($name in @('passed','sdk_https','sdk_wss','three_humans','remote_actors_drawn','sdk_movement','chat_both_guests','same_endpoint_reconnect','published_and_acknowledged')){$onlineReport[$name]=$true}
    $onlineReport|ConvertTo-Json|Set-Content (Join-Path $online 'emulator/online-play-report.json')
    @{passed=$true;home_identity=$true;private_wallet=$true;ready_journal=$true;acknowledged_fingerprint=$true}|ConvertTo-Json|Set-Content (Join-Path $online 'card-verification.json')
    $matchingSymbols='/usr/lib/debug/.build-id/ee/'+('e'*38)+'.debug'
    $dolphinPackage=@{schema=1;matchingSymbols=$matchingSymbols;headlessVersion='2609b';headlessSha256=('d'*64);headlessBuildId=('e'*40);upstreamCommit=('f'*40);sourceArchiveSha256=('1'*64);packages=@{
        'dolphin-emu'=@{version='2609.b+dfsg-1+b1';sourceVersion='2609.b+dfsg-1'}
        'dolphin-emu-dbgsym'=@{version='2609.b+dfsg-1+b1';sourceVersion='2609.b+dfsg-1'}
    }}
    $dolphinPackagePath=Join-Path $online 'dolphin-package.json'
    $dolphinPackage|ConvertTo-Json -Depth 5|Set-Content $dolphinPackagePath
    [IO.File]::WriteAllBytes((Join-Path $online 'emulator/online-play-three-humans.png'),[byte[]]@(137,80,78,71,13,10,26,10))
    Copy-OnlineEvidence $online $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)
    Assert (@(Get-ChildItem (Join-Path $reports 'scenarios/online') -File).Count -eq 5) 'Actual SDK capture, card verification, emulator provenance and exact image identity ship together'
    $dolphinPackage.matchingSymbols=$false;$dolphinPackage|ConvertTo-Json -Depth 5|Set-Content $dolphinPackagePath
    Reject {Copy-OnlineEvidence $online $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)} 'Unmatched emulator symbols must not qualify a release'
    $dolphinPackage.matchingSymbols=$matchingSymbols;$dolphinPackage.packages.'dolphin-emu-dbgsym'.version='other-revision';$dolphinPackage|ConvertTo-Json -Depth 5|Set-Content $dolphinPackagePath
    Reject {Copy-OnlineEvidence $online $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)} 'Emulator symbols from another package revision must fail'
    $dolphinPackage.packages.'dolphin-emu-dbgsym'.version='2609.b+dfsg-1+b1';$dolphinPackage|ConvertTo-Json -Depth 5|Set-Content $dolphinPackagePath
    Move-Item -LiteralPath $dolphinPackagePath -Destination ($dolphinPackagePath+'.saved')
    Reject {Copy-OnlineEvidence $online $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)} 'Missing emulator identity must not qualify a release'
    Move-Item -LiteralPath ($dolphinPackagePath+'.saved') -Destination $dolphinPackagePath
    Reject {Copy-OnlineEvidence $online $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('c'*64)} 'Another ISO cannot qualify this release'
    $onlineReport.remote_actors_drawn=$false;$onlineReport|ConvertTo-Json|Set-Content (Join-Path $online 'emulator/online-play-report.json')
    Reject {Copy-OnlineEvidence $online $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)} 'Connected seats cannot qualify remote actors that were never rendered'
    $onlineReport.remote_actors_drawn=$true
    $onlineReport.same_endpoint_reconnect=$false;$onlineReport|ConvertTo-Json|Set-Content (Join-Path $online 'emulator/online-play-report.json')
    Reject {Copy-OnlineEvidence $online $reports ('a'*40) '1.2.3' 'v1.2.3' 'AnimalTown-1.2.3.nkit.iso' ('b'*64)} 'A failed SDK reconnect must prevent online qualification'
}finally{Remove-Item -LiteralPath $directory -Recurse -Force}
Write-Host "$checks release publisher checks passed: compact-feed asset policy, frozen build identity, summaries, draft lookup, response budget and source exclusion"
