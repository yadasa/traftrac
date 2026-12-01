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
    $installed = & '.venv\Scripts\python.exe' -m pip list --format=json | ConvertFrom-Json
    if ($installed.name -contains 'onnxruntime') {
        # CPU and DirectML wheels own the same module. Migrate the previous prototype.
        & '.venv\Scripts\python.exe' -m pip uninstall --yes onnxruntime
        if ($LASTEXITCODE -ne 0) { throw 'Could not replace the previous CPU runtime.' }
        & '.venv\Scripts\python.exe' -m pip install --force-reinstall --no-deps -c requirements.lock.txt onnxruntime-directml
        if ($LASTEXITCODE -ne 0) { throw 'Could not install the Windows runtime.' }
    }
    $package = if ($Dev) { '.[dev]' } else { '.' }
    & '.venv\Scripts\python.exe' -m pip install -c requirements.lock.txt -e $package
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
    Write-Host 'Ready. Run .\run.ps1 to open Traftrac.'
} finally {
    Pop-Location
}
