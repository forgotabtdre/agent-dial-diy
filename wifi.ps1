# Put the dial on Wi-Fi, or make it forget. Needs start.ps1 running and the USB cable in.
& "$PSScriptRoot\.venv\Scripts\python.exe" "$PSScriptRoot\bridge\agent_dial.py" --wifi
