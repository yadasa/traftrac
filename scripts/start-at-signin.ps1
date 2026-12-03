param([Parameter(Mandatory=$true)][string]$DataDirectory)
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$python = (Resolve-Path "$repo\.venv\Scripts\python.exe").Path
$data = (Resolve-Path $DataDirectory).Path
$launch = '$env:TRAFTRAC_DATA_DIR = ''{0}''; & ''{1}'' -m traftrac.supervisor' -f $data.Replace("'","''"),$python.Replace("'","''")
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($launch))
$link = Join-Path ([Environment]::GetFolderPath('Startup')) 'Traftrac.lnk'
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$shortcut.TargetPath = (Get-Command powershell.exe).Source
$shortcut.Arguments = "-NoProfile -WindowStyle Hidden -EncodedCommand $encoded"
$shortcut.WorkingDirectory = $repo
$shortcut.Save()
