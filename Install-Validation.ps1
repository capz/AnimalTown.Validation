param([Parameter(Mandatory)][string]$SourceRoot,[switch]$VerifyOnly)
$ErrorActionPreference='Stop'
$harness=(Resolve-Path -LiteralPath $PSScriptRoot).Path
$root=(Resolve-Path -LiteralPath $SourceRoot).Path
$pin=Get-Content -LiteralPath (Join-Path $root 'validation.lock.json') -Raw|ConvertFrom-Json
$revision=(& git -c "safe.directory=$harness" -C $harness rev-parse HEAD).Trim()
if($LASTEXITCODE -or $pin.schema -ne 1 -or $pin.repository -cne 'capz/AnimalTown.Validation' -or $pin.commit -cne $revision){throw 'Validation checkout does not match the source revision pin'}
if(& git -c "safe.directory=$harness" -C $harness status --porcelain --untracked-files=no){throw 'The pinned validation checkout has modified files'}
$manifest=Get-Content -LiteralPath (Join-Path $harness 'payload.json') -Raw|ConvertFrom-Json
if($manifest.schema -ne 1 -or !$manifest.files.Count){throw 'Invalid validation payload manifest'}
$tracked=[Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
foreach($path in (& git -c "safe.directory=$root" -C $root ls-files)){[void]$tracked.Add($path)}
$paths=[Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
$operations=foreach($entry in $manifest.files){
    $path=[string]$entry.path
    if($path -cnotmatch '^(tests/|tools/|build/|docs/performance/)[A-Za-z0-9_./-]+$' -or $path.Split('/') -contains '..' -or $path.Split('/') -contains '.' -or !$paths.Add($path) -or $entry.sha256 -cnotmatch '^[a-f0-9]{64}$'){throw 'Unsafe or duplicate validation payload path'}
    if($tracked.Contains($path)){throw "Validation must not overwrite tracked source: $path"}
    $from=Join-Path $harness ('payload/'+$path)
    if((Get-FileHash -LiteralPath $from -Algorithm SHA256).Hash.ToLowerInvariant() -cne $entry.sha256){throw "Validation payload checksum mismatch: $path"}
    $to=Join-Path $root $path
    $cursor=$to
    while($cursor -and $cursor -ne $root){
        if((Test-Path -LiteralPath $cursor) -and ((Get-Item -Force -LiteralPath $cursor).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw "Validation destination contains a link: $path"}
        $cursor=Split-Path $cursor -Parent
    }
    [pscustomobject]@{From=$from;To=$to;Path=$path;Hash=$entry.sha256}
}
$ignored=@(for($at=0;$at -lt $operations.Count;$at+=64){
    $batch=@($operations[$at..([Math]::Min($at+63,$operations.Count-1))].Path)
    & git -c "safe.directory=$root" -C $root check-ignore -- @batch
})
if($ignored.Count -ne $operations.Count){throw "Every materialized validation path must be ignored by the source repository (expected $($operations.Count), found $($ignored.Count))"}
foreach($operation in $operations){
    if($VerifyOnly){
        if(!(Test-Path -LiteralPath $operation.To -PathType Leaf) -or (Get-FileHash -LiteralPath $operation.To -Algorithm SHA256).Hash.ToLowerInvariant() -cne $operation.Hash){throw "Installed validation file changed or is missing: $($operation.Path)"}
    }else{
        New-Item -ItemType Directory -Force -Path (Split-Path $operation.To -Parent)|Out-Null
        Copy-Item -LiteralPath $operation.From -Destination $operation.To -Force
    }
}
$sourceCommit=(& git -c "safe.directory=$root" -C $root rev-parse HEAD).Trim()
if($LASTEXITCODE -or $sourceCommit -cnotmatch '^[0-9a-f]{40}$'){throw 'Cannot determine validation source commit'}
$receipt=Join-Path $root 'out/validation/validation-harness.json'
if($VerifyOnly){
    $saved=Get-Content -LiteralPath $receipt -Raw|ConvertFrom-Json
    if($saved.sourceCommit -cne $sourceCommit -or $saved.validationCommit -cne $revision){throw 'Installed validation receipt belongs to another candidate'}
}else{
    New-Item -ItemType Directory -Force -Path (Split-Path $receipt -Parent)|Out-Null
    [IO.File]::WriteAllText($receipt,([ordered]@{schema=1;sourceCommit=$sourceCommit;validationRepository=$pin.repository;validationCommit=$revision;files=$operations.Count}|ConvertTo-Json)+"`n")
}
Write-Host "Validation $revision for $sourceCommit ($($operations.Count) files verified)"
