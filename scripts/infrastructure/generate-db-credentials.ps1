# Generate independent PostgreSQL credentials for ClaimIQ services.
# Existing credentials are preserved.

$ErrorActionPreference = "Stop"

$repositoryRoot = Resolve-Path (
    Join-Path $PSScriptRoot "../.."
)

$envFile = Join-Path $repositoryRoot ".env"

# Ensure the infrastructure environment file already exists.
if (-not (Test-Path $envFile)) {
    throw "Root .env file does not exist."
}

# Verify that Git ignores the credential file.
git -C $repositoryRoot check-ignore -q -- .env

if ($LASTEXITCODE -ne 0) {
    throw ".env is not ignored by Git. Aborting."
}

# Each service receives independent credentials.
$services = @(
    "IDENTITY",
    "CLAIMS",
    "DOCUMENTS",
    "POLICY",
    "ADJUDICATION",
    "INTEGRATION"
)

# Read existing configuration without printing values.
$existingContent = Get-Content -Path $envFile -Raw

function New-ClaimIQDatabasePassword {
    $randomBytes = [System.Security.Cryptography.RandomNumberGenerator]::GetBytes(32)

    return [Convert]::ToHexString($randomBytes).ToLowerInvariant()
}

$newEntries = @()

foreach ($service in $services) {

    $keys = @(
        "${service}_DB_APP_PASSWORD",
        "${service}_DB_MIGRATOR_PASSWORD"
    )

    foreach ($key in $keys) {

        # Preserve existing credentials.
        if ($existingContent -match "(?m)^\s*$key\s*=") {
            Write-Host "$key already configured."
            continue
        }

        $password = New-ClaimIQDatabasePassword

        $newEntries += "$key=$password"

        Write-Host "Generated $key"
    }
}

if ($newEntries.Count -gt 0) {

    $section = @(
        ""
        "# ClaimIQ service database credentials"
    ) + $newEntries

    Add-Content `
        -Path $envFile `
        -Value $section `
        -Encoding utf8NoBOM

    Write-Host ""
    Write-Host "Generated $($newEntries.Count) database credentials."
}
else {
    Write-Host "All database credentials already exist."
}