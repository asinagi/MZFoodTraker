#!/bin/bash
set -eu
cd "$(dirname "$0")"
mkdir -p tools
cd tools
fetch() {
  if [ ! -f "$1" ]; then curl -fsSL "$2" -o "$1"; fi
  printf '%s  %s\n' "$3" "$1" | shasum -a 256 -c -
}
base=https://dl.google.com/dl/android/maven2/com/android/tools
fetch aapt2.jar "$base/build/aapt2/8.7.3-12006047/aapt2-8.7.3-12006047-osx.jar" 8cfca8d3fcb8ad45cf46e3780cdd4a64cb38c70ca45b442655de9f3e7d19efc1
fetch r8.jar "$base/r8/8.7.18/r8-8.7.18.jar" 58366f77067207c39a17d469de7b05701d2877212a9c55201bcb0af43e59e903
fetch apksig.jar "$base/build/apksig/8.7.3/apksig-8.7.3.jar" c070ed1394629d74641aa0906f60b2ffa1ee77e6366a1f93437f59717b1aeb89
fetch android.jar https://repo.maven.apache.org/maven2/org/robolectric/android-all/15-robolectric-12650502/android-all-15-robolectric-12650502.jar 6c0670454f6fcee9f1b17aa393e81d71bf26e7e6ae7c5777ed3924b062191d5b
unzip -oq aapt2.jar aapt2 NOTICE
chmod u+x aapt2
