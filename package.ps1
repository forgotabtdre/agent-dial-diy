# Build dist\Agent-Dial-Setup-<version>.exe. Needs setup.ps1 once, and: winget install JRSoftware.InnoSetup
param([string]$Version = '0.2.0')
$ErrorActionPreference = 'Stop'
$python = "$PSScriptRoot\.venv\Scripts\python.exe"
$iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Inno Setup not found. Run: winget install JRSoftware.InnoSetup' }
& $python "$PSScriptRoot\bridge\test_approve.py"
if ($LASTEXITCODE) { throw 'The auto-approve tests failed.' }
& $python "$PSScriptRoot\bridge\test_done.py"
if ($LASTEXITCODE) { throw 'The mark-done tests failed.' }
& $python "$PSScriptRoot\bridge\test_home.py"
if ($LASTEXITCODE) { throw 'The Home Assistant token tests failed.' }
& $python -m PyInstaller --noconfirm --clean --windowed --log-level WARN --name 'Agent Dial' `
    --icon "$PSScriptRoot\bridge\agent-dial.ico" --paths "$PSScriptRoot\bridge" --collect-data faster_whisper --add-data "$PSScriptRoot\bridge\window.html;." `
    --hidden-import comtypes.stream --exclude-module esptool `
    --distpath "$PSScriptRoot\dist" --workpath "$PSScriptRoot\build" --specpath "$PSScriptRoot\build" `
    "$PSScriptRoot\bridge\agent_dial.py"
if ($LASTEXITCODE) { throw 'PyInstaller failed.' }
& $iscc /Qp "/DVersion=$Version" "/DSource=$PSScriptRoot\dist\Agent Dial" "/DOutput=$PSScriptRoot\dist" "$PSScriptRoot\installer\agent-dial.iss"
if ($LASTEXITCODE) { throw 'Inno Setup failed.' }
Get-Item "$PSScriptRoot\dist\Agent-Dial-Setup-$Version.exe"
