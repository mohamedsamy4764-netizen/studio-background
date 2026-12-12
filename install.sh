#!/bin/bash
# Studio Background - one-line install / update for macOS:
#   curl -fsSL https://raw.githubusercontent.com/mohamedsamy4764-netizen/studio-background/main/install.sh | bash
# Installs to ~/Studio Background (or $STUDIO_DIR). Your settings are kept on update.
set -e
REPO="mohamedsamy4764-netizen/studio-background"
DEST="${STUDIO_DIR:-$HOME/Studio Background}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "Studio Background: downloading..."
curl -fsSL "https://github.com/$REPO/archive/refs/heads/main.zip" -o "$TMP/app.zip"
ditto -x -k "$TMP/app.zip" "$TMP/x"
SRC="$(find "$TMP/x" -mindepth 1 -maxdepth 1 -type d | head -1)"

mkdir -p "$DEST"
# copy the app, but never overwrite the person's settings and data
rsync -a --exclude 'data/' "$SRC/" "$DEST/"
mkdir -p "$DEST/data"
chmod +x "$DEST/Setup.command" 2>/dev/null || true

echo "Studio Background: setting up (first time takes a few minutes)..."
STUDIO_SETUP_ONLY=1 bash "$DEST/Setup.command"

VENV="$HOME/Library/Application Support/Studio Background/venv"
nohup "$VENV/bin/python" "$DEST/app/server.py" > "$DEST/data/server.log" 2>&1 &
echo
echo "Done. Studio Background is opening in your browser."
echo "From now on open it from: ~/Applications/Studio Background/Studio Background.app"
