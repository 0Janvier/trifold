#!/bin/bash
# Compile l'aide native (Vision, EventKit, Foundation Models, CoreLocation) et l'installe dans le dossier de données.
set -euo pipefail
ici="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$ici/bin"
swiftc -O -swift-version 5 -o "$ici/bin/trifold-outils" "$ici/trifold-outils.swift"
dest="${TRIFOLD_DATA:-$HOME/Library/Application Support/Trifold}/bin"
mkdir -p "$dest"
cp "$ici/bin/trifold-outils" "$dest/"
echo "$dest/trifold-outils"
