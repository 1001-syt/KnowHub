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
& .venv\Scripts\python.exe -m pytest tests/acceptance.py -q -s --tb=short
if ($LASTEXITCODE) {throw 'Clean acceptance test failed'}
