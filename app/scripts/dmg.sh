#!/bin/zsh
# Construit dist-release/Trifold_<version>_aarch64.dmg (dmgbuild, lien Applications), signé Developer ID.
set -euo pipefail
cd "$(dirname "$0")/../.."
app/scripts/bundle.sh
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' app/Cargo.toml | head -1)
DMG="dist-release/Trifold_${VERSION}_aarch64.dmg"
SIGN="${TRIFOLD_SIGN:-$(security find-identity -v -p codesigning | sed -n 's/.*"\(Developer ID Application: .*\)"/\1/p' | head -1)}"
rm -f "$DMG"
uvx dmgbuild -s app/scripts/dmg-settings.py "Trifold" "$DMG" >/dev/null
if [[ -n "$SIGN" ]]; then
  codesign --force --timestamp --sign "$SIGN" "$DMG"
  codesign --verify "$DMG"
fi
echo "$PWD/$DMG"
