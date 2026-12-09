# Contribuer à Trifold

Merci de votre intérêt. Le projet est jeune et tenu sur du temps libre, les réponses peuvent prendre quelques jours.

## Signaler un problème

Ouvrez un ticket avec le gabarit « Anomalie ». Indiquez la version (`trifold version`), la version de macOS, la commande lancée et le message obtenu.

**Ne joignez jamais une page de notes réelle.** Une page manuscrite contient souvent des noms, des adresses ou des informations privées. Pour montrer un défaut de lecture, écrivez une page d'essai sans contenu personnel.

## Proposer une modification

1. Ouvrez d'abord un ticket pour toute modification qui dépasse une correction simple, afin d'accorder l'approche avant le code.
2. Créez une branche à partir de `main`.
3. Lancez les tests.

   ```bash
   uv sync
   uv run pytest
   ```

4. Ouvrez une demande de fusion qui décrit le besoin, le changement et la façon dont vous l'avez vérifié.

## Conventions

- **Langue.** Le code, les commandes, les messages et la documentation sont en français. Les messages de commit sont en anglais, à l'impératif, avec la version entre crochets (`[v0.1.5] Fix page split on rotated photos`).
- **Commits.** Un commit porte un seul changement.
- **Style.** Du code simple, sans abstraction en avance sur le besoin. Un commentaire explique une raison, il ne répète pas le code.
- **Tests.** Tout changement du moteur vient avec son test. Les tests n'écrivent que dans un dossier temporaire (`TRIFOLD_DATA`) et ne touchent aucun service en ligne.
- **Données.** Les jeux d'essai sont inventés. Aucun nom réel, aucune page réelle, aucun chemin propre à une machine dans le code, les tests ou la documentation.

## Règles que le code doit garder

- Un fichier déposé par l'utilisateur n'est ni déplacé ni modifié à sa place d'origine.
- Une étiquette posée par l'utilisateur n'est jamais remplacée par le rangement automatique.
- Les fichiers produits restent du Markdown lisible sans Trifold.

## Licence des contributions

Toute contribution est publiée sous la licence [MIT](LICENSE) du projet.
