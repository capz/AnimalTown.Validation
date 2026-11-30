$ErrorActionPreference='Stop'
$production=Join-Path (Split-Path $PSScriptRoot -Parent) 'server-integration.ps1'
$tokens=$null;$parseErrors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile($production,[ref]$tokens,[ref]$parseErrors)
if($parseErrors.Count){throw 'Public tunnel bootstrap must parse before its fixture can run'}
$loops=@($ast.FindAll({param($node) $node -is [Management.Automation.Language.ForStatementAst] -and $node.Extent.Text.StartsWith('for($tunnelAttempt=1;')},$true))
$helpers=@($ast.FindAll({param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ceq 'Stop-PublicTestTunnel'},$true))
$cleanups=@($ast.FindAll({param($node) $node -is [Management.Automation.Language.IfStatementAst] -and $node.Extent.Text.StartsWith('if($tunnelContainer)')},$true))
if($loops.Count -ne 1 -or $helpers.Count -ne 1 -or $cleanups.Count -ne 1){throw 'Expected one production public-tunnel bootstrap, diagnostic helper and final cleanup'}
# Exercise the real bootstrap and its cleanup with a deterministic clock and
# fake network tools. No tunnel, DNS request, database or account is created.
$bootstrap=[scriptblock]::Create($loops[0].Extent.Text.Replace('[DateTime]::UtcNow','(Get-TestUtcNow)'))
$helper=[scriptblock]::Create($helpers[0].Extent.Text)
$cleanup=[scriptblock]::Create($cleanups[0].Extent.Text)
. $helper
$temporary=Join-Path ([IO.Path]::GetTempPath()) ('animaltown-tunnel-check-'+[Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path (Join-Path $temporary 'out')|Out-Null
$checks=0
function Check([bool]$Condition,[string]$Message){$script:checks++;if(!$Condition){throw $Message}}
function Get-TestUtcNow {return $script:fixture.Utc}
function Start-Sleep([int]$Milliseconds,[int]$Seconds){$script:fixture.Utc=$script:fixture.Utc.AddMilliseconds($Milliseconds+$Seconds*1000)}
function Write-Host { $script:fixture.Diagnostics.Add(($args -join ' ')) }
function docker {
    $script:LASTEXITCODE=0
    switch($args[0]){
        'run'{
            Check ('--rm' -notin $args) 'An exited tunnel must remain available until its diagnostics have been captured'
            $nameAt=[array]::IndexOf($args,'--name');$labelAt=[array]::IndexOf($args,'--label')
            Check ($nameAt -ge 0 -and $labelAt -ge 0) 'The fixture must name and label its own tunnel'
            $name=$args[$nameAt+1];$label=$args[$labelAt+1]
            Check ($name -cmatch '^animaltown-public-[a-f0-9]{32}$' -and $label -ceq "org.animaltown.validation-tunnel=$publicTunnelOwner") 'Only a generated, ownership-labelled tunnel may be created'
            $script:fixture.Attempts++;$script:fixture.Current=$name;$script:fixture.Registered=$false
            $exited=($script:fixture.Case -in @('exited','run-failed')) -or ($script:fixture.Case -eq 'retry-exit' -and $script:fixture.Attempts -eq 1)
            $script:fixture.Containers[$name]=@{Owner=$publicTunnelOwner;Running=!$exited;LogReads=0;ExitCode=if($exited){1}else{0}}
            if($script:fixture.Case -eq 'run-failed'){$script:LASTEXITCODE=125;return}
            return $name
        }
        'logs'{
            $name=$args[-1];$tailAt=[array]::IndexOf($args,'--tail')
            Check ($tailAt -ge 0 -and $args[$tailAt+1] -in @(40,200)) 'Tunnel log reads must always have a bounded tail'
            if(!$script:fixture.Containers.ContainsKey($name)){$script:LASTEXITCODE=1;return 'No such container'}
            $current=$script:fixture.Containers[$name];$current.LogReads++
            if($script:fixture.Case -eq 'bootstrap-error' -and $args[$tailAt+1] -eq 200 -and !$script:fixture.Threw){$script:fixture.Threw=$true;throw 'Injected bootstrap observation failure'}
            if(!$current.Running){
                if($args[$tailAt+1] -eq 40){'diagnostic-padding-'+('x'*20000)}
                'ERR fixture tunnel exited before registration; exit-evidence-marker'
                return
            }
            $label=if($script:fixture.Attempts -eq 1){'first-tunnel'}else{'second-tunnel'}
            "Visit https://$label.trycloudflare.com"
            if($script:fixture.Case -ne 'never-register' -and $current.LogReads -ge 3){
                if(!$script:fixture.Registered){$script:fixture.RegisteredAt=$script:fixture.Utc}
                $script:fixture.Registered=$true
                'INF Registered tunnel connection connIndex=0 protocol=http2'
            }
        }
        'inspect'{
            $name=$args[-1]
            if(!$script:fixture.Containers.ContainsKey($name)){$script:LASTEXITCODE=1;return 'No such container'}
            $current=$script:fixture.Containers[$name]
            switch($args[2]){
                '{{index .Config.Labels "org.animaltown.validation-tunnel"}}' {return $current.Owner}
                '{{.State.Running}}' {return $current.Running.ToString().ToLowerInvariant()}
                '{{json .State}}' {return @{Running=$current.Running;ExitCode=$current.ExitCode;Error=''}|ConvertTo-Json -Compress}
                default {throw 'Unexpected public-tunnel inspection'}
            }
        }
        'rm'{
            $name=$args[-1]
            Check ($args.Count -eq 3 -and $args[1] -ceq '--force') 'Cleanup must remove one explicit tunnel, never enumerate containers'
            Check ($script:fixture.Containers.ContainsKey($name) -and $script:fixture.Containers[$name].Owner -ceq $publicTunnelOwner) 'Cleanup must never remove a container belonging to another owner'
            $script:fixture.Containers.Remove($name);$script:fixture.Removals++
        }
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
    foreach($case in @('retry-dns','never-register','delayed-dns','unhealthy','exited','retry-exit','bootstrap-error','run-failed')){
        $start=[DateTime]::new(2026,11,27,12,0,0,[DateTimeKind]::Utc)
        $script:fixture=@{Case=$case;Utc=$start;Attempts=0;Current='';Registered=$false;RegisteredAt=$start;Removals=0;Probes=0;EarlyProbes=0;LastUri='';Threw=$false;Containers=@{};Diagnostics=[Collections.Generic.List[string]]::new()}
        $serverRoot=$temporary;$ready=$false;$tunnelContainer='';$publicTunnelOwner=[Guid]::NewGuid().ToString('N')
        $log=Join-Path $temporary 'out/online-tunnel-test.log';[IO.File]::WriteAllText($log,'')
        $failure=$null
        try{. $bootstrap}catch{$failure=$_}
        $removedDuringBootstrap=$fixture.Removals
        . $cleanup
        if($case -eq 'bootstrap-error'){Check ($failure.Exception.Message -eq 'Injected bootstrap observation failure') 'An unexpected bootstrap error must remain the failure'}
        elseif($case -eq 'run-failed'){Check ($failure.Exception.Message -eq 'Public test tunnel did not start') 'A launch failure must retain its original error'}
        else{Check (!$failure) 'Ordinary bootstrap outcomes must not throw before the qualification assertion'}
        Check ($fixture.EarlyProbes -eq 0) 'A printed hostname must not be probed before a tunnel connection registers'
        Check (($fixture.Utc-$start).TotalSeconds -lt 320) 'Unreachable tunnels must consume only the bounded startup budget'
        Check ($fixture.Containers.Count -eq 0 -and $fixture.Removals -eq $fixture.Attempts) 'Every owned tunnel must be removed on success, retry, early exit and exceptions'
        $saved=[IO.File]::ReadAllText($log)
        Check ($saved.Length -le 36000) 'At most two bounded diagnostic tails and states may be retained'
        switch($case){
            'retry-dns'{
                Check ($ready -and $fixture.Attempts -eq 2 -and $removedDuringBootstrap -eq 1) 'An unreachable fresh endpoint must be removed before trying a second unbound endpoint'
                Check ($origin -eq 'https://second-tunnel.trycloudflare.com' -and $fixture.LastUri -eq "$origin/health") 'Only the healthy endpoint may be handed to account and card setup'
            }
            'never-register'{Check (!$ready -and $fixture.Probes -eq 0 -and $removedDuringBootstrap -eq 2) 'A tunnel that never registers must fail without public requests or card binding'}
            'delayed-dns'{Check ($ready -and $fixture.Attempts -eq 1 -and $removedDuringBootstrap -eq 0 -and $fixture.Probes -eq 3) 'Temporary DNS propagation must retain the same healthy tunnel'}
            'unhealthy'{Check (!$ready -and $removedDuringBootstrap -eq 2) 'A registered tunnel with an unhealthy origin must still fail qualification'}
            'exited'{
                Check (!$ready -and $fixture.Probes -eq 0 -and $fixture.Attempts -eq 2) 'Exited tunnels must not bind an origin or make health probes'
                Check ($saved.Contains('exit-evidence-marker') -and $saved.Contains('"ExitCode":1') -and !$saved.Contains('No such container')) 'The original stderr and exit status must survive early container exit'
                Check (($fixture.Utc-$start).TotalSeconds -lt 2) 'Known exited containers must not consume the full registration wait'
            }
            'retry-exit'{Check ($ready -and $fixture.Attempts -eq 2 -and $saved.Contains('exit-evidence-marker')) 'An exited first tunnel retains its diagnostics before a healthy retry'}
            'bootstrap-error'{Check ($fixture.Attempts -eq 1 -and $fixture.Removals -eq 1) 'Unexpected observation failures still invoke the production final cleanup'}
            'run-failed'{Check ($saved.Contains('exit-evidence-marker') -and $fixture.Removals -eq 1) 'A partly created launch failure retains diagnostics before cleanup'}
        }
    }
    $unowned='animaltown-public-'+[Guid]::NewGuid().ToString('N')
    $fixture.Containers[$unowned]=@{Owner='not-this-fixture';Running=$true;LogReads=0;ExitCode=0}
    $before=$fixture.Removals
    Check (!(Stop-PublicTestTunnel $unowned $publicTunnelOwner)) 'An unowned container must be refused before logs or removal'
    Check ($fixture.Removals -eq $before -and $fixture.Containers.ContainsKey($unowned) -and $fixture.Containers[$unowned].LogReads -eq 0) 'Ownership failure must preserve another container and its private diagnostics'
    $refused=$false;try{Stop-PublicTestTunnel 'other-service' $publicTunnelOwner}catch{$refused=$true}
    Check $refused 'Non-fixture container names must be refused'
}finally{
    $resolved=[IO.Path]::GetFullPath($temporary)
    $tempRoot=[IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd([IO.Path]::DirectorySeparatorChar)+[IO.Path]::DirectorySeparatorChar
    if(!$resolved.StartsWith($tempRoot,[StringComparison]::OrdinalIgnoreCase) -or [IO.Path]::GetFileName($resolved) -notmatch '^animaltown-tunnel-check-[a-f0-9]{32}$'){throw 'Unexpected tunnel fixture cleanup path'}
    Remove-Item -LiteralPath $resolved -Recurse -Force
}
[Console]::WriteLine("$checks tunnel bootstrap checks passed: registration, delayed DNS, bounded retries, retained exit diagnostics and owned-container cleanup.")
