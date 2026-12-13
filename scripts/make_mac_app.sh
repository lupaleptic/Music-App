#!/usr/bin/env bash
# Build Riffsmith.app in ~/Applications. Double-click it (or keep it in the Dock)
# to open the app in its own window; closing the window quits it.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO="$(pwd)"
APP="$HOME/Applications/Riffsmith.app"

mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" "$HOME/Library/Logs"

cat > "$APP/Contents/MacOS/Riffsmith" <<LAUNCH
#!/bin/bash
cd "$REPO/backend"
exec "$REPO/.venv/bin/python" -m musicapp.desktop >> "\$HOME/Library/Logs/Riffsmith.log" 2>&1
LAUNCH
chmod +x "$APP/Contents/MacOS/Riffsmith"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Riffsmith</string>
  <key>CFBundleDisplayName</key><string>Riffsmith</string>
  <key>CFBundleIdentifier</key><string>local.riffsmith.app</string>
  <key>CFBundleExecutable</key><string>Riffsmith</string>
  <key>CFBundleIconFile</key><string>Riffsmith</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST

# Icon: frontend/icon.png -> .icns
ICONSET="$(mktemp -d)/Riffsmith.iconset"
mkdir -p "$ICONSET"
for size in 16 32 128 256 512; do
  sips -z $size $size frontend/icon.png --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
  sips -z $((size * 2)) $((size * 2)) frontend/icon.png --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/Riffsmith.icns"
touch "$APP"

echo "Created $APP"
echo "Open it from Finder > Applications, or drag it to the Dock."
