param(
    [switch]$Samples,
    [ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9._:-]*$')][string]$Model,
    [string]$InfraEnv = (Join-Path $PSScriptRoot '../../ClaimIQ-Platform/.env'),
    [string]$SandboxEnv = (Join-Path $PSScriptRoot '../.env')
)
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
if (!(Test-Path $InfraEnv)) { throw 'Supply -InfraEnv with the existing local infrastructure .env path.' }
git check-ignore -q -- .env.pilot
if ($LASTEXITCODE -ne 0) { throw 'Check ignore rules before generating pilot credentials.' }
function New-ClaimIQToken {
    [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
}
if (!(Test-Path .env.pilot)) {
    $users = @{}
    1..5 | ForEach-Object { $users["officer$_"] = New-ClaimIQToken }
    @(
        "INTAKE_KEY=$(New-ClaimIQToken)"
        "OFFICER_USERS='$($users | ConvertTo-Json -Compress)'"
        "STARR_OFFICER_KEY=$(New-ClaimIQToken)"
        'STARR_ENABLE_SUBMIT=false'
        'ENABLE_EVAL_API=false'
        'EVAL_PUBLIC_BASE=http://127.0.0.1:8002'
        'EVAL_FILE_ORIGIN=https://example.invalid'
    ) | Set-Content -Path .env.pilot -Encoding utf8NoBOM
}
$flags = @('compose','-p','claimiq-pilot')
if (Test-Path $SandboxEnv) { $flags += @('--env-file',$SandboxEnv) }
$flags += @('--env-file',$InfraEnv,'--env-file','.env.pilot','-f','compose.yaml','-f','compose.pilot.yaml')
$oldSamples=$env:CLAIMIQ_SAMPLE_VIEWER
$oldModel=$env:CLAIMIQ_OLLAMA_MODEL
try {
if ($Samples) { $env:CLAIMIQ_SAMPLE_VIEWER='true' }
if ($Model) {
    $env:CLAIMIQ_OLLAMA_MODEL=$Model
    $flags+=@('-f','compose.llm.yaml')
}
docker @flags config --quiet
if ($LASTEXITCODE -ne 0) { throw 'Compose validation failed' }
docker @flags up -d --build
if ($LASTEXITCODE -ne 0) { throw 'Pilot startup failed. Inspect bootstrap and service logs.' }
docker @flags ps
if ($Model) {
    foreach ($attempt in 1..45) {
        docker @flags exec -T ollama ollama list 2>$null | Out-Null
        if (!$LASTEXITCODE) { break }
        Start-Sleep 2
    }
    docker @flags exec -T ollama ollama pull $Model
    if ($LASTEXITCODE) { throw 'Model unavailable' }
    docker @flags exec -T ollama ollama pull all-minilm:latest
    if ($LASTEXITCODE) { throw 'Embedding model unavailable' }
    docker @flags exec -T policy /app/.venv/bin/python -m policy_service.search
    if ($LASTEXITCODE) { throw 'Vector indexing failed' }
    Get-Content -Raw deploy/policy_probe.py | docker @flags exec -T policy /app/.venv/bin/python -
    if ($LASTEXITCODE) { throw 'Live policy probe failed' }
}
docker compose -f frontend/compose.yaml up -d --build
if ($LASTEXITCODE -ne 0) { throw 'React portal startup failed. Check port 8080 and frontend logs.' }
Write-Host 'React officer portal: http://127.0.0.1:8080/ (use .env.pilot credentials)' -ForegroundColor Green
Write-Host 'Port 8002 is the API and legacy desk.'
} finally {
    $env:CLAIMIQ_SAMPLE_VIEWER=$oldSamples
    $env:CLAIMIQ_OLLAMA_MODEL=$oldModel
}
