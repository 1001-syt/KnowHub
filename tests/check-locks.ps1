$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
function Confirm-Command { if ($LASTEXITCODE -ne 0) { throw "exit $LASTEXITCODE" } }
$paths = @('pyproject.toml','uv.lock','.python-version','.node-version','package.json','pnpm-lock.yaml','pnpm-workspace.yaml','tsconfig.json','.npmrc','web/package.json','agent-runtime/package.json','contracts/revision.ts','tests/test_layout.py')
$workspace = (Get-Location).Path
$localRoot = Join-Path $workspace '.local'
New-Item -Path $localRoot -ItemType Directory -Force | Out-Null
if ((Get-Item -LiteralPath $localRoot -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
    throw 'Refusing a linked test workspace'
}
$scratch = Join-Path $localRoot ("lock-check-" + [guid]::NewGuid().ToString('N'))
New-Item -Path $scratch -ItemType Directory | Out-Null
try {
    foreach ($i in 1,2) {
        $run = Join-Path $scratch $i
        foreach ($p in $paths) {
            $target = Join-Path $run $p
            New-Item -ItemType Directory -Force (Split-Path -Parent $target) | Out-Null
            Copy-Item -LiteralPath $p -Destination $target
        }
        Push-Location $run
        try {
            uv sync --locked; Confirm-Command
            pnpm.cmd install --frozen-lockfile; Confirm-Command
            $py = (uv pip freeze --python .venv/Scripts/python.exe | Sort-Object) -join ','
            Confirm-Command
            $js = (& .\.venv\Scripts\python.exe "$PSScriptRoot\installed.py") -join "`n"
            Confirm-Command
            if ($i -eq 1) { $a = $py; $b = $js }
            elseif ($a -cne $py -or $b -cne $js) { throw 'lock mismatch' }
            Write-Output "Clean install $i OK"
        } finally { Pop-Location }
    }
    $probe = Join-Path $run 'bad.py'
    $ts = Join-Path $run 'contracts/bad.ts'
    Set-Content -LiteralPath $probe -Value 'x=   3' -Encoding ascii
    Set-Content -LiteralPath $ts -Value 'const x: number = "bad";' -Encoding ascii
    Push-Location $run
    try {
        uv run --locked ruff format --check bad.py
        if ($LASTEXITCODE -ne 1) { throw 'Ruff probe' }
        $errorText = pnpm.cmd exec tsc --noEmit | Out-String
        if ($LASTEXITCODE -eq 0 -or $errorText -notmatch 'TS2322') { throw "type probe $errorText" }
        Write-Output $errorText
    } finally { Pop-Location; Remove-Item -LiteralPath $probe,$ts }
    Push-Location $run
    try {
        uv run --locked ruff format --check tests; Confirm-Command
        pnpm.cmd exec tsc --noEmit; Confirm-Command
    } finally { Pop-Location }
    Write-Output 'Reproducibility and negative checks passed'
} finally {
    $resolved = (Resolve-Path -LiteralPath $scratch).Path
    if ($resolved -ne $scratch -or (Split-Path -Parent $resolved) -ne $localRoot -or
        (Get-Item -LiteralPath $resolved -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Unexpected temporary directory'
    }
    Remove-Item -LiteralPath $resolved -Recurse -Force
}
