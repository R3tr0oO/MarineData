"""Couche AIS : rendu, légende, trace, effacement, avec données simulées."""
import os as _os

_ICI = _os.path.dirname(_os.path.abspath(__file__))


def FIX(nom):
    """Jeu de données de test livré avec le dépôt."""
    return _os.path.join(_ICI, "fixtures", nom)


import json, random, sys
sys.path.insert(0, _ICI)
from playwright.sync_api import sync_playwright
from simlib import new_page

LOG = []
def step(pg, name, js, wait=0):
    try: r = pg.evaluate("async () => { try { " + js + " } catch(e) { return {__err:e.message}; } }")
    except Exception as e: r = {"__err": f"EXC {e}"[:170]}
    bad = isinstance(r, dict) and "__err" in r
    LOG.append((name, bad))
    print(("  ✗ " if bad else "  ✓ ") + name + " → " + json.dumps(r, ensure_ascii=False)[:230])
    if wait: pg.wait_for_timeout(wait)
    return r

with sync_playwright() as p:
    b, pg = new_page(p)
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)[:220]))
    pg.on("console", lambda m: errs.append("console: " + m.text[:150]) if m.type == "error" else None)
    # L'API Open Waters est injoignable depuis le bac à sable : on la simule au
    # niveau réseau pour exercer le vrai chemin de code du client.
    def faux_ais(route):
        u = route.request.url
        if "/ais/track/" in u:
            coords = [[137.0 + i * 0.02, 36.9 + i * 0.015] for i in range(40)]
            route.fulfill(status=200, content_type="application/json", body=json.dumps({
                "type": "Feature", "geometry": {"type": "LineString", "coordinates": coords},
                "properties": {"times": [], "truncated": False},
                "attribution": "Open Waters AIS"}))
            return
        import urllib.parse as up
        q = dict(up.parse_qsl(up.urlsplit(u).query))
        so, no = float(q.get("south", 36.65)), float(q.get("north", 37.35))
        we, ea = float(q.get("west", 136.85)), float(q.get("east", 137.75))
        aire = (no - so) * (ea - we)
        reduit = aire > 100
        if reduit:
            k = (100 / aire) ** 0.5
            cla, clo = (so + no) / 2, (we + ea) / 2
            so, no = cla - (no - so) * k / 2, cla + (no - so) * k / 2
            we, ea = clo - (ea - we) * k / 2, clo + (ea - we) * k / 2
        random.seed(7)
        types = [70, 80, 60, 30, 31, 36, 99]
        feats = []
        for i in range(120):
            tp = types[i % len(types)]
            feats.append({"type": "Feature",
                "geometry": {"type": "Point",
                             "coordinates": [we + random.random() * (ea - we),
                                             so + random.random() * (no - so)]},
                "properties": {"mmsi": str(227001000 + i), "name": f"NAVIRE {i}",
                               "type": tp, "sog": round(random.random() * 18, 1),
                               "cog": random.randint(0, 359), "nav_status": i % 9,
                               "seen": "2026-12-05T09:50:00Z",
                               "source": "volunteer/jp-1" if i % 3 else "aishub",
                               "group": {70: "cargo", 80: "tanker", 60: "passenger",
                                         30: "fishing", 31: "towing", 36: "pleasure"}.get(tp, "other")}})
        route.fulfill(status=200, content_type="application/json", body=json.dumps({
            "type": "FeatureCollection", "features": feats, "count": len(feats),
            "groups": {}, "bbox_used": [so, we, no, ea],
            "clamped": reduit,
            "truncated": True,
            "attribution": "Open Waters AIS · volunteer receivers (ODbL) · AISHub"}))
    pg.route("**/api/proxy/ais/**", faux_ais)

    pg.goto("http://127.0.0.1:8011/", wait_until="load"); pg.wait_for_timeout(2000)
    pg.fill("#authU", "maxtest"); pg.fill("#authP", "onepiece651")
    pg.click("#authOv button[onclick*='login']"); pg.wait_for_timeout(2500)

    print("=== 0. CHEMIN NOMINAL (API simulée) ===")
    step(pg, "chargement complet depuis l'API", """
      M.setView([37.0,137.3], 9);
      await new Promise(function(r){setTimeout(r,700);});
      var bt = [].slice.call(document.querySelectorAll('button')).filter(function(b){
        return (b.getAttribute('onclick')||'').indexOf('fetchAIS') >= 0; })[0];
      await fetchAIS(bt);
      await new Promise(function(r){setTimeout(r,600);});
      if (!AIS || AIS.length !== 120) return {__err:'navires: '+(AIS||[]).length};
      var n = 0; aisLayer.eachLayer(function(){n++;});
      if (n !== 120) return {__err:'marqueurs: '+n};
      if ($('aisLeg').style.display === 'none') return {__err:'légende cachée'};
      return {navires:AIS.length, marqueurs:n,
              categories:$('aisLegTypes').children.length,
              info:$('aisInfo').textContent.slice(0,80),
              attribution:$('aisAttrib').textContent.slice(0,60)};""", wait=400)

    step(pg, "mention « liste tronquée » remontée", """
      var m = $('aisInfo').textContent;
      if (m.indexOf('tronqu') < 0 && m.indexOf('truncated') < 0)
        return {__err:'pas signalé : '+m};
      return {info:m.slice(0,70)};""")

    step(pg, "trace réelle via le bouton de l'infobulle", """
      await aisTrack('227001005', null);
      await new Promise(function(r){setTimeout(r,500);});
      if (!aisTrackLayer) return {__err:'pas de trace'};
      var pts = 0;
      aisTrackLayer.eachLayer(function(l){ if(l.getLatLngs) pts = l.getLatLngs().length; });
      if (pts !== 40) return {__err:'points: '+pts};
      return {points:pts, message:$('tMsg').textContent.slice(0,50)};""", wait=400)

    step(pg, "filtres transmis à la requête", """
      $('aisAge').value='6h'; $('aisKind').value='sar'; $('aisSog').value='10';
      var vue = null;
      var of = window.fetch;
      window.fetch = function(u){ if(String(u).indexOf('ais/vessels')>=0) vue = String(u); return of.apply(this, arguments); };
      var bt = [].slice.call(document.querySelectorAll('button')).filter(function(b){
        return (b.getAttribute('onclick')||'').indexOf('fetchAIS') >= 0; })[0];
      await fetchAIS(bt);
      window.fetch = of;
      $('aisAge').value='1h'; $('aisKind').value='vessel'; $('aisSog').value='0';
      if (!vue) return {__err:'aucune requête'};
      ['max_age=6h','kind=sar','min_sog=10'].forEach(function(k){
        if (vue.indexOf(k) < 0) throw new Error('paramètre absent : '+k); });
      return {url: vue.split('?')[1].slice(0,95)};""", wait=500)

    step(pg, "emprise réduite : rectangle de la zone interrogée", """
      M.fitBounds([[-20,100],[20,140]]);
      await new Promise(function(r){setTimeout(r,900);});
      var bt = [].slice.call(document.querySelectorAll('button')).filter(function(b){
        return (b.getAttribute('onclick')||'').indexOf('fetchAIS') >= 0; })[0];
      await fetchAIS(bt);
      await new Promise(function(r){setTimeout(r,600);});
      if (!aisBoxLayer) return {__err:'pas de rectangle de zone'};
      var b = aisBoxLayer.getBounds();
      var aire = (b.getNorth()-b.getSouth())*(b.getEast()-b.getWest());
      if (aire > 101) return {__err:'zone non réduite : '+aire.toFixed(0)};
      var i = $('aisInfo').textContent;
      if (i.indexOf('réduite') < 0 && i.indexOf('reduced') < 0)
        return {__err:'réduction non annoncée : '+i};
      return {aire_interrogee: +aire.toFixed(1), info: i.slice(0, 80)};""", wait=400)

    step(pg, "le rectangle disparaît à l'effacement", """
      clearAIS();
      if (aisBoxLayer) return {__err:'rectangle survivant'};
      return {efface:true};""")

    print("=== 1. ERREUR RÉSEAU (interception retirée) ===")
    pg.unroute("**/api/proxy/ais/**")
    step(pg, "erreur réseau gérée", """
      var bt = [].slice.call(document.querySelectorAll('button')).filter(function(b){
        return (b.getAttribute('onclick')||'').indexOf('fetchAIS') >= 0; })[0];
      if (!bt) return {__err:'bouton AIS introuvable'};
      await fetchAIS(bt);
      var i = $('aisInfo').textContent;
      if (i.indexOf('[object') >= 0) return {__err:'erreur mal formatée : ' + i};
      if (!i) return {__err:'aucun retour utilisateur'};
      return {info: i.slice(0, 90)};""", wait=600)

    print("=== 2. GARDE-FOU D'EMPRISE (serveur) ===")
    step(pg, "sans réduction, le quota est refusé avec explication", """
      var r = await fetch('/api/proxy/ais/vessels?south=-20&north=20&west=100&east=140&clamp=0');
      if (r.status !== 422) return {__err:'statut ' + r.status};
      var d = await r.json();
      if (d.detail.indexOf('degrés carrés') < 0) return {__err:'message : ' + d.detail};
      if (d.detail.indexOf('OPENWATERS_TOKEN') < 0) return {__err:'ne dit pas comment faire mieux'};
      return {message: d.detail.slice(0, 115)};""", wait=300)

    print("=== 3. RENDU AVEC DONNÉES SIMULÉES ===")
    step(pg, "40 navires rendus + légende", """
      M.setView([37.0,137.3], 9);
      var types = [70, 80, 60, 30, 31, 36, 99];
      AIS = []; 
      for (var i=0;i<40;i++) {
        var tp = types[i % types.length];
        AIS.push({type:'Feature',
          geometry:{type:'Point',coordinates:[137.0+(i%8)*0.08, 36.8+Math.floor(i/8)*0.09]},
          properties:{mmsi:'22700'+String(1000+i), name:'NAVIRE '+i, type:tp,
            group:(tp>=70&&tp<80)?'cargo':(tp>=80&&tp<90)?'tanker':(tp>=60&&tp<70)?'passenger':
                  (tp===30)?'fishing':(tp===31)?'towing':(tp===36)?'pleasure':'other',
            sog:(i%5)*3, cog:(i*37)%360, heading:(i*37)%360, nav_status:i%9,
            seen:new Date(Date.now()-i*45000).toISOString(), source:'volunteer/jp-1'}});
      }
      AIS_ATTRIB = 'Open Waters AIS · volunteer receivers (ODbL)';
      renderAIS();
      var n = 0; aisLayer.eachLayer(function(){n++;});
      var leg = $('aisLeg').style.display !== 'none';
      var cats = $('aisLegTypes').children.length;
      if (n !== 40) return {__err:'marqueurs: '+n};
      if (!leg || cats < 5) return {__err:'légende: '+leg+' '+cats};
      return {marqueurs:n, categories:cats,
              attribution:$('aisAttrib').textContent,
              legende:$('aisLegTypes').textContent.replace(/\\s+/g,' ').slice(0,70)};""", wait=500)

    step(pg, "icône orientée pour un navire en route", """
      var svgs = document.querySelectorAll('.ais-ic svg');
      var poly = 0, circ = 0;
      svgs.forEach(function(s){ if(s.querySelector('polygon')) poly++; else circ++; });
      if (!poly || !circ) return {__err:'triangles='+poly+' ronds='+circ};
      var r = document.querySelector('.ais-ic svg polygon').getAttribute('transform');
      if (!/rotate/.test(r||'')) return {__err:'pas de rotation'};
      return {en_route:poly, arretes:circ, rotation:r};""")

    step(pg, "infobulle complète", """
      var m = null; aisLayer.eachLayer(function(l){ if(!m) m = l; });
      m.openPopup();
      await new Promise(function(r){setTimeout(r,400);});
      var h = document.querySelector('.leaflet-popup-content');
      if (!h) return {__err:'pas de popup'};
      var txt = h.textContent.replace(/\\s+/g,' ');
      // libellés traduits selon la langue : on accepte les deux
      [['MMSI','MMSI'],['Vitesse','Speed'],['Route','Course'],
       ['Statut','Status'],['Source','Source'],['Trace','track']].forEach(function(p){
        if (txt.indexOf(p[0]) < 0 && txt.indexOf(p[1]) < 0)
          throw new Error('champ manquant : '+p[0]); });
      return {contenu: txt.slice(0, 140)};""", wait=300)

    step(pg, "vitesse convertie selon les unités", """
      setUnits('metric'); var m1 = aisSpeed(12);
      setUnits('imperial'); var m2 = aisSpeed(12);
      setUnits('metric');
      if (m2.indexOf('kt') < 0) return {__err:'impérial: '+m2};
      if (m1.indexOf('m/s') < 0) return {__err:'métrique: '+m1};
      return {metrique:m1, imperial:m2};""")

    step(pg, "opacité", """
      setAISOp(30);
      var o = document.querySelector('.ais-ic svg').style.opacity;
      setAISOp(90);
      if (Math.abs(parseFloat(o) - 0.3) > 0.01) return {__err:'opacité='+o};
      return {opacite:o};""")

    print("=== 4. TRACE ===")
    step(pg, "trace dessinée (GeoJSON simulé)", """
      var gj = {type:'Feature', geometry:{type:'LineString', coordinates:[]},
                properties:{times:[]}};
      for (var i=0;i<30;i++) gj.geometry.coordinates.push([137.0+i*0.02, 36.9+i*0.015]);
      if (aisTrackLayer) M.removeLayer(aisTrackLayer);
      aisTrackLayer = L.geoJSON(gj, {style:{color:'#ffd166',weight:2,opacity:AIS_OP}}).addTo(M);
      var n = 0; aisTrackLayer.eachLayer(function(){n++;});
      return {couches:n, bornes: !!aisTrackLayer.getBounds().isValid()};""", wait=300)

    step(pg, "MMSI invalide : message clair", """
      await aisTrack('ABC', null);
      var m = $('tMsg').textContent;
      if (!/MMSI/i.test(m)) return {__err:'message: '+m};
      return {message:m};""", wait=600)

    print("=== 5. EFFACEMENT ===")
    step(pg, "effacement de la couche", """
      clearAIS();
      if (aisLayer || aisTrackLayer || AIS) return {__err:'reste des données'};
      if ($('aisLeg').style.display !== 'none') return {__err:'légende visible'};
      return {efface:true};""")

    step(pg, "effacement global n'oublie pas l'AIS", """
      AIS = [{type:'Feature',geometry:{type:'Point',coordinates:[137,37]},
              properties:{mmsi:'227001000',group:'cargo',sog:5,cog:90}}];
      renderAIS();
      window.confirm = function(){ return true; };
      clearAllData();
      if (aisLayer) return {__err:'couche AIS survivante'};
      return {efface_par_clearAllData:true};""", wait=400)

    print("\nerreurs JS :", [e for e in dict.fromkeys(errs)] or "aucune")
    b.close()

bad = [n for n, x in LOG if x]
print("\nRÉSULTAT:", len(LOG) - len(bad), "/", len(LOG), "| échecs:", bad or "aucun")
