# Fetch what the repo leaves out: the Python environment and the ESP32 toolchain (about 6 GB).
# Install arduino-cli first: https://arduino.github.io/arduino-cli/latest/installation/
$ErrorActionPreference = 'Stop'
$t = "$PSScriptRoot\tools"
function Assert-Ok { if ($LASTEXITCODE) { throw "The last step failed with exit code $LASTEXITCODE." } }

$cli = "$t\arduino-cli\arduino-cli.exe"
if (-not (Test-Path $cli)) {
    $found = Get-Command arduino-cli -ErrorAction SilentlyContinue
    if (-not $found) { throw 'arduino-cli not found. Run: winget install ArduinoSA.CLI, then open a new terminal.' }
    New-Item -ItemType Directory -Force "$t\arduino-cli" | Out-Null
    Copy-Item $found.Source $cli
}

if (-not (Test-Path "$PSScriptRoot\.venv")) { python -m venv "$PSScriptRoot\.venv"; Assert-Ok }
& "$PSScriptRoot\.venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r "$PSScriptRoot\requirements.txt"; Assert-Ok

$env:ARDUINO_DIRECTORIES_DATA = "$t\arduino-data"
$env:ARDUINO_DIRECTORIES_DOWNLOADS = "$t\arduino-dl"
$env:ARDUINO_DIRECTORIES_USER = "$t\arduino-user"
$env:ARDUINO_BOARD_MANAGER_ADDITIONAL_URLS = 'https://espressif.github.io/arduino-esp32/package_esp32_index.json'
& $cli core update-index; Assert-Ok
& $cli core install esp32:esp32@3.3.8; Assert-Ok
& $cli lib update-index; Assert-Ok
& $cli lib install 'LovyanGFX@1.2.7' 'Adafruit NeoPixel@1.15.1' 'cst816t@1.5.1' 'ArduinoJson@7.4.3'; Assert-Ok
# Elecrow's panel fixes; the published library does not suit this board.
Copy-Item "$PSScriptRoot\firmware\lovyangfx-elecrow\src" "$t\arduino-user\libraries\LovyanGFX" -Recurse -Force
