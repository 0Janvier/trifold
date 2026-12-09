# Raccourci iOS « Vers Trifold »

Le raccourci dépose une photo de note papier dans `iCloud Drive › Trifold › Dépôt`, le dossier scruté par défaut. Le Mac lit ce dossier à chaque scrutation, lancée dans l'app ou par le passage de fond (Réglages › Passage de fond). L'original reste en place, Trifold n'en garde qu'une copie dans sa base.

Un fichier `.shortcut` signé ne se fabrique pas hors de l'app Raccourcis, d'où la construction à la main, deux minutes.

## Construction (iPhone ou iPad)

1. App **Fichiers** › iCloud Drive, créer le dossier `Trifold`, puis le dossier `Dépôt` à l'intérieur.
2. App **Raccourcis** › `+` › nommer le raccourci « Vers Trifold ».
3. Action **Prendre une photo** (ou **Sélectionner des photos**, « Sélectionner plusieurs » activé, pour une pile de feuilles).
4. Action **Enregistrer le fichier**.
   - « Demander où enregistrer » désactivé.
   - Destination, `iCloud Drive › Trifold › Dépôt` (toucher le dossier proposé et choisir `Dépôt`).
   - « Écraser si le fichier existe » désactivé.
5. Réglages du raccourci (icône ⓘ) › activer **Afficher dans la feuille de partage**, type d'entrée **Images**. Le raccourci sert alors aussi depuis Photos.
6. Facultatif, ajouter le raccourci à l'écran d'accueil ou au bouton Action.

## Usage

- Photo d'une ou plusieurs feuilles, à plat, page entière dans le cadre. La géolocalisation de la photo, quand elle existe, sert de signal « lieu » au classement.
- Depuis Photos ou un message, Partager › « Vers Trifold ».
- Sans raccourci, Partager › Enregistrer dans Fichiers › `Trifold › Dépôt` donne le même résultat.

## Vérification

Sur le Mac, la note paraît dans la boîte à trier de l'app à la scrutation suivante (`trifold a-trier` en ligne de commande). Pour forcer une scrutation, `trifold tout`.
