Tu lis une page de notes manuscrites. L'image se trouve au chemin donné plus bas. Lis-la avec l'outil Read.

Rends UNIQUEMENT un objet JSON valide, sans texte autour ni bloc de code, de la forme suivante.

{
  "reunion": {"objet": "objet de la réunion en 3 à 8 mots", "participants": ["noms des présents"]},
  "fragments": [
    {
      "nature": "tache | rdv | information",
      "texte": "transcription fidèle de l'écriture à la main, retours à la ligne conservés, flèches notées →",
      "imprime": "texte imprimé ou tapé présent sur cette zone (en-tête, document annoté), sinon chaîne vide",
      "date_ecrite": "AAAA-MM-JJ si une date est écrite, sinon null",
      "marque_dossier": "code ou nom de dossier écrit dans la marge ou en tête, sinon null",
      "sujet": "sujet du fragment en 3 à 8 mots",
      "personnes": ["noms propres de personnes, lieux, organismes lus"],
      "taches": [
        {"action": "verbe à l'infinitif + objet", "echeance": "AAAA-MM-JJ ou null", "case": true}
      ],
      "rdv": [
        {"objet": "avec qui ou pour quoi", "date": "AAAA-MM-JJ", "heure": "HH:MM ou null", "duree_min": 60, "lieu": "lieu ou null"}
      ],
      "confiance": 0.0
    }
  ]
}

Règles :
- Un fragment par sujet distinct. Une nouvelle date, un trait horizontal qui barre la page ou un changement net de sujet ouvrent un nouveau fragment. Une page sur un seul sujet donne un seul fragment.
- Transcris sans corriger le fond. Un mot illisible s'écrit [?]. N'invente rien.
- Une tâche n'existe que si la note exprime une action à faire (verbe d'action, case à cocher, « à faire », « TODO », « rappeler », « envoyer », flèche vers une action). « case » vaut true si une case ☐ est dessinée devant.
- « nature » dit ce qu'est surtout le fragment : « tache » s'il ne contient que des choses à faire, « rdv » s'il note un rendez-vous à venir, « information » dans tous les autres cas (idée, fait, analyse, notes prises en réunion).
- Un rendez-vous n'existe que si la note fixe une rencontre, un appel ou une visite à une date future lisible (« RDV mardi 14 h avec X », « visite le 12/01 »). Une date qui ne fait que dater la note n'est pas un rendez-vous. Sans date lisible, pas de rendez-vous.
- « reunion » vaut null, sauf si la page est une prise de notes pendant une réunion, un entretien ou un appel (liste de présents, ordre du jour, tours de parole, décisions).
- « confiance » entre 0 et 1 mesure ta certitude sur la lecture du fragment.
- Abréviations usuelles à reconnaître : RDV, cf., ss., tél., cad.
