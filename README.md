# MarineData v27 — Architecture Python (FastAPI)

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

## Sommaire

- [Démarrage rapide](#démarrage-rapide)
- [API](#api)
- [Arborescence](#arborescence)
- [Données sans clé API](#données-sans-clé-api)
- [Couverture géographique — ce qui marche où](#couverture-géographique--ce-qui-marche-où)
- [Couches de sécurité](#couches-de-sécurité)
- **[Feuille de route](#feuille-de-route)** — ce qui vient ensuite, et pourquoi
- [Historique des versions](#historique-des-versions)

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

## API

Résumé ci-dessous ; la documentation interactive complète est servie sur `/docs`.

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
| GET | `/api/process/hycom-profile` | Profil vertical T°/salinité de la colonne d'eau en un point |
| GET | `/api/process/sar-change` | Composite bi-date de deux scènes Sentinel-1 (détection de changement) |
| POST/DELETE | `/api/projects/{id}/share` | Crée / révoque un lien de consultation en lecture seule |
| GET | `/api/shared/{token}` | Lecture publique d'un projet partagé (sans authentification) |

## Arborescence

```
marinedata/
├── docker-compose.yml        # api (+ PostGIS commenté)
├── Dockerfile                # python:3.12-slim, uvicorn
├── requirements.txt         # dépendances d'exécution
├── requirements-dev.txt     # pytest, ruff, playwright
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

## Couverture géographique — ce qui marche où

| Fonction | Couverture | Limite |
|----------|-----------|--------|
| Bathymétrie ETOPO/GEBCO, isobathes, transect, vue 3D | **mondiale** | — |
| Fond de carte, géocodage, ports, ZEE | **mondiale** | — |
| Séismes USGS | **mondiale** | — |
| Nuages, T° de l'air (Open-Meteo) | **mondiale** | archive ERA5 + prévision 16 j |
| Marqueurs, règle, heatmap, multicritère, PDF, projets, partage | **mondiale** | calculs locaux sur les données chargées |
| Courants, T° de l'eau, profil vertical (HYCOM) | océan mondial | **80°S à 90°N** ; pas de mers fermées (Caspienne) ; maille 1/12° (~8 km) : les très petites baies peuvent n'avoir aucune cellule marine |
| Vagues (NOAA WaveWatch III) | océan mondial | **±77,5° de latitude**, et **prévision seulement** (≈ aujourd'hui → J+7), pas d'archive |
| SAR Sentinel-1 | terres, côtes, routes maritimes | acquisition éparse en plein océan ; recherche dans **RTC puis repli automatique sur GRD** pour maximiser la couverture |
| Toutes les cartes | jusqu'à ~85° de latitude | projection Web Mercator (limite commune à Leaflet et aux tuiles) |

**Antiméridien (180°).** Une vue à cheval sur la ligne de changement de date
(Fidji, détroit de Béring) n'est pas prise en charge : les requêtes renvoient un
message explicite demandant de décaler la carte d'un côté ou de l'autre. Le
support complet exigerait de découper chaque requête en deux et de recoudre les
images.

**Format des CSV.** Le parser de bathymétrie lit l'en-tête (`latitude,longitude`
ou `longitude,latitude`) pour savoir quelle colonne est laquelle ; sans en-tête,
il suit la convention `lat,lon` et ne l'inverse que si la première colonne ne
peut pas être une latitude. Les grilles en longitudes 0-360 sont ramenées en
-180..180.

## Feuille de route

Tenue à jour à chaque version. Trois critères de classement : ce qui **bloque
ou menace** l'existant, ce qui **sert le plus d'utilisateurs** (l'outil vise
un usage mondial), et ce qui **coûte peu pour ce qu'il rapporte**.

### ⚠ Échéance datée — avant le 31 décembre 2026

**Surveiller la couverture AIS.** aisstream.io ferme le 31 décembre 2026.
Open Waters, la source retenue en v25, l'utilise encore comme amont : les
positions que seul aisstream fournissait disparaîtront à cette date, et la
couverture mondiale se réduira à l'instantané AISHub. Rien à coder pour
l'instant, mais il faut mesurer la perte en janvier et, si elle est forte,
décider entre contribuer un récepteur (clé RTL-SDR, ~25 €, qui ouvre aussi
une clé AISHub) ou ajouter EuRIS pour les voies navigables européennes.

### Priorité haute — lèvent une limite subie

| Sujet | Pourquoi | Effort |
|---|---|---|
| **Support de l'antiméridien** | Toute zone à cheval sur 180° est refusée : Fidji, Kamtchatka, Aléoutiennes, une partie de la Nouvelle-Zélande. Pour un outil qui « sert partout », c'est le trou géographique le plus visible. Demande de découper l'emprise en deux requêtes et de recoller les grilles | élevé |
| **Isobathes côté serveur** | L'endpoint existe et n'est appelé par personne. Au-delà de 500 000 cellules, le calcul dans le navigateur fige l'interface. Le brancher est presque gratuit | faible |
| **Messages interpolés traduits** | Les textes fixes sont traduits à 98 %, mais **63 messages construits par concaténation** restent en français (« Erreur HYCOM : … », « Composite bi-date … »). Les 13 déjà traités, dans les couches AIS et soleil, montrent la méthode : composer à partir de fragments traduits plutôt que d'une phrase entière | moyen |
| **Statistiques de zone** | Profondeur moyenne, pente, surface par type de sédiment, nombre de navires — sur un polygone dessiné. Répond à la question que tout le monde pose après avoir chargé des données | moyen |

### Priorité moyenne — valeur claire, pas urgent

| Sujet | Détail |
|---|---|
| **Détection de navires CFAR sur SAR** | Les points brillants en mer sont des coques. Un seuillage adaptatif les extrait ; recoupés avec l'AIS, les écarts désignent les navires qui n'émettent pas. C'est l'ajout le plus directement exploitable en investigation |
| **Comparateur avant/après à curseur** | Deux dates SAR côte à côte, séparateur glissant. La détection de changement existe déjà ; il manque la lecture côte à côte |
| **Import GPX et KML** | Traces et points depuis un GPS ou Google Earth. Pendant naturel de l'export GeoJSON déjà présent |
| **Export SIG** | GeoTIFF pour les grilles, Shapefile ou GeoPackage pour les vecteurs, pour reprendre le travail dans QGIS |
| **Superposition d'image géoréférencée** | Caler une carte scannée ou une capture sur la carte, par quatre points de calage |
| **Zone de miroitement solaire** | Où le soleil se réfléchit sur l'eau dans l'axe du capteur — explique les taches blanches qui ruinent une image optique. La géométrie solaire est déjà là |
| **Diagramme T-S** | Température contre salinité, pour identifier les masses d'eau. HYCOM fournit déjà les deux |
| **Vitesse du son et portée sonar** | Formule de Mackenzie à partir de température, salinité et profondeur. Intéresse quiconque travaille à l'acoustique |
| **Annotations riches et journal** | Marqueurs avec texte long, pièces jointes, horodatage, et un journal exportable — l'outil devient un carnet d'enquête et plus seulement un visualiseur |
| **Export d'un dossier ZIP** | Rapport PDF, données brutes, GeoJSON et captures en une archive, pour transmettre un travail complet |

### Priorité basse — utile un jour

- **Timelapse SAR** : animer une série de scènes sur plusieurs mois.
- **Calculateur ROV** : autonomie, portée, consommation selon le courant.
- **Mode terrain hors ligne** : service worker et cache des tuiles, pour un
  usage en mer sans réseau.
- **API d'ingestion** : déposer des données par requête plutôt que par
  l'interface, pour alimenter l'outil depuis un script.

### Industrialisation

| Sujet | État |
|---|---|
| **Migrations de schéma (Alembic)** | ✅ fait en v23 |
| **Intégration continue** | ✅ fait en v23 — ruff, pytest, et les tests d'interface |
| **Quotas par utilisateur** | ✅ fait en v23 |
| **Simulations navigateur dans le dépôt** | ✅ fait en v27 |
| **PostGIS** | Basculer `DATABASE_URL` suffit pour les tables ; l'intérêt vient après, en migrant les grilles en rasters PostGIS pour interroger spatialement (profondeur en un point, navires dans un polygone) sans tout charger |
| **Deuxième facteur (TOTP)** | Nécessaire si l'instance est exposée et héberge des données d'enquête |
| **Frontend modulaire** | `index.html` fait 7 615 lignes et 369 ko. Encore tenable, mais la limite approche : extraire vers des modules ES avec Vite le jour où une modification devient risquée |
| **WebSocket temps réel** | FastAPI le gère nativement. Utile pour un flux AIS continu plutôt que par requêtes — à reconsidérer une fois la situation AIS stabilisée en janvier |

### Ce qui n'est pas prévu, et pourquoi

- **Sources payantes** (MarineTraffic, Datalastic, VesselFinder, Kpler) :
  leurs conditions interdisent d'exposer les données dans une application
  publique, ce qui est incompatible avec les liens de partage.
- **Global Fishing Watch** : jeu de données remarquable, mais licence non
  commerciale. Envisageable en couche optionnelle, pas en source par défaut.
- **Clés d'API obligatoires** : le choix de n'utiliser que des sources
  ouvertes est ce qui rend l'outil installable par n'importe qui en cinq
  minutes. Une source qui exige une inscription reste optionnelle, jamais
  nécessaire au fonctionnement.

---

# Historique des versions

## v27 — campagne de tests exhaustive et trois correctifs

Campagne systématique sur toutes les fonctionnalités et leurs combinaisons :
41 routes, 107 actions déclenchables depuis l'interface, 14 types de page de
rapport, toutes les couches ensemble puis une à une. Elle a sorti trois
défauts réels, dont un de sécurité.

### 🔒 Relais ouvert vers les services externes

`/api/proxy/*` et `/api/geocode/*` n'exigeaient **aucun compte** : seules des
limites de débit les protégeaient. Une instance exposée sur Internet servait
donc de relais anonyme vers ETOPO, HYCOM, USGS, Open-Meteo, Marine Regions et
Open Waters AIS — aux frais du quota de son administrateur, et sous son
adresse. Le quota anonyme d'Open Waters, 120 requêtes par minute et par
adresse, est partagé par toute l'instance : quelques requêtes extérieures
suffisaient à priver les utilisateurs légitimes de la couche navires.

Les deux routeurs exigent désormais une session, comme `/api/process`
l'exigeait déjà. Les liens de partage en lecture seule restent publics,
c'est leur raison d'être, et deux tests le vérifient dans les deux sens.

Effet de bord corrigé dans la foulée : la page de consultation partagée
faisait surgir l'écran de connexion, parce qu'un 401 sur une couche annexe
déclenchait le formulaire. En consultation partagée il n'y a pas de compte à
proposer — le formulaire ne s'affiche plus, et la couche concernée n'est
même plus demandée.

### 📅 Dates transmises telles quelles aux services distants

`hycom-direct`, `hycom-temp-direct` et `hycom-profile` ne validaient pas le
paramètre `time`. Une saisie fautive partait vers HYCOM, qui répondait par
une erreur de transport : l'utilisateur lisait **« service injoignable »**
alors que le problème était sa propre date. Les trois routes passent
maintenant par `check_instant()`, partagé avec les routes qui validaient
déjà à la main, et répondent 400 avec le format attendu. Une date
syntaxiquement correcte mais inexistante (`2026-02-30T12:00:00Z`) est
également refusée.

### 🧪 Un test d'authentification qui validait dans le vide

Le test censé vérifier que toutes les routes exigent un compte ne parcourait
que `app.routes` à plat. Or `include_router` enveloppe les routeurs dans des
conteneurs : le test voyait **une route sur quarante et une** et passait donc
sans rien contrôler — c'est d'ailleurs pour cela que le relais ouvert n'avait
pas été repéré plus tôt. Le parcours est désormais récursif, et un garde-fou
échoue si le compte de routes s'effondre.

### Les simulations navigateur sont livrées avec le dépôt

Elles vivaient hors du projet ; elles sont maintenant dans `tests/browser/`,
avec leurs jeux de données, leur `package.json` et leur mode d'emploi.

| Script | Couverture |
|---|---|
| `sim_matrix.py` | chaque couche, leur coexistence, aller-retour de projet, rapport PDF des 14 pages, exports |
| `sim_cross.py` | langue, unités, coordonnées, opacités, fonds, zoom, effacements individuels — avec tout chargé |
| `sim_full.py` | parcours de base |
| `sim_heavy.py` | vue 3D, export PNG, rapport |
| `sim_mcda.py` | analyse multicritère |
| `sim_new.py` | profil vertical, dérive, partage, animation, fichiers archivés |
| `sim_ais.py` | navires, traces, quotas d'emprise |
| `sim_sun.py` | positions solaires, isolignes, ombres, ensoleillement |

Les API externes sont interceptées et remplacées par des jeux synthétiques :
les tests sont reproductibles, rapides, et ne consomment aucun quota.

### Ce que la campagne vérifie vraiment

Au-delà du « ça s'affiche » :

- **Coexistence** — les treize couches chargées ensemble, puis chacune
  effacée isolément, en vérifiant qu'aucune autre n'est touchée.
- **Fidélité du projet** — l'état complet avant sauvegarde est comparé champ
  par champ à l'état après restauration.
- **Propreté de l'affichage** — aucun `[object Object]`, `NaN` ou `undefined`
  dans les libellés de valeurs, avec les treize couches actives et dans les
  deux langues.
- **Robustesse des entrées** — cinq emprises invalides et quatre dates
  fautives contre chaque route géographique ; aucune ne doit répondre 500 ni
  laisser fuir une trace Python.
- **Pages de rapport** — les quatorze types générés en un seul PDF, et chacun
  testé sans données pour vérifier le message de refus.

### Vérification

```bash
pip install -r requirements-dev.txt
pytest -q                                  # 194 tests
ruff check app tests
cd tests/browser && npm install
python3 sim_matrix.py && python3 sim_cross.py
MD_LOCALE=en-US MD_FORCE_LANG=en python3 sim_matrix.py
```

---

## Nouveautés de la v26 — soleil, ombres, ensoleillement

Une couche `☀️ Soleil` répond à deux questions différentes qu'il faut
distinguer : **où le soleil est-il au-dessus de l'horizon** (géométrie, exacte
et calculable partout) et **où est-il réellement visible** (météo, observée).

### Géométrie solaire — aucun réseau, n'importe quelle date

Tout est calculé dans le navigateur par l'algorithme de position solaire de la
NOAA : pas de requête, pas de clé, pas de limite de date, et cela fonctionne
hors ligne. Validé contre des positions de référence sur sept lieux et
saisons, Paris à Sydney et les deux pôles, avec un écart maximal de 1,04°
— qui vient de l'arrondi des valeurs de référence, pas de l'algorithme : au
point subsolaire, le calcul redonne 90,000000°.

### Isolignes de hauteur solaire, au pas choisi

L'ensemble des points où le soleil est à *h* degrés au-dessus de l'horizon est
**exactement le cercle de rayon (90° − h) autour du point subsolaire**. Les
isolignes sont donc tracées analytiquement, pas par contourage approché : la
vérification mesure un écart de 10⁻¹³ degré sur 657 points répartis sur neuf
angles et quatre saisons.

| Réglage | Valeurs |
|---|---|
| Pas des isolignes | 1°, 2°, **5°** (défaut), 10° |
| Plage tracée | −18° (nuit astronomique) à +85° |
| Terminateur | ligne 0° en trait plein ambre, toujours tracée quel que soit le pas |
| Sous l'horizon | traits pointillés bleutés, du crépuscule civil à la nuit astronomique |
| Ombrage | la zone sous l'horizon apparent (−0,833°) est assombrie, désactivable |
| Étiquettes | l'angle de chaque isoligne, placé près du centre de la vue |

Le point subsolaire est marqué quand il est dans la vue, et la légende donne
la hauteur et l'azimut au centre de la carte.

### Ombres — pour dater une photo ou vérifier un lieu

Le bouton `🕳 Ombre` met la carte en mode clic. Pour le point choisi, à la date
et l'heure de la section, le panneau donne la hauteur et l'azimut du soleil,
**l'azimut de l'ombre portée** et sa longueur en multiple de la hauteur de
l'objet, puis lever, coucher, crépuscule civil et hauteur maximale du jour.
Le trait d'ombre est dessiné sur la carte.

C'est l'outil de géolocalisation par ombre : dans une photo, la direction
d'une ombre et l'azimut solaire sont la même information. Connaissant le lieu,
on déduit l'heure ; connaissant l'heure, on vérifie le lieu. Les cas polaires
sont traités (`jour polaire`, `nuit polaire` au lieu d'une heure absente), et
sous l'horizon aucune ombre n'est inventée.

### Ensoleillement réel — Open-Meteo, sans clé

Quatre variables, sur la grille de la zone affichée :

| Variable | Unité | Ce qu'elle dit |
|---|---|---|
| `sunshine_duration` | min | minutes d'ensoleillement de l'heure, au sens de l'OMM — irradiance normale directe au-dessus de 120 W/m². **C'est la mesure du soleil effectivement visible** |
| `direct_normal_irradiance` | W/m² | intensité du rayonnement direct, perpendiculairement au soleil |
| `shortwave_radiation` | W/m² | rayonnement global reçu à l'horizontale |
| `cloud_cover` | % | nébulosité |

Bascule automatique entre prévision et archive ERA5 selon la date (l'archive
remonte à 1940), source indiquée dans l'en-tête `X-Data-Source` et dans la
légende, exactement comme la couche de vagues. La couche passe par le rendu
scalaire habituel : légende, opacité, animation temporelle, analyse
multicritère et page de rapport PDF.

### Vue 3D éclairée par le vrai soleil

Si une date est posée dans la section Soleil, la vue 3D de bathymétrie n'est
plus éclairée par une source arbitraire mais par la géométrie solaire réelle
de l'instant, au centre de la carte. Sous 10° de hauteur la lumière vire au
chaud, sous l'horizon elle devient une lueur froide d'intensité réduite
plutôt que le noir complet, qui rendrait la vue inutilisable. Sans date posée,
l'éclairage rasant d'origine est conservé.

### Deux défauts trouvés par la vérification visuelle

| Symptôme | Cause |
|---|---|
| L'ombrage nocturne couvrait le **jour** au lieu de la nuit | l'équation `sin(φ+ψ) = sin(h)/R` a deux solutions ; prendre systématiquement `asin` plaçait le terminateur hors du globe sur la moitié du tour. On retient désormais celle qui tombe dans [−90°, +90°] |
| Aucun ombrage les jours d'équinoxe | la déclinaison passe par zéro, le terminateur suit les méridiens et cesse d'être une fonction de la longitude. Dans cette fenêtre de deux jours par an, il est tracé à hauteur nulle exactement, ce qui lève la dégénérescence pour un écart invisible |

Le premier n'apparaissait sur aucun test numérique — il a fallu regarder une
capture d'écran pour voir que la zone sombre était du mauvais côté.

### Point d'entrée ajouté

`GET /api/process/sunshine-direct` — paramètres `south`, `north`, `west`,
`east`, `time`, `variable` ; renvoie un CSV `lat,lon,value` et les en-têtes
`X-Data-Source` et `X-Unit`. Réponses en cache une heure.

### Vérification

```bash
pytest -q                     # 130 tests
python3 sim_sun.py            # 19 vérifications navigateur
```

Les contrôles solaires ne se contentent pas de vérifier que « ça s'affiche » :
ils comparent les positions calculées à des valeurs de référence, vérifient
que chaque point de chaque isoligne est bien à la hauteur annoncée, que le
contour d'ombrage est bien sur le terminateur à toutes les saisons, que
l'azimut de l'ombre est exactement opposé à celui du soleil, et qu'au lever et
au coucher à l'équinoxe sur l'équateur on retombe sur 6 h et 18 h.

---

## Nouveautés de la v25 — suivi de navires (AIS)

Une couche `🚢 Navires` affiche le trafic maritime en temps quasi réel, dans la
section « Données sans clé API ».

### Source : Open Waters AIS

[Open Waters AIS](https://openwaters.io/ais/) agrège les autorités côtières
norvégienne et finlandaise, des récepteurs bénévoles et l'instantané mondial
d'AISHub. Son API REST **fonctionne sans jeton** : 100 degrés carrés par
requête et 120 requêtes par minute et par adresse.

Un jeton personnel, gratuit et obtenu en un clic sans compte ni adresse e-mail,
porte la limite à 400 degrés carrés. Il se renseigne par variable
d'environnement, l'application le détecte seule :

```bash
export OPENWATERS_TOKEN="votre-jeton"
```

> **Pourquoi pas aisstream.io** — le service a fermé ses inscriptions et sera
> arrêté le 31 décembre 2026. Open Waters expose un point d'accès compatible,
> et c'est la route de remplacement retenue.

### Ce que la couche affiche

| Élément | Détail |
|---|---|
| Position | triangle orienté sur la route pour un navire en mouvement, rond pour un navire à l'arrêt |
| Couleur | catégorie ITU : cargo, pétrolier, passagers, pêche, remorquage, service, plaisance, autre |
| Infobulle | nom, MMSI, type, vitesse, route, statut de navigation, position, ancienneté, **source de la donnée** |
| Trace | bouton dans l'infobulle — trajet des 24 dernières heures (l'API remonte jusqu'à 366 jours) |
| Légende | décompte par catégorie, curseur d'opacité, mention d'attribution |

Filtres disponibles : ancienneté maximale de la position (15 min à 24 h),
nature de l'émetteur (navires, secours, balises, stations côtières) et vitesse
minimale. La couche s'ajoute au rapport PDF comme toutes les autres.

### Emprise réduite automatiquement

La vue par défaut de la carte dépasse largement les 100 degrés carrés
autorisés — un simple clic aurait donc presque toujours échoué. Le serveur
**réduit l'emprise autour de son centre** jusqu'à la taille permise, le signale
dans le message de retour, et le client **dessine en pointillés la zone
réellement interrogée** : l'absence de navires en dehors de ce rectangle ne
peut pas passer pour une absence de navires tout court.

Le paramètre `clamp=0` désactive la réduction et fait répondre 422 avec une
explication, ce qui sert aux tests et aux appels programmatiques.

### Limites à connaître

- **La couverture gratuite est côtière.** L'AIS terrestre porte à 40–80 km des
  côtes ; le large demande de l'AIS satellite, qui est payant partout. Une zone
  hauturière vide ne signifie pas qu'il n'y a pas de navires.
- Les positions issues d'AISHub arrivent avec environ une minute de retard.
- La Norvège exclut les pêcheurs de moins de 15 m et la plaisance de moins de
  45 m ; la Finlande retire la classe B pour raisons de vie privée.
- Chaque position porte un champ `source` que la licence impose de conserver :
  il est affiché dans l'infobulle, et la mention d'attribution renvoyée par
  l'API figure sous la légende et dans le pied de page du rapport PDF.

### Points d'entrée ajoutés

| Route | Rôle |
|---|---|
| `GET /api/proxy/ais/vessels` | positions de l'emprise, GeoJSON enrichi (`group`, `groups`, `bbox_used`, `clamped`) |
| `GET /api/proxy/ais/track/{mmsi}` | trace d'un navire, GeoJSON |
| `GET /api/proxy/ais/stats` | état du réseau : stations, navires, sources |

Les réponses sont mises en cache côté serveur (1 min pour les positions,
10 min pour les traces) : le quota de l'API est partagé par tous les
utilisateurs d'une même instance.

### Correctif d'isolation des tests

Un défaut sérieux est apparu en écrivant les tests AIS : `tests/conftest.py`
posait les variables d'environnement dans une *fixture*, donc tout module de
test important `app.*` en tête de fichier figeait `app.config.DATA_DIR` sur la
**base de production** avant que la fixture ne s'exécute. La suite créait alors
ses comptes dans la vraie base et échouait sur des collisions de noms.

L'environnement est désormais posé à l'import de `conftest.py`, que pytest
charge avant les modules de test, et un test de garde
(`test_la_suite_ne_touche_pas_la_base_de_production`) vérifie à chaque exécution
que l'application pointe bien sur un dossier jetable.

### Vérification

```bash
pip install -r requirements-dev.txt
pytest -q                             # 119 tests
ruff check app tests
python3 sim_ais.py                    # 17 vérifications navigateur
```

Les tests AIS lancent leurs coroutines avec `asyncio.run` plutôt qu'un plugin
pytest asynchrone, et simulent l'API par un transport `httpx.MockTransport` :
aucune dépendance de test supplémentaire, et aucun appel réseau.

---

## Nouveautés de la v24 — ouverture internationale

### 🌐 Interface bilingue français / anglais

L'interface existe en deux langues, avec bascule instantanée par le bouton
`FR`/`EN` de la barre d'outils ou par le menu *⚙ Préférences*.

- **Détection automatique** au premier affichage : un navigateur configuré en
  anglais ouvre l'application en anglais, sans aucune action. Le choix est
  ensuite mémorisé (`localStorage`), y compris sur l'écran de connexion.
- **229 entrées de traduction**, soit 98 % des textes visibles (titres de
  sections, boutons, infobulles, options de menus, messages d'erreur, visite
  guidée, aide sur les formats de fichiers). Ne restent en l'état que les noms
  propres (GEBCO, OSM) et les exemples de format de coordonnées.
- **Technique** : le texte français sert de clé de traduction, donc aucun
  balisage à maintenir dans le HTML. Un `WeakSet` mémorise le texte d'origine
  de chaque nœud à sa première rencontre, ce qui permet d'aller et venir entre
  les langues sans jamais perdre le français.
- Les dates suivent la langue choisie (`fr-FR` ou `en-GB`).

### 📐 Unités métriques ou impériales

| Grandeur | Métrique | Impérial |
|---|---|---|
| Profondeur, altitude | m | ft |
| Distance | km | NM (milles nautiques) |
| Surface | km² | NM² |
| Vitesse de courant | m/s | kt (nœuds) |
| Température | °C | °F |

Le choix s'applique partout : règle de mesure, transect, profil vertical,
légendes, infobulles, info-barre. Une valeur inattendue retombe sur le
métrique sans casser l'affichage.

**Trois formats de coordonnées** également disponibles :

| Format | Exemple |
|---|---|
| Degrés décimaux | `37.0512°N, 137.2834°E` |
| Degrés minutes secondes | `37°03'04.3"N 137°17'00.2"E` |
| UTM | `53S 703047E 4102991N` |

La conversion UTM utilise une formulation de Karney simplifiée et gère les
deux hémisphères (`38.5000°S, 73.5000°W` → `18H 630800E 5737641N`).

### 🧭 Prise en main guidée au premier lancement

À la première connexion, une carte d'accueil propose deux portes d'entrée :

1. **Charger la démo** — jeu de données synthétique (bathymétrie 90×110,
   courants, sédiments, un marqueur) centré sur la baie de Toyama, qui permet
   d'essayer immédiatement le transect, la vue 3D, le rapport PDF et l'analyse
   multicritère **sans dépendre du réseau**. Un bandeau jaune persistant
   rappelle que ces données sont synthétiques et non réelles.
2. **Visite guidée en 6 étapes** — surlignage successif de la recherche de
   lieu, du téléchargement de bathymétrie, des couches datées, des outils
   d'analyse, du rapport PDF et des projets. Bilingue, navigable dans les deux
   sens, et rejouable à tout moment par le bouton `🧭`.

L'accueil ne s'affiche qu'une fois (`md_tour_done`), mais reste accessible.

### 🌊 Archive de hauteur de vagues — toute date

La couche de vagues ne se limitait qu'aux prévisions NOAA WaveWatch III,
soit une fenêtre de J à J+7. Elle accepte désormais **n'importe quelle date
passée** grâce à une sélection de source automatique :

| Date demandée | Source utilisée | En-tête `X-Data-Source` |
|---|---|---|
| Hier et avant | Open-Meteo Marine (réanalyse) | `open-meteo-archive` |
| Aujourd'hui, prévisions | NOAA WW3 via ERDDAP PacIOOS | `noaa-ww3` |

L'archive est interrogée sur une grille de 12×12 points couvrant l'emprise
affichée, puis convertie au même format CSV que les autres couches scalaires —
donc légende, opacité, animation temporelle, rapport PDF et analyse
multicritère fonctionnent sans distinction de source. L'interface indique
laquelle a répondu, dans le message de confirmation comme dans la légende.
Les deux services sont gratuits et sans clé d'API.

### Correctifs livrés avec la v24

| Symptôme | Cause |
|---|---|
| L'export PNG pouvait être considéré comme terminé avant l'écriture du fichier | `canvas.toBlob` est asynchrone et `exportPNG` rendait la main sans attendre ; la fonction renvoie désormais une promesse |
| Les dates restaient au format français quelle que soit la langue | locale `fr-FR` codée en dur en trois endroits |
| Une seconde bascule de langue perdait le texte français d'origine | la collecte des nœuds repartait de zéro et mémorisait l'anglais comme original |
| `fmtCoord` nouvellement ajoutée était masquée par une fonction homonyme | collision de noms, détectée par le test de non-redéfinition ; renommée `fmtLatLon` |
| Un `var t` local masquait la fonction de traduction `t()` par *hoisting* | même piège corrigé dans `T()` et dans `fetchWaves` |

Deux tests mal calibrés ont également été corrigés : le test de partage
sauvegardait un projet vide (il validait donc un lien qui ne montrait rien),
et le test de rechargement de fichier sélectionnait un fichier de sédiments
pour vérifier la restauration de la bathymétrie.

### Vérification

```bash
pip install -r requirements-dev.txt   # pytest, ruff, playwright
pytest -q                             # 79 tests
ruff check app tests
```

Les 16 nouveaux tests couvrent la densité du dictionnaire, l'absence de
traduction morte, un seuil de couverture de 90 %, la présence des formateurs
d'unités, l'absence de collision de noms, le caractère bilingue de la visite
guidée, le convertisseur d'archive de vagues et le choix de source selon la
date. Les simulations navigateur se rejouent dans les deux langues :

```bash
MD_LOCALE=en-US MD_FORCE_LANG=en python3 sim_full.py
```

---

## Fondations multi-utilisateurs (v23)

### Migrations de schéma (Alembic)

Fini les « supprimez `data/marinedata.db` ». Au démarrage, l'application met la
base au niveau du dernier schéma. Trois cas gérés :

- base absente → création complète ;
- base déjà suivie → application des migrations manquantes ;
- **base créée avant Alembic** → adoption automatique (estampillage à la
  révision initiale), sans perte de données.

Après une modification de modèle :

```bash
python -m alembic revision --autogenerate -m "décrire le changement"
python -m alembic upgrade head        # appliqué aussi au prochain démarrage
```

Un test (`tests/test_migrations.py`) échoue si un modèle change sans migration
correspondante — c'est le garde-fou qui empêche la dérive de revenir.

### Quotas par utilisateur et entretien automatique

| Limite | Défaut | Variable d'environnement |
|--------|--------|--------------------------|
| Stockage des fichiers par compte | 500 Mo | `MARINEDATA_QUOTA_UPLOAD_MB` |
| Nombre de fichiers par compte | 200 | `MARINEDATA_QUOTA_DATASETS` |
| Taille cumulée des projets | 150 Mo | `MARINEDATA_QUOTA_PROJECT_MB` |
| Nombre de projets | 100 | `MARINEDATA_QUOTA_PROJECTS` |
| Plafond du cache partagé | 1 Go | `MARINEDATA_CACHE_MAX_MB` |

Les quotas sont calculés par agrégation SQL (jamais désynchronisés), affichés
en barres dans « Mes fichiers » (`GET /api/auth/quota`), et le dépassement
renvoie un message qui dit quoi faire. Écraser un projet existant ne compte
que la différence de taille.

Un **entretien** tourne au démarrage puis toutes les heures : purge du cache
expiré, éviction des entrées les plus anciennes si le plafond est dépassé,
suppression des fichiers orphelins du disque.

### Tests et intégration continue

```bash
pip install pytest ruff playwright && playwright install chromium
pytest                 # tests unitaires et API (rapides, sans réseau)
pytest -m ui           # parcours navigateur de bout en bout
ruff check app tests   # linter
```

63 tests répartis en : authentification et isolation entre comptes, projets
(aller-retour GeoJSON, résumé serveur, partage et révocation), fichiers et
quotas, rapport PDF (tous les types de pages, cas dégénérés, emprises
mondiales), services purs (conversions NetCDF, profil vertical, parseur WW3,
SAR, validation d'emprise), migrations, et **contrôles statiques de
l'interface** qui rejouent les régressions déjà rencontrées : identifiant
dupliqué, fonction redéfinie, référence DOM inexistante, `window.open` sur une
route authentifiée, gestion d'erreur illisible, code du Web Worker invalide.

Deux interrupteurs destinés aux tests : `MARINEDATA_DISABLE_RATE_LIMIT=1` et
`MARINEDATA_NO_TILES=1` (pas de téléchargement de fonds de carte).

Le workflow GitHub Actions (`.github/workflows/ci.yml`) lance le linter et les
tests sur Python 3.11 et 3.12, puis le parcours navigateur dans un job dédié.

## Nouveautés de la v21 — Analyse multicritère

Section **🎯 Analyse multicritère** : l'outil qui transforme les couches en
réponse à la question « où chercher ? ».

**Principe.** Chaque donnée chargée devient un *critère* : vous fixez une valeur
cible (ou une limite, ou des classes acceptées) et un poids. Chaque cellule de
la vue reçoit un score de 0 à 100 % exprimant sa correspondance au profil
demandé, et la carte s'affiche en heatmap. C'est une analyse multicritère
pondérée (*weighted overlay*), la méthode standard des SIG — le pourcentage
mesure une **correspondance au profil**, pas une probabilité statistique.

**Critères détectés automatiquement** selon ce qui est chargé :

| Critère | Type | Exemple |
|---------|------|---------|
| Profondeur | cible ± tolérance | 651 m ± 80 m |
| Pente du fond | maximum | ≤ 5° (calculée depuis la bathymétrie) |
| Type de sédiment | classes acceptées | Clay, Silt |
| T° de l'eau | cible ± tolérance | 2 °C ± 1,5 |
| Hauteur de vagues | maximum | ≤ 1,5 m |
| Vitesse du courant | maximum | ≤ 0,3 m/s |
| Couverture nuageuse | maximum | ≤ 30 % |
| Distance aux marqueurs | maximum | ≤ 10 km |
| Score importé (heatmap) | cible | reprend votre CSV de scores |

**Réglages.** Finesse de la grille (40×40 à 160×160 — 25 600 cellules calculées
en moins de 20 ms, tout est local), et mode de combinaison :

- **moyenne pondérée** — un critère faible est compensé par les autres ;
- **minimum** — un critère raté élimine la cellule (recherche stricte) ;
- **produit** — pénalise fortement les écarts, sans éliminer.

Les cellules où une donnée manque ne sont pas pénalisées : le critère est
simplement neutralisé localement, et une cellule sans aucune donnée reste
transparente.

**Sorties.** Légende dédiée avec son curseur d'opacité, liste des **5 meilleures
cellules** (clic → la carte s'y rend), bouton pour les **poser en marqueurs**,
**export CSV** `lat,lon,score` (rechargeable comme heatmap), et une **page dans
le rapport PDF** qui liste les critères et leurs poids en pied de page.

**Reproductibilité.** Les critères, leurs poids et le mode sont enregistrés dans
le projet. À la réouverture, ils sont réappliqués et la carte est recalculée à
l'identique — une analyse se rejoue, se partage et se discute.

## Nouveautés de la v20

### 🌡 Profil vertical de la colonne d'eau
Bouton **🌡** de la barre d'outils → mode actif, puis clic sur un point en mer.
Le serveur interroge HYCOM `ts3z` sur **tous les niveaux de profondeur** et le
panneau trace température en fonction de la profondeur, avec un repère pointillé
à la profondeur du champ principal (651 m par défaut) et la valeur interpolée à
cette profondeur. `GET /api/process/hycom-profile` — un point + une date =
résultat immuable, donc cache 7 jours.

### 🔀 Détection de changement SAR (bi-date)
Après une recherche de scènes, deux sélecteurs **A** et **B** et le bouton
**🔀 Comparer**. Le serveur lit les deux scènes **sur exactement la même grille**
(fenêtres COG alignées sur l'intersection des emprises), les étire avec la même
échelle dB — sinon le composite mentirait — et renvoie une image où :
**rouge** = présent sur A seule · **cyan** = présent sur B seule · **gris** =
inchangé. Le pourcentage de pixels ayant varié de plus de 3 dB est affiché.
`GET /api/process/sar-change`, cache 30 jours.

### 🌊 Simulation de dérive
Section **🧪 Analyse**. Des particules sont advectées heure par heure le long des
courants HYCOM chargés, depuis vos marqueurs (ou le centre de la carte si aucun),
avec une petite dispersion initiale qui matérialise l'incertitude de position.
Le cadre vert en pointillés est l'enveloppe des positions finales — la zone de
recherche probable. Calcul entièrement local (interpolation bilinéaire du champ
de courants), donc instantané et sans appel réseau.

### 🔥 Heatmap de scores
Importez un CSV `lat,lon,score` (la sortie de votre moteur d'analyse) : chaque
point devient un disque dont la taille et la couleur suivent le score
(bleu froid → rouge vif), avec infobulle de valeur, curseur d'opacité et
légende min/max. Le fichier est archivé comme les autres (type `scores`).

### ▶ Animation temporelle
Choisissez la couche (courants / T° de l'eau / vagues) et un nombre de pas de
3 h : l'heure avance automatiquement et la couche se recharge à chaque pas. Le
cache serveur rend les secondes lectures instantanées. Bouton bascule
lecture/arrêt.

### 📁 Mes fichiers
Liste les fichiers archivés sur le serveur (type, nom, taille, date, emprise)
avec **↺ recharger** — le fichier repart dans la bonne couche sans quitter la
page — et **🗑 supprimer**. La table `datasets` cesse enfin d'être une archive
passive.

### 🔗 Lien de partage en lecture seule
Bouton **🔗 Partager** de la carte Projets : choisissez un projet, un lien
`/s/<jeton>` est créé et copié dans le presse-papier. Le visiteur ouvre la carte
complète (toutes les couches, marqueurs, vue) **sans compte**, avec un bandeau
« lecture seule ». Révocable à tout moment (préfixe `r` dans le sélecteur) :
le lien cesse immédiatement de fonctionner. Jeton de 24 octets aléatoires,
aucune donnée de compte exposée.

### 📉 Transect enrichi
Le profil bathymétrique affiche désormais aussi, le long du même tracé :
la **courbe de température** (pointillés rouges, échelle propre indiquée) issue
de la couche scalaire chargée, et une **bande de lithologie** aux couleurs des
types de sol traversés.

### Correctifs livrés avec la v20

| Anomalie | Effet avant correction |
|----------|------------------------|
| `haversine()` redéfinie par la règle de mesure avec une autre signature | **distance du transect = NaN** depuis la v17, profil et axes faussés |
| `dlETOPO()` définie deux fois, la seconde via `window.open` | téléchargement ETOPO en 401 (le jeton n'est pas transmis par un nouvel onglet) |
| `dlHYCOM()` idem | téléchargement HYCOM en 401 |
| Libellé « sédiments » du transect | chevauchait la graduation des distances |

## Correctifs de la v19 (campagne de tests automatisés)

Cette version corrige les anomalies trouvées par une campagne de simulation
(navigateur headless pilotant l'interface réelle + balayage de tous les
endpoints + cas limites) :

| # | Anomalie | Effet visible avant correction |
|---|----------|-------------------------------|
| 1 | Rapport PDF plafonné à 8 pages côté serveur alors que l'UI en propose 11 | au-delà de 8 couches cochées, échec total du rapport |
| 2 | Messages d'erreur affichant `[object Object]` | impossible de comprendre pourquoi une action échouait |
| 3 | `case 'currents'` absent dans la restauration de projet | les courants n'étaient **jamais** restaurés depuis un projet |
| 4 | ID HTML `oSC` dupliqué (opacité scalaire / courants) | le curseur d'opacité des courants n'était plus pilotable |
| 5 | `validDepths` non défini dans le profil de transect | fin du tracé (repère de profondeur max, repères A/B, cadre) jamais dessinée |
| 6 | Règle de mesure non exclusive du mode transect | clics capturés par la règle, transect bloqué |
| 7 | Grille de 1 cellule → plantage serveur (HTTP 500) | rapport impossible sur une zone minuscule |
| 8 | Image SAR illisible → HTTP 500 | erreur opaque au lieu d'un message clair |
| 9 | Pieds de page du PDF qui se chevauchaient | texte illisible en bas des pages |
| 10 | Ordre des pages du rapport incohérent | 3D au milieu, sédiments après les marqueurs |
| 11 | `/api/history` appelé sans session | erreur 401 dans la console à chaque chargement |
| 12 | Libellés CSV, noms de ports (Overpass) et de marqueurs insérés en HTML brut | affichage cassé et injection HTML possible |
| 13 | `URL.revokeObjectURL` immédiat après le clic | téléchargements parfois interrompus |
| 14 | Favicon absente | 404 à chaque chargement |
| 15 | Sélecteurs de fond de carte trop étroits | libellé « Satellite » tronqué |

Limites ajustées au passage : rapport PDF **14 pages** maximum et **12
générations/minute** (au lieu de 8 et 5).

### Reproduire les tests

Ces correctifs sont désormais couverts par la suite de tests livrée avec le
dépôt (voir « Tests et intégration continue ») :

```bash
pip install -r requirements-dev.txt
playwright install chromium     # uniquement pour les tests d'interface
pytest -q                       # 79 tests
pytest -q -m ui                 # tests pilotant un vrai navigateur
```

La méthode reste la même : lancer le serveur, piloter l'interface avec
Playwright en injectant des grilles synthétiques, et comparer l'état
avant/après un aller-retour de projet. Les simulations acceptent
`MD_LOCALE` et `MD_FORCE_LANG` pour rejouer chaque parcours en anglais.
