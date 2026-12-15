#!/usr/bin/env bash
# Pinned Blender for GitHub runners (x86_64 only; official builds have no linux arm64). Same pattern as gh_setup_ffmpeg.sh:
# (1) the cached tarball in CACHE if its sha256 matches the pin, else (2) download from the pinned URL, verify sha256 (fail closed);
# then extract into DEST and check the reported version. Prints the blender executable path on stdout.
#   tools/gh_setup_blender.sh engine_env/blender_pin.json CACHE DEST
set -euo pipefail
PIN="$1"; CACHE="$2"; DEST="$3"
[ "$(uname -m)" = x86_64 ] || { echo "pinned Blender is linux x64 only (got $(uname -m))" >&2; exit 1; }
read -r VER NAME SHA URL < <(python3 -c "import json,sys;p=json.load(open(sys.argv[1]));a=p['assets']['linux64'];print(p['version'],a['name'],a['sha256'],a['url'])" "$PIN")
mkdir -p "$CACHE" "$DEST"
if [ -f "$CACHE/$NAME" ] && echo "$SHA  $CACHE/$NAME" | sha256sum -c --quiet - 2>/dev/null; then echo "blender_source=cache" >&2
else
  rm -f "$CACHE/$NAME"; curl -fsSL --retry 3 -o "$CACHE/$NAME" "$URL"
  echo "$SHA  $CACHE/$NAME" | sha256sum -c - >&2 || { echo "Blender download checksum mismatch (fail closed)" >&2; rm -f "$CACHE/$NAME"; exit 1; }
  echo "blender_source=download" >&2
fi
tar -xJf "$CACHE/$NAME" -C "$DEST" --strip-components=1
BV=$("$DEST/blender" -b --factory-startup --version 2>/dev/null || true)
grep -qE "^Blender ${VER//./\\.}( |$)" <<<"$BV" || { echo "pinned Blender reports another version" >&2; exit 1; }
missing=$(ldd "$DEST/blender" | grep "not found" || true)
[ -z "$missing" ] || { echo "Blender is missing system libraries: $missing" >&2; exit 1; }
echo "$DEST/blender"
