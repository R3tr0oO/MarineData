"""Harnais commun : navigateur + interception CDN → fichiers locaux.

Les simulations tournent sans réseau : les bibliothèques servies par CDN
(Leaflet, three.js) sont remplacées par les copies locales installées par
``npm install`` dans ce dossier. Variables d'environnement reconnues :
``MD_LOCALE`` (langue du navigateur) et ``MD_FORCE_LANG`` (langue figée).
"""
import os
import pathlib

LIB = pathlib.Path(os.environ.get(
    "MD_NODE_MODULES",
    pathlib.Path(__file__).resolve().parent / "node_modules"))
MAP = {
    "leaflet.min.css": LIB / "leaflet/dist/leaflet.css",
    "leaflet.css":     LIB / "leaflet/dist/leaflet.css",
    "leaflet.min.js":  LIB / "leaflet/dist/leaflet.js",
    "leaflet.js":      LIB / "leaflet/dist/leaflet.js",
    "three.min.js":    LIB / "three/build/three.min.js",
}

def route_cdn(route, request):
    url = request.url
    for name, path in MAP.items():
        if url.endswith(name):
            ctype = "text/css" if name.endswith(".css") else "application/javascript"
            route.fulfill(status=200, content_type=ctype, body=path.read_bytes())
            return
    # tuiles de carte & polices : image/fichier vide, pas d'erreur réseau
    if any(k in url for k in ("tile.openstreetmap", "arcgisonline", "basemaps.cartocdn",
                              "fonts.g", "unpkg", "geo.vliz.be", "cdnjs")):
        route.fulfill(status=200, content_type="image/png", body=b"")
        return
    route.continue_()

def new_page(p, base="http://127.0.0.1:8011", locale=None):
    """locale : l'appli détecte la langue du navigateur au premier affichage.
    Les sims attendent des libellés français, d'où fr-FR par défaut."""
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome",
                          args=["--no-sandbox", "--disable-dev-shm-usage",
                                "--use-gl=angle", "--use-angle=swiftshader",
                                "--enable-unsafe-swiftshader", "--disable-gpu-sandbox"])
    locale = locale or os.environ.get("MD_LOCALE", "fr-FR")
    pg = b.new_page(viewport={"width": 1440, "height": 900}, locale=locale)
    if os.environ.get("MD_FORCE_LANG"):
        # Les sims attendent des libellés français : on fige la langue avant
        # le premier affichage, sans toucher à la détection automatique.
        pg.add_init_script("try{localStorage.setItem('md_lang',%r);}catch(e){}"
                           % os.environ["MD_FORCE_LANG"])
    pg.route("**/*", route_cdn)
    return b, pg
