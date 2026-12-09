<p align="center">
  <img src="app/icons/icon.png" width="128" alt="Icône de Trifold">
</p>

<h1 align="center">Trifold</h1>

<p align="center">
  <strong>Pour ceux qui pensent mieux un stylo à la main.</strong><br>
  Vos pages manuscrites lues, rangées par dossier et par thème, transformées en tâches, en rendez-vous et en Markdown.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/macOS-26%2B-111111?logo=apple&logoColor=white" alt="macOS 26 ou plus récent">
  <img src="https://img.shields.io/badge/Apple%20Silicon-requis-555555" alt="Apple Silicon requis">
  <img src="https://img.shields.io/badge/IA-locale%20ou%20Claude-2e7d5b" alt="IA locale ou Claude">
  <img src="https://img.shields.io/badge/licence-MIT-3b6ea5" alt="Licence MIT">
</p>

<p align="center">
  <img src="docs/captures/boite-a-trier.png" width="860" alt="La boîte à trier : la page manuscrite à gauche, les fragments lus et leurs propositions de dossier et de thème à droite">
</p>

> **In English.** Trifold is for people who still think with a pen. It reads your handwritten pages (scans and phone photos) on your Mac, files each note under a project and a theme, and turns tasks into Reminders, appointments into Calendar events and everything into plain Markdown. Reading can run fully on-device (Vision and Apple Intelligence) or call Claude for hard pages, and a single switch forbids anything from leaving the Mac. The interface and the documentation are in French.

## Pourquoi Trifold

Quand on passe ses journées à écrire au stylo, on finit par avoir des notes partout. Le carnet de réunion, la feuille volante griffonnée au téléphone, la tablette e-ink, le dos d'une convocation, la photo d'un tableau blanc. Chaque page contient un peu de tout, une idée pour un projet, deux tâches pour un autre, un rendez-vous noté dans la marge, et le tout se perd dès que la page est tournée.

Les solutions existantes demandent presque toujours de renoncer à quelque chose. Les applications de prise de notes veulent qu'on écrive sur leur écran, avec leur stylet, dans leur format. La reconnaissance d'écriture des tablettes transcrit la page, puis la laisse dans un dossier où personne ne la relit. Les outils de tâches attendent qu'on recopie à la main ce qu'on vient déjà d'écrire à la main. Et les services qui savent vraiment lire une écriture pressée envoient chaque page dans le nuage, ce qui n'est pas toujours possible quand on écrit des choses confidentielles.

Trifold part de l'habitude inverse. On continue d'écrire comme avant, sur le papier qu'on aime. Le Mac lit les pages, découpe chaque page en fragments, propose pour chacun un dossier et un thème, relève les tâches et les rendez-vous, et écrit le tout en Markdown ordinaire. On garde la main sur ce qui compte. Un fragment douteux attend dans une boîte à trier, une tâche ne part dans Rappels qu'après un geste, et chaque correction rend les propositions suivantes plus justes.

## En bref

- **Il collecte.** Les scans et les photos déposés dans des dossiers que vous choisissez. Une photo qui montre plusieurs feuilles est découpée et redressée.
- **Il lit.** Vision transcrit la page sur le Mac. Les pages douteuses passent, selon votre réglage, chez Apple Intelligence (sur l'appareil) ou chez Claude.
- **Il range.** Chaque fragment reçoit un dossier et un thème. Les cas sûrs sont rangés d'office, les autres attendent votre avis, et vos gestes guident la suite.
- **Il relève les tâches et les rendez-vous.** Une case dessinée devant une ligne, une flèche, une date, une heure. Rien ne part dans Rappels ou dans Calendrier sans votre accord.
- **Il écrit du Markdown.** Une note par fragment, un fichier par dossier, par thème et par jour, dans le dossier du Finder de votre choix (un coffre Obsidian, par exemple). Les fichiers restent lisibles sans Trifold.
- **Il se corrige à la main.** Un fragment mal lu se reprend dans l'app (touche M), et la lecture d'origine reste à un geste.

## IA locale ou Claude, à vous de choisir

Trifold propose quatre moteurs de lecture, réglables dans l'app.

| Moteur | Ce qui lit | Ce qui sort du Mac |
|---|---|---|
| **Mixte** (par défaut) | Vision d'abord, Claude pour les seules pages où la lecture locale reste douteuse | les pages douteuses |
| **Apple seul** | Vision, puis Apple Intelligence pour la mise en ordre, le classement et les tâches | rien |
| **Claude** | Claude pour chaque page | toutes les pages lues |
| **Vision seul** | Vision, sans modèle de langue | rien |

L'interrupteur **IA locales uniquement** passe au-dessus de tout le reste. Une fois activé, aucun appel à Claude n'est fait, même si le moteur choisi le prévoit, même pour l'arbitrage d'un classement ou la rédaction d'une fiche de synthèse. Le moteur mixte devient alors Apple seul. Sans la ligne de commande [Claude Code](https://claude.com/claude-code) installée, Trifold fonctionne de la même manière, entièrement sur l'appareil.

```bash
trifold regle ia_locale oui      # rien ne quitte le Mac
trifold regle moteur apple       # Vision et Apple Intelligence
```

## Le parcours d'une page

```mermaid
flowchart LR
    A["Scans,<br>photos"] --> B["Vision<br>transcription"]
    B --> C{"Lecture<br>sûre ?"}
    C -- oui --> D["Fragments, tâches,<br>rendez-vous"]
    C -- non --> E["Apple Intelligence<br>ou Claude"]
    E --> D
    D --> F{"Confiance<br>suffisante ?"}
    F -- oui --> G["Rangé par dossier<br>et par thème"]
    F -- non --> H["Boîte à trier"]
    H -- votre geste --> G
    G --> I["Markdown"]
    G -. à votre demande .-> J["Rappels"]
    G -. à votre demande .-> K["Calendrier"]
```

## En images

| | |
|:--:|:--:|
| <img src="docs/captures/par-dossier.png" alt="Notes rangées par dossier"><br>**Notes.** Les fragments d'un dossier ou d'un thème, dans l'ordre des pages. | <img src="docs/captures/a-faire.png" alt="Vue À faire"><br>**À faire.** Les tâches et les rendez-vous relevés, à retenir ou à écarter. |
| <img src="docs/captures/recherche.png" alt="Recherche plein texte"><br>**Recherche.** Plein texte sur toutes les pages lues. | <img src="docs/captures/rendez-vous.png" alt="Fiche d'un rendez-vous"><br>**Rendez-vous.** Objet, date, heure et calendrier, relus avant l'enregistrement. |

<p align="center">
  <img src="docs/captures/reglages.png" width="640" alt="Réglages"><br>
  <strong>Réglages.</strong> Dossiers scrutés, lecture et IA locale, thèmes, dossiers, apparence.
</p>

Les captures montrent la base de démonstration du dépôt. Les pages y sont dessinées par un script et tous les noms sont inventés.

## Essayer en deux minutes

La base de démonstration tient dans `~/.cache/trifold-demo`. Avec `TRIFOLD_PROJECTIONS=0`, rien n'en sort (aucun rappel, aucun événement, le Markdown s'écrit dans la base).

```bash
uv sync
uv run python outils/demo.py     # quatre pages manuscrites inventées, deux dossiers, les réglages

export TRIFOLD_DATA="$HOME/.cache/trifold-demo/data" \
       TRIFOLD_BIN="$HOME/.cache/trifold-demo/data/bin/trifold" \
       TRIFOLD_PROJECTIONS=0 TRIFOLD_IA_LOCALE=1

outils/build.sh                  # compile l'aide native (Vision, Apple Intelligence, Rappels, Calendrier)
uv run trifold tout              # lit et range les quatre pages
app/scripts/bundle.sh            # construit l'app (quelques minutes la première fois)
"dist-release/Trifold.app/Contents/MacOS/trifold-app"
```

Pour tout effacer ensuite, supprimez le dossier `~/.cache/trifold-demo`.

## Prérequis

- macOS 26 ou plus récent, sur Apple Silicon.
- [uv](https://docs.astral.sh/uv/) pour le moteur (il fournit Python 3.12 ou plus récent).
- Les outils de ligne de commande Xcode (`xcode-select --install`) pour l'aide native en Swift.
- [Rust](https://rustup.rs) pour construire l'app.
- En option, Apple Intelligence activé, pour la mise en ordre du texte sur l'appareil.
- En option, la ligne de commande [Claude Code](https://claude.com/claude-code) installée et connectée, pour la lecture des pages difficiles.

## Installation

```bash
uv sync
outils/installer.sh    # moteur et aide native dans ~/Library/Application Support/Trifold
app/scripts/dmg.sh     # app et image disque dans dist-release/
```

Ouvrez l'image disque et glissez l'app dans Applications. Au premier lancement, ajoutez un dossier scruté dans **Trifold › Réglages…** (⌘,) et choisissez votre moteur de lecture.

Sans identité Developer ID dans le trousseau, l'app reçoit une signature locale et se lance sur le Mac qui l'a construite. Pour forcer cette signature, `TRIFOLD_SIGN=- app/scripts/dmg.sh`.

macOS demande l'accès à Rappels, à Calendrier et à la position au moment où vous vous en servez pour la première fois.

## Au clavier

Trifold se pilote sans souris. Les lettres de choix sont voisines sur un clavier AZERTY.

| Touche | Effet |
|---|---|
| `⏎` | Valider la proposition de dossier et de thème |
| `⇧⏎` | Valider toute la page |
| `A` `Z` `E` | Prendre une autre proposition de dossier |
| `Q` `S` `D` | Prendre une autre proposition de thème |
| `⌘K` | Chercher un dossier, reclasser un fragment |
| `J` `K` ou `↓` `↑` | Fragment suivant, précédent |
| `M`, `⇧M` | Modifier le texte du fragment, revenir à la lecture d'origine |
| `T` | Retenir la tâche du fragment |
| `R` `V` | Créer le rappel, enregistrer le rendez-vous |
| `X` `⌫` | Tâche faite, tâche écartée (vue À faire) |
| `⌘1` `⌘2` `⌘3` | Trier, Notes, À faire |
| `⌘F` | Rechercher |
| `⌘,` | Réglages |

## Réglages

Tout se règle dans l'app, menu **Trifold › Réglages…** (⌘,), ou en ligne de commande par `trifold regle`, `trifold sources`, `trifold themes`, `trifold dossiers` et `trifold racines`.

- **Dossiers scrutés**, ajoutés par le Finder, chacun pour les scans, les photos ou les deux.
- **Lecture**, moteur, interrupteur « IA locales uniquement », profil de l'auteur des notes (métier, sigles usuels) et seuil de classement.
- **Thèmes**, aucun au premier lancement, à créer, renommer ou retirer, avec description, mots-clés, liste de Rappels, calendrier et lieu.
- **Dossiers**, créés dans l'app ou lus dans une racine du Finder (chaque sous-dossier compte pour un dossier), avec thème, mots-clés et lieu.
- **Rappels et Calendrier**, liste par défaut, priorité, durée d'un rendez-vous.
- **Notes Markdown**, dossier de sortie, écriture active ou coupée.
- **Apparence** et **passage de fond** (lecture automatique même app fermée, coupée par défaut).

Une racine du Finder peut aussi porter des fiches Markdown dont le frontmatter (`theme:` ou `perimetre:`) donne le thème de chaque dossier. Un logiciel métier se branche par un **connecteur**, un module Python qui expose `charger(cfg)` (et, au besoin, `agenda(cfg, debut, fin)`) et que l'on déclare dans la clé `connecteurs` de `reglages.json`.

## Ligne de commande

Le moteur fait tout ce que fait l'app.

```bash
trifold reglages                              # tous les réglages, en JSON
trifold regle ia_locale oui                   # interdit tout appel à Claude
trifold sources --ajoute ~/Scans --nature scans
trifold themes ajoute "Voyages" --mots "train, hôtel"
trifold racines --ajoute ~/Projets --theme perso
trifold tout                                  # collecte, lecture, rangement, Markdown
trifold a-trier                               # fragments qui attendent une étiquette
trifold chercher mot1 mot2                    # recherche plein texte
trifold texte 12 "Texte corrigé"              # remplace le texte du fragment 12
trifold rappel 12 --cree                      # inscrit la tâche 12 dans Rappels
trifold rdv 3 --cree                          # enregistre le rendez-vous 3 au Calendrier
```

Formats acceptés : JPEG, PNG, HEIC, TIFF et PDF. Le guide [docs/raccourci-ios.md](docs/raccourci-ios.md) décrit un raccourci iPhone qui dépose une photo dans un dossier scruté.

## Vos données

- La base, les images et les copies des originaux restent sur votre Mac, dans `~/Library/Application Support/Trifold` (ou dans le dossier donné par `TRIFOLD_DATA`).
- Un scan ou une photo reste à sa place, intact. Trifold travaille sur une copie.
- Avec le moteur Apple seul ou Vision seul, ou avec « IA locales uniquement », aucune page ne quitte le Mac. Avec Claude, seules les pages envoyées pour lecture partent, par la ligne de commande Claude Code de votre compte.
- Trifold n'envoie aucune statistique d'usage.

## Limites connues

- **La lecture d'une écriture manuscrite reste imparfaite.** Une écriture serrée ou une photo sombre donnent des mots faux. L'image de la page reste affichée à côté du texte, et un mot incertain est marqué `[?]`.
- **Les dates relatives sont parfois mal résolues.** « Jeudi 14 h » ou « avant mars » peuvent tomber sur le mauvais jour. Chaque rendez-vous se relit dans sa fiche avant l'enregistrement.
- **L'interface est en français.** Les pages en français sont les seules à avoir été essayées.
- **L'app construite sur votre Mac n'est pas notarisée.** Elle se lance sur ce Mac, Gatekeeper la refuse sur un autre.

## Développement

```bash
uv sync
uv run pytest
```

```text
moteur/trifold/    moteur Python (collecte, lecture, rangement, Markdown)
app/               app macOS (Rust, GPUI)
outils/            aide native Swift, installation, base de démonstration, banc de lecture
tests/             tests du moteur
docs/              guides et captures
```

Le banc de lecture ([docs/banc-lecture.md](docs/banc-lecture.md)) mesure la qualité de la transcription sur vos propres pages. Pour proposer une modification, lisez [CONTRIBUTING.md](CONTRIBUTING.md). Pour signaler une faille, lisez [SECURITY.md](SECURITY.md).

## Licence

[MIT](LICENSE).

Trifold est un projet indépendant, sans lien avec Apple Inc. ou Anthropic. Apple, macOS, Rappels, Calendrier, Vision et Apple Intelligence sont des marques d'Apple Inc. Claude est une marque d'Anthropic.
