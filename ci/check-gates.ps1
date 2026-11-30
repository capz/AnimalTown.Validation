param([Parameter(Mandatory)][string]$SourceRoot)
$ErrorActionPreference='Stop'
function Gate([string]$Path){
    $text=[IO.File]::ReadAllText($Path)
    $body=[regex]::Match($text,'(?s).*        run: \|\r?\n(.*)$').Groups[1].Value
    if(!$body){throw 'Required gate script was not found'}
    [scriptblock]::Create(($body -replace '(?m)^          ',''))
}
$sourceGate=Gate (Join-Path $SourceRoot '.github/workflows/releases.yml')
$onlineGate=Gate (Join-Path (Split-Path $PSScriptRoot -Parent) '.github/workflows/online.yml')
$checks=0
function Expect([scriptblock]$Gate,$Results,[bool]$Pass){
    $env:RESULTS=$Results|ConvertTo-Json -Depth 8 -Compress
    $accepted=$true;try{& $Gate}catch{$accepted=$false}
    $script:checks++;if($accepted -ne $Pass){throw 'Required gate accepted a failed/skipped candidate or rejected a successful one'}
}
try{
    foreach($fork in @('false','true')){
        $env:FORK=$fork;$required=if($fork -eq 'true'){'fork-tests'}else{'candidate'}
        foreach($state in @('success','failure','cancelled','skipped')){
            $results=@{online=@{result='success'};candidate=@{result='skipped'};'fork-tests'=@{result='skipped'}}
            $results[$required].result=$state
            Expect $sourceGate $results ($state -eq 'success')
        }
    }
    $env:FORK='false'
    Expect $sourceGate @{online=@{result='failure'};candidate=@{result='success'}} $false
    foreach($selected in @('true','false')){
        $good=if($selected -eq 'true'){'success'}else{'skipped'}
        foreach($state in @('success','failure','cancelled','skipped')){
            $results=@{selection=@{result='success';outputs=@{online=$selected}};'shutdown-diagnostics'=@{result=$good};'public-route'=@{result=$state}}
            Expect $onlineGate $results ($state -eq $good)
        }
    }
    Expect $onlineGate @{selection=@{result='cancelled';outputs=@{online='false'}};'shutdown-diagnostics'=@{result='skipped'};'public-route'=@{result='skipped'}} $false
    . (Join-Path $SourceRoot 'tools/validation-plan.ps1')
    $plan=Get-ValidationPlan -ChangedPaths @('validation.lock.json')
    if(!$plan.full -or !$plan.backend -or 'online-play' -notin $plan.emulator){throw 'Harness pin changes must require full validation'}
    Write-Host "$checks failure/cancellation/selection gate checks and harness update selection passed"
}finally{Remove-Item Env:RESULTS,Env:FORK -ErrorAction SilentlyContinue}
