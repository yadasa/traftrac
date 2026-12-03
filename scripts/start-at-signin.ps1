param([Parameter(Mandatory=$true)][string]$DataDirectory, [switch]$Launch)
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$python = (Resolve-Path "$repo\.venv\Scripts\python.exe").Path
$data = (Resolve-Path $DataDirectory).Path
if ($Launch) {
    $env:TRAFTRAC_DATA_DIR = $data
    & $python -m traftrac.supervisor
    exit $LASTEXITCODE
}
$link = Join-Path ([Environment]::GetFolderPath('Startup')) 'Traftrac.lnk'
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$shortcut.TargetPath = (Get-Command powershell.exe).Source
$shortcut.Arguments = '-NoProfile -WindowStyle Hidden -File "{0}" -DataDirectory "{1}" -Launch' -f $PSCommandPath,$data
$shortcut.WorkingDirectory = $repo
$shortcut.Save()
