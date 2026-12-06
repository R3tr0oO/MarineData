import os as _os

_ICI = _os.path.dirname(_os.path.abspath(__file__))


def FIX(nom):
    """Jeu de données de test livré avec le dépôt."""
    return _os.path.join(_ICI, "fixtures", nom)


import sys, json; sys.path.insert(0, _ICI)
from playwright.sync_api import sync_playwright
from simlib import new_page
LOG=[]
def step(pg,name,js,wait=0):
    try: r=pg.evaluate("async () => { try { "+js+" } catch(e) { return {__err:e.message+' @ '+(e.stack||'').split('\\n')[1]}; } }")
    except Exception as e: r={"__err":f"EXC {e}"[:170]}
    bad=isinstance(r,dict) and "__err" in r; LOG.append((name,bad))
    print(("  ✗ " if bad else "  ✓ ")+name+" → "+json.dumps(r,ensure_ascii=False)[:300])
    if wait: pg.wait_for_timeout(wait)
    return r
with sync_playwright() as p:
    b,pg=new_page(p); errs=[]
    pg.on("pageerror", lambda e: errs.append(str(e)[:220]))
    pg.goto("http://127.0.0.1:8011/", wait_until="load"); pg.wait_for_timeout(1900)
    pg.fill("#authU","maxtest"); pg.fill("#authP","onepiece651")
    pg.click("#authOv button[onclick*='login']"); pg.wait_for_timeout(1200)
    if pg.eval_on_selector("#authOv","e=>getComputedStyle(e).display")!="none":
        pg.click("#authOv button[onclick*='login']"); pg.wait_for_timeout(1200)
    pg.evaluate("M.setView([37.0,137.3],9); $('inLoc').value='Toyama'; $('inD').value=651;"); pg.wait_for_timeout(400)
    pg.set_input_files("#fIn",FIX("bathy.csv")); pg.wait_for_timeout(3300)
    pg.set_input_files("#fInC",FIX("curr.csv")); pg.wait_for_timeout(2000)
    pg.set_input_files("#fInL",FIX("litho.csv")); pg.wait_for_timeout(2400)
    pg.evaluate("""() => {
      var nr=12,nc=14,la=[],lo=[],f=new Float32Array(nr*nc);
      for(var i=0;i<nr;i++) la.push(36.65+i*0.062); for(var j=0;j<nc;j++) lo.push(136.85+j*0.068);
      for(var k=0;k<nr*nc;k++) f[k]=0.8+(k%17)*0.12;
      renderScalar({nr:nr,nc:nc,la:la,lo:lo,flat:f},'🌡 T° eau à 651 m','°C');
      addMarker(37.02,137.28,'Hypothèse principale',true);
    }"""); pg.wait_for_timeout(800)

    print("=== DÉTECTION DES CRITÈRES ===")
    step(pg,"catalogue","""
      mcDetect(document.querySelector("button[onclick='mcDetect(this)']"));
      return {criteres: MC_DEFS.map(function(d){return d.id+'('+d.kind+')';}),
              options_visibles: $('mcOpts').style.display!=='none',
              lignes: $('mcRows').querySelectorAll('input[type=checkbox]').length};""")
    step(pg,"échantillonneurs unitaires","""
      return {profondeur:+getDepthAt(37.0,137.3).toFixed(1),
              pente:+(mcSlopeAt(37.0,137.3)||0).toFixed(2),
              sediment:sampleSoilAt(37.0,137.3),
              T_eau:mcSampleSnap(WT_SNAP,37.0,137.3),
              courant:+Math.hypot(sampleCurrent(37.0,137.3).u, sampleCurrent(37.0,137.3).v).toFixed(3),
              dist_marqueur_km:+mcDistToMarkers(37.0,137.3).toFixed(2)};""")
    step(pg,"fonctions d'appartenance","""
      return {cible_exacte:+mcScoreTarget(651,651,80).toFixed(3),
              cible_1tol:+mcScoreTarget(731,651,80).toFixed(3),
              cible_3tol:+mcScoreTarget(891,651,80).toFixed(3),
              max_sous_limite:+mcScoreMax(2,5,4).toFixed(3),
              max_au_dessus:+mcScoreMax(13,5,4).toFixed(3),
              classe_ok:mcScoreClasses(1,['1','2']), classe_non:mcScoreClasses(5,['1','2'])};""")

    print("=== CALCUL ===")
    step(pg,"moyenne pondérée 70×70","""
      $('mcRes').value='70'; $('mcMode').value='mean';
      mcRun(document.querySelector("button[onclick='mcRun(this)']"));
      var g=MC_GRID; if(!g) return {__err:'pas de grille'};
      var vals=Array.from(g.flat).filter(function(v){return !isNaN(v);});
      return {cellules:vals.length, min:+Math.min.apply(null,vals).toFixed(1),
              max:+Math.max.apply(null,vals).toFixed(1),
              couche:!!mcLayer, legende:$('sLegT').textContent,
              top1:g.top[0].v.toFixed(1)+'% @ '+g.top[0].lat.toFixed(3)+','+g.top[0].lon.toFixed(3),
              info:$('mcInfo').textContent.slice(0,90)};""", wait=600)
    step(pg,"mode minimum (restrictif)","""
      $('mcMode').value='min'; mcRun(null);
      var vals=Array.from(MC_GRID.flat).filter(function(v){return !isNaN(v);});
      return {max_min:+Math.max.apply(null,vals).toFixed(1)};""")
    step(pg,"mode produit","""
      $('mcMode').value='prod'; mcRun(null);
      var vals=Array.from(MC_GRID.flat).filter(function(v){return !isNaN(v);});
      return {max_prod:+Math.max.apply(null,vals).toFixed(1)};""")
    step(pg,"cohérence des modes (min ≤ prod ≤ moyenne)","""
      var res={};
      ['min','prod','mean'].forEach(function(m){ $('mcMode').value=m; mcRun(null);
        var v=Array.from(MC_GRID.flat).filter(function(x){return !isNaN(x);});
        res[m]=+Math.max.apply(null,v).toFixed(1); });
      return Object.assign(res, {ordre_correct: res.min<=res.prod+0.01 && res.prod<=res.mean+0.01});""")
    step(pg,"finesse 160×160","""
      $('mcRes').value='160'; $('mcMode').value='mean';
      var t0=performance.now(); mcRun(null); var dt=performance.now()-t0;
      var vals=Array.from(MC_GRID.flat).filter(function(v){return !isNaN(v);});
      return {cellules:vals.length, ms:Math.round(dt)};""")
    step(pg,"un seul critère désactivé change le résultat","""
      $('mcRes').value='70'; mcRun(null);
      var avant=MC_GRID.top[0].v;
      $('mcE0').checked=false; mcRun(null);
      var apres=MC_GRID.top[0].v;
      $('mcE0').checked=true;
      return {avant:+avant.toFixed(1), apres:+apres.toFixed(1), different: Math.abs(avant-apres)>0.01};""")
    step(pg,"aucun critère actif → message","""
      MC_DEFS.forEach(function(d,i){ if($('mcE'+i)) $('mcE'+i).checked=false; });
      mcRun(null);
      var msg=$('tst').textContent.slice(0,60);
      MC_DEFS.forEach(function(d,i){ if($('mcE'+i)) $('mcE'+i).checked=true; });
      mcRun(null);
      return {message:msg};""")

    print("=== SORTIES ===")
    step(pg,"export CSV","""
      var cap=null; HTMLAnchorElement.prototype.click=function(){cap={name:this.download};};
      mcExport(); return cap||{__err:'pas de téléchargement'};""")
    step(pg,"marquer le top 5","var n0=MK.length; mcMarkTop(); return {avant:n0, apres:MK.length, dernier:MK[MK.length-1].label};")
    step(pg,"opacité + effacement","mcSetOp(40); mcClear(); return {couche:!!mcLayer, grille:!!MC_GRID, legende:$('sLeg').style.display};")
    print("\nerreurs JS :", [e for e in dict.fromkeys(errs)] or "aucune")
    b.close()
bad=[n for n,x in LOG if x]
print("\nRÉSULTAT:", len(LOG)-len(bad),"/",len(LOG),"| échecs:", bad or "aucun")
