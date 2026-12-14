#!/bin/bash
set -eu
cd "$(dirname "$0")"
mkdir -p build/classes build/dex
if [ -e build/assets ]; then mv build/assets "build/previous-$(date +%s)"; fi
python3 prepare.py
tools/aapt2 compile --dir res -o build/res.zip
tools/aapt2 link -I tools/android.jar --manifest AndroidManifest.xml -A build/assets -o build/unsigned.apk build/res.zip
javac -encoding UTF-8 -source 8 -target 8 -classpath tools/android.jar -d build/classes src/kr/mzfood/app/*.java
java -cp tools/r8.jar com.android.tools.r8.D8 --min-api 26 --lib tools/android.jar --output build/dex build/classes/kr/mzfood/app/*.class
(cd build/dex; zip -q ../unsigned.apk classes.dex)
if [ ! -f tools/debug.p12 ]; then
  keytool -genkeypair -keystore tools/debug.p12 -storetype PKCS12 -alias debug -storepass android -keypass android -keyalg RSA -keysize 2048 -validity 365 -dname 'CN=MZ Classroom Debug'
fi
java -cp tools/apksig.jar Sign.java
tools/aapt2 dump badging MZFood-class.apk | head -12
