#!/usr/bin/env bash
# build-apk.sh - builds tvapp.apk (phone / tablet) without Gradle on Linux / macOS.
# Same steps as build-apk.ps1: aapt2 + javac + d8 + zipalign + apksigner.
#   ANDROID_HOME=~/Android/Sdk ./build-apk.sh            # -> tvapp.apk, copied to ../release/
#   ./build-apk.sh --install                             # also adb install -r
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
cd "$here"

sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}"
[ -d "$sdk/build-tools" ] || { echo "Android SDK not found: set ANDROID_HOME" >&2; exit 1; }
bt="$(ls -d "$sdk"/build-tools/* | sort -V | tail -1)"
jar="$(ls -d "$sdk"/platforms/*/android.jar | sort -V | tail -1)"
echo "sdk=$sdk build-tools=$(basename "$bt") platform=$(basename "$(dirname "$jar")")"

# 0. native player libraries (Media3 ExoPlayer + FFmpeg audio decoder), pinned in libs.lock
[ -d libs/jars ] && [ -d libs/jni ] || python3 fetch-libs.py
LIBCP="$(ls libs/jars/*.jar | tr '\n' ':')"

# 1. assets (index.html lives here; catalogue, player and logos are shared with the other builds)
mkdir -p assets
cp ../channels.json assets/channels.json
cp ../hls.min.js assets/hls.min.js
cp ../firetv/assets/logos.json assets/logos.json
rm -rf assets/logos && cp -R ../firetv/assets/logos assets/logos
echo "[1/7] assets: index.html + channels.json + hls.min.js + logos"

# 2. key
if [ ! -f debug.keystore ]; then
  keytool -genkeypair -keystore debug.keystore -alias androiddebugkey -keyalg RSA -keysize 2048 \
    -validity 10000 -storepass android -keypass android -dname "CN=Android Debug,O=Android,C=US" >/dev/null
fi
echo "[2/7] keystore ready"

# 3. resources + manifest
rm -f res-compiled.zip app-unsigned.apk
"$bt/aapt2" compile --dir res -o res-compiled.zip
"$bt/aapt2" link -o app-unsigned.apk -I "$jar" --manifest AndroidManifest.xml -A assets \
  -R res-compiled.zip --auto-add-overlay --min-sdk-version 23 --target-sdk-version 34
echo "[3/7] resources linked"

# 4. compile
rm -rf classes && mkdir classes
find src -name '*.java' > sources.txt
javac -source 8 -target 8 -encoding UTF-8 -nowarn -classpath "$jar:$LIBCP" -d classes @sources.txt 2>&1 | grep -v '^warning' || true
[ -n "$(find classes -name '*.class' | head -1)" ] || { echo "javac failed" >&2; exit 1; }
echo "[4/7] java compiled ($(wc -l < sources.txt) files)"

# 5. dex
rm -rf dexout classes.jar && mkdir dexout
jar cf classes.jar -C classes .
# our classes + every library jar; d8 splits into classes2.dex... when it passes 64K methods
"$bt/d8" --lib "$jar" --min-api 23 --output dexout classes.jar libs/jars/*.jar 2>&1 | grep -v -E "^Warning|Missing class|is missing|^ *$" || true
[ -f dexout/classes.dex ] || { echo "d8 failed" >&2; exit 1; }
echo "[5/7] dexed"

# 6. dex files + the FFmpeg decoder's native libraries into the apk
(cd dexout && zip -q -j ../app-unsigned.apk classes*.dex)
rm -rf apklib && mkdir -p apklib/lib && cp -R libs/jni/* apklib/lib/
(cd apklib && zip -q -r ../app-unsigned.apk lib)
echo "[6/7] $(ls dexout | wc -l) dex files + native libs ($(ls libs/jni | tr '\n' ' ')) added"

# 7. align + sign
rm -f app-aligned.apk tvapp.apk
"$bt/zipalign" -f 4 app-unsigned.apk app-aligned.apk
"$bt/apksigner" sign --ks debug.keystore --ks-pass pass:android --key-pass pass:android \
  --out tvapp.apk app-aligned.apk
mkdir -p ../release && cp tvapp.apk ../release/tvapp.apk
echo "[7/7] signed -> tvapp.apk ($(du -h tvapp.apk | cut -f1)), copied to release/"
"$bt/apksigner" verify --print-certs tvapp.apk | head -2

if [ "${1:-}" = "--install" ]; then
  adb install -r tvapp.apk || { echo "if the old app was signed with another key: adb uninstall com.tvapp.player" >&2; exit 1; }
fi
