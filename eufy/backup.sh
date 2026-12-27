#!/usr/bin/env bash
# Daily local backup of HA config + logger data. The archive contains the
# eufy credentials HA stores, so it is chmod 600 and never leaves the VPS
# unless Vidit copies it somewhere encrypted himself.
set -euo pipefail

BASE="${INSTALL_DIR:-/opt/eufy-c28}"
DEST="$BASE/backups"
STAMP="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$DEST"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# Consistent SQLite copy if the logger DB exists.
if [[ -f "$BASE/app/data/eufy_c28.db" ]]; then
  mkdir -p "$TMP/app/data"
  python3 - "$BASE/app/data/eufy_c28.db" "$TMP/app/data/eufy_c28.db" <<'PY'
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close(); src.close()
PY
fi
[[ -f "$BASE/app/config.json" ]] && { mkdir -p "$TMP/app"; cp "$BASE/app/config.json" "$TMP/app/"; }

tar -czf "$DEST/eufy-c28-$STAMP.tar.gz" \
  -C "$BASE" ha-config \
  -C "$TMP" app 2>/dev/null || \
tar -czf "$DEST/eufy-c28-$STAMP.tar.gz" -C "$BASE" ha-config
chmod 600 "$DEST/eufy-c28-$STAMP.tar.gz"

# Keep 14 daily backups.
ls -1t "$DEST"/eufy-c28-*.tar.gz 2>/dev/null | tail -n +15 | xargs -r rm -f
echo "$(date -Is) backup ok: $DEST/eufy-c28-$STAMP.tar.gz ($(du -h "$DEST/eufy-c28-$STAMP.tar.gz" | cut -f1))"
