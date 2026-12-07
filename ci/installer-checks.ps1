$ErrorActionPreference='Stop'
$harness=Split-Path $PSScriptRoot -Parent
$revision=(& git -C $harness rev-parse HEAD).Trim()
$temporary=Join-Path ([IO.Path]::GetTempPath()) ('animaltown-validation-'+[guid]::NewGuid().ToString('N'))
$checks=0
function Check($value,[string]$message){$script:checks++;if(!$value){throw $message}}
function Refuse([scriptblock]$action,[string]$message){$refused=$false;try{& $action}catch{$refused=$true};Check $refused $message}
try{
    New-Item -ItemType Directory -Force -Path $temporary|Out-Null
    & git -C $temporary init --quiet
    if($LASTEXITCODE){throw 'The isolated installer fixture could not initialize its repository'}
    $actualRoot=(& git -C $temporary rev-parse --show-toplevel).Trim()
    $comparison=if($IsWindows){[StringComparison]::OrdinalIgnoreCase}else{[StringComparison]::Ordinal}
    if($LASTEXITCODE -or ![string]::Equals([IO.Path]::GetFullPath($actualRoot),[IO.Path]::GetFullPath($temporary),$comparison)){
        throw 'The installer fixture resolved outside its own repository'
    }
    & git -C $temporary config user.name 'Validation fixture'
    & git -C $temporary config user.email 'fixture@example.invalid'
    $manifest=Get-Content (Join-Path $harness 'payload.json') -Raw|ConvertFrom-Json
    [IO.File]::WriteAllText((Join-Path $temporary '.gitignore'),"/out/`n"+(($manifest.files.path|ForEach-Object{'/'+$_})-join "`n")+"`n")
    $pin=[ordered]@{schema=1;repository='capz/AnimalTown.Validation';commit=$revision}
    $lock=Join-Path $temporary 'validation.lock.json'
    [IO.File]::WriteAllText($lock,($pin|ConvertTo-Json))
    & git -C $temporary add .gitignore validation.lock.json
    & git -C $temporary commit --quiet -m 'Create isolated installer fixture'
    if($LASTEXITCODE){throw 'Fixture commit failed'}
    & (Join-Path $harness 'Install-Validation.ps1') -SourceRoot $temporary
    & (Join-Path $harness 'Install-Validation.ps1') -SourceRoot $temporary -VerifyOnly
    if($IsLinux -and (Get-Command sudo -ErrorAction SilentlyContinue)){
        # Hosted runners own the checkout; the build container runs as root.
        & sudo --non-interactive (Get-Command pwsh).Source -NoProfile -File (Join-Path $harness 'Install-Validation.ps1') -SourceRoot $temporary -VerifyOnly
        Check ($LASTEXITCODE -eq 0) 'A different build user must verify only the explicitly trusted checkout'
    }
    Check (!(& git -C $temporary status --porcelain)) 'Installing tests must keep source clean'
    $first=$manifest.files[0];$installed=Join-Path $temporary $first.path
    [IO.File]::AppendAllText($installed,'tampered')
    Refuse {& (Join-Path $harness 'Install-Validation.ps1') -SourceRoot $temporary -VerifyOnly} 'Changed installed test bytes must fail verification'
    & (Join-Path $harness 'Install-Validation.ps1') -SourceRoot $temporary
    Check ((Get-FileHash $installed -Algorithm SHA256).Hash.ToLowerInvariant() -ceq $first.sha256) 'Restore must repair modified materialized files'
    & git -C $temporary add --force -- $first.path
    Refuse {& (Join-Path $harness 'Install-Validation.ps1') -SourceRoot $temporary} 'Tracked source must never be overwritten'
    & git -C $temporary reset --quiet HEAD -- $first.path
    $pin.commit='0'*40;[IO.File]::WriteAllText($lock,($pin|ConvertTo-Json))
    Refuse {& (Join-Path $harness 'Install-Validation.ps1') -SourceRoot $temporary} 'Wrong harness revisions must be rejected'
    $pin.commit=$revision;[IO.File]::WriteAllText($lock,($pin|ConvertTo-Json))
    $receiptPath=Join-Path $temporary 'out/validation/validation-harness.json'
    $receipt=Get-Content $receiptPath -Raw|ConvertFrom-Json;$receipt.sourceCommit='0'*40
    [IO.File]::WriteAllText($receiptPath,($receipt|ConvertTo-Json))
    Refuse {& (Join-Path $harness 'Install-Validation.ps1') -SourceRoot $temporary -VerifyOnly} 'A receipt for an older candidate must fail'
    $binary=@($manifest.files|Where-Object path -like '*.bin')[0]
    Check ((Get-FileHash (Join-Path $temporary $binary.path) -Algorithm SHA256).Hash.ToLowerInvariant() -ceq $binary.sha256) 'Binary save fixtures must retain exact bytes'
    Write-Host "$checks validation installer checks passed"
}finally{
    $resolved=[IO.Path]::GetFullPath($temporary)
    $tempRoot=[IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd([IO.Path]::DirectorySeparatorChar)+[IO.Path]::DirectorySeparatorChar
    if(!$resolved.StartsWith($tempRoot,[StringComparison]::OrdinalIgnoreCase) -or [IO.Path]::GetFileName($resolved) -notmatch '^animaltown-validation-[a-f0-9]{32}$'){throw 'Unexpected installer fixture cleanup path'}
    if(Test-Path -LiteralPath $resolved){Remove-Item -LiteralPath $resolved -Recurse -Force}
}
