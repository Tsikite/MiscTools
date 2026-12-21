$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$launcher = Join-Path $PSScriptRoot 'run_app.py'

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    Write-Error "Virtual environment Python not found: $python"
    exit 1
}

Push-Location $PSScriptRoot
try {
    & $python $launcher @args
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
