#!/bin/bash
# Build «Studio Background.zip» to send to other people.
# Leaves out your Python setup, settings, presets, cache and Lightroom link.
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAGE="$(mktemp -d)"
DEST="$STAGE/Studio Background"
mkdir -p "$DEST/app/static"
cp "$ROOT"/app/*.py "$DEST/app/"
cp "$ROOT/app/static/index.html" "$ROOT/app/static/i18n.json" "$DEST/app/static/"
cp "$ROOT/requirements.txt" "$ROOT/pyproject.toml" "$ROOT/Setup.command" "$ROOT/Setup.bat" "$ROOT/README.txt" "$ROOT/README.md" "$DEST/"
chmod +x "$DEST/Setup.command"
OUT="${1:-$ROOT/../Studio Background.zip}"
rm -f "$OUT"
ditto -c -k --norsrc --keepParent "$DEST" "$OUT"
rm -r "$STAGE"
echo "$OUT"
