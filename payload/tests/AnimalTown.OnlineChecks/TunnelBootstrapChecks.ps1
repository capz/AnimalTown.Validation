$ErrorActionPreference='Stop'
$production=Join-Path (Split-Path $PSScriptRoot -Parent) 'server-integration.ps1'
$tokens=$null;$parseErrors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile($production,[ref]$tokens,[ref]$parseErrors)
if($parseErrors.Count){throw 'Public tunnel bootstrap must parse before its fixture can run'}
$loops=@($ast.FindAll({param($node) $node -is [Management.Automation.Language.ForStatementAst] -and $node.Extent.Text.StartsWith('for($tunnelAttempt=1;')},$true))
if($loops.Count -ne 1){throw 'Expected exactly one production public-tunnel bootstrap loop'}
# Exercise the real bootstrap with a deterministic clock and fake network tools.
# No tunnel, DNS request, database or account is created by these checks.
$bootstrap=[scriptblock]::Create($loops[0].Extent.Text.Replace('[DateTime]::UtcNow','(Get-TestUtcNow)'))
$temporary=Join-Path ([IO.Path]::GetTempPath()) ('animaltown-tunnel-check-'+[Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path (Join-Path $temporary 'out')|Out-Null
$checks=0
function Check([bool]$Condition,[string]$Message){$script:checks++;if(!$Condition){throw $Message}}
function Get-TestUtcNow {return $script:fixture.Utc}
function Get-Random([int]$Minimum,[int]$Maximum){
    Check ($Minimum -eq 0 -and $Maximum -eq 16) 'Provisioning jitter must stay within its bound'
    return 7
}
function Test-RateLimited {
    $script:fixture.Case -eq 'always-rate-limited' -or
       ($script:fixture.Case -eq 'rate-limit-recovers' -and $script:fixture.Attempts -lt 3)
}
function Start-Sleep([int]$Milliseconds,[int]$Seconds){$script:fixture.Utc=$script:fixture.Utc.AddMilliseconds($Milliseconds+$Seconds*1000)}
function Write-Host { $script:fixture.Diagnostics.Add(($args -join ' ')) }
function docker {
    $script:LASTEXITCODE=0
    switch($args[0]){
        'run'{
            Check ($args -notcontains '--rm') 'An exited tunnel must retain logs until the runner reads them'
            $script:fixture.Attempts++;$script:fixture.Starts.Add($script:fixture.Utc);$script:fixture.LogReads=0;$script:fixture.Registered=$false
            return 'disposable-fake-container'
        }
        'logs'{
            $script:fixture.LogReads++
            if(Test-RateLimited){'ERR quick tunnel provisioning failed with status 429';return}
            if($script:fixture.Case -eq 'exits-early' -and $script:fixture.Attempts -eq 1){'Simulated tunnel registration exited';return}
            $label=if($script:fixture.Attempts -eq 1){'first-tunnel'}else{'second-tunnel'}
            "Visit https://$label.trycloudflare.com"
            if($script:fixture.Case -ne 'never-register' -and $script:fixture.LogReads -ge 3){
                if(!$script:fixture.Registered){$script:fixture.RegisteredAt=$script:fixture.Utc}
                $script:fixture.Registered=$true
                'INF Registered tunnel connection connIndex=0 protocol=http2'
            }
        }
        'inspect'{if((Test-RateLimited) -or ($script:fixture.Case -eq 'exits-early' -and $script:fixture.Attempts -eq 1)){'false'}else{'true'}}
        'rm'{$script:fixture.Stops++}
        default{throw 'Unexpected Docker operation in the isolated bootstrap fixture'}
    }
}
function Invoke-WebRequest([string]$Uri,[int]$TimeoutSec,[switch]$SkipHttpErrorCheck){
    if(!$script:fixture.Registered){$script:fixture.EarlyProbes++}
    else {Check (($script:fixture.Utc-$script:fixture.RegisteredAt).TotalSeconds -ge 2) 'Public DNS must have a settling interval after registration'}
    $script:fixture.Probes++
    $script:fixture.LastUri=$Uri
    if(($script:fixture.Case -eq 'retry-dns' -and $script:fixture.Attempts -eq 1) -or
       ($script:fixture.Case -eq 'delayed-dns' -and $script:fixture.Probes -lt 3)){
        $script:fixture.Utc=$script:fixture.Utc.AddSeconds($TimeoutSec)
        throw [Net.Http.HttpRequestException]::new('Simulated unresolvable new hostname')
    }
    return @{StatusCode=if($script:fixture.Case -eq 'unhealthy'){503}else{200}}
}
try{
    foreach($case in @('retry-dns','never-register','delayed-dns','unhealthy','exits-early','rate-limit-recovers','always-rate-limited')){
        $start=[DateTime]::new(2026,11,27,12,0,0,[DateTimeKind]::Utc)
        $script:fixture=@{Case=$case;Utc=$start;Attempts=0;LogReads=0;Registered=$false;RegisteredAt=$start;Stops=0;Probes=0;EarlyProbes=0;LastUri='';Starts=[Collections.Generic.List[datetime]]::new();Diagnostics=[Collections.Generic.List[string]]::new()}
        $serverRoot=$temporary;$ready=$false;$tunnelContainer=''
        . $bootstrap
        Check ($fixture.EarlyProbes -eq 0) 'A printed hostname must not be probed before a tunnel connection registers'
        Check (($fixture.Utc-$start).TotalSeconds -lt 320) 'Unreachable tunnels must consume only the bounded startup budget'
        if($case -in @('rate-limit-recovers','always-rate-limited')){
            Check ($fixture.Attempts -eq 3) 'Rate limits must have exactly the bounded three attempts'
            Check (($fixture.Starts[1]-$fixture.Starts[0]).TotalSeconds -eq 52) 'First 429 needs the 45 second backoff plus jitter'
            Check (($fixture.Starts[2]-$fixture.Starts[1]).TotalSeconds -eq 97) 'Second 429 needs the 90 second backoff plus jitter'
        }
        switch($case){
            'rate-limit-recovers'{
                Check ($ready -and $fixture.Probes -eq 1 -and $fixture.Stops -eq 2) 'Only probe the healthy third tunnel after two provisioning limits'
            }
            'always-rate-limited'{
                Check (!$ready -and $tunnelRateLimited -and $fixture.Probes -eq 0 -and $fixture.Stops -eq 3) 'A persistent provisioning limit must fail without binding a client'
            }
            'retry-dns'{
                Check ($ready -and $fixture.Attempts -eq 2 -and $fixture.Stops -eq 1) 'An unreachable fresh endpoint must stop before trying a second unbound endpoint'
                Check ($origin -eq 'https://second-tunnel.trycloudflare.com' -and $fixture.LastUri -eq "$origin/health") 'Only the healthy endpoint may be handed to account and card setup'
            }
            'never-register'{Check (!$ready -and $fixture.Probes -eq 0 -and $fixture.Stops -eq 3) 'A tunnel that never registers must fail without public requests or card binding'}
            'delayed-dns'{Check ($ready -and $fixture.Attempts -eq 1 -and $fixture.Stops -eq 0 -and $fixture.Probes -eq 3) 'Temporary DNS propagation must retain the same healthy tunnel'}
            'unhealthy'{Check (!$ready -and $fixture.Stops -eq 3) 'A registered tunnel with an unhealthy origin must still fail qualification'}
            'exits-early'{
                Check ($ready -and $fixture.Attempts -eq 2 -and $fixture.Stops -eq 1 -and ($fixture.Utc-$start).TotalSeconds -lt 12) 'An exited tunnel must be replaced without waiting for its registration deadline'
                Check ((Get-Content -Raw (Join-Path $temporary 'out/online-tunnel-test.log')).Contains('Simulated tunnel registration exited')) 'The exited tunnel log must be saved before removal'
            }
        }
    }
}finally{
    Remove-Item -LiteralPath $temporary -Recurse -Force
}
# Exercise the launcher helpers separately with a controlled status response.
$launcher=Join-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) 'tools/online-poc.ps1'
$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile($launcher,[ref]$null,[ref]$errors)
Check (!$errors.Count) 'Online launcher must parse'
foreach($name in @('Get-NamedTunnelOrigin','Get-ReadyOnlineOrigin')){
    $definition=$ast.Find({param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $name},$true)
    . ([scriptblock]::Create($definition.Extent.Text))
}
Check ((Get-NamedTunnelOrigin ' Game.Example.com ') -ceq 'https://game.example.com') 'The stable origin must match the console hostname format'
foreach($invalid in @('https://game.example.com','game.example.com/path','user@game.example.com','game.example.com:8443','127.0.0.1','-game.example.com',(('a'*60)+'.com'))){
    $rejected=$false
    try{Get-NamedTunnelOrigin $invalid|Out-Null}catch{$rejected=$true}
    Check $rejected 'An invalid or oversized hostname must not be handed to the console'
}
$script:probes=0
$script:healthy=$false
function Start-Sleep([int]$Seconds){}
function Invoke-WebRequest([string]$Uri,[int]$MaximumRedirection,[int]$TimeoutSec,[switch]$SkipHttpErrorCheck){
    $script:probes++
    Check ($Uri -ceq 'https://game.example.com/health' -and !$MaximumRedirection) 'Probe only the configured HTTPS host without following redirects'
    @{StatusCode=200;Content=if($script:healthy){'{"service":"AnimalTown.Server","protocol":1}'}else{'{"service":"another-service","protocol":1}'}}
}
$origin='https://game.example.com'
Check (!(Get-ReadyOnlineOrigin $origin {'Connecting'} 1) -and !$script:probes) 'Wait for named connector registration before probing'
Check (!(Get-ReadyOnlineOrigin $origin {'Registered tunnel connection'} 1) -and $script:probes -eq 1) 'An unrelated health response must not publish the configured origin'
$script:healthy=$true
Check ((Get-ReadyOnlineOrigin $origin {'Registered tunnel connection'} 1) -ceq $origin) 'A registered connector and matching health response publish the stable origin'
[Console]::WriteLine("$checks tunnel bootstrap checks passed: connection registration, delayed DNS, bounded retries and no premature endpoint binding.")
