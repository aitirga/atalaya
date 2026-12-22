#!/bin/bash
# Builds Moonlight Enhanced with the options Atalaya opens it with (launch.patch).
#
#   enhanced.sh TAG FOLDER    leaves FOLDER/MoonlightEnhanced.app, built from that release's source
#
# FOLDER keeps the source and its libraries for the next one. It needs Xcode with its Metal tools, and meson,
# ninja and nasm the first time. The result is signed for this Mac only.
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
TAG=$1
WORK=$2
HERE=$(cd "$(dirname "$0")" && pwd)
SOURCE="$WORK/source"
APP="$WORK/built/Build/Products/Release/MoonlightEnhanced.app"
LIBRARIES="https://github.com/coofdy/moonlight-mobile-deps/releases/download/latest/moonlight-apple-xcframeworks.zip"

[[ "$TAG" =~ ^v[0-9][0-9.]*$ ]] || { echo "not a release: $TAG" >&2; exit 2; }
mkdir -p "$WORK"
[ -d "$SOURCE/.git" ] || git clone -q --depth 1 --branch "$TAG" https://github.com/skyhua0224/moonlight-macos-enhanced.git "$SOURCE"
cd "$SOURCE"
git fetch -q --depth 1 origin "refs/tags/$TAG:refs/tags/$TAG" --force
git checkout -q --force "$TAG"
git submodule -q update --init --recursive --depth 1 --force
git apply --whitespace=nowarn "$HERE/launch.patch"

if [ ! -d xcframeworks/SDL2.xcframework ]; then
  mkdir -p xcframeworks
  curl -fsSL --retry 3 --max-time 600 -o "$WORK/libraries.zip" "$LIBRARIES"
  unzip -q -o "$WORK/libraries.zip" -d xcframeworks
  rm -f "$WORK/libraries.zip"
fi
bash scripts/build_dav1d.sh
ARCHS=arm64 bash scripts/build_openssl.sh

rm -rf "$WORK/built" "$WORK/MoonlightEnhanced.app"
# No address to update from: the official one would come back without the options.
xcodebuild -quiet -project Moonlight.xcodeproj -scheme "Moonlight for macOS" -configuration Release \
  -derivedDataPath "$WORK/built" -destination "platform=macOS,arch=arm64" ARCHS=arm64 ONLY_ACTIVE_ARCH=YES \
  CODE_SIGN_IDENTITY="-" CODE_SIGNING_REQUIRED=NO CODE_SIGNING_ALLOWED=NO \
  BUILD_NUMBER=1 MARKETING_VERSION="${TAG#v}" UPDATE_DISPLAY_VERSION="${TAG#v}" UPDATE_CHANNEL=beta \
  SPARKLE_ED_PUBLIC_KEY="" SPARKLE_FEED_URL="" build

grep -q launchHost "$APP/Contents/MacOS/MoonlightEnhanced" || { echo "the options are not in it" >&2; exit 3; }
/usr/libexec/PlistBuddy -c "Add :AtalayaLaunch integer 1" "$APP/Contents/Info.plist"
codesign --force --deep --timestamp=none --sign - "$APP"
codesign --verify --deep --strict "$APP"
mv "$APP" "$WORK/MoonlightEnhanced.app"
rm -rf "$WORK/built"
echo "built $TAG"
