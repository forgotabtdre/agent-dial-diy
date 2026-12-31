# Build dist\Agent-Dial-Setup-<version>.exe. Needs setup.ps1 once, and: winget install JRSoftware.InnoSetup
param([string]$Version = '0.3.2')
$ErrorActionPreference = 'Stop'
$python = "$PSScriptRoot\.venv\Scripts\python.exe"
$iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Inno Setup not found. Run: winget install JRSoftware.InnoSetup' }
$firmware = "$PSScriptRoot\firmware\build\agent_dial.ino.merged.bin"
$fw = [regex]::Match((Get-Content -Raw "$PSScriptRoot\firmware\agent_dial\agent_dial.ino"), 'FW_VERSION "([^"]+)"').Groups[1].Value
if (-not (Test-Path $firmware) -or -not [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($firmware)).Contains($fw)) {
    throw "The built firmware is missing or isn't $fw. Run .\build.ps1 first."
}
# esptool goes in as its own program, with its license and source as the GPL asks.
$tools = "$PSScriptRoot\tools\esptool"
$get = @(
    @('esptool.zip', 'https://github.com/espressif/esptool/releases/download/v5.7.0/esptool-v5.7.0-windows-amd64.zip', 'c97911246149141eab535b3a6dd5367cd3c16ba17098bce27ac6af780708c9e9'),
    @('esptool-5.7.0-source.tar.gz', 'https://files.pythonhosted.org/packages/5d/73/0b88aaf4e40cd8a18294ac79fe7cbc8730c027f2567dd324d954a814df38/esptool-5.7.0.tar.gz', 'cc5e66bfa7e0e01ac814c12618abf56e2d793d92827820f65755c6c128034da5'))
New-Item -ItemType Directory -Force $tools | Out-Null
foreach ($g in $get) {
    $file = "$tools\$($g[0])"
    if (-not (Test-Path $file)) { Invoke-WebRequest $g[1] -OutFile $file -UseBasicParsing }
    if ((Get-FileHash $file).Hash -ne $g[2]) { Remove-Item $file; throw "$($g[0]) isn't the expected download." }
}
Expand-Archive "$tools\esptool.zip" $tools -Force
& $python "$PSScriptRoot\bridge\test_flash.py"
if ($LASTEXITCODE) { throw 'The firmware tests failed.' }
& $python "$PSScriptRoot\bridge\test_report.py"
if ($LASTEXITCODE) { throw 'The report tests failed.' }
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
Set-Content "$PSScriptRoot\dist\Agent Dial\_internal\version.txt" $Version -Encoding ascii
$flash = New-Item -ItemType Directory -Force "$PSScriptRoot\dist\Agent Dial\_internal\flash"
Copy-Item $firmware "$flash\agent-dial-firmware.bin"
Copy-Item "$tools\esptool-windows-amd64\esptool.exe", "$tools\esptool-windows-amd64\LICENSE", "$tools\esptool-5.7.0-source.tar.gz" $flash
Copy-Item $firmware "$PSScriptRoot\dist\agent-dial-firmware-$Version.bin"
& $iscc /Qp "/DVersion=$Version" "/DSource=$PSScriptRoot\dist\Agent Dial" "/DOutput=$PSScriptRoot\dist" "$PSScriptRoot\installer\agent-dial.iss"
if ($LASTEXITCODE) { throw 'Inno Setup failed.' }
Get-Item "$PSScriptRoot\dist\Agent-Dial-Setup-$Version.exe"
