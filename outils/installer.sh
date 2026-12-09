#!/bin/bash
# Installe le moteur dans ~/Library/Application Support/Trifold (venv à part, aide Swift compilée).
# Le passage de fond ne s'installe pas ici : il s'active dans les réglages de l'app (trifold fond --active).
set -euo pipefail
ici="$(cd "$(dirname "$0")/.." && pwd)"
dest="${TRIFOLD_DATA:-$HOME/Library/Application Support/Trifold}"

mkdir -p "$dest/bin" "$dest/journaux"

# Agent de fond d'une version 0.3 : déchargé, plist rangé dans $dest/ancien. Le nouveau s'active dans l'app.
for ancien in $(ls "$HOME/Library/LaunchAgents" 2>/dev/null | sed -n 's/^\(.*\.trifold\)\.plist$/\1/p'); do
  plist="$HOME/Library/LaunchAgents/$ancien.plist"
  if [ -f "$plist" ] && [ -z "${TRIFOLD_DATA:-}" ]; then
    launchctl bootout "gui/$(id -u)/$ancien" 2>/dev/null || true
    mkdir -p "$dest/ancien"
    mv "$plist" "$dest/ancien/"
    echo "Ancien agent $ancien déchargé, plist rangé dans $dest/ancien/ (trifold fond --active pour le nouveau)"
  fi
done

# Environnement figé : une copie du moteur dans un venv à part, le dépôt peut bouger sans casser le passage.
uv venv --quiet --allow-existing --python 3.14 "$dest/venv"
uv pip install --quiet --python "$dest/venv/bin/python" --reinstall-package trifold "$ici"

cat > "$dest/bin/trifold" <<EOF
#!/bin/bash
export PATH="\$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
exec "$dest/venv/bin/python" -m trifold.cli "\$@"
EOF
chmod +x "$dest/bin/trifold"

TRIFOLD_DATA="$dest" "$ici/outils/build.sh" >/dev/null

"$dest/bin/trifold" version
