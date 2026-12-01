$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
        throw 'Run .\setup.ps1 first.'
    }
    & '.venv\Scripts\python.exe' -m traftrac.server
    if ($LASTEXITCODE -ne 0) { throw 'Traftrac exited with an error.' }
} finally {
    Pop-Location
}
