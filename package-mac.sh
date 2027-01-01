#!/bin/zsh
# Build dist/Agent Dial.app and dist/Agent-Dial-<version>.dmg. The Mac stand-in for package.ps1.
#
#   ./package-mac.sh 0.3.4
#
# Needs the venv from start-mac.sh. The voice model is not bundled: it downloads on first run.
set -e
cd "$(dirname "$0")"
VERSION="${1:-0.3.4}"
PY="$PWD/.venv/bin/python"
NAME="Agent Dial"
[ -d .venv ] || { echo "no .venv; run ./start-mac.sh once first" >&2; exit 1; }

# The dial's firmware and esptool, as in package.ps1. esptool goes in with its license and source, as the GPL asks.
# ponytail: Apple silicon only, and the public release's firmware; an Intel build needs the macos-amd64 esptool.
FW=agent-dial-firmware-0.3.4.bin
TOOLS="$PWD/tools/esptool-mac"
mkdir -p "$TOOLS"
get() {
    [ -f "$TOOLS/$1" ] || curl -fsSL "$2" -o "$TOOLS/$1"
    echo "$3  $TOOLS/$1" | shasum -a 256 -c - > /dev/null || { rm -f "$TOOLS/$1"; echo "$1 isn't the expected download" >&2; exit 1; }
}
get "$FW" "https://github.com/forgotabtdre/agent-dial-diy/releases/download/v0.3.4/$FW" db46099c1314dd125459594bce66959763398d83521cb71ee29cd218f4dd2f8b
get esptool.tar.gz https://github.com/espressif/esptool/releases/download/v5.7.0/esptool-v5.7.0-macos-arm64.tar.gz 91ed98320f1f591ba9c2895bf3b85bdda1a64542447fc314547dbd67cd43623c
get esptool-5.7.0-source.tar.gz https://files.pythonhosted.org/packages/5d/73/0b88aaf4e40cd8a18294ac79fe7cbc8730c027f2567dd324d954a814df38/esptool-5.7.0.tar.gz cc5e66bfa7e0e01ac814c12618abf56e2d793d92827820f65755c6c128034da5
rm -rf "$TOOLS/flash" "$TOOLS/out"; mkdir -p "$TOOLS/flash" "$TOOLS/out"
tar -xzf "$TOOLS/esptool.tar.gz" -C "$TOOLS/out"
cp "$TOOLS"/out/*/esptool "$TOOLS"/out/*/LICENSE "$TOOLS/esptool-5.7.0-source.tar.gz" "$TOOLS/flash/"
cp "$TOOLS/$FW" "$TOOLS/flash/agent-dial-firmware.bin"
echo "$VERSION" > "$TOOLS/version.txt"

for t in test_approve test_done test_flash test_home test_report test_tray; do
    "$PY" "bridge/$t.py" > /dev/null || { echo "$t failed" >&2; exit 1; }
done

# Python's own build settings name this user's folders, so the app gets a copy without them.
CLEAN="$PWD/build/clean"
rm -rf "$CLEAN"; mkdir -p "$CLEAN"
"$PY" - "$CLEAN" <<'EOF'
import importlib, pathlib, sys, sysconfig
m = importlib.import_module(sysconfig._get_sysconfigdata_name())
text = pathlib.Path(m.__file__).read_text().replace(sys.base_prefix, "/usr/local").replace(str(pathlib.Path.home()), "/usr/local")
(pathlib.Path(sys.argv[1]) / pathlib.Path(m.__file__).name).write_text(text)
EOF

"$PY" -m PyInstaller --noconfirm --clean --windowed --log-level WARN \
    --name "$NAME" --paths "$CLEAN" --paths "$PWD/bridge" \
    --collect-data faster_whisper \
    --add-data "$PWD/bridge/window.html:." \
    --add-data "$TOOLS/version.txt:." \
    --add-data "$TOOLS/flash:flash" --exclude-module esptool \
    --osx-bundle-identifier com.forgotabtdre.agent-dial \
    --distpath "$PWD/dist" --workpath "$PWD/build" --specpath "$PWD/build" \
    --icon "$PWD/bridge/AgentDial.icns" \
    "$PWD/bridge/agent_dial.py"
[ -d "dist/$NAME.app" ] || { echo "PyInstaller made no app" >&2; exit 1; }

# The plist goes before signing: editing it later breaks the signature.
PLIST="dist/$NAME.app/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Add :LSUIElement bool true" "$PLIST"
/usr/libexec/PlistBuddy -c "Add :NSMicrophoneUsageDescription string Agent Dial needs the microphone for push to talk." "$PLIST"
/usr/libexec/PlistBuddy -c "Add :NSAppTransportSecurity:NSAllowsLocalNetworking bool true" "$PLIST"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$PLIST"

/usr/libexec/PlistBuddy -c "Add :LSMinimumSystemVersion string 14.0" "$PLIST"       # what numpy and onnxruntime need

# Signed without an Apple account and not notarized, so macOS blocks the first launch: see the README.
codesign --force --deep --sign - "dist/$NAME.app" 2>/dev/null || echo "not signed; it will still run"

# The dmg gets the app and a symlink to /Applications, so dragging is optional but offered.
rm -f "dist/Agent-Dial-$VERSION.dmg"
STAGE="build/dmg-stage"
rm -rf "$STAGE"
mkdir -p "$STAGE"
cp -R "dist/$NAME.app" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -volname "$NAME" -srcfolder "$STAGE" -ov -format UDZO \
    "dist/Agent-Dial-$VERSION.dmg" > /dev/null
rm -rf "$STAGE"
ls -lh "dist/Agent-Dial-$VERSION.dmg"