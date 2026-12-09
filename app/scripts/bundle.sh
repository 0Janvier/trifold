#!/bin/sh
# Construit « dist-release/Trifold.app » (release, icône, signature Developer ID, runtime renforcé).
# TRIFOLD_SIGN=- pour une signature ad hoc. Lancé depuis n'importe où.
set -e
cd "$(dirname "$0")/../.."
# Le chemin du dossier personnel ne reste pas dans le binaire (chemins des sources dans les messages de panique).
(cd app && CARGO_ENCODED_RUSTFLAGS="--remap-path-prefix=$HOME=~" cargo build --release)
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' app/Cargo.toml | head -1)
APP="dist-release/Trifold.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp app/icons/icon.icns "$APP/Contents/Resources/AppIcon.icns"
cp app/target/release/trifold-app "$APP/Contents/MacOS/trifold-app"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Trifold</string>
  <key>CFBundleDisplayName</key><string>Trifold</string>
  <key>CFBundleIdentifier</key><string>fr.trifold.app</string>
  <key>CFBundleExecutable</key><string>trifold-app</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>CFBundleDevelopmentRegion</key><string>fr</string>
  <key>LSMinimumSystemVersion</key><string>26.0</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>NSHumanReadableCopyright</key><string>Trifold</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppleEventsUsageDescription</key><string>Trifold inscrit dans Rappels et Calendrier les tâches et rendez-vous que vous validez.</string>
  <key>NSCalendarsFullAccessUsageDescription</key><string>Trifold enregistre au Calendrier les rendez-vous que vous validez.</string>
  <key>NSLocationWhenInUseUsageDescription</key><string>Trifold attache la position actuelle à un thème ou à un dossier, à votre demande.</string>
  <key>NSLocationUsageDescription</key><string>Trifold attache la position actuelle à un thème ou à un dossier, à votre demande.</string>
  <key>NSRemindersFullAccessUsageDescription</key><string>Trifold crée dans Rappels les tâches que vous validez.</string>
</dict></plist>
PLIST
# Première identité Developer ID du trousseau, sauf TRIFOLD_SIGN.
SIGN="${TRIFOLD_SIGN:-$(security find-identity -v -p codesigning | sed -n 's/.*"\(Developer ID Application: .*\)"/\1/p' | head -1)}"
[ -n "$SIGN" ] || SIGN=-
if [ "$SIGN" = "-" ]; then
  codesign --force --sign - "$APP"
else
  codesign --force --options runtime --timestamp --entitlements app/scripts/entitlements.plist --sign "$SIGN" "$APP"
fi
codesign --verify --strict "$APP"
echo "$APP"
