param([ValidateSet('92','93','sources','imports','stages','snapshots','parsing','release','sourceqa','reading','multilingual','research_web','unified','knowledge','remote','study','relations','development','live_repositories','full','demo')][string]$Step = '92')
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
. .\.local\activate.ps1
$env:DEEPSEEK_API_KEY=$null
$env:PYTHONPATH="$PWD\backend"
$env:PYTHONUTF8="1"
$env:APP_ENV="test"
$env:KNOWHUB_INTEGRATION="test"
$env:KH_DRILL_MYSQL="$PWD\.local\mysql-8.4.13-winx64"
$env:KH_REDIS_TEST_BIN="$PWD\.local\redis74\Redis-7.4.11-Windows-x64-msys2\redis-server.exe"
$cases = @("tests/acceptance.py::test_$Step")
if ($Step -eq 'full') {
    $cases += 'tests/acceptance.py::test_interruption', 'tests/release_drill.py', 'tests/source_backup_drill.py'
}
& .venv\Scripts\python.exe -m pytest @cases -q -s --tb=short
if ($LASTEXITCODE) {throw 'Clean acceptance test failed'}
