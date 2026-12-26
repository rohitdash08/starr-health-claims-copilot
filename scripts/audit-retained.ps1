# Manual read-only re-audit of an existing stopped benchmark. No worker or model startup.
param([Parameter(Mandatory)][ValidatePattern('^iqbench-[0-9a-f]{10}$')][string]$Project)
$ErrorActionPreference = 'Stop'
$root = Join-Path $PSScriptRoot '..'
$folder = Join-Path $root ".local-results/benchmarks/$Project"
$meta = Get-Content -Raw (Join-Path $folder 'run-metadata.json') | ConvertFrom-Json
if ($meta.run_id -cne $Project -or $meta.requested -notin @(20,60) -or $meta.failed_phase -ne 'audit') {
    throw 'Expected an existing failed benchmark audit'
}
$mode = if ($meta.model) { 'model' } else { 'baseline' }
$containers = @{}
foreach ($service in 'postgres','claims') {
    $name = "$Project-$service-1"
    $state = docker inspect --type container --format '{{.State.Status}}' $name
    $labels = docker inspect --type container --format '{{json .Config.Labels}}' $name | ConvertFrom-Json
    if ($LASTEXITCODE -or $state -ne 'exited' -or
        $labels.'com.docker.compose.project' -cne $Project -or
        $labels.'com.docker.compose.service' -cne $service -or
        $labels.'com.docker.compose.project.config_files' -notmatch 'compose\.benchmark\.yaml') {
        throw 'Expected stopped benchmark containers with verified ownership'
    }
    $containers[$service] = $name
}
$started = @()
try {
    foreach ($service in 'postgres','claims') {
        $name = $containers[$service]
        docker start $name | Out-Null
        if ($LASTEXITCODE) { throw "Failed to start $service" }
        $started = @($name) + $started
        if ($service -eq 'postgres') {
            $ready = $false
            foreach ($attempt in 1..30) {
                docker exec $name pg_isready -q -h 127.0.0.1
                if (!$LASTEXITCODE) { $ready = $true; break }
                Start-Sleep -Seconds 1
            }
            if (!$ready) { throw 'Retained PostgreSQL is unavailable' }
        }
    }
    $result = Get-Content -Raw (Join-Path $root 'deploy/audit_run.py') |
        docker exec -i $containers.claims /app/.venv/bin/python - $meta.requested $mode --metadata
    $code = $LASTEXITCODE
    if (!$result) { throw 'No audit report returned' }
    $report = $result | ConvertFrom-Json
    $result | Set-Content -Encoding utf8 (Join-Path $folder 'retained-audit.json')
    $report | Select-Object applicable,verified,failed_conditions | Format-List
    $report.claims | Where-Object { $_.holds -or $_.missing } |
        Format-Table ordinal,holds,reasoning,clause,error
} finally {
    if ($started.Count) {
        docker stop @started | Out-Null
        if ($LASTEXITCODE) { throw 'Check retained container state' }
    }
}
exit $code
