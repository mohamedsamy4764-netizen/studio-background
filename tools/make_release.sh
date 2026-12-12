#!/bin/bash
# Build the clean public copy of the app (code only: no settings, photos, models or cache)
# into dist/repo, ready to push to GitHub.  Usage: tools/make_release.sh OWNER/REPO
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REPO="${1:?give OWNER/REPO, e.g. tools/make_release.sh someone/studio-background}"
OUT="${STUDIO_REPO_DIR:-$HOME/Library/Application Support/Studio Background/repo}"  # on the Mac disk: git needs real file permissions
mkdir -p "$OUT"
# keep .git if it is there, replace everything else
find "$OUT" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
mkdir -p "$OUT/app/static" "$OUT/tools" "$OUT/docs"
cp "$ROOT"/app/*.py "$OUT/app/"
cp "$ROOT"/app/static/index.html "$ROOT"/app/static/i18n.json "$OUT/app/static/"
cp "$ROOT"/tools/make_zip.sh "$ROOT"/tools/make_release.sh "$OUT/tools/"
cp "$ROOT"/docs/index.html "$OUT/docs/"
touch "$OUT/docs/.nojekyll"
cp "$ROOT"/requirements.txt "$ROOT"/pyproject.toml "$ROOT"/Setup.command "$ROOT"/Setup.bat \
   "$ROOT"/README.txt "$ROOT"/README.md "$ROOT"/install.sh "$ROOT"/install.ps1 "$OUT/"
chmod +x "$OUT/Setup.command" "$OUT/install.sh" "$OUT"/tools/*.sh
for f in "$OUT/README.md" "$OUT/install.sh" "$OUT/install.ps1"; do
  sed -i "" "s#__REPO__#$REPO#g; s#__OWNER__#${REPO%%/*}#g" "$f"
done
cat > "$OUT/.gitignore" <<'EOF'
data/
dist/
.venv/
__pycache__/
._*
.DS_Store
*.app
EOF
cat > "$OUT/.gitattributes" <<'EOF'
*.bat text eol=crlf
*.ps1 text eol=crlf
*.sh text eol=lf
*.command text eol=lf
EOF
echo "$OUT"
