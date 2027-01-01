#!/usr/bin/env bash
# Runs a command with Google's Firestore emulator (needs Java 21):
#   tools/firestore-emulator.sh uv run pytest
set -euo pipefail

# Newer versions need Java 25. The checksum is the one in the source of firebase-tools 15.0.0.
version=1.20.2
sha256=4a117fc297b1441eac1b7756e80442e86ef88865b9e3caf6f59eabf83da574f8
port=${FIRESTORE_PORT:-8790}
cache=${XDG_CACHE_HOME:-$HOME/.cache}/firestore-emulator
jar=$cache/cloud-firestore-emulator-v$version.jar

if [[ ! -f $jar ]]; then
  mkdir -p "$cache"
  curl -fsSL -o "$jar.part" \
    "https://storage.googleapis.com/firebase-preview-drop/emulator/${jar##*/}"
  echo "$sha256  $jar.part" | sha256sum --check --quiet
  mv "$jar.part" "$jar"
fi

java -jar "$jar" --host=127.0.0.1 --port="$port" >"$cache/log" 2>&1 &
emulator=$!
trap 'kill $emulator 2>/dev/null || true' EXIT
until curl -fs --noproxy 127.0.0.1 "http://127.0.0.1:$port/" >/dev/null; do
  kill -0 $emulator 2>/dev/null || { cat "$cache/log" >&2; exit 1; }
  sleep 0.5
done
FIRESTORE_EMULATOR_HOST=127.0.0.1:$port "$@"
