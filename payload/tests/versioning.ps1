$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$false
. (Join-Path $PSScriptRoot '../tools/version.ps1')
$checks=0
function Assert($value,[string]$message){$script:checks++;if(!$value){throw $message}}
function Reject([scriptblock]$action,[string]$message){$rejected=$false;try{& $action|Out-Null}catch{$rejected=$true};Assert $rejected $message}
$repo=Join-Path (Split-Path $PSScriptRoot -Parent) ('out/version-tests/'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $repo|Out-Null
function FixtureGit([string[]]$Arguments){Invoke-VersionGit $repo $Arguments}
function Commit([string]$message){$null=FixtureGit @('-c','commit.gpgsign=false','commit','--allow-empty','-m',$message)}
$null=FixtureGit @('init','-b','main');$null=FixtureGit @('config','user.name','Version checks');$null=FixtureGit @('config','user.email','version-checks@example.invalid');$null=FixtureGit @('config','core.autocrlf','false')
[IO.File]::WriteAllText((Join-Path $repo '.gitignore'),"out/`n")
[IO.File]::WriteAllText((Join-Path $repo 'version.json'),'{"schema":1}')
$null=FixtureGit @('add','.gitignore','version.json');Commit 'Existing main baseline'
$base=FixtureGit @('rev-parse','HEAD')
$config=@{schema=2;major=0;minor=11;patch=10;baseCommit=$base}
function Config {
    [IO.File]::WriteAllText((Join-Path $repo 'version.json'),($config|ConvertTo-Json)+"`n")
    if($script:commitConfig){$null=FixtureGit @('add','version.json');Commit 'Fixture checkpoint configuration'}
}
Config;$null=FixtureGit @('add','version.json');Commit 'Adopt policy'
$merges=@()
function Version([string]$kind='main',[string]$mainRef='main') {Get-BuildVersion $repo -BuildKind $kind -MainRef $mainRef -MergedPullRequests $script:merges}
$a=Version
Assert ($a.version -ceq '0.11.10' -and $a.isMain -and !$a.dirty) 'Adoption freezes the current numeric baseline'
Assert (!$a.canPublish) 'Unmerged direct main commits cannot overwrite a numbered release'
Assert ((Version).version -ceq $a.version) 'Repeated resolution is deterministic'
$empty=Get-BuildVersion $repo -BuildKind branch -MainRef $base
Assert ($empty.policySource -ceq 'migration') 'The adoption PR can introduce the new frozen checkpoint before main has schema 2'
Assert ((Get-BuildVersion $repo -BuildKind branch -MainRef $base).version -ceq $empty.version) 'Empty baseline history round-trips through the offline cache'
Assert (@((Get-Content (Join-Path $repo 'out/version-context.json') -Raw|ConvertFrom-Json).merges).Count -eq 0) 'Empty cached history contains an empty array rather than a null entry'
$null=FixtureGit @('switch','-c','feature')
Commit 'feat!: first implementation';Commit 'fix: supporting fix';Commit 'Unclassified implementation'
$branchBefore=Version 'branch'
Assert ($branchBefore.baseVersion -ceq '0.11.10' -and $branchBefore.version -ceq "0.11.10+$($branchBefore.bb)") 'Branch commits never advance the numeric main version'
Assert ($branchBefore.bb -ceq (FixtureGit @('rev-parse','--short=12','HEAD'))) 'Branch identity uses the actual head SHA'
Assert (!$branchBefore.isMain -and $branchBefore.canPublish) 'Branch artifacts use a unique build-metadata suffix'
$featureCommit=$branchBefore.commit
$null=FixtureGit @('switch','main')
$null=FixtureGit @('-c','commit.gpgsign=false','merge','--no-ff','feature','-m','Merge pull request #101 from feature')
$merge=FixtureGit @('rev-parse','HEAD');$merges+=@{number=101;mergeCommit=$merge}
$b=Version
Assert ($b.version -ceq '0.11.11' -and $b.changes.Count -eq 1 -and $b.canPublish) 'A multi-commit feature PR bumps patch exactly once'
Assert ($b.major -eq 0 -and $b.minor -eq 11) 'Major and minor remain frozen regardless of feature titles'
$null=FixtureGit @('tag',$b.tag)
Assert ((Get-ReleaseAnchor $repo 'HEAD') -ceq 'v0.11.11') 'Hashless main release tags are validation anchors'
Assert (!(Get-ReleaseAnchor $repo 'HEAD^')) 'A rerun excludes its own release anchor'
Commit 'Unclassified direct main change'
Assert ((Version).version -ceq '0.11.11' -and !(Version).canPublish) 'Direct main commits do not masquerade as a merged PR'
# A squash PR has a single integration commit, independent of its title.
Commit 'Document the river (#102)';$squash=FixtureGit @('rev-parse','HEAD');$merges+=@{number=102;mergeCommit=$squash}
Assert ((Version).version -ceq '0.11.12') 'Documentation-only squash PRs also bump patch once'
# GitHub reports the final rebased commit as merge_commit_sha.
Commit 'Rebased implementation one';$rebaseFirst=FixtureGit @('rev-parse','HEAD')
Commit 'Rebased implementation two';$rebaseLast=FixtureGit @('rev-parse','HEAD');$merges+=@{number=103;mergeCommit=$rebaseLast}
Assert ((Version).version -ceq '0.11.13' -and (Version).changes.Count -eq 3) 'A rebased multi-commit PR bumps once at its reported integration boundary'
$null=FixtureGit @('switch','--detach',$rebaseFirst)
Assert ((Version 'main' $rebaseFirst).version -ceq '0.11.12') 'A historical main build excludes PRs integrated later'
$null=FixtureGit @('switch','main')
Reject {Version 'main' $merge} 'Main builds cannot pair another integration snapshot with their checkout'
$null=FixtureGit @('switch','-c','stale-feature',$featureCommit)
$branchAfter=Version 'branch'
Assert ($branchAfter.version -ceq "0.11.13+$($branchBefore.bb)") 'A stale feature branch builds against current main instead of its fork point'
Assert ($branchAfter.commit -ceq $featureCommit -and $branchAfter.mainCommit -ceq $rebaseLast) 'Source and main snapshots are recorded separately'
Assert ((Version 'branch').version -ceq $branchAfter.version) 'The same source/main pair is stable on rebuild'
$null=FixtureGit @('tag',$branchAfter.tag)
Assert ((Get-ReleaseAnchor $repo 'HEAD') -ceq $branchAfter.tag) 'New branch build-metadata tags are recognized'
$legacy="build-$($branchAfter.bb)";$null=FixtureGit @('tag',$legacy)
Assert ((Get-ReleaseAnchor $repo 'HEAD') -in @($legacy,$branchAfter.tag)) 'Legacy build tags remain compatible'
$null=FixtureGit @('tag','v99.99.99.aaaaaaaaaaaa');$null=FixtureGit @('tag','v-not-a-release')
Assert ((Get-ReleaseAnchor $repo 'HEAD') -in @($legacy,$branchAfter.tag)) 'Mismatched hash suffixes and malformed tags are ignored'
Write-VersionMetadata $branchAfter $repo
Assert (!(Version 'branch').dirty) 'Generated version metadata is not a source change'
Assert ((Get-Content (Join-Path $repo 'out/version.json') -Raw|ConvertFrom-Json).mainCommit -ceq $rebaseLast) 'Metadata preserves the pinned main snapshot'
$merges+=@{number=104;mergeCommit=$base}
Assert ((Version 'branch').patch -eq 13) 'Baseline PRs are not counted twice'
$merges+=@{number=101;mergeCommit=$merge}
Reject {Version 'branch'} 'Duplicate PR records cannot inflate the patch'
$merges=$merges[0..2]
$merges+=@{number=0;mergeCommit=$merge};Reject {Version 'branch'} 'Invalid PR identities are rejected';$merges=$merges[0..2]
Reject {Version 'branch' 'missing-main'} 'Missing main history fails instead of falling back to feature history'
$config.patch=99;Config
Assert ((Version 'branch').patch -eq 13 -and (Version 'branch').policySource -ceq 'main') 'Feature-branch configuration edits cannot alter current main version numbers'
$config.patch=10;Config
$null=FixtureGit @('switch','main');$script:commitConfig=$true
$config.baseCommit='ffffffffffffffffffffffffffffffffffffffff';Config
Reject {Version 'branch'} 'Missing baseline fails instead of inventing a version'
$config.baseCommit=$featureCommit;Config
Reject {Version 'branch'} 'A side-branch baseline cannot silently drop integration history'
$config.baseCommit=$base;$config.major=-1;Config
Reject {Version 'branch'} 'Negative version components are rejected'
$config.major=0;$config.patch=1.5;Config
Reject {Version 'branch'} 'Fractional version components are rejected'
$config.patch=[int]::MaxValue;Config
Reject {Version 'branch'} 'Patch overflow is rejected'
$config.patch=10;Config
# Exercise REST normalization/pagination without a network request or credentials.
$null=FixtureGit @('remote','add','origin','https://github.com/example/version-fixture.git')
$script:requests=@();$script:failApi=$false
function Invoke-RestMethod {
    param($Uri,$Headers,$ErrorAction)
    if($script:failApi){throw 'Fixture API unavailable'}
    $script:requests+=@($Uri)
    if($Uri.EndsWith('page=1')){
        $response=@(1..100|ForEach-Object {[pscustomobject]@{number=$_;merged_at='2026-11-10T00:00:00Z';merge_commit_sha=('a'*40);base=@{ref='main'}}})
        $response[98].merged_at=$null;$response[99].base.ref='develop'
        return ,$response
    }
    return ,@([pscustomobject]@{number=101;merged_at='2026-11-10T00:00:00Z';merge_commit_sha=('b'*40);base=@{ref='main'}})
}
$normalized=@(Get-VersionPullRequests $repo)
Assert ($script:requests.Count -eq 2 -and $normalized.Count -eq 99) 'All REST pages are read; closed-unmerged and other-base PRs are excluded'
Assert ($normalized[-1].number -eq 101 -and $normalized[-1].mergeCommit -ceq ('b'*40)) 'GitHub integration boundaries are normalized without title parsing'
$script:failApi=$true;Reject {Get-VersionPullRequests $repo} 'Unavailable GitHub history cannot silently reset the version'
Remove-Item -LiteralPath Function:\Invoke-RestMethod
# Cache the immutable main merge history so build containers need no GitHub token.
$script:apiCalls=0
function Get-VersionPullRequests {param([string]$Root);$script:apiCalls++;return $script:merges}
$c=Get-BuildVersion $repo -BuildKind branch -MainRef main -Refresh
$cached=Get-BuildVersion $repo -BuildKind branch -MainRef main
Assert ($script:apiCalls -eq 1 -and $cached.version -ceq $c.version) 'Matching snapshots reuse cached PR history offline'
$frozen=Get-BuildVersion $repo -BuildKind branch -MainRef main -RequireCachedHistory
Assert ($frozen.version -ceq $cached.version -and $script:apiCalls -eq 1) 'Publication resolves its frozen history without a GitHub request'
$historyPath=Join-Path $repo 'out/version-context.json';$historyBytes=[IO.File]::ReadAllBytes($historyPath)
Remove-Item -LiteralPath $historyPath
Reject {Get-BuildVersion $repo -BuildKind branch -MainRef main -RequireCachedHistory} 'Publication refuses missing history before querying GitHub'
Assert ($script:apiCalls -eq 1) 'A missing publication context cannot fall back to GitHub'
[IO.File]::WriteAllBytes($historyPath,$historyBytes)
# Depot retains version.json exactly. Replay publication in fresh processes:
# matching values must also retain the bytes produced by the console build.
Write-VersionMetadata $c $repo
$metadata=Join-Path $repo 'out/version.json'
$metadataHash=(Get-FileHash -LiteralPath $metadata -Algorithm SHA256).Hash
$rewrite=Join-Path $repo 'out/rewrite-version.ps1'
[IO.File]::WriteAllText($rewrite,@'
param([string]$VersionScript,[string]$Root)
$ErrorActionPreference='Stop'
. $VersionScript
Write-VersionMetadata (Get-BuildVersion $Root -BuildKind branch -MainRef main) $Root
'@)
$versionScript=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../tools/version.ps1')).Path
$pwsh=Join-Path $PSHOME $(if($IsWindows){'pwsh.exe'}else{'pwsh'})
for($attempt=0;$attempt -lt 8;$attempt++){
    & $pwsh -NoLogo -NoProfile -File $rewrite -VersionScript $versionScript -Root $repo
    Assert ($LASTEXITCODE -eq 0) 'Fresh publication process resolves the pinned identity offline'
    Assert ((Get-FileHash -LiteralPath $metadata -Algorithm SHA256).Hash -ceq $metadataHash) 'Fresh publication process preserves byte-exact packaged version metadata'
}
$null=FixtureGit @('switch','main');Commit 'Another integrated PR';$last=FixtureGit @('rev-parse','HEAD');$merges+=@{number=105;mergeCommit=$last}
$d=Get-BuildVersion $repo -BuildKind main -MainRef HEAD
Assert ($d.version -ceq '0.11.14' -and $script:apiCalls -eq 2) 'An advanced main snapshot invalidates cached history'
Assert ((Get-BuildVersion $repo -BuildKind branch -MainRef main).version -ceq "0.11.14+$($d.bb)") 'Detached/branch builds at main SHA still carry build metadata'
$config.patch=11;Config
$updated=Get-BuildVersion $repo -BuildKind main -MainRef HEAD
Assert ($updated.version -ceq '0.11.15' -and $script:apiCalls -eq 3) 'An explicit checkpoint configuration change invalidates cached history'
# Explicit user-requested migration starts at the current numeric main identity.
$config.baseCommit=FixtureGit @('rev-parse','HEAD');$config.minor=11;$config.patch=38;$config.increment='minor';Config
Assert ((Version).version -ceq '0.11.38') 'New checkpoint preserves its numeric baseline before integrations'
Commit 'Minor policy PR integration';$policyMerge=FixtureGit @('rev-parse','HEAD');$merges+=@{number=106;mergeCommit=$policyMerge}
Assert ((Version).version -ceq '0.12.0') 'The policy PR advances minor and resets patch'
Commit 'Next merged PR';$nextMerge=FixtureGit @('rev-parse','HEAD');$merges+=@{number=107;mergeCommit=$nextMerge}
Assert ((Version).version -ceq '0.13.0') 'Every subsequent PR advances minor exactly once'
Assert ((Version 'branch').version -ceq "0.13.0+$((Version).bb)") 'Review builds retain hash suffixes under the minor policy'
Assert ((Version).version -ceq (Version).version) 'Retries do not consume another minor version'
$mergesFile=Join-Path $repo 'out/determinism-merges.json'
[IO.File]::WriteAllText($mergesFile,($merges|ConvertTo-Json -Depth 5))
$versionScript=(Resolve-Path (Join-Path $PSScriptRoot '../tools/version.ps1')).Path
function Quote-Literal([string]$text){return "'"+$text.Replace("'","''")+"'"}
$command='. '+(Quote-Literal $versionScript)+'; Get-BuildVersion '+(Quote-Literal $repo)+' -BuildKind main -MainRef HEAD -MergedPullRequests @(Get-Content -LiteralPath '+(Quote-Literal $mergesFile)+' -Raw | ConvertFrom-Json) | ConvertTo-Json -Depth 5 -Compress'
$encoded=[Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($command))
$serializations=foreach($attempt in 1..12){
    $result=& (Join-Path $PSHOME 'pwsh') -NoLogo -NoProfile -EncodedCommand $encoded
    if($LASTEXITCODE){throw 'Cross-process version fixture failed'}
    $result -join "`n"
}
Assert (@($serializations | Sort-Object -Unique).Count -eq 1) 'Identical source/main snapshots must serialize identically across independent PowerShell processes'
$config.minor=[int]::MaxValue;Config
Reject {Version} 'Minor overflow is rejected'
$config.minor=11;$config.increment='unknown';Config
Reject {Version} 'Unsupported increment policies fail closed'

# Two user requests in one PR make one release paragraph. Notes already on
# main keep their original version, even if a stale branch still carries them.
$null=FixtureGit @('restore','--','version.json')
$null=FixtureGit @('switch','-c','notes-main',$nextMerge)
$old=Version 'main' 'notes-main'
Assert ($old.summary -ceq '' -and $old.requestSummaries.Count -eq 0) 'Old versions load with no summary'
function RequestNote([string]$id,[string]$first){
    [pscustomobject]@{id=$id;lines=@($first,'Scope of the change.','Behavior for players.','Compatibility detail.')}
}
$null=FixtureGit @('switch','-c','notes-feature')
$notesConfig=Get-Content (Join-Path $repo 'version.json') -Raw|ConvertFrom-Json -AsHashtable
$first=RequestNote 'sun-position' 'See local sunrise and sunset.'
$second=RequestNote 'forest-leaves' 'Kick up leaves while walking'
$notesConfig.requestSummaries=@($first,$second)
function Commit-Requests {
    [IO.File]::WriteAllText((Join-Path $repo 'version.json'),($notesConfig|ConvertTo-Json -Depth 5)+"`n")
    $null=FixtureGit @('add','version.json');Commit 'Record request notes'
}
Commit-Requests
$preview=Version 'branch' 'notes-main'
Assert ($preview.baseVersion -ceq $old.version -and $preview.requestSummaries.Count -eq 2 -and $preview.summary -ceq 'See local sunrise and sunset. Kick up leaves while walking.') 'Branch release combines each new request without changing its counter'
Assert ($preview.requestSummaries[0].lines.Count -eq 4 -and $preview.requestSummaries[1].lines.Count -eq 4) 'Generated metadata retains the four source lines for each request'
$null=FixtureGit @('switch','notes-main')
$null=FixtureGit @('-c','commit.gpgsign=false','merge','--no-ff','notes-feature','-m','Integrate two requests')
$introduced=FixtureGit @('rev-parse','HEAD');$merges+=@{number=108;mergeCommit=$introduced}
$published=Version 'main' 'notes-main'
Assert ($published.version -ceq '0.14.0' -and $published.summary -ceq $preview.summary) 'The merged version carries the same summary'
$null=FixtureGit @('switch','notes-feature')
Assert ((Version 'branch' 'notes-main').summary -ceq '') 'A branch does not repeat summaries already integrated on main'
$null=FixtureGit @('switch','notes-main')
$notesConfig.requestSummaries+=@(RequestNote 'save-quit' 'Save and return to the title screen.')
Commit-Requests
$following=FixtureGit @('rev-parse','HEAD');$merges+=@{number=109;mergeCommit=$following}
$published=Version 'main' 'notes-main'
Assert ($published.version -ceq '0.15.0' -and $published.requestSummaries.Count -eq 1 -and $published.summary -ceq 'Save and return to the title screen.') 'Each numbered release includes only its own requests'
$many=@(1..4|ForEach-Object {RequestNote "long-$_" (('A'*88)+'.')})
$short=Get-ReleaseSummary $many
Assert ($short.Length -le 220 -and $short.EndsWith('Plus 2 other changes.') -and $many.Count -eq 4) 'Long collections keep complete sentences and record the omitted count'
$null=FixtureGit @('switch','-c','bad-request-notes')
$notesConfig.requestSummaries=@([pscustomobject]@{id='incomplete';lines=@('Only one line.')})
Commit-Requests
Reject {Version 'branch' 'notes-main'} 'Every request needs exactly four source lines'
$notesConfig.requestSummaries=@($first,$first)
Commit-Requests
Reject {Version 'branch' 'notes-main'} 'A summary ID cannot be repeated'
$notesConfig.requestSummaries=@(RequestNote 'bad-line' "First line`nSecond line.")
Commit-Requests
Reject {Version 'branch' 'notes-main'} 'Control characters cannot reach the updater summary'

. (Join-Path $PSScriptRoot '../tools/update-feed.ps1')
foreach($number in @('0.12.0','0.12.0+abcdef123456')){
    $iso=Join-Path $repo "AnimalTown-$number.nkit.iso";$feed=Join-Path $repo 'update.json'
    [IO.File]::WriteAllBytes($iso,[byte[]]::new(2048))
    Write-UpdateFeed $iso $number 'capz/AnimalTown' $feed
    $manifest=Get-Content $feed -Raw|ConvertFrom-Json
    Assert ($manifest.tag_name -ceq "v$number" -and !$manifest.draft -and $manifest.assets.Count -eq 1) 'Feed identifies one exact published build'
    Assert ($manifest.assets[0].size -eq 2048 -and $manifest.assets[0].digest -ceq ('sha256:'+(Get-FileHash $iso -Algorithm SHA256).Hash.ToLowerInvariant())) 'Feed binds actual ISO bytes'
    Assert ((Get-Item $feed).Length -lt 2048 -and $manifest.assets[0].browser_download_url.Contains([Uri]::EscapeDataString("v$number"))) 'Feed stays bounded and encodes review identities'
}
Reject {Write-UpdateFeed $iso '0.12.0' 'capz/AnimalTown' $feed} 'Feed rejects version/basename disagreement'
Write-Host "Versioning checks passed ($checks cases)."
