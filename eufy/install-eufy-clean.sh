#!/usr/bin/env bash
# Install/update the eufy-clean custom component (robovac_mqtt) into
# ha-config/custom_components/. Idempotent; backs up the previous copy.
# Usage: install-eufy-clean.sh [ha-config-dir]
# Env:   EUFY_FORK=smcneece/eufy-clean  EUFY_REF=main
set -euo pipefail

HA_CONFIG="${1:-/opt/eufy-c28/ha-config}"
FORK="${EUFY_FORK:-smcneece/eufy-clean}"
REF="${EUFY_REF:-main}"
DEST="$HA_CONFIG/custom_components/robovac_mqtt"
MARKER="$DEST/.eufy-clean-source"
WANT="$FORK@$REF"

if [[ -f "$MARKER" && "$(cat "$MARKER")" == "$WANT" && -f "$DEST/manifest.json" ]]; then
  echo "eufy-clean $WANT already installed, skipping."
  exit 0
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
echo "Downloading $WANT ..."
curl -fsSL "https://codeload.github.com/${FORK}/tar.gz/refs/heads/${REF}" -o "$TMP/src.tgz"
tar -xzf "$TMP/src.tgz" -C "$TMP"
SRC="$(find "$TMP" -maxdepth 4 -type d -path '*/custom_components/robovac_mqtt' | head -1)"
if [[ -z "$SRC" || ! -f "$SRC/manifest.json" ]]; then
  echo "ERROR: custom_components/robovac_mqtt not found in $WANT tarball." >&2
  exit 1
fi

if [[ -d "$DEST" ]]; then
  BACKUP="${INSTALL_DIR:-$(dirname "$HA_CONFIG")}/backups/robovac_mqtt.$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$(dirname "$BACKUP")"
  cp -a "$DEST" "$BACKUP"
  echo "Previous component backed up to $BACKUP"
fi

mkdir -p "$DEST"
rsync -a --delete --exclude '.eufy-clean-source' "$SRC"/ "$DEST"/

# Some forks omit runtime deps from manifest.json (observed on upstream:
# HA then fails with "No module named 'google'"). Ensure they are declared
# so HA installs them into its venv on load.
python3 - "$DEST/manifest.json" <<'PY'
import json, sys
path = sys.argv[1]
with open(path) as f:
    manifest = json.load(f)
reqs = manifest.get("requirements", [])
have = {r.split("=")[0].split(">")[0].split("<")[0].strip().lower() for r in reqs}
for dep in ("protobuf", "Pillow", "paho-mqtt"):
    if dep.lower() not in have:
        reqs.append(dep)
manifest["requirements"] = reqs
with open(path, "w") as f:
    json.dump(manifest, f, indent=2)
    f.write("\n")
print("manifest requirements:", ", ".join(reqs))
PY

echo "$WANT" > "$MARKER"
echo "eufy-clean $WANT installed to $DEST"
echo "Restart HA to load it: docker compose -f ${INSTALL_DIR:-$(dirname "$HA_CONFIG")}/docker-compose.yml restart homeassistant"
