param([switch]$Dev)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
        python -m venv --without-pip .venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
    }
    # This also works when the system Python's bundled ensurepip wheel is missing.
    python -m pip --python .venv install --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw 'Could not bootstrap pip in .venv.' }
    $package = if ($Dev) { '.[dev]' } else { '.' }
    & '.venv\Scripts\python.exe' -m pip install -c requirements.lock.txt -e $package
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
    Write-Host 'Ready. Run .\run.ps1 to open Traftrac.'
} finally {
    Pop-Location
}
