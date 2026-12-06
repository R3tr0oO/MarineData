"""Génération du rapport PDF — une page carte par couche choisie.

Fonctionnement :
1. Le frontend envoie l'emprise, un titre, et pour chaque page demandée : la
   couche (grille bathy/scalaire décimée, vecteurs de courants, marqueurs) et
   le fond de carte souhaité (osm | satellite | dark).
2. Pour chaque page, le serveur télécharge les tuiles du fond de carte
   correspondant à l'emprise (zoom auto, ≤ 42 tuiles), les assemble en une
   image en projection Web Mercator ; si les tuiles sont injoignables, un fond
   neutre avec graticule est dessiné à la place (le rapport sort toujours).
3. La couche est dessinée par-dessus avec matplotlib dans la même projection
   (pcolormesh pour les grilles, quiver pour les courants, points annotés pour
   les marqueurs), avec barre de couleurs, titre, source et emprise.
4. Les pages sont écrites dans un même PDF (PdfPages) renvoyé en flux.
"""
import base64
import io
import math
import os
from datetime import UTC, datetime

import httpx
import matplotlib
import numpy as np
from PIL import Image

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

from ..config import USER_AGENT  # noqa: E402

TILE_SOURCES = {
    "osm": ("https://tile.openstreetmap.org/{z}/{x}/{y}.png", "© OpenStreetMap"),
    "satellite": ("https://server.arcgisonline.com/ArcGIS/rest/services/"
                  "World_Imagery/MapServer/tile/{z}/{y}/{x}", "© Esri World Imagery"),
    "dark": ("https://basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png", "© CARTO"),
}
MAX_TILES = 42
TILE = 256
EEZ_WMS = "https://geo.vliz.be/geoserver/MarineRegions/wms"
R_MERC = 6378137.0

# Rampe identique au frontend (bleu → cyan → jaune → rouge)
SCALAR_CMAP = LinearSegmentedColormap.from_list(
    "marinedata", ["#0d47a1", "#00e5ff", "#ffeb3b", "#f44336"])
CLOUDS_CMAP = LinearSegmentedColormap.from_list(
    "clouds", ["#16203a", "#8b9bb4", "#ffffff"])
CONTOUR_CMAP = LinearSegmentedColormap.from_list(
    "isobaths", ["#29b6f6", "#1565c0", "#0d2c54"])
PROBA_CMAP = LinearSegmentedColormap.from_list(
    "proba", ["#14285a", "#00aabe", "#f0dc3c", "#ff3c1e"])
BATHY_CMAP = LinearSegmentedColormap.from_list(
    "bathy", ["#e3f2fd", "#64b5f6", "#1565c0", "#0d2c54"])


def _clip(txt: str, maxlen: int) -> str:
    """Tronque proprement un texte de pied de page pour éviter les chevauchements."""
    txt = " ".join(str(txt).split())
    return txt if len(txt) <= maxlen else txt[: maxlen - 1] + "…"


def _merc_y(lat: float) -> float:
    lat = max(-85.05, min(85.05, lat))
    return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def _tile_range(s: float, n: float, w: float, e: float) -> tuple[int, int, int, int, int]:
    """Zoom auto pour rester ≤ MAX_TILES, puis bornes de tuiles (z, x0, x1, y0, y1)."""
    for z in range(10, 2, -1):
        scale = 2 ** z
        x0 = int((w + 180) / 360 * scale)
        x1 = int((e + 180) / 360 * scale)
        y0 = int((1 - _merc_y(n) / math.pi) / 2 * scale)
        y1 = int((1 - _merc_y(s) / math.pi) / 2 * scale)
        if (x1 - x0 + 1) * (y1 - y0 + 1) <= MAX_TILES:
            return z, x0, x1, y0, y1
    return 3, 0, 0, 0, 0


NO_TILES = os.getenv("MARINEDATA_NO_TILES", "") == "1"


def _fetch_basemap(basemap: str, s: float, n: float, w: float, e: float):
    """Assemble les tuiles → (image RGB, extent mercator [x0,x1,y0,y1], attribution).
    Retourne image=None si le réseau échoue (le rendu bascule sur le graticule)."""
    url_tpl, attribution = TILE_SOURCES.get(basemap, TILE_SOURCES["osm"])
    if NO_TILES:                       # tests : pas d'appel réseau, fond graticule
        return None, None, attribution
    z, x0, x1, y0, y1 = _tile_range(s, n, w, e)
    scale = 2 ** z
    mosaic = Image.new("RGB", ((x1 - x0 + 1) * TILE, (y1 - y0 + 1) * TILE), (20, 26, 40))
    got_any = False
    with httpx.Client(timeout=15, headers={"User-Agent": USER_AGENT}) as client:
        for tx in range(x0, x1 + 1):
            for ty in range(y0, y1 + 1):
                try:
                    r = client.get(url_tpl.format(z=z, x=tx, y=ty))
                    if r.status_code == 200:
                        tile = Image.open(io.BytesIO(r.content)).convert("RGB")
                        mosaic.paste(tile, ((tx - x0) * TILE, (ty - y0) * TILE))
                        got_any = True
                except httpx.HTTPError:
                    pass
    if not got_any:
        return None, None, attribution
    # Extent mercator normalisé [0..1] → coordonnées x=lon-like, y=merc
    ext = [x0 / scale * 360 - 180, (x1 + 1) / scale * 360 - 180,
           math.degrees(2 * math.atan(math.exp((1 - 2 * (y1 + 1) / scale) * math.pi)) - math.pi / 2),
           math.degrees(2 * math.atan(math.exp((1 - 2 * y0 / scale) * math.pi)) - math.pi / 2)]
    return mosaic, ext, attribution


def _setup_axes(ax, basemap, s, n, w, e):
    """Fond de carte (tuiles ou graticule de secours) en projection mercator sur l'axe."""
    img, ext, attribution = _fetch_basemap(basemap, s, n, w, e)
    if img is not None:
        ax.imshow(np.asarray(img),
                  extent=[ext[0], ext[1], _merc_y(ext[2]), _merc_y(ext[3])],
                  origin="upper", zorder=0)
    else:
        ax.set_facecolor("#141a28")
        for la in np.arange(math.floor(s), math.ceil(n) + 1, max(0.5, round((n - s) / 6, 1))):
            ax.axhline(_merc_y(la), color="#2a3550", lw=0.5, zorder=0)
        for lo in np.arange(math.floor(w), math.ceil(e) + 1, max(0.5, round((e - w) / 6, 1))):
            ax.axvline(lo, color="#2a3550", lw=0.5, zorder=0)
        attribution += " (tuiles indisponibles — graticule)"
    ax.set_xlim(w, e)
    ax.set_ylim(_merc_y(s), _merc_y(n))
    # Aspect Web-Mercator vrai : l'axe Y est en radians mercator, l'axe X en degrés
    ax.set_aspect(180 / math.pi, adjustable="box")
    # Graduations en degrés lisibles
    yticks = np.linspace(s, n, 5)
    ax.set_yticks([_merc_y(v) for v in yticks])
    ax.set_yticklabels([f"{v:.2f}°" for v in yticks], fontsize=7)
    xticks = np.linspace(w, e, 5)
    ax.set_xticks(xticks)
    ax.set_xticklabels([f"{v:.2f}°" for v in xticks], fontsize=7)
    ax.tick_params(length=2)
    return attribution


def _grid_mesh(la: list, lo: list):
    la_arr = np.asarray(la, dtype=float)
    lo_arr = np.asarray(lo, dtype=float)
    y = np.array([_merc_y(v) for v in la_arr])
    return np.meshgrid(lo_arr, y)


def render_pdf(payload: dict) -> bytes:
    bb = payload["bbox"]
    s, n, w, e = bb["s"], bb["n"], bb["w"], bb["e"]
    title = payload.get("title") or "Rapport MarineData"
    buf = io.BytesIO()
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")

    with PdfPages(buf) as pdf:
        for page in payload["pages"]:
            if page["layer"] == "bathy3d":
                _render_3d_page(pdf, page, title, now, s, n, w, e)
                continue
            fig, ax = plt.subplots(figsize=(11, 8))
            attribution = _setup_axes(ax, page.get("basemap", "osm"), s, n, w, e)
            kind = page["layer"]
            legend_label = ""

            if kind == "bathymetry":
                g = page["grid"]
                X, Y = _grid_mesh(g["la"], g["lo"])
                Z = np.asarray(g["flat"], dtype=float).reshape(g["nr"], g["nc"])
                Z = np.where(np.isfinite(Z), Z, np.nan)
                # Lignes bathymétriques (isobathes) étiquetées
                try:
                    cs = ax.contour(X, Y, Z, levels=12, cmap=BATHY_CMAP.reversed(),
                                    linewidths=1.1, zorder=2)
                    ax.clabel(cs, fmt=lambda v: f"{v:.0f} m", fontsize=6.5,
                              inline=True, inline_spacing=3)
                except (TypeError, ValueError):
                    # grille trop petite / trop plate pour des isobathes → aplat
                    cs = ax.pcolormesh(X, Y, Z, cmap=BATHY_CMAP, alpha=0.72,
                                       shading="auto", zorder=2)
                cb = fig.colorbar(cs, ax=ax, fraction=0.035, pad=0.02)
                cb.set_label("Profondeur (m)", fontsize=8)
                cb.ax.tick_params(labelsize=7)
                legend_label = page.get("label") or "Isobathes (m)"

            elif kind == "scalar":
                g = page["grid"]
                X, Y = _grid_mesh(g["la"], g["lo"])
                Z = np.asarray(g["flat"], dtype=float).reshape(g["nr"], g["nc"])
                Z = np.where(np.isfinite(Z), Z, np.nan)
                _cm = page.get("cmap")
                cmap = (CLOUDS_CMAP if _cm == "clouds"
                        else PROBA_CMAP if _cm == "proba" else SCALAR_CMAP)
                pm = ax.pcolormesh(X, Y, Z, cmap=cmap, alpha=0.72,
                                   shading="auto", zorder=2)
                cb = fig.colorbar(pm, ax=ax, fraction=0.035, pad=0.02)
                cb.set_label(page.get("unit") or "", fontsize=8)
                cb.ax.tick_params(labelsize=7)
                legend_label = page.get("label") or "Donnée"

            elif kind == "lithology":
                g = page["grid"]
                classes = {int(k): v for k, v in (page.get("classes") or {}).items()}
                X, Y = _grid_mesh(g["la"], g["lo"])
                Z = np.asarray(g["flat"], dtype=float).reshape(g["nr"], g["nc"])
                # Image RGBA : couleur de classe, transparent hors classes
                rgba = np.zeros((g["nr"], g["nc"], 4))
                for cid, spec in classes.items():
                    m = Z == cid
                    col = spec.get("color", [150, 150, 150])
                    rgba[m] = [col[0] / 255, col[1] / 255, col[2] / 255, 0.75]
                ax.imshow(rgba[::-1], extent=[min(g["lo"]), max(g["lo"]),
                                              _merc_y(min(g["la"])), _merc_y(max(g["la"]))],
                          origin="upper", zorder=2,
                          interpolation="nearest")
                ax.set_aspect(180 / math.pi, adjustable="box")
                ax.set_aspect(180 / math.pi, adjustable="box")   # imshow réinitialise l'aspect
                import matplotlib.patches as mpatches
                handles = [mpatches.Patch(
                    color=[c / 255 for c in spec.get("color", [150, 150, 150])],
                    label=(spec.get("label") or f"Type {cid}")[:38])
                    for cid, spec in sorted(classes.items())]
                if handles:
                    ax.legend(handles=handles, loc="upper right", fontsize=6.5,
                              framealpha=0.85, facecolor="#f4f4f4")
                legend_label = page.get("label") or "Sédimentologie"

            elif kind == "currents":
                c = page["vectors"]
                X, Y = _grid_mesh(c["lats"], c["lons"])
                U = np.asarray(c["u"], dtype=float).reshape(len(c["lats"]), len(c["lons"]))
                V = np.asarray(c["v"], dtype=float).reshape(len(c["lats"]), len(c["lons"]))
                step = max(1, int(max(U.shape) / 28))
                ax.quiver(X[::step, ::step], Y[::step, ::step],
                          U[::step, ::step], V[::step, ::step],
                          np.hypot(U, V)[::step, ::step],
                          cmap=SCALAR_CMAP, zorder=2, width=0.0022, scale=25)
                legend_label = page.get("label") or "Courants (m/s)"

            elif kind == "earthquakes":
                q = page["quakes"]
                lats2 = [p2["lat"] for p2 in q]
                lons2 = [p2["lng"] for p2 in q]
                mags = np.array([max(0.1, p2.get("mag") or 0.1) for p2 in q])
                deps = np.array([p2.get("depth") or 0 for p2 in q])
                sc = ax.scatter(lons2, [_merc_y(v) for v in lats2],
                                s=(mags ** 2) * 9, c=deps, cmap="plasma_r",
                                alpha=0.8, edgecolors="white", linewidths=0.4, zorder=3)
                cb = fig.colorbar(sc, ax=ax, fraction=0.035, pad=0.02)
                cb.set_label("Profondeur du foyer (km)", fontsize=8)
                cb.ax.tick_params(labelsize=7)
                # Échelle des magnitudes
                for mref in (3, 5, 7):
                    ax.scatter([], [], s=(mref ** 2) * 9, c="#888",
                               edgecolors="white", linewidths=0.4, label=f"M{mref}")
                ax.legend(loc="upper right", fontsize=7, framealpha=0.85,
                          title="Magnitude", title_fontsize=7)
                legend_label = page.get("label") or f"{len(q)} séisme(s) USGS"

            elif kind == "ais":
                nav = page["vessels"]
                couleurs = {"cargo": "#1f77b4", "tanker": "#d62728",
                            "passenger": "#ff7f0e", "fishing": "#2ca02c",
                            "towing": "#9467bd", "service": "#7f7f7f",
                            "pleasure": "#17becf", "other": "#8c564b"}
                noms = {"cargo": "Cargo", "tanker": "Pétrolier",
                        "passenger": "Passagers", "fishing": "Pêche",
                        "towing": "Remorquage", "service": "Service",
                        "pleasure": "Plaisance", "other": "Autre"}
                par_groupe: dict[str, list] = {}
                for v in nav:
                    par_groupe.setdefault(v.get("group") or "other", []).append(v)
                # Les navires en route sont dessinés comme des flèches orientées
                # sur leur route, les autres comme des points.
                for g in sorted(par_groupe, key=lambda k: -len(par_groupe[k])):
                    lot = par_groupe[g]
                    col = couleurs.get(g, couleurs["other"])
                    ax.scatter([v["lng"] for v in lot],
                               [_merc_y(v["lat"]) for v in lot],
                               s=18, c=col, alpha=0.9, edgecolors="white",
                               linewidths=0.3, zorder=3,
                               label=f"{noms.get(g, g)} ({len(lot)})")
                    for v in lot:
                        cog, sog = v.get("cog"), v.get("sog") or 0
                        if cog is None or sog <= 0.5:
                            continue
                        rad = math.radians(float(cog))
                        # Longueur proportionnelle à la vitesse, bornée pour
                        # rester lisible sans saturer la carte.
                        ech = 0.022 + min(1.0, sog / 20.0) * 0.028
                        dx = math.sin(rad) * (e - w) * ech
                        dy = math.cos(rad) * (_merc_y(n) - _merc_y(s)) * ech
                        ax.annotate("", xytext=(v["lng"], _merc_y(v["lat"])),
                                    xy=(v["lng"] + dx, _merc_y(v["lat"]) + dy),
                                    arrowprops=dict(arrowstyle="-|>", color=col,
                                                    lw=1.1, alpha=0.9,
                                                    mutation_scale=9),
                                    zorder=3, annotation_clip=True)
                ax.legend(loc="upper right", fontsize=7, framealpha=0.85,
                          title="Type de navire", title_fontsize=7)
                ax.set_aspect(180 / math.pi, adjustable="box")
                legend_label = page.get("label") or f"{len(nav)} navire(s) — AIS"

            elif kind == "eez":
                overlay = _fetch_eez_overlay(s, n, w, e)
                if overlay is not None:
                    ax.imshow(overlay, extent=[w, e, _merc_y(s), _merc_y(n)],
                              origin="upper", zorder=3)
                    ax.set_aspect(180 / math.pi, adjustable="box")
                    ax.set_aspect(180 / math.pi, adjustable="box")
                    legend_label = "Frontières ZEE (Marine Regions)"
                else:
                    ax.text(0.5, 0.5, "Service WMS Marine Regions injoignable",
                            transform=ax.transAxes, ha="center", fontsize=11,
                            color="#c00", zorder=3,
                            bbox=dict(fc="white", alpha=0.85))
                    legend_label = "ZEE — service indisponible"

            elif kind == "sar":
                try:
                    raw = base64.b64decode(page["image_b64"], validate=True)
                    img = np.asarray(Image.open(io.BytesIO(raw)).convert("RGBA"),
                                     dtype=float)
                except Exception as exc:
                    raise ValueError("Page SAR : image illisible — réaffichez la "
                                     "scène avant de générer le rapport") from exc
                gray = img[..., 0] / 255.0
                gray = np.ma.masked_where(img[..., 3] < 10, gray)
                bs, bw, bn, be = page["bounds"]          # s, w, n, e
                hpx, wpx = gray.shape
                lons = np.linspace(bw, be, wpx)
                lats = np.linspace(bn, bs, hpx)          # ligne 0 = nord
                Xs, Ys = np.meshgrid(lons, [_merc_y(v) for v in lats])
                ax.pcolormesh(Xs, Ys, gray, cmap="gray", vmin=0, vmax=1,
                              shading="auto", zorder=2)
                legend_label = page.get("label") or "SAR Sentinel-1 VV"

            elif kind == "markers":
                for m in page["markers"]:
                    ax.plot(m["lng"], _merc_y(m["lat"]), marker="v", ms=11,
                            mfc="#ff3d71", mec="white", mew=1.2, zorder=3)
                    ax.annotate(m["label"], (m["lng"], _merc_y(m["lat"])),
                                xytext=(0, 9), textcoords="offset points",
                                ha="center", fontsize=8, color="white", zorder=4,
                                bbox=dict(boxstyle="round,pad=0.25",
                                          fc="#0a0e17", ec="#2a3550", alpha=0.85))
                legend_label = f"{len(page['markers'])} marqueur(s)"

            ax.set_title(page.get("title") or legend_label, fontsize=13, pad=10)
            src_line = page.get("source") or ""
            footer = f"{title} — {legend_label}"
            if src_line:
                footer += f"  ·  {src_line}"
            fig.text(0.06, 0.030, _clip(footer, 105), fontsize=8, color="#444")
            fig.text(0.94, 0.030, f"généré le {now}", fontsize=7,
                     color="#777", ha="right")
            fig.text(0.06, 0.013,
                     f"Emprise : {s:.3f}°N→{n:.3f}°N, {w:.3f}°E→{e:.3f}°E",
                     fontsize=7, color="#777")
            fig.text(0.94, 0.013, _clip(attribution, 70), fontsize=7,
                     color="#777", ha="right")
            fig.tight_layout(rect=(0, 0.045, 1, 1))
            pdf.savefig(fig, dpi=150)
            plt.close(fig)

        meta = pdf.infodict()
        meta["Title"] = title
        meta["Creator"] = "MarineData"

    return buf.getvalue()


def _fetch_eez_overlay(s: float, n: float, w: float, e: float):
    """GetMap WMS Marine Regions en EPSG:3857 → PNG RGBA aligné sur l'axe mercator."""
    def m3857(lon=None, lat=None):
        if lon is not None:
            return R_MERC * math.radians(lon)
        return R_MERC * _merc_y(lat)
    width = 1400
    height = max(200, int(width * (_merc_y(n) - _merc_y(s)) / math.radians(e - w)))
    params = {
        "service": "WMS", "version": "1.3.0", "request": "GetMap",
        "layers": "MarineRegions:eez_boundaries", "styles": "",
        "crs": "EPSG:3857", "format": "image/png", "transparent": "true",
        "width": width, "height": min(height, 2000),
        "bbox": f"{m3857(lon=w)},{m3857(lat=s)},{m3857(lon=e)},{m3857(lat=n)}",
    }
    try:
        with httpx.Client(timeout=30, headers={"User-Agent": USER_AGENT}) as client:
            r = client.get(EEZ_WMS, params=params)
        if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image"):
            return None
        return np.asarray(Image.open(io.BytesIO(r.content)).convert("RGBA"))
    except httpx.HTTPError:
        return None


def _render_3d_page(pdf, page, title, now, s, n, w, e):
    """Page 3D : plot_surface matplotlib de la grille bathymétrique."""
    from mpl_toolkits.mplot3d import Axes3D  # noqa: F401

    g = page["grid"]
    la = np.asarray(g["la"], dtype=float)
    lo = np.asarray(g["lo"], dtype=float)
    Z = np.asarray(g["flat"], dtype=float).reshape(g["nr"], g["nc"])
    Z = np.where(np.isfinite(Z), Z, 0.0)
    X, Y = np.meshgrid(lo, la)

    exag = float(page.get("exaggeration") or 25)
    fig = plt.figure(figsize=(11, 8))
    ax = fig.add_subplot(projection="3d")
    surf = ax.plot_surface(X, Y, -Z, cmap=BATHY_CMAP.reversed(),
                           rstride=1, cstride=1, linewidth=0,
                           antialiased=True, alpha=0.95)
    # Proportions géographiques + exagération verticale
    mid = math.cos(math.radians((la[0] + la[-1]) / 2))
    zspan = max(1.0, float(np.nanmax(Z)))
    ax.set_box_aspect(((lo[-1] - lo[0]) * mid, la[-1] - la[0],
                       (la[-1] - la[0]) * exag / 100))
    ax.view_init(elev=38, azim=-115)
    ax.set_zlim(-zspan, 0)
    ax.set_xlabel("Longitude (°E)", fontsize=8, labelpad=6)
    ax.set_ylabel("Latitude (°N)", fontsize=8, labelpad=6)
    ax.set_zlabel("Profondeur (m)", fontsize=8, labelpad=6)
    ax.tick_params(labelsize=7)
    cb = fig.colorbar(surf, ax=ax, fraction=0.03, pad=0.06)
    cb.set_label("Profondeur (m)", fontsize=8)
    cb.ax.tick_params(labelsize=7)
    # Marqueurs plantés dans le relief
    for m in (page.get("markers") or []):
        if not (la[0] <= m["lat"] <= la[-1] and lo[0] <= m["lng"] <= lo[-1]):
            continue
        ri = int(np.argmin(np.abs(la - m["lat"])))
        ci = int(np.argmin(np.abs(lo - m["lng"])))
        zt = -Z[ri, ci]
        ax.scatter([m["lng"]], [m["lat"]], [zt], c="#ff3d71", s=55,
                   marker="v", edgecolors="white", linewidths=0.8, zorder=10)
        ax.text(m["lng"], m["lat"], zt + zspan * 0.06, m["label"],
                fontsize=7.5, color="#111", ha="center",
                bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="#999", alpha=0.85))
    ax.set_title(page.get("title") or "Vue 3D — bathymétrie", fontsize=13, pad=12)
    fig.text(0.06, 0.030, _clip(f"{title} — Vue 3D (exagération ×{exag:.0f})", 105),
             fontsize=8, color="#444")
    fig.text(0.94, 0.030, f"généré le {now}", fontsize=7, color="#777", ha="right")
    fig.text(0.06, 0.013, f"Emprise : {s:.3f}°N→{n:.3f}°N, {w:.3f}°E→{e:.3f}°E",
             fontsize=7, color="#777")
    fig.text(0.94, 0.013, "MarineData — rendu 3D", fontsize=7, color="#777", ha="right")
    pdf.savefig(fig, dpi=150)
    plt.close(fig)
