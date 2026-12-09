# Banc de lecture

`outils/banc.py` mesure le taux d'erreur par caractère (CER) de chaque moteur sur vos propres pages. Le CER est la distance d'édition rapportée à la longueur de la référence, après mise en minuscules et réduction des espaces.

## Mode d'emploi

1. Déposez quelques pages d'essai dans un dossier scruté et lancez `trifold tout`.
2. Écrivez à la main la transcription exacte de cinq pages dans `~/.cache/trifold-banc/reference/`, un fichier texte par page.
3. Lancez `uv run python outils/banc.py`. Le rapport compare « Vision seul » et « Vision et Apple Intelligence ».

## Lecture du rapport

| Colonne | Sens |
|---|---|
| CER moyen, CER médian | Plus bas, plus juste |
| Temps par page | Lecture et mise en ordre comprises |
| Fragments par page, tâches par page | Découpage obtenu |
| Échecs | Pages non lues |

La transcription parfaite n'est pas requise pour ranger. Les mots-clés des dossiers et des thèmes, et vos corrections, compensent au classement.
