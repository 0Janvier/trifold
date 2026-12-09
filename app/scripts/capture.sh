#!/bin/bash
# Recette visuelle : lance l'app sur une base d'essai, joue les étapes, capture la fenêtre.
# En recette, la fenêtre est un panneau flottant (couche 101) qui ne prend pas le clavier.
#   capture.sh <binaire> <sortie.png> "<étapes>" [sombre]
set -euo pipefail
bin="$1"; sortie="$2"; etapes="$3"
export TRIFOLD_DATA="${TRIFOLD_DATA:-$HOME/.cache/trifold-essai/data}"
export TRIFOLD_RECETTE="$etapes"
[ "${4:-}" = sombre ] && export TRIFOLD_SOMBRE=1 || export TRIFOLD_CLAIR=1
"$bin" & pid=$!
trap 'kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null || true' EXIT
n=$(awk -F, '{print NF}' <<<"$etapes")
sleep $(( 3 + n * 2 ))
[ -z "${pid:-}" ] && exit 1
wid=$(swift -e 'import CoreGraphics
let l = CGWindowListCopyWindowInfo(.optionOnScreenOnly, kCGNullWindowID) as! [[String: Any]]
for w in l where (w["kCGWindowOwnerPID"] as? Int) == Int(CommandLine.arguments[1])! && [0, 101].contains((w["kCGWindowLayer"] as? Int) ?? -1) { print(w["kCGWindowNumber"]!); break }' "$pid")
screencapture -x -o -l"$wid" "$sortie"
echo "$sortie"
