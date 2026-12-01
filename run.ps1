$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
        throw 'Run .\setup.ps1 first.'
    }
    & '.venv\Scripts\python.exe' -m streamlit run app.py --server.address 127.0.0.1
    if ($LASTEXITCODE -ne 0) { throw 'Traftrac exited with an error.' }
} finally {
    Pop-Location
}
