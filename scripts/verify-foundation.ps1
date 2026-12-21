#requires -Version 7.4
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$repositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$previousCache = $env:UV_CACHE_DIR
$previousDownloads = $env:UV_PYTHON_DOWNLOADS
try {
    $env:UV_CACHE_DIR = Join-Path $repositoryRoot '.uv-cache'
    $env:UV_PYTHON_DOWNLOADS = 'never'
    uv cache dir
    foreach ($name in 'identity','claims','document','policy','adjudication','integration') {
        Write-Host "Checking $name-service"
        Push-Location (Join-Path $repositoryRoot "services/$name-service")
        try {
            uv sync --python 3.12 --locked --group dev
            & .\.venv\Scripts\python.exe --version
            & .\.venv\Scripts\python.exe -m pytest -q
            & .\.venv\Scripts\ruff.exe check .
            & .\.venv\Scripts\ruff.exe format --check .
            & .\.venv\Scripts\python.exe -m mypy src tests
        } finally {
            Pop-Location
        }
    }
    Write-Host 'All six services passed.'
} finally {
    $env:UV_CACHE_DIR = $previousCache
    $env:UV_PYTHON_DOWNLOADS = $previousDownloads
}
