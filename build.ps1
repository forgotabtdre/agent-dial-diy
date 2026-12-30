# Compile the dial firmware; add -Flash to write it to the dial.
param([switch]$Flash)
$ErrorActionPreference = 'Stop'
$t = "$PSScriptRoot\tools"
$env:ARDUINO_DIRECTORIES_DATA = "$t\arduino-data"
$env:ARDUINO_DIRECTORIES_DOWNLOADS = "$t\arduino-dl"
$env:ARDUINO_DIRECTORIES_USER = "$t\arduino-user"
$env:ARDUINO_BOARD_MANAGER_ADDITIONAL_URLS = 'https://espressif.github.io/arduino-esp32/package_esp32_index.json'
$cli = "$t\arduino-cli\arduino-cli.exe"
$fqbn = 'esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=default,FlashSize=16M,FlashMode=dio,PSRAM=opi,PartitionScheme=app3M_fat9M_16MB'
$out = "$PSScriptRoot\firmware\build"
& $cli compile --fqbn $fqbn --output-dir $out "$PSScriptRoot\firmware\agent_dial"
if ($LASTEXITCODE) { exit $LASTEXITCODE }
if ($Flash) {
    $port = & "$PSScriptRoot\.venv\Scripts\python.exe" -c "import sys; sys.path.insert(0, r'$PSScriptRoot\bridge'); import agent_dial as d; print(d.find_port(d.load_config()['dial_serial']) or '')"
    if (-not $port) { throw 'Dial not found on USB.' }
    & $cli upload --fqbn $fqbn --port $port --input-dir $out "$PSScriptRoot\firmware\agent_dial"
    exit $LASTEXITCODE
}
