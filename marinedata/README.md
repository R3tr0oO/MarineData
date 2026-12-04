# MarineData v2 — Architecture Python (FastAPI)

Migration de l'application monofichier HTML vers une architecture client/serveur
industrialisable : backend **FastAPI**, base de données (**SQLite** par défaut,
**PostgreSQL/PostGIS**-ready), frontend Leaflet inchangé fonctionnellement mais
branché sur l'API.

```
frontend Leaflet (app/static/index.html)
        ↕  REST /api/*
FastAPI  ── proxys anti-CORS + cache serveur (Nominatim, Overpass, Open-Meteo,
             USGS, ERDDAP/ETOPO, HYCOM)
         ── persistance : projets, datasets, historique de recherche
         ── calculs géo serveur : isobathes marching squares (numpy vectorisé)
        ↕  SQLAlchemy 2
SQLite (défaut)  /  PostgreSQL + PostGIS (DATABASE_URL)
```

**Projets — schéma GeoJSON v3** : l'export/sauvegarde inclut désormais TOUTES
les couches : vue (+ état ZEE), bathymétrie, courants, sédiments, nuages, T° air,
**couche scalaire (T° eau/vagues) avec sa grille, sa source, sa date et son
opacité**, et les **marqueurs** — le tout restauré à l'identique à l'import. À la
sauvegarde, le serveur **analyse le GeoJSON** et stocke en colonnes un résumé
interrogeable (`layers` JSON, `bbox`, `schema_version`) affiché dans la liste
des projets (🗄️). Note : nouvelles colonnes → supprimer `data/marinedata.db`
en dev.

**Multi-utilisateur** : chaque compte possède ses projets, datasets et historique
(FK `user_id`, isolation vérifiée par tests — accès croisé → 404). Mots de passe
hachés PBKDF2-SHA256 (200k itérations, salt par utilisateur) ; sessions par token
Bearer dont seul le SHA-256 est stocké en base. Le frontend affiche un écran de
connexion/inscription et injecte le token automatiquement dans tous les appels
`/api/*` ; un 401 rouvre l'écran de connexion. Les proxys et leur cache restent
partagés entre utilisateurs (mutualisation des téléchargements ETOPO/nuages/séismes).

**Note migration** : le schéma a changé (colonnes `user_id`, `is_admin`) — en dev, supprimer
`data/marinedata.db` avant relance ; en prod, passer par Alembic.

## Démarrage rapide

### Terminal, sans Docker (Windows / Linux / Raspberry Pi)
```bash
./start.sh               # Linux/macOS — crée le venv, installe, lance
start.bat                # Windows — idem (double-clic possible)
```
Ou manuellement :
```bash
pip install -r requirements.txt
python run.py                    # http://localhost:8000
python run.py --https            # https://localhost:8443 (certs locaux)
python run.py --host 0.0.0.0     # exposer sur le réseau local
```
Docs API : `/docs` — Administration : `/admin`.

### Docker + HTTPS (recommandé pour l'industrialisation)
```bash
docker compose up --build     # https://localhost (certificat auto-signé)
```
Le stack lance **Caddy** en frontal TLS + l'API en réseau interne (jamais
exposée directement). Deux modes :

- **Local / sans domaine** (défaut) : le dépôt embarque une CA locale et un
  certificat serveur déjà générés dans `certs/` (SANs : localhost,
  marinedata.local, 127.0.0.1, ::1 — validité 825 j, le max accepté par les
  navigateurs). Pour un **cadenas vert sans aucun avertissement**, importer la
  racine `certs/marinedata-ca.crt` dans Windows : double-clic → Installer le
  certificat → Ordinateur local → « Autorités de certification racines de
  confiance » (ou en admin : `certutil -addstore -f Root certs\marinedata-ca.crt`),
  puis redémarrer le navigateur. Régénération : `./scripts/gen-local-cert.sh`
  (Git Bash/WSL). ⚠️ Ces fichiers sont pour le dev local uniquement : ne jamais
  les committer ni les réutiliser ailleurs (`certs/` est dans le .gitignore) ;
  la clé CA signe tout ce que votre OS acceptera — à garder sur votre machine.
- **Production avec domaine** : commenter la ligne `tls` du Caddyfile, puis dans `.env`, définir
  `MARINEDATA_DOMAIN=marinedata.example.com` (DNS pointant sur la machine,
  ports 80/443 ouverts). Caddy obtient et **renouvelle automatiquement** un
  certificat Let's Encrypt. HTTP→HTTPS et HTTP/3 sont automatiques.

Derrière TLS, `MARINEDATA_HSTS=1` et `MARINEDATA_ALLOWED_HOSTS` sont déjà
activés par le compose, et Caddy transmet l'IP réelle du client
(`X-Forwarded-For`) pour que le rate limiting fonctionne.

Le volume `marinedata_data` conserve la base SQLite et les fichiers uploadés ;
`caddy_data` conserve les certificats (ne pas le supprimer : quotas Let's Encrypt).
Pour PostgreSQL/PostGIS : décommenter le service `db` dans `docker-compose.yml`,
la ligne `psycopg` dans `requirements.txt`, et la variable `DATABASE_URL`.
Aucun changement de code nécessaire (SQLAlchemy).

## Ce qui change par rapport à la v1 (monofichier)

| Problème v1 | Solution v2 |
|---|---|
| CORS sur ETOPO/ERDDAP (`fetchAndSave` échouait selon le navigateur) | `/api/proxy/etopo` — le **serveur** télécharge et met en cache 30 jours |
| HYCOM ouvert dans un onglet, échec silencieux | `/api/proxy/hycom` — NetCDF **streamé** à travers le serveur, nom de fichier propre |
| Nominatim/Overpass/USGS/Open-Meteo appelés à chaque fois | Proxys avec **cache en base** (géocodage 24 h, séismes 5 min, nuages 30 min) |
| Projets uniquement en fichier `.geojson` local | **CRUD serveur** `/api/projects` — boutons ☁️ (sauvegarder) et 🗄️ (ouvrir/supprimer) dans l'UI, l'export fichier reste disponible |
| Historique en localStorage, perdu au changement de navigateur | Synchronisé avec `/api/history` (écriture fire-and-forget, seed au démarrage) |
| Fichiers sources (ASC/CSV) perdus après import | Archivés automatiquement dans `/api/datasets` avec métadonnées (dimensions, emprise) |
| Marching squares JS main-thread, lent sur grandes grilles | Endpoint `POST /api/datasets/isobaths` — numpy vectorisé, prêt à brancher |

## API (résumé — documentation interactive complète sur `/docs`)

| Méthode | Route | Rôle |
|---|---|---|
| GET | `/api/health` | Sonde de vie |
| POST | `/api/auth/register` · `/login` · `/logout` | Comptes + tokens Bearer (30 j) |
| GET | `/api/auth/me` | Utilisateur courant |
| GET | `/api/geocode/search?q=` | Géocodage (format Nominatim, cache 24 h) |
| POST | `/api/geocode/ports` | Ports/marinas Overpass |
| GET | `/api/proxy/clouds/{forecast\|archive}` | Couverture nuageuse Open-Meteo |
| GET | `/api/proxy/earthquakes` | Séismes USGS FDSN |
| GET | `/api/proxy/etopo?s&n&w&e&stride` | Bathymétrie ETOPO (CSV, cache 30 j) |
| GET | `/api/proxy/hycom?north&south&west&east&time&depth` | Courants HYCOM (NetCDF streamé) |
| GET/POST | `/api/projects` | Liste / créer-écraser un projet |
| GET/DELETE | `/api/projects/{id}` | Charger / supprimer |
| GET/POST/DELETE | `/api/history` | Historique de recherche |
| GET/POST/DELETE | `/api/datasets` (+ `/upload`, `/{id}/download`) | Bibliothèque de fichiers sources |
| POST | `/api/datasets/isobaths` | Isobathes serveur (marching squares numpy) |
| GET | `/api/process/hycom-direct` | Télécharge HYCOM côté serveur ET convertit → courants sur la carte en un clic |

## Arborescence

```
marinedata/
├── docker-compose.yml        # api (+ PostGIS commenté)
├── Dockerfile                # python:3.12-slim, uvicorn
├── requirements.txt
├── run.py                    # lanceur dev (reload)
├── .env.example
└── app/
    ├── main.py               # app FastAPI, montage routers + frontend
    ├── config.py             # URLs sources, TTL cache, chemins
    ├── database.py           # engine SQLAlchemy (SQLite/PostgreSQL)
    ├── models.py             # Project, Dataset, SearchHistory, ProxyCache
    ├── schemas.py            # Pydantic
    ├── routers/
    │   ├── geocode.py        # Nominatim + Overpass
    │   ├── proxy.py          # clouds, earthquakes, etopo, hycom
    │   ├── projects.py       # CRUD projets
    │   ├── history.py        # historique
    │   └── datasets.py       # uploads + isobathes serveur
    ├── services/
    │   ├── cache.py          # cache clé/valeur en base
    │   ├── isobaths.py       # marching squares numpy vectorisé
    │   └── parsers.py        # probe ASC/CSV (métadonnées)
    └── static/
        └── index.html        # frontend v1 adapté (6 appels externes → /api/*)
```

## Courants HYCOM — chargement direct

Le panneau contient un bouton **⤓ Charger les courants (zone affichée)** : le
serveur télécharge le NetCDF HYCOM pour l'emprise à l'écran (date J-2,
profondeur du champ), le convertit (longitudes renormalisées, cellules
terrestres exclues, décimation) et les vecteurs s'affichent — plus aucun
téléchargement/import manuel.
Endpoint : `GET /api/process/hycom-direct`.

La couche **température** (Open-Meteo, sélection jour+heure comme les nuages)
est intégrée au frontend et passe par le proxy avec cache.

## Données sans clé API

Section **🌐 Données sans clé API** du panneau — sources ouvertes, gratuites,
sans clé ni quota bloquant (et mutualisées par le cache serveur) :

- **🌡 T° de l'eau en profondeur** : HYCOM `ts3z` téléchargé et converti côté
  serveur pour la zone affichée, à la date, l'heure et la profondeur
  choisies dans les sélecteurs dédiés (rendu en dégradé bleu→rouge avec
  légende min/max). `GET /api/process/hycom-temp-direct`.
- **🌊 Hauteur de vagues** : **NOAA WaveWatch III** (ERDDAP PacIOOS) — grille
  complète 0,5° de la zone affichée, à la date/heure de ses sélecteurs (pas de
  3 h, fenêtre ~aujourd'hui à J+7, couverture ±77,5°). Téléchargée et convertie
  côté serveur, cache 30 min. `GET /api/process/waves-direct`.
- **🗺 Frontières ZEE** : tuiles WMS Marine Regions (mondial, couche statique).

Chaque donnée (courants, température de l'eau, vagues) possède **ses propres
sélecteurs date/heure** (et profondeur le cas échéant), comme les nuages ; les
couches raster partagent le curseur d'opacité et le bouton ✕.

## Vue 3D de la bathymétrie

Bouton **🏔** (barre d'outils, bathymétrie chargée requise) : la **zone
actuellement visible à l'écran** (pas toute la grille chargée) devient
un terrain 3D three.js (chargé à la demande depuis le CDN, décimé ≤ 220×220) —
maillage coloré par profondeur, éclairage rasant qui révèle canyons et pentes,
surface de l'eau translucide, proportions géographiques réelles (cos lat).
Les **marqueurs sont plantés dans le relief** à leur profondeur (épingle + tige
+ étiquette). Contrôles : glisser = orbite, molette = zoom, curseur
d'**exagération verticale ×5–×80** en direct, **📷 export PNG** de la vue.

## Rapport PDF & export image

- **📷 Export PNG** (barre d'outils) : capture la carte avec toutes les couches,
  y compris désormais la **couche scalaire** et les **marqueurs** (nom inclus),
  plus la barre d'info et la légende.
- **🖨 Rapport PDF** (panneau) : cocher les couches voulues — bathymétrie (**lignes isobathes étiquetées** en mètres,
  découpées sur l'emprise du rapport),
  **T° de l'eau** et **vagues** (cases séparées, chacune garde son dernier
  chargement), sédimentologie (classes + légende, filtres respectés),
  couverture nuageuse, courants, **séismes USGS** (taille = magnitude, couleur =
  profondeur du foyer, échelle M3/M5/M7), **frontières ZEE** (WMS Marine Regions
  récupéré par le serveur, toujours disponible), marqueurs, **SAR Sentinel-1** (la scène affichée, avec date et étirement dB), et **vue 3D** de la
  bathymétrie (plot_surface **découpé sur l'emprise du rapport**, exagération du
  curseur 3D, marqueurs plantés dans le relief) — grisées si aucune donnée, choisir **un fond
  de carte par page** (OSM / Satellite / Sombre), générer. Le serveur assemble
  les tuiles du fond (zoom auto, ≤ 42 tuiles/page ; repli en graticule si les
  tuiles sont injoignables), projette la couche en Web Mercator par-dessus
  (matplotlib : pcolormesh, quiver, points annotés), ajoute barre de couleurs,
  titre, source, emprise et attribution, et renvoie un PDF multi-pages
  (`POST /api/report/pdf`, 5/min, grilles décimées côté client à ≤ 220×220).

## Règle de mesure

Bouton **📏** : cliquez pour poser des points — chaque segment affiche sa
**distance et son cap** en infobulle, le panneau flottant cumule la distance
totale ; **▣ Fermer** transforme le tracé en polygone et calcule la **surface**
(m²/ha/km², excès sphérique). Exclusif avec le mode marqueur, double-clic pour
terminer, ✕ pour effacer.

## Marqueurs & effacement

- **📍 Marqueurs** : bouton 📍 (barre d'outils ou panneau) → mode pose ; chaque
  clic sur la carte crée un point nommé (popup : nom, coordonnées, suppression).
  Les marqueurs sont **inclus dans l'export/sauvegarde du projet** (features
  `_type: marker`, restaurés à l'import) et exportables seuls en GeoJSON
  standard (`marinedata_marqueurs.geojson`).
- **🗑 Effacer les données** : bouton de la barre d'outils — retire toutes les
  couches affichées (bathy, isobathes, courants, sédiments, météo, scalaires,
  WMS) après confirmation. Les marqueurs sont conservés.

## Maintenance de la base

```bash
python scripts/reset_db.py            # état (aucune suppression)
python scripts/reset_db.py --all      # tout vider (comptes inclus + uploads)
python scripts/reset_db.py --data     # vider les données, GARDER les comptes
python scripts/reset_db.py --cache    # cache proxy uniquement
python scripts/reset_db.py --sessions # déconnecter tout le monde
python scripts/reset_db.py --table X  # une table précise
```
Confirmation demandée (contourner avec `-y`). Sous Windows :
`.\.venv\Scripts\python.exe scripts\reset_db.py --all`.
Compatible SQLite et PostgreSQL (suppression enfants→parents pour les FK).

## Administration

Le **premier compte créé devient automatiquement administrateur** (loggé au
démarrage). Alternative : définir `MARINEDATA_ADMIN_USER` /
`MARINEDATA_ADMIN_PASSWORD` — le compte est créé ou promu au démarrage.

Les admins voient un bouton 🛡️ dans la barre d'outils ouvrant **`/admin`** :
navigateur des tables de la base (compteurs, contenu paginé, liste des
utilisateurs). Lecture seule, et les secrets ne sortent jamais : hashs de mots
de passe et de tokens tronqués, blobs (projets, cache) résumés par leur taille.
API correspondante : `GET /api/admin/tables`, `/api/admin/tables/{nom}`,
`/api/admin/stats` — 403 pour les non-admins.

## Couches de sécurité

| Couche | Implémentation |
|---|---|
| Anti-brute-force | Rate limiting par IP : login 5/min, register 3/min, uploads 20/min, geocode 60/min, proxys 120/min — réponse 429 + `Retry-After` |
| Anti-énumération de comptes | PBKDF2 exécuté même pour un utilisateur inexistant (hash factice) → temps de réponse constant ; message d'erreur identique |
| Mots de passe | PBKDF2-SHA256, 200k itérations, salt aléatoire par utilisateur, comparaison `hmac.compare_digest` |
| Tokens | 32 octets aléatoires, seul le SHA-256 stocké en base, TTL 30 j, purge des sessions expirées au démarrage |
| Headers HTTP | CSP stricte (CDN whitelistés), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, COOP ; HSTS opt-in (`MARINEDATA_HSTS=1` derrière TLS) |
| Corps de requête | Limite globale 250 Mo configurable — Content-Length vérifié ET octets réellement reçus comptés (un client peut mentir) |
| Uploads | Whitelist d'extensions (`.asc .csv .txt .xyz`), rejet des fichiers binaires (octet nul), taille max 200 Mo, noms de fichiers assainis |
| Path traversal | Le téléchargement d'un dataset vérifie que le chemin résolu reste sous `data/uploads/` |
| Host header injection | `TrustedHostMiddleware` opt-in via `MARINEDATA_ALLOWED_HOSTS` |
| Injection SQL | Requêtes 100 % paramétrées via l'ORM SQLAlchemy |
| Journalisation | Échecs de connexion loggés avec IP source |
| Docker | Conteneur non-root (uid 10001), `--proxy-headers` pour l'IP réelle derrière reverse proxy |

**En production** : placer l'app derrière un reverse proxy TLS (Caddy fait le
HTTPS automatique en 3 lignes), activer `MARINEDATA_HSTS=1` et
`MARINEDATA_ALLOWED_HOSTS`, et lancer uvicorn avec
`--forwarded-allow-ips` pointant sur l'IP du proxy pour que le rate limiting
voie les vraies IP clients. Pour du multi-instance, déplacer le rate limiting
vers Redis (interface identique).

## Prochaines étapes d'industrialisation

1. **PostGIS** : basculer `DATABASE_URL`, puis migrer les grilles bathymétriques
   en rasters PostGIS pour des requêtes spatiales natives (profondeur en un point,
   navires dans un polygone).
2. **Brancher les isobathes serveur** dans le frontend pour les grilles > 500k
   cellules (l'endpoint est prêt).
3. **WebSocket AIS temps réel** : FastAPI le supporte nativement
   (`@app.websocket`), idéal pour un flux aisstream.io.
4. **CI/CD** : GitHub Actions (lint ruff + pytest + build Docker), déploiement
   identique du Raspberry Pi 5 à un VPS.
5. **Alembic** : migrations de schéma versionnées (le multi-utilisateur est fait).
6. **Frontend modulaire** : extraire le JS inline vers des modules ES + Vite
   quand le monofichier deviendra limitant.
