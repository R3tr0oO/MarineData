"""Combinaisons croisées : langue, unités, coordonnées, fonds, effacements.

Toutes les couches sont chargées, puis on fait varier un réglage à la fois et
on vérifie qu'aucune autre couche n'est perdue ni corrompue. C'est là que les
régressions se cachent : une fonctionnalité isolée marche, deux ensemble non.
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
                        " } catch(e) { return {__err: e.message}; } }")
    except Exception as e:
        r = {"__err": f"EXC {e}"[:180]}
    bad = isinstance(r, dict) and "__err" in r
    LOG.append((name, bad))
    print(("  ✗ " if bad else "  ✓ ") + name + " → " +
          json.dumps(r, ensure_ascii=False)[:220])
    if wait:
        pg.wait_for_timeout(wait)
    return r


# Inventaire de l'état : sert de référence avant/après chaque bascule.
ETAT = """() => ({
  G: G ? G.nr + 'x' + G.nc : null,
  CUR: CUR ? CUR.nr + 'x' + CUR.nc : null,
  LITHO: LITHO ? LITHO.nr + 'x' + LITHO.nc : null,
  SCALAR: SCALAR ? SCALAR.nr + 'x' + SCALAR.nc : null,
  EQ: EQ_RAW ? EQ_RAW.length : 0,
  AIS: AIS ? AIS.length : 0,
  MK: MK.length,
  soleil: !!sunLayer,
  eez: !!wmsLayers.eez,
  MCDA: MC_GRID ? MC_GRID.nr + 'x' + MC_GRID.nc : null,
  HEAT: HEAT ? HEAT.pts.length : 0,
  couches: (function(){ var n = 0; M.eachLayer(function(){ n++; }); return n; })()
})"""


def charge_tout(pg):
    """Charge chaque couche avec des données simulées ou locales."""
    pg.set_input_files("#fIn", FIX("bathy.csv"))
    pg.wait_for_timeout(3000)
    pg.set_input_files("#fInC", FIX("curr.csv"))
    pg.wait_for_timeout(1600)
    pg.set_input_files("#fInL", FIX("litho.csv"))
    pg.wait_for_timeout(2000)
    pg.evaluate("""async () => {
      await hycomTempDirect(document.querySelector("button[onclick*='hycomTempDirect']"));
      await fetchEarthquakes();
      await fetchAIS([].slice.call(document.querySelectorAll('button')).filter(function(x){
        return (x.getAttribute('onclick')||'').indexOf('fetchAIS')>=0;})[0]);
      addMarker(37.05, 137.25, 'Sphère estimée', true);
      addMarker(36.85, 137.05, 'Déploiement', true);
      if (!wmsLayers.eez) toggleWms('eez');
      $('sunDate').value='2026-12-05'; $('sunHour').value='10'; $('sunStep').value='5';
      drawSun(document.querySelector("button[onclick='drawSun(this)']"));
      var csv = 'lat,lon,score\\n';
      for (var i=0;i<14;i++) for (var j=0;j<14;j++)
        csv += (36.75+i*0.04).toFixed(4)+','+(137.0+j*0.05).toFixed(4)+','+
               ((i*j%11)/10).toFixed(3)+'\\n';
      await loadHeatmap(new File([csv],'scores.csv'), null);
      mcDetect();
      await mcRun(document.querySelector("button[onclick*='mcRun']"));
    }""")
    pg.wait_for_timeout(3000)


def main(base="http://127.0.0.1:8011"):
    with sync_playwright() as p:
        b, pg = new_page(p)
        pg.on("pageerror", lambda e: ERRS.append("page: " + str(e)[:200]))
        pg.on("console", lambda m: ERRS.append("console: " + m.text[:150])
              if m.type == "error" else None)

        def faux_csv(route):
            lignes = ["lat,lon,value"]
            for i in range(12):
                for j in range(12):
                    lignes.append(f"{36.65+i*0.06:.4f},{136.9+j*0.07:.4f},{(i*5+j*3)%47:.2f}")
            route.fulfill(status=200, content_type="text/csv",
                          headers={"X-Data-Source": "simulé"}, body="\n".join(lignes) + "\n")

        def faux_ais(route):
            feats = [{"type": "Feature",
                      "geometry": {"type": "Point",
                                   "coordinates": [136.95 + (i % 8) * .1, 36.75 + (i // 8) * .1]},
                      "properties": {"mmsi": str(227001000 + i), "name": f"N{i}", "type": 70,
                                     "sog": (i % 5) * 4, "cog": (i * 31) % 360, "nav_status": 0,
                                     "seen": "2026-12-05T10:00:00Z", "source": "sim",
                                     "group": "cargo"}} for i in range(30)]
            route.fulfill(status=200, content_type="application/json", body=json.dumps({
                "type": "FeatureCollection", "features": feats, "count": 30, "groups": {},
                "bbox_used": [36.7, 136.9, 37.4, 137.8], "clamped": False,
                "truncated": False, "attribution": "simulé"}))

        def faux_quakes(route):
            feats = [{"type": "Feature",
                      "geometry": {"type": "Point",
                                   "coordinates": [136.95 + (i % 6) * .13, 36.75 + (i // 6) * .12, 15 + i * 8]},
                      "properties": {"mag": 2.5 + (i % 7) * 0.4, "place": f"z{i}",
                                     "time": 1764930000000 - i * 7200000}} for i in range(20)]
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"type": "FeatureCollection", "features": feats}))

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

        print("=== CHARGEMENT COMPLET ===")
        charge_tout(pg)
        ref = pg.evaluate(ETAT)
        print("  état de référence :", json.dumps(ref, ensure_ascii=False))
        manquant = [k for k, v in ref.items() if not v and k != "couches"]
        LOG.append(("toutes les couches chargées", bool(manquant)))
        print(("  ✓ " if not manquant else "  ✗ ") + "toutes les couches chargées" +
              (f" — absentes : {manquant}" if manquant else ""))

        # ─────────────── Langue ───────────────
        print("\n=== BASCULE DE LANGUE, COUCHES CHARGÉES ===")
        step(pg, "FR → EN : aucune couche perdue", """
          // Texte réellement visible : document.body.textContent inclut le
          // contenu des balises script, ce qui produit de faux positifs.
          function texteVisible() {
            var w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
              acceptNode: function(n) {
                var p = n.parentElement;
                if (!p) return NodeFilter.FILTER_REJECT;
                var tag = p.tagName;
                if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'TEMPLATE')
                  return NodeFilter.FILTER_REJECT;
                return NodeFilter.FILTER_ACCEPT;
              }
            });
            var out = [], n;
            while ((n = w.nextNode())) out.push(n.textContent);
            return out.join(' ');
          }
          var avant = %s;
          setLang('en');
          await new Promise(function(r){setTimeout(r,600);});
          var apres = %s;
          var perdu = Object.keys(avant).filter(function(k){
            return k !== 'couches' && JSON.stringify(avant[k]) !== JSON.stringify(apres[k]); });
          if (perdu.length) return {__err:'modifiées : '+perdu.join(', ')};
          var txt = texteVisible();
          if (txt.indexOf('Téléchargement bathymétrie') >= 0)
            return {__err:'texte resté en français'};
          return {langue: LANG, couches: apres.couches};""" % (ETAT[6:], ETAT[6:]), wait=400)

        step(pg, "EN → FR : retour complet", """
          setLang('fr');
          await new Promise(function(r){setTimeout(r,600);});
          var s = document.querySelectorAll('.sec')[1].textContent.trim();
          if (s.indexOf('Téléchargement') < 0) return {__err:'section : '+s};
          var apres = %s;
          return {langue: LANG, section: s, couches: apres.couches};""" % ETAT[6:], wait=400)

        step(pg, "aucun « [object Object] » ni « undefined » visible", r"""
          // Texte réellement visible : document.body.textContent inclut le
          // contenu des balises script, ce qui produit de faux positifs.
          function texteVisible() {
            var w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
              acceptNode: function(n) {
                var p = n.parentElement;
                if (!p) return NodeFilter.FILTER_REJECT;
                var tag = p.tagName;
                if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'TEMPLATE')
                  return NodeFilter.FILTER_REJECT;
                return NodeFilter.FILTER_ACCEPT;
              }
            });
            var out = [], n;
            while ((n = w.nextNode())) out.push(n.textContent);
            return out.join(' ');
          }
          // Les valeurs affichées vivent dans de courts libellés ; la prose
          // documentaire (« les valeurs NaN sont ignorées ») n'en est pas une.
          function valeursAffichees() {
            var out = [], els = document.querySelectorAll(
              'span, td, th, label, button, option, div, b, strong');
            for (var i = 0; i < els.length; i++) {
              var e = els[i];
              if (e.children.length) continue;          // seulement les feuilles
              var t = (e.textContent || '').trim();
              if (t && t.length <= 70) out.push(t);
            }
            return out.join(' | ');
          }
          var txt = valeursAffichees();
          // On vise les valeurs affichées, pas les mentions documentaires :
          // « les valeurs NaN sont ignorées » est une phrase légitime.
          var motifs = [
            /\[object Object\]/, /\[native code\]/,
            /\b(NaN|Infinity|undefined|null)\s*(km|m|ft|NM|°|%|kt|min|Mo|pts?)\b/,
            /\b(NaN|Infinity|undefined)\s*[,)]/,
            /:\s*(NaN|Infinity|undefined|null)\b/,
            /×\s*(NaN|Infinity|undefined)/
          ];
          var vus = [];
          motifs.forEach(function(re){
            var m = txt.match(re);
            if (m) vus.push({motif: String(re),
              contexte: txt.slice(Math.max(0, m.index-45), m.index+35).replace(/\s+/g,' ')});
          });
          if (vus.length) return {__err: JSON.stringify(vus)};
          return {propre: true, longueur_texte: txt.length};""")

        # ─────────────── Unités ───────────────
        print("\n=== UNITÉS ET COORDONNÉES, COUCHES CHARGÉES ===")
        step(pg, "métrique → impérial : conversions et couches intactes", """
          var avant = %s;
          setUnits('imperial');
          await new Promise(function(r){setTimeout(r,400);});
          var apres = %s;
          var perdu = Object.keys(avant).filter(function(k){
            return k !== 'couches' && JSON.stringify(avant[k]) !== JSON.stringify(apres[k]); });
          if (perdu.length) return {__err:'modifiées : '+perdu.join(', ')};
          var v = {prof: fmtDepth(651), dist: fmtLength(69400), aire: fmtArea2(12.5e6),
                   vit: fmtSpeed(0.35), temp: fmtTemp(2.4)};
          if (v.prof.indexOf('ft')<0 || v.vit.indexOf('kt')<0) return {__err:JSON.stringify(v)};
          return v;""" % (ETAT[6:], ETAT[6:]), wait=300)

        step(pg, "les trois formats de coordonnées", """
          var out = {};
          ['dd','dms','utm'].forEach(function(f){
            setCoordFmt(f); out[f] = fmtLatLon(37.0512, 137.2834);
            if (/NaN|undefined/.test(out[f])) throw new Error(f + ' : ' + out[f]);
          });
          var sud = {};
          ['dd','dms','utm'].forEach(function(f){
            setCoordFmt(f); sud[f] = fmtLatLon(-38.5, -73.5);
            if (/NaN|undefined/.test(sud[f])) throw new Error('sud ' + f + ' : ' + sud[f]);
          });
          setCoordFmt('dd');
          return {nord: out, sud: sud};""")

        step(pg, "retour au métrique", """
          setUnits('metric');
          await new Promise(function(r){setTimeout(r,300);});
          return {prof: fmtDepth(651), vit: fmtSpeed(0.35)};""", wait=200)

        # ─────────────── Opacités ───────────────
        print("\n=== CURSEURS D'OPACITÉ ===")
        step(pg, "chaque curseur agit sans casser les autres couches", """
          var avant = %s;
          var curseurs = [['setBOp',40],['setCOp',30],['setLOp',55],['setScalarOp',20],
                          ['setEQOp',35],['setAISOp',45],['setSunOp',25],['setIOp',60]];
          var appliques = [];
          curseurs.forEach(function(c){
            if (typeof window[c[0]] === 'function') { window[c[0]](c[1]); appliques.push(c[0]); }
          });
          await new Promise(function(r){setTimeout(r,500);});
          var apres = %s;
          var perdu = Object.keys(avant).filter(function(k){
            return k !== 'couches' && JSON.stringify(avant[k]) !== JSON.stringify(apres[k]); });
          if (perdu.length) return {__err:'couches modifiées : '+perdu.join(', ')};
          return {curseurs: appliques.length, noms: appliques};""" % (ETAT[6:], ETAT[6:]), wait=400)

        # ─────────────── Fonds de carte ───────────────
        print("\n=== FONDS DE CARTE ===")
        step(pg, "changement de fond : les couches de données restent", """
          var avant = %s;
          var fonds = Object.keys(BASE_CONFIGS || {});
          var testes = [];
          for (var i = 0; i < fonds.length; i++) {
            switchLayer(fonds[i]); testes.push(fonds[i]);
            await new Promise(function(r){setTimeout(r,250);});
          }
          var apres = %s;
          var perdu = Object.keys(avant).filter(function(k){
            return k !== 'couches' && JSON.stringify(avant[k]) !== JSON.stringify(apres[k]); });
          if (perdu.length) return {__err:'perdues : '+perdu.join(', ')};
          return {fonds: testes};""" % (ETAT[6:], ETAT[6:]), wait=400)

        # ─────────────── Zoom et déplacement ───────────────
        print("\n=== ZOOM ET DÉPLACEMENT ===")
        step(pg, "zoom 5 → 12 avec toutes les couches", """
          var avant = %s;
          for (var z = 5; z <= 12; z++) {
            M.setZoom(z);
            await new Promise(function(r){setTimeout(r,180);});
          }
          M.setView([37.0,137.3], 9);
          await new Promise(function(r){setTimeout(r,500);});
          var apres = %s;
          var perdu = Object.keys(avant).filter(function(k){
            return k !== 'couches' && JSON.stringify(avant[k]) !== JSON.stringify(apres[k]); });
          if (perdu.length) return {__err:'perdues : '+perdu.join(', ')};
          return {zoom_final: M.getZoom(), couches: apres.couches};""" % (ETAT[6:], ETAT[6:]), wait=400)

        step(pg, "déplacement hors zone de données", """
          M.setView([0, -30], 4);
          await new Promise(function(r){setTimeout(r,700);});
          M.setView([37.0, 137.3], 9);
          await new Promise(function(r){setTimeout(r,700);});
          var apres = %s;
          if (!apres.G || !apres.CUR) return {__err:'couches perdues au retour'};
          return {retour: true, couches: apres.couches};""" % ETAT[6:], wait=400)

        # ─────────────── Effacements individuels ───────────────
        print("\n=== EFFACEMENTS INDIVIDUELS : LES AUTRES SURVIVENT ===")
        for nom, fonction, cle in [
            ("séismes", "clearEarthquakes()", "EQ"),
            ("navires", "clearAIS()", "AIS"),
            ("soleil", "clearSun()", "soleil"),
            ("scalaire", "clearScalar()", "SCALAR"),
            ("heatmap", "clearHeatmap()", "HEAT"),
            ("multicritère", "mcClear()", "MCDA"),
        ]:
            step(pg, f"effacer {nom} laisse le reste intact", """
              var avant = %s;
              %s;
              await new Promise(function(r){setTimeout(r,500);});
              var apres = %s;
              if (apres['%s'] && apres['%s'] !== 0) return {__err:'%s non effacé'};
              var casse = Object.keys(avant).filter(function(k){
                return k !== 'couches' && k !== '%s' &&
                       JSON.stringify(avant[k]) !== JSON.stringify(apres[k]); });
              if (casse.length) return {__err:'dégâts collatéraux : '+casse.join(', ')};
              return {efface: '%s', intact: Object.keys(apres).filter(function(k){
                return k !== 'couches' && apres[k]; })};""" % (
                ETAT[6:], fonction, ETAT[6:], cle, cle, nom, cle, nom), wait=300)

        step(pg, "les couches de base ont survécu à tous les effacements", """
          var e = %s;
          var manquant = [];
          ['G','CUR','LITHO'].forEach(function(k){ if (!e[k]) manquant.push(k); });
          if (e.MK !== 2) manquant.push('marqueurs');
          if (!e.eez) manquant.push('ZEE');
          if (manquant.length) return {__err:'perdues : '+manquant.join(', ')};
          return e;""" % ETAT[6:])

        print("\nerreurs JS :", [e for e in dict.fromkeys(ERRS)] or "aucune")
        b.close()

    bad = [n for n, x in LOG if x]
    print("\nRÉSULTAT:", len(LOG) - len(bad), "/", len(LOG), "| échecs:", bad or "aucun")
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
