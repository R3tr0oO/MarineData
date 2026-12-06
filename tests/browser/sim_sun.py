"""Couche solaire : exactitude astronomique, isolignes, ombres, ensoleillement."""
import os as _os

_ICI = _os.path.dirname(_os.path.abspath(__file__))


def FIX(nom):
    """Jeu de données de test livré avec le dépôt."""
    return _os.path.join(_ICI, "fixtures", nom)


import json, sys
sys.path.insert(0, _ICI)
from playwright.sync_api import sync_playwright
from simlib import new_page

LOG = []
def step(pg, name, js, wait=0):
    try: r = pg.evaluate("async () => { try { " + js + " } catch(e) { return {__err:e.message}; } }")
    except Exception as e: r = {"__err": f"EXC {e}"[:170]}
    bad = isinstance(r, dict) and "__err" in r
    LOG.append((name, bad))
    print(("  ✗ " if bad else "  ✓ ") + name + " → " + json.dumps(r, ensure_ascii=False)[:240])
    if wait: pg.wait_for_timeout(wait)
    return r

with sync_playwright() as p:
    b, pg = new_page(p)
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)[:220]))
    pg.on("console", lambda m: errs.append("console: " + m.text[:150]) if m.type == "error" else None)

    def faux_soleil(route):
        lignes = ["lat,lon,value"]
        for i in range(12):
            for j in range(12):
                lignes.append(f"{36.65+i*0.06:.4f},{136.9+j*0.07:.4f},{(i*7+j*3) % 61:.2f}")
        route.fulfill(status=200, content_type="text/csv",
                      headers={"X-Data-Source": "open-meteo-archive", "X-Unit": "min"},
                      body="\n".join(lignes) + "\n")
    pg.route("**/api/process/sunshine-direct*", faux_soleil)

    pg.goto("http://127.0.0.1:8011/", wait_until="load"); pg.wait_for_timeout(2000)
    pg.fill("#authU", "maxtest"); pg.fill("#authP", "onepiece651")
    pg.click("#authOv button[onclick*='login']"); pg.wait_for_timeout(2500)

    print("=== 1. EXACTITUDE ASTRONOMIQUE ===")
    step(pg, "positions solaires contre valeurs de référence", """
      var cas = [
        ['Paris été',    48.8566,   2.3522, '2026-06-21T12:00:00Z', 63.5, 2.0],
        ['Paris hiver',  48.8566,   2.3522, '2026-12-21T12:00:00Z', 17.0, 2.0],
        ['Équateur',      0.0,      0.0,    '2026-03-20T12:00:00Z', 88.0, 2.5],
        ['Toyama',       36.7,    137.2,    '2026-06-21T03:00:00Z', 76.0, 2.0],
        ['Pôle N été',   89.9,      0.0,    '2026-06-21T12:00:00Z', 23.4, 1.2],
        ['Pôle N hiver', 89.9,      0.0,    '2026-12-21T12:00:00Z', -23.4, 1.2],
        ['Sydney',      -33.8688, 151.2093, '2026-12-21T02:00:00Z', 79.5, 2.0]
      ];
      var pire = 0, detail = [];
      cas.forEach(function(c){
        var h = sunPosition(c[1], c[2], new Date(c[3])).elevation;
        var err = Math.abs(h - c[4]);
        if (err > c[5]) throw new Error(c[0] + ' : ' + h.toFixed(2) + '° au lieu de ≈' + c[4] + '°');
        pire = Math.max(pire, err);
        detail.push(c[0] + '=' + h.toFixed(1) + '°');
      });
      return {ecart_max: +pire.toFixed(2), mesures: detail.join(' ')};""")

    step(pg, "le point subsolaire voit le soleil au zénith", """
      var pire = 0;
      ['2026-03-20T12:00:00Z','2026-06-21T06:00:00Z','2026-12-05T10:00:00Z'].forEach(function(t){
        var sp = subsolarPoint(new Date(t));
        var h = sunPosition(sp.lat, sp.lon, new Date(t), false).elevation;
        pire = Math.max(pire, Math.abs(h - 90));
      });
      if (pire > 0.01) return {__err:'écart ' + pire};
      return {ecart_max_deg: +pire.toExponential(1)};""")

    step(pg, "chaque isoligne est exacte à sa hauteur", """
      var d = new Date('2026-12-05T10:00:00Z'), pire = 0, nPts = 0, nBrins = 0;
      [-18,-12,-6,0,5,25,50,75,85].forEach(function(h){
        var brins = sunIsoline(d, h, 5);
        nBrins += brins.length;
        brins.forEach(function(br){ br.forEach(function(pt){
          var e = sunPosition(pt[0], pt[1], d, false).elevation;
          pire = Math.max(pire, Math.abs(e - h)); nPts++;
        });});
      });
      if (pire > 1e-6) return {__err:'écart ' + pire};
      return {points: nPts, brins: nBrins, ecart_max: +pire.toExponential(1)};""")

    step(pg, "aucun saut d'antiméridien dans un brin", """
      var sauts = 0, d = new Date('2026-09-15T23:00:00Z');
      [-18,-6,0,20,60].forEach(function(h){
        sunIsoline(d, h, 5).forEach(function(br){
          for (var i=1;i<br.length;i++) if (Math.abs(br[i][1]-br[i-1][1]) > 180) sauts++;
        });});
      if (sauts) return {__err: sauts + ' sauts'};
      return {sauts: 0};""")

    step(pg, "cas limites : zénith et nadir", """
      if (sunIsoline(new Date(), 90, 5).length) return {__err:'h=90 devrait être vide'};
      if (sunIsoline(new Date(), -90, 5).length) return {__err:'h=-90 devrait être vide'};
      return {zenith_vide: true, nadir_vide: true};""")

    print("=== 2. TRACÉ SUR LA CARTE ===")
    step(pg, "tracé au pas de 5° et comptage des couches", """
      M.setView([37.0, 137.3], 5);
      $('sunDate').value = '2026-12-05'; $('sunHour').value = '10';
      $('sunMin').value = '0'; $('sunStep').value = '5';
      drawSun(document.querySelector("button[onclick='drawSun(this)']"));
      await new Promise(function(r){setTimeout(r,600);});
      if (!sunLayer) return {__err:'aucune couche'};
      var lignes = 0, polys = 0, labels = 0;
      sunLayer.eachLayer(function(l){
        if (l instanceof L.Polygon) polys++;
        else if (l instanceof L.Polyline) lignes++;
        else labels++;
      });
      if (lignes < 10) return {__err:'trop peu d\\'isolignes : ' + lignes};
      if (!polys) return {__err:'ombrage de nuit absent'};
      if ($('sunLeg').style.display === 'none') return {__err:'légende cachée'};
      return {isolignes: lignes, ombrage: polys, etiquettes: labels,
              info: $('sunInfo').textContent.slice(0, 70)};""", wait=400)

    step(pg, "le pas change le nombre d'isolignes", """
      function compte(pas){
        $('sunStep').value = String(pas);
        drawSun(document.querySelector("button[onclick='drawSun(this)']"));
        var n = 0; sunLayer.eachLayer(function(l){ if (l instanceof L.Polyline && !(l instanceof L.Polygon)) n++; });
        return n;
      }
      var a = compte(10), b2 = compte(5), c = compte(1);
      $('sunStep').value = '5';
      if (!(a < b2 && b2 < c)) return {__err:'10°='+a+' 5°='+b2+' 1°='+c};
      return {pas_10: a, pas_5: b2, pas_1: c};""", wait=300)

    step(pg, "l'ombrage de nuit se désactive", """
      drawSun(document.querySelector("button[onclick='drawSun(this)']"));
      var avant = 0; sunLayer.eachLayer(function(l){ if (l instanceof L.Polygon) avant++; });
      $('sunNight').checked = false; renderSun();
      var apres = 0; sunLayer.eachLayer(function(l){ if (l instanceof L.Polygon) apres++; });
      $('sunNight').checked = true; renderSun();
      if (!(avant > 0 && apres === 0)) return {__err:'avant='+avant+' après='+apres};
      return {avec: avant, sans: apres};""", wait=300)

    step(pg, "opacité des isolignes", """
      // On ne regarde que les polylignes : le polygone d'ombrage garde une
      // opacité de contour de 1 bien qu'il soit dessiné sans contour.
      function opacites(){
        var v = [];
        sunLayer.eachLayer(function(l){
          if (l instanceof L.Polyline && !(l instanceof L.Polygon)) v.push(l.options.opacity);
        });
        return v;
      }
      setSunOp(25); var bas = opacites();
      setSunOp(80); var haut = opacites();
      if (!bas.length) return {__err:'aucune polyligne'};
      var maxBas = Math.max.apply(null, bas), maxHaut = Math.max.apply(null, haut);
      if (maxBas > 0.26 || maxHaut < 0.7) return {__err:'bas='+maxBas+' haut='+maxHaut};
      return {a_25: +maxBas.toFixed(2), a_80: +maxHaut.toFixed(2), lignes: bas.length};""")

    print("=== 3. OMBRES ===")
    step(pg, "azimut d'ombre opposé au soleil", """
      var d = new Date('2026-06-21T10:00:00Z');
      var p = sunPosition(43.6047, 1.4442, d), sh = shadowOf(43.6047, 1.4442, d);
      var ecart = Math.abs(((sh.azimuth - p.azimuth) % 360 + 360) % 360 - 180);
      if (ecart > 0.01) return {__err:'écart ' + ecart};
      var attendu = 1 / Math.tan(p.elevation * Math.PI / 180);
      if (Math.abs(sh.ratio - attendu) > 1e-9) return {__err:'rapport ' + sh.ratio};
      return {soleil: Math.round(p.azimuth)+'°', ombre: Math.round(sh.azimuth)+'°',
              longueur: '×' + sh.ratio.toFixed(2)};""")

    step(pg, "soleil sous l'horizon : pas d'ombre", """
      var sh = shadowOf(43.6, 1.44, new Date('2026-12-21T23:00:00Z'));
      if (sh.azimuth !== null || sh.ratio !== null) return {__err:'ombre calculée de nuit'};
      return {hauteur: sh.elevation.toFixed(1) + '°', ombre: null};""")

    step(pg, "panneau d'ombre au clic", """
      toggleShadow(document.querySelector("button[onclick='toggleShadow(this)']"));
      shadowAt(37.0512, 137.2834);
      await new Promise(function(r){setTimeout(r,300);});
      var h = $('shadowOut').textContent.replace(/\\s+/g,' ');
      ['Hauteur du soleil','Azimut','Lever','Coucher'].forEach(function(k){
        if (h.indexOf(k) < 0 && h.indexOf('Sun')<0) throw new Error('champ manquant : '+k); });
      if (!shadowMk) return {__err:'pas de marqueur'};
      return {contenu: h.slice(0, 150), marqueur: true, trait: !!shadowLine};""", wait=300)

    step(pg, "lever et coucher cohérents", """
      // À l'équinoxe et sur l'équateur, lever ≈ 06:00 et coucher ≈ 18:00 solaire.
      var tm = sunTimes(0, 0, new Date('2026-03-20T12:00:00Z'));
      var lev = tm.lever.getUTCHours() + tm.lever.getUTCMinutes()/60;
      var cou = tm.coucher.getUTCHours() + tm.coucher.getUTCMinutes()/60;
      if (Math.abs(lev - 6) > 0.4 || Math.abs(cou - 18) > 0.4)
        return {__err:'lever='+lev.toFixed(2)+' coucher='+cou.toFixed(2)};
      // Jour polaire au pôle nord en juin
      var pol = sunTimes(89, 0, new Date('2026-06-21T12:00:00Z'));
      if (pol.polaire !== 'jour') return {__err:'polaire=' + pol.polaire};
      var nuit = sunTimes(89, 0, new Date('2026-12-21T12:00:00Z'));
      if (nuit.polaire !== 'nuit') return {__err:'polaire=' + nuit.polaire};
      return {lever: lev.toFixed(2)+'h', coucher: cou.toFixed(2)+'h',
              pole_juin: pol.polaire, pole_decembre: nuit.polaire};""")

    print("=== 4. ENSOLEILLEMENT (API simulée) ===")
    step(pg, "couche scalaire chargée", """
      M.setView([37.0,137.3], 9);
      await new Promise(function(r){setTimeout(r,500);});
      await fetchSunshine(document.querySelector("button[onclick='fetchSunshine(this)']"));
      await new Promise(function(r){setTimeout(r,800);});
      if (!SCALAR) return {__err:'aucune couche scalaire'};
      return {points: SCALAR.nr * SCALAR.nc, label: SCALAR.label,
              unite: SCALAR.unit, source: $('sLegSub').textContent.slice(0,45)};""", wait=400)

    step(pg, "changement de variable", """
      $('sunVar').value = 'cloud_cover';
      await fetchSunshine(document.querySelector("button[onclick='fetchSunshine(this)']"));
      await new Promise(function(r){setTimeout(r,700);});
      $('sunVar').value = 'sunshine_duration';
      if (SCALAR.label.indexOf('nuageu') < 0 && SCALAR.label.indexOf('loud') < 0)
        return {__err:'libellé : ' + SCALAR.label};
      return {label: SCALAR.label, unite: SCALAR.unit};""", wait=300)

    step(pg, "page PDF d'ensoleillement disponible et générée", """
      $('sunVar').value = 'sunshine_duration';
      await fetchSunshine(document.querySelector("button[onclick='fetchSunshine(this)']"));
      await new Promise(function(r){setTimeout(r,800);});
      if (!SUN_SNAP) return {__err:'aucun instantané'};
      updatePdfAvailability();
      if ($('pdfSun').disabled) return {__err:'case PDF désactivée'};
      ['pdfBathy','pdfWT','pdfWV','pdfCurr','pdfLitho','pdfEQ','pdfAis','pdfEez','pdfMc','pdfB3d','pdfClouds','pdfSar']
        .forEach(function(i){ var e = $(i); if (e) e.checked = false; });
      $('pdfSun').checked = true;
      var orig = HTMLAnchorElement.prototype.click, cap = null;
      HTMLAnchorElement.prototype.click = function(){ cap = {name:this.download}; };
      await generatePDF($('pdfBtn') || document.querySelector("button[onclick^='generatePDF']"));
      HTMLAnchorElement.prototype.click = orig;
      if (!cap) return {__err:'PDF non généré : ' + $('pdfInfo').textContent};
      return {fichier: cap.name, info: $('pdfInfo').textContent,
              etiquette: SUN_SNAP.label, source: SUN_SNAP.source};""", wait=1200)

    print("=== 5. VUE 3D ÉCLAIRÉE PAR LE SOLEIL RÉEL ===")
    step(pg, "éclairage déduit de la date choisie", """
      G = null;
      var nr=40, nc=46, la=[], lo=[], flat=[];
      for (var i=0;i<nr;i++) la.push(36.7+i*0.015);
      for (var j=0;j<nc;j++) lo.push(137.0+j*0.015);
      for (i=0;i<nr;i++) for (j=0;j<nc;j++)
        flat.push(-(200+600*Math.sin(i/7)*Math.cos(j/9)+i*8));
      G = {la:la, lo:lo, nr:nr, nc:nc, flat:flat};
      normalizeGrid(G);
      $('sunDate').value='2026-06-21'; $('sunHour').value='03'; $('sunMin').value='0';
      drawSun(document.querySelector("button[onclick='drawSun(this)']"));
      open3D();
      await new Promise(function(r){setTimeout(r,2500);});
      if (!V3D) return {__err:'vue 3D non ouverte'};
      if (!V3D_SUN) return {__err:'éclairage solaire non appliqué'};
      var res = {elevation:+V3D_SUN.elevation.toFixed(1), azimut:+V3D_SUN.azimuth.toFixed(1)};
      close3D();
      await new Promise(function(r){setTimeout(r,500);});
      return res;""", wait=600)

    step(pg, "sans date posée, éclairage par défaut", """
      clearSun(true);
      open3D();
      await new Promise(function(r){setTimeout(r,2200);});
      var r2 = {solaire: V3D_SUN};
      close3D();
      await new Promise(function(r){setTimeout(r,400);});
      if (r2.solaire !== null) return {__err:'éclairage solaire appliqué sans date'};
      return {eclairage_par_defaut: true};""", wait=500)

    print("=== 6. EFFACEMENT ===")
    step(pg, "effacement global n'oublie pas le soleil", """
      $('sunDate').value='2026-12-05';
      drawSun(document.querySelector("button[onclick='drawSun(this)']"));
      if (!sunLayer) return {__err:'rien à effacer'};
      window.confirm = function(){ return true; };
      clearAllData();
      if (sunLayer || SUN_WHEN) return {__err:'couche solaire survivante'};
      return {efface: true};""", wait=400)

    print("\nerreurs JS :", [e for e in dict.fromkeys(errs)] or "aucune")
    b.close()

bad = [n for n, x in LOG if x]
print("\nRÉSULTAT:", len(LOG) - len(bad), "/", len(LOG), "| échecs:", bad or "aucun")
