#!/bin/bash
# Build the standalone scene viewer (sceneviewer-qml) from the patched sources that
# makepkg prepared in plugin/src. Run `cd plugin && makepkg -o` first.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
src="$root/plugin/src/plasma6-wallpapers-wallpaper-engine-git/src/backend_scene/standalone_view"
[ -d "$src" ] || { echo "run 'cd plugin && makepkg -o' first" >&2; exit 1; }
cmake -B "$root/build-viewer" -S "$src" -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo \
      -DBUILD_QML=ON -DQT_MAJOR_VERSION=6 -DCMAKE_CXX_FLAGS="-include cassert"
cmake --build "$root/build-viewer"
echo "viewer: $root/build-viewer/sceneviewer-qml"
