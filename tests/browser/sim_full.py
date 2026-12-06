import os as _os

_ICI = _os.path.dirname(_os.path.abspath(__file__))


def FIX(nom):
    """Jeu de données de test livré avec le dépôt."""
    return _os.path.join(_ICI, "fixtures", nom)


import sys, json; sys.path.insert(0, _ICI)
from playwright.sync_api import sync_playwright
from simlib import new_page

LOG = []
def step(pg, name, js, timeout=30000):
    """Exécute un bout de JS, capture les exceptions proprement."""
    try:
        r = pg.evaluate("async () => { try { " + js + " } catch(e) { return {__err: e.message + ' | ' + (e.stack||'').split('\\n')[1]}; } }")
    except Exception as e:
        r = {"__err": f"TIMEOUT/EXC {e}"[:200]}
    bad = isinstance(r, dict) and "__err" in r
    LOG.append((name, "ERREUR" if bad else "ok", r))
    print(("  ✗ " if bad else "  ✓ ") + name + " → " + json.dumps(r, ensure_ascii=False)[:230])
    return r

errors, pagefails = [], []
with sync_playwright() as p:
    b, pg = new_page(p)
    pg.on("console", lambda m: errors.append(m.text[:200]) if m.type == "error" else None)
    pg.on("pageerror", lambda e: pagefails.append(str(e)[:250]))
    pg.goto("http://127.0.0.1:8011/", wait_until="load"); pg.wait_for_timeout(2000)
    pg.fill("#authU","maxtest"); pg.fill("#authP","onepiece651")
    pg.click("#authOv button[onclick*='login']"); pg.wait_for_timeout(1200)

    print("\n=== 1. Positionnement + chargement des couches ===")
    step(pg, "setView Toyama", "M.setView([37.0,137.3],9); return 'ok';")
    pg.wait_for_timeout(500)

    pg.set_input_files("#fIn", FIX("bathy.csv")); pg.wait_for_timeout(3500)
    step(pg, "bathymétrie chargée", "return G ? {nr:G.nr, nc:G.nc, min:Math.min(...G.flat), max:Math.max(...G.flat)} : {__err:'G null'};")
    pg.set_input_files("#fInC", FIX("curr.csv")); pg.wait_for_timeout(2500)
    step(pg, "courants chargés", "return CUR ? {nr:CUR.nr, nc:CUR.nc} : {__err:'CUR null'};")
    pg.set_input_files("#fInL", FIX("litho.csv")); pg.wait_for_timeout(3000)
    step(pg, "lithologie chargée", "return LITHO ? {nr:LITHO.nr, nc:LITHO.nc, labels:Object.keys(LITHO.labels||{}).length} : {__err:'LITHO null'};")

    print("\n=== 2. Couches scalaires (T° eau, vagues) ===")
    step(pg, "renderScalar T° eau", """
      var nr=12,nc=14,la=[],lo=[],flat=new Float32Array(nr*nc);
      for(var i=0;i<nr;i++) la.push(36.6+i*0.066);
      for(var j=0;j<nc;j++) lo.push(136.8+j*0.07);
      for(var k=0;k<nr*nc;k++) flat[k]=0.8+(k%17)*0.12;
      renderScalar({nr:nr,nc:nc,la:la,lo:lo,flat:flat}, '🌡 T° eau à 651 m', '°C');
      $('sLegSub').textContent='HYCOM · 2026-12-02 12:00Z · 651 m';
      if (typeof WT_SNAP!=='undefined' && WT_SNAP) WT_SNAP.source=$('sLegSub').textContent;
      return {WT_SNAP: typeof WT_SNAP!=='undefined' && !!WT_SNAP, legende:$('sLeg').style.display!=='none', titre:$('sLegT').textContent};""")
    step(pg, "renderScalar vagues", """
      var nr=10,nc=11,la=[],lo=[],flat=new Float32Array(nr*nc);
      for(var i=0;i<nr;i++) la.push(36.6+i*0.08);
      for(var j=0;j<nc;j++) lo.push(136.8+j*0.09);
      for(var k=0;k<nr*nc;k++) flat[k]=0.5+(k%9)*0.2;
      renderScalar({nr:nr,nc:nc,la:la,lo:lo,flat:flat}, '🌊 Vagues 2026-12-05 12h', 'm');
      if (typeof WV_SNAP!=='undefined' && WV_SNAP) WV_SNAP.source='NOAA WW3';
      return {WV_SNAP: typeof WV_SNAP!=='undefined' && !!WV_SNAP, WT_conserve: typeof WT_SNAP!=='undefined' && !!WT_SNAP};""")
    step(pg, "opacité scalaire (sync curseurs)", "setScalarOp(40); return {panneau:$('scalarOp').value, legende:$('oSC').value, couche: scalarLayer? scalarLayer.options.opacity : null};")

    print("\n=== 3. Nuages (grille synthétique) ===")
    step(pg, "CLOUDS + renderClouds", """
      var nr=10,nc=12,lats=new Float64Array(nr),lons=new Float64Array(nc),g=new Float32Array(nr*nc);
      for(var i=0;i<nr;i++) lats[i]=36.6+i*0.08;
      for(var j=0;j<nc;j++) lons[j]=136.8+j*0.083;
      for(var k=0;k<nr*nc;k++) g[k]=(k*7)%100;
      CLOUDS={lats:lats,lons:lons,grid:g,nr:nr,nc:nc,datetime:'2026-12-04 12:00 UTC'};
      renderClouds();
      return {ok:!!cloudLayer};""")

    print("\n=== 4. Marqueurs ===")
    step(pg, "ajout de 2 marqueurs", "addMarker(37.05,137.25,'Sphère estimée',true); addMarker(36.85,137.05,'Déploiement',true); return {n:MK.length, info:$('mkInfo').textContent.slice(0,60)};")
    step(pg, "export GeoJSON marqueurs (structure)", """
      var gj={type:'FeatureCollection',features:MK.map(function(m){return {type:'Feature',geometry:{type:'Point',coordinates:[m.lng,m.lat]},properties:{name:m.label}};})};
      return {n:gj.features.length, premier:gj.features[0].properties.name};""")

    print("\n=== 5. Règle de mesure ===")
    step(pg, "toggle + 3 points + surface", """
      toggleMeasure();
      measureAddPoint({lat:36.8,lng:137.0});
      measureAddPoint({lat:37.0,lng:137.3});
      measureAddPoint({lat:36.9,lng:137.6});
      measureClose();
      var txt=$('msVals').textContent;
      return {actif:MS_ON, pts:MS_PTS.length, ferme:MS_CLOSED, affiche:txt.replace(/\\s+/g,' ').slice(0,120)};""")
    step(pg, "exclusivité avec marqueurs", "toggleMarkerMode(); return {MK_ON:MK_ON, MS_ON:MS_ON};")
    step(pg, "nettoyage règle", "if(MK_ON) toggleMarkerMode(); if(MS_ON) toggleMeasure(); measureClear(); return {pts:MS_PTS.length, layers:MS_LAYERS.length};")

    print("\n=== 6. Disponibilité du rapport PDF ===")
    step(pg, "updatePdfAvailability", """
      updatePdfAvailability();
      var ids=['pdfBathy','pdfWT','pdfWV','pdfCurr','pdfMk','pdfLitho','pdfClouds','pdfEQ','pdfEez','pdfSar','pdfB3d'];
      var out={}; ids.forEach(function(i){var el=$(i); out[i]= el? (el.disabled?'grisé':'actif') : 'ABSENT';});
      return out;""")

    print("\n=== erreurs console ===")
    for e in dict.fromkeys(errors + pagefails): print("  ", e)
    if not errors and not pagefails: print("   aucune")
    pg.screenshot(path="/tmp/shot_full.png")
    b.close()

bad = [n for n, s, _ in LOG if s == "ERREUR"]
print("\nRÉSULTAT:", len(LOG)-len(bad), "ok /", len(LOG), "| échecs:", bad or "aucun")
