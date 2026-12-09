# Journal des versions

Le format suit [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/) et les numéros suivent le [versionnage sémantique](https://semver.org/lang/fr/). Avant la version 1.0, le format de la base peut changer d'une version mineure à l'autre.

## [0.4.0] - 2026-12-09

Fusion de Trifold 0.3.1 et de l'édition Apple (1.0.1). L'interface de 0.3.1 est gardée, les réglages complets de l'édition Apple y entrent, et Claude devient optionnel.

### Ajouté
- Réglage `ia_locale` (« IA locales uniquement ») : aucun appel à Claude, ni pour la lecture, ni pour l'arbitrage d'un classement, ni pour la rédaction des fiches. Le moteur mixte devient alors Apple seul. Variable `TRIFOLD_IA_LOCALE=1`.
- Moteur `apple` : Vision, puis Apple Intelligence (Foundation Models) pour la mise en ordre, le classement et les tâches, sur l'appareil. Sans Claude installé, le moteur mixte passe de lui-même par Apple Intelligence.
- Réglage `profil` : une phrase sur l'auteur des notes (métier, sigles usuels), transmise au modèle de lecture.
- Réglages complets dans l'app (⌘,) : dossiers scrutés, lecture et IA locale, thèmes, dossiers, racines du Finder, Rappels et Calendrier, Markdown, apparence, passage de fond.
- Thèmes et dossiers créés, renommés et retirés dans l'app, avec description, mots-clés, liste de Rappels, calendrier et lieu.
- Connecteurs : un module Python déclaré dans `connecteurs` fournit des dossiers (`charger`) et, au besoin, des rendez-vous (`agenda`).
- Racines du Finder à fiches Markdown : le thème de chaque dossier se lit dans le frontmatter (`theme` ou `perimetre`), avec un préfixe et des alias par racine.
- Base de démonstration (`outils/demo.py`) et captures prises sur elle.

### Modifié
- Thèmes, listes de Rappels, racines et dépôts ne sont plus écrits dans le code : tout vient de `reglages.json`. Les anciennes clés (`depot_scans`, `depot_photos`, `listes_par_theme`, `moteur_lecture`) sont reprises à la lecture.
- Les étiquettes posées à la main portent l'origine `utilisateur`. La base est migrée à l'ouverture.
- Le passage de fond s'active dans les réglages de l'app (`trifold fond --active`), sous le label `fr.trifold.app`.
- `trifold depot` laisse la place à `trifold sources`.
- Aucun thème n'est déclaré d'office. Au premier lancement, l'utilisateur crée les siens, et un fragment reste sans thème tant qu'il n'en existe aucun.
- Exemples des tests et des consignes de lecture rendus neutres.

### Retiré
- Connexion à la tablette reMarkable (collecte par rmapi, commandes `collecte`, `rendu` et `tablette`, option `tout --sans-tablette`, réglage `tablette`). Trifold lit les scans et les photos déposés dans les dossiers scrutés. Les pages déjà lues restent dans la base.

## [0.3.1] - 2026-12-08

### Ajouté
- Commande `texte ID [TEXTE | -]` : remplace le texte d'un fragment. La lecture d'origine reste en base (`texte_lu`) et `texte ID --retablit` la rend. Sans texte, la commande affiche la fiche du fragment. Un mot illisible se note `[?]`.
- App : le texte d'un fragment se modifie à sa place, dans Trier, Notes et Recherche. M ou un double-clic ouvre l'édition, ⌘⏎ enregistre, Échap abandonne (deux fois si le texte a changé), ⇥ saute au mot douteux suivant, ⇧M rend la lecture d'origine. Un fragment modifié porte la pastille « modifié ».
- Quand une page est relue, le texte modifié et les étiquettes posées à la main suivent le nouveau fragment le plus proche de l'ancienne lecture. Une correction sans fragment proche part au journal avec son texte.

### Corrigé
- App 0.3.0 : Trier, Notes et Recherche restaient vides alors que les compteurs étaient justes (identifiant de page lu comme un nombre).

### Modifié
- Recette de l'app (`TRIFOLD_RECETTE`) : la fenêtre d'essai est un panneau flottant qui ne prend pas le clavier.

## [0.3.0] - 2026-12-07

### Ajouté
- Seuils de classement d'office par axe (`seuil_theme`, `seuil_aucun`), lus dans `reglages.json`. Commande `seuils`, qui repose les étiquettes d'office sans recalcul ni appel au modèle.
- Commande `bruit` : les restes de découpage (moins de deux mots lisibles, sans tâche ni rendez-vous) passent à l'état `bruit`. Ils restent cherchables, rien n'est supprimé.
- Commande `natures` : un fragment qui porte une tâche prend la nature « tâche », une date à venir avec une heure ou un mot de rendez-vous donne un rendez-vous proposé. Règles locales sur le texte déjà lu.
- Commande `tablette` et réglage `tablette_exclus` : dossiers de la tablette lus ou exclus, choisis dans les réglages de l'app.
- `tache` accepte plusieurs identifiants.
- App : ⇧⏎ valide une page entière (Trier), ⇧⏎ et ⇧⌫ retiennent ou écartent toutes les tâches d'un fragment (À faire), tâches de plus de 30 jours repliées sous « Plus anciennes » (O).

### Modifié
- Moteur de lecture `mixte` par défaut : Vision d'Apple d'abord, Claude seulement pour les pages de la tablette ou une lecture locale incertaine (`seuil_vision`, confiance minimale par ligne).
- App en trois onglets (Trier, Notes, À faire). Recherche par ⌘F, réglages par ⌘,.
- `trifold tout` écarte le bruit et retrouve les natures entre la lecture et le classement.

## [0.2.0] - 2026-12-07

### Ajouté
- Trois natures d'information par fragment : tâche, rendez-vous, information.
- Rappels : fiche pré-remplie (titre, échéance, liste, priorité), création immédiate dans Rappels d'Apple, et retour de la coche (tâche « faite »).
- Rendez-vous : fiche (titre, date, heure, durée, lieu, calendrier) et enregistrement au Calendrier d'Apple, par EventKit ou, à défaut, par l'app Calendrier.
- Connaissances en Markdown : une note par fragment, un fichier chronologique par dossier et par thème, un journal par jour, les comptes rendus de réunion, les index « Tâches » et « Rendez-vous ».
- Dossiers lus hors de la base : sous-dossiers d'un coffre Obsidian et racines du Finder, chacune rattachée à un thème (commande `racines`, section « Dossiers lus » de l'app). Rien n'y est écrit.
- App : touches R (rappel) et V (rendez-vous), vue « À faire » en deux sections, pastille de nature dans la boîte à trier.

### Modifié
- Le projet s'appelle Trifold (ancien nom, Nautilus). `outils/installer.sh` reprend les données de l'ancien dossier par copie et range l'ancien LaunchAgent.
- Les variables d'environnement portent le préfixe `TRIFOLD_`. L'ancien préfixe reste lu.

## [0.1.4] - 2026-12-04

### Ajouté
- Choix des dossiers surveillés (scans, photos) par la commande `depot` et dans l'app.
- Vue « Dossiers scrutés » dans l'app, avec le nombre de fichiers en attente.
- Option `tout --sans-tablette` pour un passage sur les seuls dossiers surveillés.

## [0.1.3] - 2026-12-04

### Ajouté
- App macOS native (Rust, GPUI) : boîte à trier au clavier, vues par étiquette, tâches, recherche, thèmes clair et sombre.
- Icône, scripts de construction du bundle et de l'image disque.

### Modifié
- Les gestes de l'utilisateur (poser une étiquette, valider) ne sont plus bloqués pendant un passage de lecture.

## [0.1.2] - 2026-12-04

### Ajouté
- Script d'installation et passage automatique toutes les 30 minutes (LaunchAgent).
- Guide du raccourci iPhone qui dépose une photo dans le dossier surveillé.

## [0.1.1] - 2026-12-04

### Ajouté
- Banc de lecture (`outils/banc.py`), qui mesure le taux d'erreur par caractère de chaque moteur sur un jeu de pages.

## [0.1.0] - 2026-12-04

### Ajouté
- Collecte des carnets reMarkable par rmapi, en lecture seule.
- Collecte des scans et photos (JPEG, PNG, HEIC, TIFF, PDF), découpe et redressement des feuilles, pages blanches écartées.
- Lecture des pages par modèle de langage ou par Vision d'Apple, découpage en fragments, relevé des tâches.
- Rangement des fragments par étiquette avec score de confiance, boîte à trier, apprentissage à partir des corrections.
- Écriture d'une note Markdown par jour dans le dossier choisi.
- Recherche plein texte.