# Simulations navigateur

Ces scripts pilotent l'interface réelle dans un Chromium sans affichage. Ils
ont trouvé des défauts qu'aucun test unitaire ne voyait : une couche absente
d'un projet restauré, une fonction écrasée par une homonyme, un ombrage
nocturne du mauvais côté du terminateur.

## Installation

```bash
pip install -r ../../requirements-dev.txt
playwright install chromium
npm install            # Leaflet et three.js servis localement, sans CDN
```

## Lancer

Le serveur doit tourner, avec un compte `maxtest` / `onepiece651` :

```bash
python3 -m uvicorn app.main:app --port 8011 &
python3 sim_matrix.py      # toutes les couches, projet, PDF complet
python3 sim_cross.py       # langue, unités, coordonnées, effacements croisés
python3 sim_full.py        # parcours de base
python3 sim_heavy.py       # vue 3D, export PNG, rapport
python3 sim_mcda.py        # analyse multicritère
python3 sim_new.py         # profil, dérive, partage, animation
python3 sim_ais.py         # navires AIS
python3 sim_sun.py         # soleil, isolignes, ombres
```

Chaque script sort `RÉSULTAT: n / n | échecs:` et un code de retour non nul
si quelque chose a cassé.

## Rejouer en anglais

L'interface détecte la langue du navigateur. Pour exercer les deux :

```bash
MD_LOCALE=en-US MD_FORCE_LANG=en python3 sim_matrix.py
```

## Pourquoi les API externes sont simulées

Les scripts interceptent les appels sortants et répondent par des jeux
synthétiques. Les tests restent donc reproductibles, rapides, et ne
consomment pas les quotas des services gratuits.
