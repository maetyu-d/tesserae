#!/bin/sh
# Build tesserae.app for this Mac's processor and zip it for a release.
#
#   ./build_mac.sh 0.1.0
#
# Needs PyInstaller (python3 -m pip install pyinstaller) beside the PySide6 that tesserae already uses.
# The app holds Python, Qt, the instruments and the examples. It does not hold SuperCollider, which is
# still needed for sound, and it is signed ad hoc, not notarised by Apple.
set -e

version="${1:?give a version, as in ./build_mac.sh 0.1.0}"
root="$(cd "$(dirname "$0")" && pwd)"
work="$root/build"
out="$root/dist"
app="$out/tesserae.app"
zip="$out/tesserae-$version-mac-$(uname -m).zip"

python3 -m PyInstaller --version > /dev/null 2>&1 || {
    echo "PyInstaller is missing: python3 -m pip install pyinstaller" >&2
    exit 1
}

rm -rf "$work" "$app" "$zip"
mkdir -p "$work"
printf 'from tesserae.__main__ import main\nmain()\n' > "$work/launch.py"

# The icon, in each size a Mac asks for.
icons="$work/tesserae.iconset"
mkdir -p "$icons"
for size in 16 32 128 256 512; do
    sips -z $size $size "$root/tesserae/icon.png" --out "$icons/icon_${size}x${size}.png" > /dev/null
    sips -z $((size * 2)) $((size * 2)) "$root/tesserae/icon.png" --out "$icons/icon_${size}x${size}@2x.png" > /dev/null
done
iconutil -c icns "$icons" -o "$work/tesserae.icns"

# The code finds instruments/ and examples/ beside the tesserae package, and defs/ inside it.
python3 -m PyInstaller --noconfirm --windowed --name tesserae --icon "$work/tesserae.icns" \
    --paths "$root" --workpath "$work" --specpath "$work" --distpath "$out" \
    --add-data "$root/instruments:instruments" \
    --add-data "$root/effects:effects" \
    --add-data "$root/examples:examples" \
    --add-data "$root/tesserae/defs:tesserae/defs" \
    --add-data "$root/tesserae/icon.png:tesserae" \
    --osx-bundle-identifier io.github.maetyu-d.tesserae \
    --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets \
    --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick --exclude-module PySide6.Qt3DCore \
    --exclude-module PySide6.QtPdf --exclude-module PySide6.QtMultimedia --exclude-module tkinter \
    "$work/launch.py" > "$work/build.log" 2>&1 || {
    tail -20 "$work/build.log" >&2
    exit 1
}
rm -rf "$out/tesserae"          # PyInstaller's loose copy of what is inside the app

plist="$app/Contents/Info.plist"
plutil -replace CFBundleShortVersionString -string "$version" "$plist"
plutil -replace CFBundleVersion -string "$version" "$plist" 2> /dev/null ||
    plutil -insert CFBundleVersion -string "$version" "$plist"
codesign --force --deep -s - "$app" 2> /dev/null
codesign --verify --deep "$app"

# The built app must find its own instruments and examples: write one example out as sound.
check="$work/check.wav"
"$app/Contents/MacOS/tesserae" "$(find "$app" -name 01-start.tesserae | head -1)" --render "$check" > /dev/null
test -s "$check"

ditto -c -k --keepParent "$app" "$zip"
echo "built $zip"
echo "to attach it: gh release upload v$version \"$zip\""
