# Run from PowerShell with Docker Compose v2 and uv installed.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
function Confirm-LocalCheck {
    if ($LASTEXITCODE -ne 0) { throw "Local data check failed ($LASTEXITCODE)" }
}
$endpoint = docker context inspect --format '{{.Endpoints.docker.Host}}'
Confirm-LocalCheck
if ($env:DOCKER_HOST -or $endpoint -notlike 'npipe:////./pipe/docker*') {
    throw 'Use a local Windows Docker context with DOCKER_HOST unset.'
}
if ($env:KH_TEST_MYSQL_PASSWORD -or $env:KH_TEST_ROOT_PASSWORD -or $env:KH_TEST_REDIS_PASSWORD -or $env:KNOWHUB_INTEGRATION) {
    throw 'Use a fresh PowerShell process without test credentials.'
}
$env:KNOWHUB_INTEGRATION = 'test'
$run = [guid]::NewGuid().ToString('N')
foreach ($name in 'MYSQL','REDIS','ROOT') {
    [Environment]::SetEnvironmentVariable("KH_TEST_${name}_PASSWORD", [guid]::NewGuid().ToString('N'), 'Process')
}
# Use a new project so an existing volume or running environment is never reused.
$compose = @('compose','-p',"kh-test-$run",'-f','deploy/test.yaml')
try {
    docker @compose up -d --wait
    Confirm-LocalCheck
    uv run --locked pytest -q tests/test_data.py
    Confirm-LocalCheck
    uv run --locked python tests/restart_probe.py before $run
    Confirm-LocalCheck
    docker @compose restart -t 60
    Confirm-LocalCheck
    docker @compose up -d --wait
    Confirm-LocalCheck
    uv run --locked python tests/restart_probe.py after $run
    Confirm-LocalCheck
    uv run --locked pytest -q tests/test_data.py
    Confirm-LocalCheck
} finally {
    docker @compose down -v
    $cleanupCode = $LASTEXITCODE
    foreach ($name in 'MYSQL','REDIS','ROOT') {
        [Environment]::SetEnvironmentVariable("KH_TEST_${name}_PASSWORD", $null, 'Process')
    }
    $env:KNOWHUB_INTEGRATION = $null
    if ($cleanupCode -ne 0) { throw "Review isolated test project kh-test-$run" }
}
