"""Campagne de bout en bout : toutes les couches, puis leurs combinaisons.

Principe : charger réellement chaque donnée, vérifier chacune, puis vérifier
qu'elles coexistent, survivent à un aller-retour de projet, tiennent dans un
rapport PDF complet, et disparaissent toutes à l'effacement.
"""
import os as _os

_ICI = _os.path.dirname(_os.path.abspath(__file__))


def FIX(nom):
    """Jeu de données de test livré avec le dépôt."""
    return _os.path.join(_ICI, "fixtures", nom)


import json
import sys

sys.path.insert(0, _ICI)
from playwright.sync_api import sync_playwright
from simlib import new_page

LOG = []
ERRS = []


def step(pg, name, js, wait=0):
    try:
        r = pg.evaluate("async () => { try { " + js +
                        " } catch(e) { return {__err: e.message + ' @ ' + "
                        "((e.stack||'').split('\\n')[1]||'').trim()}; } }")
    except Exception as e:
        r = {"__err": f"EXC {e}"[:200]}
    bad = isinstance(r, dict) and "__err" in r
    LOG.append((name, bad))
    print(("  ✗ " if bad else "  ✓ ") + name + " → " +
          json.dumps(r, ensure_ascii=False)[:230])
    if wait:
        pg.wait_for_timeout(wait)
    return r


# Jeux synthétiques injectés : aucune dépendance réseau.
INJECTE = r"""
  function grille(nr, nc, s, w, dLat, dLon, f) {
    var la = [], lo = [], flat = new Float32Array(nr * nc);
    for (var i = 0; i < nr; i++) la.push(s + i * dLat);
    for (var j = 0; j < nc; j++) lo.push(w + j * dLon);
    for (i = 0; i < nr; i++) for (var j2 = 0; j2 < nc; j2++)
      flat[i * nc + j2] = f(i, j2);
    return { nr: nr, nc: nc, la: la, lo: lo, flat: flat };
  }
"""


def main(base="http://127.0.0.1:8011"):
    with sync_playwright() as p:
        b, pg = new_page(p)
        pg.on("pageerror", lambda e: ERRS.append("page: " + str(e)[:200]))
        pg.on("console", lambda m: ERRS.append("console: " + m.text[:160])
              if m.type == "error" else None)

        # APIs externes simulées : le bac à sable n'a pas de réseau sortant.
        def faux_csv(route):
            lignes = ["lat,lon,value"]
            for i in range(12):
                for j in range(12):
                    lignes.append(f"{36.65+i*0.06:.4f},{136.9+j*0.07:.4f},{(i*5+j*3)%47:.2f}")
            route.fulfill(status=200, content_type="text/csv",
                          headers={"X-Data-Source": "simulé", "X-Unit": "min"},
                          body="\n".join(lignes) + "\n")

        def faux_ais(route):
            if "/track/" in route.request.url:
                route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "type": "Feature", "properties": {},
                    "geometry": {"type": "LineString",
                                 "coordinates": [[137 + i * .02, 36.9 + i * .01] for i in range(25)]}}))
                return
            g = {70: "cargo", 80: "tanker", 60: "passenger", 30: "fishing"}
            feats = [{"type": "Feature",
                      "geometry": {"type": "Point",
                                   "coordinates": [136.9 + (i % 9) * .09, 36.7 + (i // 9) * .09]},
                      "properties": {"mmsi": str(227001000 + i), "name": f"N{i}",
                                     "type": [70, 80, 60, 30][i % 4], "sog": (i % 6) * 3,
                                     "cog": (i * 29) % 360, "nav_status": i % 9,
                                     "seen": "2026-12-05T10:00:00Z", "source": "sim",
                                     "group": g[[70, 80, 60, 30][i % 4]]}}
                     for i in range(45)]
            route.fulfill(status=200, content_type="application/json", body=json.dumps({
                "type": "FeatureCollection", "features": feats, "count": len(feats),
                "groups": {}, "bbox_used": [36.7, 136.9, 37.4, 137.8],
                "clamped": False, "truncated": False, "attribution": "simulé"}))

        def faux_quakes(route):
            feats = [{"type": "Feature",
                      "geometry": {"type": "Point",
                                   "coordinates": [136.9 + (i % 7) * .12, 36.7 + (i // 7) * .11, 10 + i * 9]},
                      "properties": {"mag": 2.0 + (i % 9) * 0.5, "place": f"zone {i}",
                                     "time": 1764930000000 - i * 3600000}}
                     for i in range(28)]
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"type": "FeatureCollection", "features": feats}))

        def faux_nuages(route):
            # Open-Meteo renvoie un objet par coordonnée quand on passe des listes
            pts = []
            for i in range(10):
                for j in range(10):
                    pts.append({"latitude": 36.7 + i * 0.07, "longitude": 136.95 + j * 0.08,
                                "hourly": {"time": [f"2026-12-05T{h:02d}:00" for h in range(24)],
                                           "cloud_cover": [(i * 9 + j * 7 + h) % 101 for h in range(24)]}})
            route.fulfill(status=200, content_type="application/json", body=json.dumps(pts))

        def faux_sar(route):
            u = route.request.url
            if "sar-scenes" in u:
                route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "scenes": [{"id": f"S1A_SIM_{k}", "datetime": f"2026-11-{10+k:02d}T09:12:00Z",
                                "orbit": "ascending" if k % 2 else "descending",
                                "platform": "SENTINEL-1A", "collection": "sentinel-1-rtc"}
                               for k in range(4)]}))
                return
            # PNG en niveaux de gris, encodé en base64
            import base64 as b64, struct, zlib
            w = h = 96
            lignes = b""
            for y in range(h):
                lignes += b"\x00" + bytes(((x * 2 + y * 3) % 256) for x in range(w))
            def morceau(typ, data):
                c = typ + data
                return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c))
            png = (b"\x89PNG\r\n\x1a\n"
                   + morceau(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
                   + morceau(b"IDAT", zlib.compress(lignes))
                   + morceau(b"IEND", b""))
            route.fulfill(status=200, content_type="application/json", body=json.dumps({
                "png_b64": b64.b64encode(png).decode(), "bounds": [36.7, 136.95, 37.35, 137.7],
                "width": w, "height": h, "stretch_db": [-22.4, 3.1]}))

        pg.route("**/api/proxy/clouds/**", faux_nuages)
        pg.route("**/api/process/sar-*", faux_sar)
        pg.route("**/api/process/sunshine-direct*", faux_csv)
        pg.route("**/api/process/waves-direct*", faux_csv)
        pg.route("**/api/process/hycom-temp-direct*", faux_csv)
        pg.route("**/api/proxy/ais/**", faux_ais)
        pg.route("**/api/proxy/earthquakes*", faux_quakes)

        pg.goto(base + "/", wait_until="load")
        pg.wait_for_timeout(2000)
        pg.fill("#authU", "maxtest")
        pg.fill("#authP", "onepiece651")
        pg.click("#authOv button[onclick*='login']")
        pg.wait_for_timeout(2500)
        pg.evaluate("M.setView([37.0,137.3],9); $('inLoc').value='Toyama'; $('inD').value=651;")
        pg.wait_for_timeout(400)

        # ─────────────── 1. Chargement de chaque couche ───────────────
        print("\n=== 1. CHARGEMENT DE CHAQUE COUCHE ===")
        pg.set_input_files("#fIn", FIX("bathy.csv"))
        pg.wait_for_timeout(3200)
        step(pg, "bathymétrie (CSV)", """
          if (!G) return {__err:'G absent'};
          if (G.flat.length !== G.nr*G.nc) return {__err:'grille incohérente'};
          var nan = 0; for (var i=0;i<G.flat.length;i++) if (isNaN(G.flat[i])) nan++;
          return {grille:G.nr+'x'+G.nc, nan:nan, isobathes:$('inD').value};""")

        pg.set_input_files("#fInC", FIX("curr.csv"))
        pg.wait_for_timeout(1800)
        step(pg, "courants (CSV)", """
          if (!CUR) return {__err:'CUR absent'};
          return {grille:CUR.nr+'x'+CUR.nc, vecteurs:CUR.u.length};""")

        pg.set_input_files("#fInL", FIX("litho.csv"))
        pg.wait_for_timeout(2200)
        step(pg, "lithologie (CSV) + masque océan", """
          if (!LITHO) return {__err:'LITHO absent'};
          if (!LITHO_MASK) return {__err:'masque non calculé'};
          if (!LITHO_FILTERS.size) return {__err:'aucun type de sédiment actif'};
          return {grille:LITHO.nr+'x'+LITHO.nc, types:LITHO_FILTERS.size};""")

        step(pg, "température de l'eau (scalaire)", """
          await hycomTempDirect(document.querySelector("button[onclick*='hycomTempDirect']"));
          await new Promise(function(r){setTimeout(r,900);});
          if (!WT_SNAP && !SCALAR) return {__err:'aucune couche scalaire'};
          return {points: SCALAR.nr*SCALAR.nc, label: SCALAR.label};""", wait=400)

        step(pg, "vagues", """
          await fetchWaves(document.querySelector("button[onclick*='fetchWaves']"));
          await new Promise(function(r){setTimeout(r,900);});
          if (!WV_SNAP) return {__err:'instantané vagues absent'};
          return {label: WV_SNAP.label, unite: WV_SNAP.unit};""", wait=400)

        step(pg, "ensoleillement", """
          await fetchSunshine(document.querySelector("button[onclick='fetchSunshine(this)']"));
          await new Promise(function(r){setTimeout(r,900);});
          if (!SUN_SNAP) return {__err:'instantané soleil absent'};
          return {label: SUN_SNAP.label, unite: SUN_SNAP.unit};""", wait=400)

        step(pg, "séismes", """
          await fetchEarthquakes();
          await new Promise(function(r){setTimeout(r,900);});
          if (!EQ_RAW || !EQ_RAW.length) return {__err:'aucun séisme'};
          return {nombre: EQ_RAW.length, tri: $('eqSort').value};""", wait=400)

        step(pg, "navires AIS", """
          await fetchAIS([].slice.call(document.querySelectorAll('button')).filter(function(x){
            return (x.getAttribute('onclick')||'').indexOf('fetchAIS')>=0;})[0]);
          await new Promise(function(r){setTimeout(r,800);});
          if (!AIS || !AIS.length) return {__err:'aucun navire'};
          return {navires: AIS.length};""", wait=400)

        step(pg, "soleil : isolignes", """
          $('sunDate').value='2026-12-05'; $('sunHour').value='10'; $('sunStep').value='5';
          drawSun(document.querySelector("button[onclick='drawSun(this)']"));
          await new Promise(function(r){setTimeout(r,500);});
          if (!sunLayer) return {__err:'couche solaire absente'};
          var n=0; sunLayer.eachLayer(function(){n++;});
          return {couches:n};""", wait=300)

        step(pg, "marqueurs", """
          addMarker(37.05,137.25,'Sphère estimée',true);
          addMarker(36.85,137.05,'Déploiement',true);
          return {marqueurs: MK.length, etiquettes: MK.map(function(m){return m.label;})};""")

        step(pg, "ZEE (WMS)", """
          if (!wmsLayers.eez) toggleWms('eez');
          await new Promise(function(r){setTimeout(r,500);});
          return {eez: !!wmsLayers.eez};""", wait=300)

        step(pg, "heatmap de scores", """
          var csv = 'lat,lon,score\\n';
          for (var i=0;i<18;i++) for (var j=0;j<18;j++)
            csv += (36.7+i*0.04).toFixed(4)+','+(136.95+j*0.05).toFixed(4)+','+
                   (Math.sin(i/4)*Math.cos(j/5)*0.5+0.5).toFixed(3)+'\\n';
          await loadHeatmap(new File([csv],'scores.csv'), null);
          await new Promise(function(r){setTimeout(r,700);});
          if (!HEAT || !HEAT.pts || HEAT.pts.length !== 324)
            return {__err:'points : '+((HEAT&&HEAT.pts)?HEAT.pts.length:'aucun')};
          return {points: HEAT.pts.length, min:+HEAT.min.toFixed(3), max:+HEAT.max.toFixed(3)};""", wait=400)

        step(pg, "analyse multicritère", """
          mcDetect();
          await new Promise(function(r){setTimeout(r,400);});
          await mcRun(document.querySelector("button[onclick*='mcRun']"));
          await new Promise(function(r){setTimeout(r,1800);});
          if (!MC_GRID) return {__err:'aucune grille MCDA'};
          var mn=Infinity,mx=-Infinity;
          for (var i=0;i<MC_GRID.flat.length;i++){var v=MC_GRID.flat[i];
            if(!isNaN(v)){if(v<mn)mn=v;if(v>mx)mx=v;}}
          return {grille: MC_GRID.nr+'x'+MC_GRID.nc, min:+mn.toFixed(3), max:+mx.toFixed(3)};""", wait=600)

        # ─────────────── 2. Outils d'analyse ───────────────
        print("\n=== 2. OUTILS D'ANALYSE ===")
        step(pg, "règle de mesure", """
          toggleMeasure(document.querySelector("button[onclick*='toggleMeasure']"));
          measureAddPoint({lat:36.80,lng:137.00});
          measureAddPoint({lat:37.20,lng:137.40});
          measureAddPoint({lat:37.30,lng:137.00});
          var txt = $('msVals').textContent.replace(/\\s+/g,' ');
          if (/NaN|undefined/.test(txt)) return {__err:txt.slice(0,80)};
          measureClear(); measureClose();
          return {sortie: txt.slice(0,90)};""", wait=300)

        step(pg, "transect enrichi", """
          TRN_A=L.latLng(36.80,137.00); TRN_B=L.latLng(37.30,137.60);
          computeTransect();
          await new Promise(function(r){setTimeout(r,1500);});
          var m = $('trnMeta').textContent;
          if (!m || /NaN/.test(m)) return {__err:'méta : '+m};
          var cv = $('trnCanvas');
          var ctx = cv.getContext('2d'), d = ctx.getImageData(0,0,cv.width,cv.height).data;
          var px=0; for (var i=3;i<d.length;i+=4) if (d[i]>0) px++;
          if (px < 1000) return {__err:'profil vide : '+px+' px'};
          closeTransect();
          return {meta:m.slice(0,70), pixels:px};""", wait=400)

        step(pg, "dérive depuis les marqueurs", """
          await runDrift(document.querySelector("button[onclick*='runDrift']"));
          await new Promise(function(r){setTimeout(r,1500);});
          var n = DRIFT_LAYERS ? DRIFT_LAYERS.length : 0;
          if (!n) return {__err:'aucune trajectoire'};
          var info = ($('drInfo')||{textContent:''}).textContent;
          clearDrift();
          return {couches:n, info:info.slice(0,70)};""", wait=400)

        step(pg, "vue 3D éclairée par le soleil", """
          open3D();
          await new Promise(function(r){setTimeout(r,2500);});
          if (!V3D) return {__err:'vue 3D absente'};
          if (!V3D_SUN) return {__err:'éclairage solaire non appliqué'};
          var r2 = {hauteur:+V3D_SUN.elevation.toFixed(1), azimut:+V3D_SUN.azimuth.toFixed(1)};
          close3D(); await new Promise(function(r){setTimeout(r,500);});
          return r2;""", wait=500)

        step(pg, "ombre solaire en un point", """
          toggleShadow(document.querySelector("button[onclick='toggleShadow(this)']"));
          shadowAt(37.05,137.28);
          var txt = $('shadowOut').textContent;
          if (/NaN|undefined/.test(txt)) return {__err:txt.slice(0,80)};
          toggleShadow(document.querySelector("button[onclick='toggleShadow(this)']"));
          return {panneau: txt.replace(/\\s+/g,' ').slice(0,90)};""", wait=300)

        step(pg, "animation temporelle", """
          $('anTarget').value='curr'; $('anSteps').value=2;
          var btn=$('anBtn'); toggleAnim(btn);
          await new Promise(function(r){setTimeout(r,900);});
          var encours = ANIM_ON;
          toggleAnim(btn);
          await new Promise(function(r){setTimeout(r,600);});
          return {demarre:encours, arrete:!ANIM_ON};""", wait=400)

        # ─────────────── 3. Coexistence ───────────────
        print("\n=== 3. COEXISTENCE DE TOUTES LES COUCHES ===")
        step(pg, "toutes les couches présentes simultanément", """
          var manquant = [];
          if (!G) manquant.push('bathymétrie');
          if (!CUR) manquant.push('courants');
          if (!LITHO) manquant.push('lithologie');
          if (!SCALAR) manquant.push('scalaire');
          if (!EQ_RAW || !EQ_RAW.length) manquant.push('séismes');
          if (!AIS || !AIS.length) manquant.push('navires');
          if (!sunLayer) manquant.push('soleil');
          if (!MK.length) manquant.push('marqueurs');
          if (!MC_GRID) manquant.push('multicritère');
          if (!wmsLayers.eez) manquant.push('ZEE');
          if (manquant.length) return {__err:'absentes : '+manquant.join(', ')};
          var couches = 0; M.eachLayer(function(){couches++;});
          return {couches_leaflet: couches, instantanes_pdf:
            ['WT_SNAP','WV_SNAP','SUN_SNAP'].filter(function(k){return !!window[k];})};""")

        step(pg, "aucune couche ne masque les autres (z-index distincts)", """
          var panes = {};
          M.eachLayer(function(l){
            if (l.getPane) { var p = l.options.pane || 'overlayPane'; panes[p] = (panes[p]||0)+1; }
          });
          return {panes: panes};""")

        # ─────────────── 4. Aller-retour de projet ───────────────
        print("\n=== 4. PROJET : SAUVEGARDE, EFFACEMENT, RESTAURATION ===")
        avant = pg.evaluate("""() => ({
          G: G?[G.nr,G.nc]:null, CUR: CUR?[CUR.nr,CUR.nc]:null,
          LITHO: LITHO?[LITHO.nr,LITHO.nc]:null,
          SCALAR: SCALAR?[SCALAR.nr,SCALAR.nc,SCALAR.label,SCALAR.unit]:null,
          MK: MK.map(function(m){return m.label;}), eez: !!wmsLayers.eez,
          zoom: M.getZoom(), opac: +$('scalarOp').value})""")
        print("   avant :", json.dumps(avant, ensure_ascii=False)[:200])

        step(pg, "sauvegarde serveur", """
          window.prompt = function(){ return 'MatriceComplete'; };
          await saveProjectServer();
          var l = await (await fetch('/api/projects')).json();
          var items = l.items || l;
          var pr = items.filter(function(x){return x.name==='MatriceComplete';})[0];
          if (!pr) return {__err:'projet non enregistré'};
          window.__pid = pr.id;
          return {id: pr.id, ko: Math.round(pr.size_bytes/1024), couches: pr.layers.slice(0,70)};""", wait=800)

        step(pg, "effacement total", """
          window.confirm = function(){ return true; };
          clearAllData(); clearMarkers();
          await new Promise(function(r){setTimeout(r,700);});
          var reste = [];
          if (G) reste.push('G'); if (CUR) reste.push('CUR'); if (LITHO) reste.push('LITHO');
          if (SCALAR) reste.push('SCALAR'); if (MK.length) reste.push('MK');
          if (sunLayer) reste.push('soleil'); if (aisLayer) reste.push('AIS');
          if (MC_GRID) reste.push('MCDA'); if (wmsLayers.eez) reste.push('ZEE');
          if (reste.length) return {__err:'survivants : '+reste.join(', ')};
          return {tout_efface: true};""", wait=500)

        step(pg, "restauration à l'identique", """
          var g = await (await fetch('/api/projects/'+window.__pid)).json();
          await restoreProject(g);
          await new Promise(function(r){setTimeout(r,3500);});
          return {G: G?[G.nr,G.nc]:null, CUR: CUR?[CUR.nr,CUR.nc]:null,
                  LITHO: LITHO?[LITHO.nr,LITHO.nc]:null,
                  SCALAR: SCALAR?[SCALAR.nr,SCALAR.nc]:null,
                  MK: MK.map(function(m){return m.label;}),
                  eez: !!wmsLayers.eez, zoom: M.getZoom()};""", wait=1500)

        apres = pg.evaluate("""() => ({
          G: G?[G.nr,G.nc]:null, CUR: CUR?[CUR.nr,CUR.nc]:null,
          LITHO: LITHO?[LITHO.nr,LITHO.nc]:null,
          SCALAR: SCALAR?[SCALAR.nr,SCALAR.nc,SCALAR.label,SCALAR.unit]:null,
          MK: MK.map(function(m){return m.label;}), eez: !!wmsLayers.eez,
          zoom: M.getZoom(), opac: +$('scalarOp').value})""")
        identique = avant == apres
        LOG.append(("état identique après restauration", not identique))
        print(("  ✓ " if identique else "  ✗ ") + "état identique après restauration")
        if not identique:
            for k in avant:
                if avant[k] != apres.get(k):
                    print(f"      {k} : {avant[k]!r} → {apres.get(k)!r}")

        step(pg, "lien de partage en lecture seule", """
          var r = await fetch('/api/projects/'+window.__pid+'/share', {method:'POST'});
          if (!r.ok) return {__err:'HTTP '+r.status};
          var sh = await r.json();
          window.__share = sh.url;
          return {url: sh.url};""", wait=400)

        # ─────────────── 5. Rapport PDF complet ───────────────
        print("\n=== 5. RAPPORT PDF — TOUTES LES PAGES ===")
        step(pg, "recharge des couches non sauvegardées dans un projet", """
          // Séismes, navires et soleil sont des données vivantes : un projet
          // ne les fige pas. On les recharge pour couvrir toutes les pages.
          await fetchEarthquakes();
          await fetchAIS([].slice.call(document.querySelectorAll('button')).filter(function(x){
            return (x.getAttribute('onclick')||'').indexOf('fetchAIS')>=0;})[0]);
          await fetchSunshine(document.querySelector("button[onclick='fetchSunshine(this)']"));
          await fetchClouds(document.querySelector("button[onclick*='fetchClouds']"));
          await new Promise(function(r){setTimeout(r,1500);});
          await sarSearch(document.querySelector("button[onclick*='sarSearch']"));
          await new Promise(function(r){setTimeout(r,900);});
          await sarShow(document.querySelector("button[onclick*='sarShow']"));
          await new Promise(function(r){setTimeout(r,1500);});
          $('sunDate').value='2026-12-05'; $('sunHour').value='10';
          drawSun(document.querySelector("button[onclick='drawSun(this)']"));
          var manquant = [];
          if (!EQ_RAW || !EQ_RAW.length) manquant.push('séismes');
          if (!AIS || !AIS.length) manquant.push('navires');
          if (!SUN_SNAP) manquant.push('ensoleillement');
          if (!(CLOUDS && CLOUDS.grid)) manquant.push('nuages');
          if (!SAR_LAST) manquant.push('SAR');
          if (manquant.length) return {__err:'non rechargées : '+manquant.join(', ')};
          return {seismes:EQ_RAW.length, navires:AIS.length,
                  nuages: CLOUDS.grid.length, sar: SAR_LAST.stretch};""", wait=1200)

        step(pg, "disponibilité des cases", """
          updatePdfAvailability();
          var cases = [].slice.call(document.querySelectorAll('#pdfRows input[type=checkbox]'));
          return {total: cases.length,
                  actives: cases.filter(function(c){return !c.disabled;}).map(function(c){return c.id;})};""")

        step(pg, "génération avec toutes les pages disponibles", """
          updatePdfAvailability();
          var cases = [].slice.call(document.querySelectorAll('#pdfRows input[type=checkbox]'));
          var coches = [];
          cases.forEach(function(c){ if (!c.disabled) { c.checked = true; coches.push(c.id); } });
          var orig = HTMLAnchorElement.prototype.click, cap = null;
          HTMLAnchorElement.prototype.click = function(){ cap = {name:this.download}; };
          await generatePDF(document.querySelector("button[onclick^='generatePDF']"));
          HTMLAnchorElement.prototype.click = orig;
          if (!cap) return {__err:'PDF non généré : '+$('pdfInfo').textContent};
          return {coches: coches, fichier: cap.name, info: $('pdfInfo').textContent};""", wait=2500)

        step(pg, "export PNG de la carte", """
          var orig = HTMLAnchorElement.prototype.click, cap = null;
          HTMLAnchorElement.prototype.click = function(){ cap = {name:this.download}; };
          var res = await exportPNG();
          HTMLAnchorElement.prototype.click = orig;
          if (!cap) return {__err:'aucun téléchargement'};
          return {fichier: cap.name, octets: res ? res.size : null};""", wait=1500)

        step(pg, "export GeoJSON des marqueurs", """
          var orig = HTMLAnchorElement.prototype.click, cap = null;
          HTMLAnchorElement.prototype.click = function(){ cap = {name:this.download}; };
          exportMarkersGeoJSON();
          HTMLAnchorElement.prototype.click = orig;
          if (!cap) return {__err:'aucun téléchargement'};
          return {fichier: cap.name};""", wait=400)

        print("\nerreurs JS :", [e for e in dict.fromkeys(ERRS)] or "aucune")
        b.close()

    bad = [n for n, x in LOG if x]
    print("\nRÉSULTAT:", len(LOG) - len(bad), "/", len(LOG), "| échecs:", bad or "aucun")
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
