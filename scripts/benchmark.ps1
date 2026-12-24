param([Parameter(Mandatory)][string]$Pack,[ValidateSet(20,60)][int]$Count=20,
[ValidateSet('true','false')][string]$Network='true',
[switch]$Bedrock,
[ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9._:-]*$')][string]$Model,
[string]$InfraEnv='D:\StartUp\ClaimIQ-Platform\.env',
[string]$SandboxEnv='D:\StartUp\Starr-Health-Claims-Copilot\.env')
$ErrorActionPreference='Stop'
Set-Location (Join-Path $PSScriptRoot '..')
if ($Bedrock -and $Model) { throw 'Select Bedrock or Ollama, not both' }
$oldModel=$env:CLAIMIQ_OLLAMA_MODEL
$oldClaims=$env:BENCH_CLAIMS
$oldPort=$env:PILOT_PORT
$env:BENCH_CLAIMS=(Resolve-Path (Join-Path $Pack 'claims')).Path
$env:PILOT_PORT='18002'
$project="iqbench-"+[guid]::NewGuid().ToString("N").Substring(0,10)
$flags=@('compose','-p',$project,'--env-file',$SandboxEnv,'--env-file',$InfraEnv,'--env-file','.env.pilot','-f','compose.yaml','-f','compose.pilot.yaml','-f','compose.benchmark.yaml')
$auditMode='baseline'
if ($Bedrock) {
    $flags+=@('-f','compose.bedrock.yaml','-f','compose.bedrock.benchmark.yaml')
    $auditMode='model'
} elseif ($Model) {
    $env:CLAIMIQ_OLLAMA_MODEL=$Model
    $flags+=@('-f','compose.llm.yaml')
    $auditMode='model'
} else {
    $env:CLAIMIQ_OLLAMA_MODEL=''
}
Write-Host "Fresh synthetic test project $project. Network assumption $Network. SOAP lookups enabled."
try {
    docker @flags config --quiet
    if ($LASTEXITCODE) { throw 'Invalid benchmark config' }
    docker @flags up -d --build
    if ($LASTEXITCODE) { throw 'Startup failed' }
    if ($Model) {
        $available=$false
        foreach ($attempt in 1..45) {
            docker @flags exec -T ollama ollama list 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) { $available=$true; break }
            Start-Sleep 2
        }
        if (!$available) { throw 'Local model server unavailable' }
        docker @flags exec -T ollama ollama pull $Model
        if ($LASTEXITCODE) { throw 'Model download failed' }
    }
    if ($Bedrock -or $Model) {
        Write-Host "Loading model and checking grounded policy explanations..."
        Get-Content -Raw deploy/policy_probe.py | docker @flags exec -T policy /app/.venv/bin/python -
        if ($LASTEXITCODE) { throw 'Grounded explanation probe failed' }
    }
    $ready=$false
    foreach ($attempt in 1..60) {
        try {
            $response=Invoke-WebRequest http://127.0.0.1:18080/api/eval/claims -SkipHttpErrorCheck -TimeoutSec 3
            if ($response.StatusCode -eq 405) { $ready=$true; break }
        } catch {}
        Start-Sleep 2
    }
    if (!$ready) { throw 'Portal or eval endpoint unavailable' }
    uv run --project services/document-service --locked python evaluations/benchmark.py "$Pack" --count $Count --network $Network
    if ($LASTEXITCODE) { throw 'Benchmark incomplete. Check failures before proceeding.' }
    Get-Content -Raw deploy/audit_run.py | docker @flags exec -T claims /app/.venv/bin/python - $Count $auditMode
    if ($LASTEXITCODE) { throw 'Assessment validation failed' }
} finally {
    if ($Bedrock) {
        docker @flags rm -s -f policy
    }
    docker @flags stop
    Write-Host "Stopped $project. Volumes retained. Review disk usage before repeating."
    $env:CLAIMIQ_OLLAMA_MODEL=$oldModel
    $env:BENCH_CLAIMS=$oldClaims
    $env:PILOT_PORT=$oldPort
}
