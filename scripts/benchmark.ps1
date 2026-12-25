param([Parameter(Mandatory)][string]$Pack,[ValidateSet(20,60)][int]$Count=20,
[ValidateSet('true','false')][string]$Network='true',
[switch]$Bedrock,
[ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9._:-]*$')][string]$Model,
[string]$InfraEnv=(Join-Path $PSScriptRoot '../../ClaimIQ-Platform/.env'),
[string]$SandboxEnv=(Join-Path $PSScriptRoot '../.env'),
[switch]$ReuseLocalModels,
[switch]$ModelCheckOnly,
[ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9_.-]*$')][string]$ModelVolume='claimiq-pilot_ollama_models')
$ErrorActionPreference='Stop'
Set-Location (Join-Path $PSScriptRoot '..')
if ($Bedrock -and $Model) { throw 'Select Bedrock or Ollama, not both' }
if ($ModelCheckOnly -and !$ReuseLocalModels) { throw '-ModelCheckOnly requires -ReuseLocalModels' }
if ($ReuseLocalModels -and (!$Model -or $Bedrock)) { throw 'Reuse requires an explicit local -Model' }
if (!$ReuseLocalModels -and $PSBoundParameters.ContainsKey('ModelVolume')) {
    throw '-ModelVolume requires -ReuseLocalModels'
}
$oldVolume=$env:BENCH_MODEL_VOLUME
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
$started=$false
try {
    if ($ReuseLocalModels) {
        $env:BENCH_MODEL_VOLUME=$ModelVolume
        $flags+=@('-f','compose.benchmark.reuse.yaml')
        docker volume inspect $ModelVolume --format '{{.Name}}' | Out-Null
        if ($LASTEXITCODE) { throw 'Existing Ollama volume missing. Check -ModelVolume.' }
        $users=docker ps -q --filter "volume=$ModelVolume"
        if ($LASTEXITCODE -or $users) { throw 'Cannot confirm an idle model volume. Check Docker and stop its other users first.' }
    }
    docker @flags config --quiet
    if ($LASTEXITCODE) { throw 'Invalid benchmark config' }
    if ($ReuseLocalModels) {
        Write-Host "Checking local inference in $project. No claims or SOAP in this check."
        $started=$true
        docker @flags up -d --no-deps --pull never ollama
        if ($LASTEXITCODE) { throw 'Check cached Ollama image, Compose subpath support and model volume layout.' }
        Get-Content -Raw scripts/benchmark_model.py | docker @flags run --rm -T --no-deps --pull never model-check
        if ($LASTEXITCODE) { throw 'Local probe failed. Check cached python:3.12-slim and Ollama logs.' }
        if ($ModelCheckOnly) { return }
    }
    Write-Host "Fresh synthetic test project $project. Network assumption $Network. SOAP lookups enabled."
    $started=$true
    docker @flags up -d --build
    if ($LASTEXITCODE) { throw 'Startup failed' }
    if ($Model -and !$ReuseLocalModels) {
        $available=$false
        foreach ($attempt in 1..45) {
            docker @flags exec -T ollama ollama list 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) { $available=$true; break }
            Start-Sleep 2
        }
        if (!$available) { throw 'Local model server unavailable' }
        docker @flags exec -T ollama ollama pull $Model
        if ($LASTEXITCODE) { throw 'Model download failed' }
        docker @flags exec -T ollama ollama pull all-minilm:latest
        if ($LASTEXITCODE) { throw 'Embedding model download failed' }
    }
    if ($Model) {
        docker @flags exec -T policy /app/.venv/bin/python -m policy_service.search
        if ($LASTEXITCODE) { throw 'Policy vector index or retrieval failed' }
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
    if ($started -and $Bedrock) {
        docker @flags rm -s -f policy
    }
    if ($started) {
        docker @flags stop
        if ($LASTEXITCODE) { Write-Warning "Check running services in $project" }
        else { Write-Host "Stopped $project. Volumes retained. Review disk usage before repeating." }
    }
    $env:BENCH_MODEL_VOLUME=$oldVolume
    $env:CLAIMIQ_OLLAMA_MODEL=$oldModel
    $env:BENCH_CLAIMS=$oldClaims
    $env:PILOT_PORT=$oldPort
}
