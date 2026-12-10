#!/usr/bin/env bash
# Pinned ffmpeg for GitHub runners (v0.4.1). Same release as the local pinned build (engine_env/ffmpeg_pin.json).
# Order: (1) an ffmpeg already on PATH with exactly the pinned version, (2) the actions/cache directory DEST,
# (3) download from the pinned release, verify sha256 against the pin (fail closed), extract into DEST.
# Prints the bin directory to use on stdout and appends it to $GITHUB_PATH when set.
#   tools/gh_setup_ffmpeg.sh engine_env/ffmpeg_pin.json DEST
set -euo pipefail
PIN="$1"; DEST="$2"
VER=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['version'])" "$PIN")
case "$(uname -m)" in x86_64) ARCH=linux64;; aarch64) ARCH=linuxarm64;; *) echo "unsupported arch $(uname -m)" >&2; exit 1;; esac
read -r NAME SHA TAG < <(python3 -c "import json,sys;p=json.load(open(sys.argv[1]));a=p['assets'][sys.argv[2]];print(a['name'],a['sha256'],p['release_tag'])" "$PIN" "$ARCH")
ver_of() { "$1" -version 2>/dev/null | head -1 | sed -nE 's/^ffmpeg version n?([0-9]+\.[0-9]+(\.[0-9]+)?).*/\1/p'; }
emit() { echo "ffmpeg_source=$2" >&2; [ -n "${GITHUB_PATH:-}" ] && echo "$1" >> "$GITHUB_PATH"; echo "$1"; }
if command -v ffmpeg >/dev/null && [ "$(ver_of "$(command -v ffmpeg)")" = "$VER" ] && command -v ffprobe >/dev/null; then
  emit "$(dirname "$(command -v ffmpeg)")" preinstalled; exit 0; fi
if [ -x "$DEST/bin/ffmpeg" ] && [ "$(ver_of "$DEST/bin/ffmpeg")" = "$VER" ]; then emit "$DEST/bin" cache; exit 0; fi
mkdir -p "$DEST"; TMP=$(mktemp -d)
curl -fsSL --retry 3 -o "$TMP/$NAME" "https://github.com/BtbN/FFmpeg-Builds/releases/download/$TAG/$NAME"
echo "$SHA  $TMP/$NAME" | sha256sum -c - >&2 || { echo "ffmpeg download checksum mismatch (fail closed)" >&2; exit 1; }
python3 -c "import sys,tarfile;tarfile.open(sys.argv[1]).extractall(sys.argv[2], filter='tar')" "$TMP/$NAME" "$TMP"
rm -f "$TMP/$NAME"
D=$(find "$TMP" -maxdepth 1 -mindepth 1 -type d | head -1)
cp -a "$D/bin" "$DEST/"; rm -rf "$TMP"
[ "$(ver_of "$DEST/bin/ffmpeg")" = "$VER" ] || { echo "pinned ffmpeg reports another version" >&2; exit 1; }
emit "$DEST/bin" download
