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
    print(("  ✗ " if bad else "  ✓ ")+name+" → "+json.dumps(r,ensure_ascii=False)[:250])
    if wait: pg.wait_for_timeout(wait)
    return r
with sync_playwright() as p:
    b,pg=new_page(p); errs=[]
    pg.on("pageerror", lambda e: errs.append(str(e)[:220]))
    pg.on("console", lambda m: errs.append("console: "+m.text[:150]) if m.type=="error" else None)
    pg.goto("http://127.0.0.1:8011/", wait_until="load"); pg.wait_for_timeout(2000)
    pg.fill("#authU","maxtest"); pg.fill("#authP","onepiece651")
    pg.click("#authOv button[onclick*='login']"); pg.wait_for_timeout(1300)
    if pg.eval_on_selector("#authOv","e=>getComputedStyle(e).display") != "none":
        pg.click("#authOv button[onclick*='login']"); pg.wait_for_timeout(1300)
    pg.evaluate("M.setView([37.0,137.3],9); $('inLoc').value='Toyama'; $('inD').value=651;"); pg.wait_for_timeout(400)
    pg.set_input_files("#fIn",FIX("bathy.csv")); pg.wait_for_timeout(3400)
    pg.set_input_files("#fInC",FIX("curr.csv")); pg.wait_for_timeout(2200)
    pg.set_input_files("#fInL",FIX("litho.csv")); pg.wait_for_timeout(2600)

    print("=== 1. PROFIL VERTICAL ===")
    step(pg,"activation du mode","toggleProfile(); return {actif:PV_ON, panneau:$('pvBox').style.display!=='none'};")
    step(pg,"clic → appel serveur (réseau bloqué → erreur propre)","""
      await fetchProfile(37.0,137.3);
      return {meta:$('pvMeta').textContent.slice(0,80), marqueur:!!PV_MARK};""", wait=1500)
    step(pg,"tracé avec données simulées","""
      var prof=[]; for (var d of [0,10,30,50,100,200,300,500,651,800]) prof.push({depth:d, value:18-16*(1-Math.exp(-d/180))});
      PV_DATA={lat:37.0,lon:137.3,time:'2026-12-02T12:00:00Z',var:'water_temp',unit:'°C',profile:prof};
      drawProfile(PV_DATA);
      var cv=$('pvCanvas'), ctx=cv.getContext('2d');
      var px=ctx.getImageData(0,0,cv.width,cv.height).data;
      var dessine=0; for(var i=3;i<px.length;i+=4) if(px[i]>0) dessine++;
      return {pixels_dessines:dessine, meta:$('pvMeta').textContent.slice(0,60)};""")
    step(pg,"fermeture","closeProfile(); return {actif:PV_ON, marqueur:!!PV_MARK};")

    print("=== 2. DÉRIVE HYCOM ===")
    step(pg,"échantillonnage du courant","var c=sampleCurrent(37.0,137.3); return c? {u:+c.u.toFixed(3), v:+c.v.toFixed(3)} : {__err:'hors grille'};")
    step(pg,"simulation depuis marqueurs","""
      addMarker(37.05,137.25,'Sphère estimée',true);
      $('drHours').value=48; $('drSpread').value=6;
      runDrift(document.querySelector("button[onclick='runDrift(this)']"));
      return {couches:DRIFT_LAYERS.length, info:$('drInfo').textContent.slice(0,90)};""", wait=600)
    step(pg,"effacement dérive","clearDrift(); return {couches:DRIFT_LAYERS.length};")

    print("=== 3. HEATMAP DE SCORES ===")
    pg.set_input_files("#fInHeat",FIX("scores.csv")); pg.wait_for_timeout(1600)
    step(pg,"import CSV de scores","return HEAT? {points:HEAT.pts.length, min:+HEAT.min.toFixed(2), max:+HEAT.max.toFixed(2), couche:!!heatLayer, info:$('heatInfo').textContent.slice(0,60)} : {__err:'HEAT vide'};")
    step(pg,"opacité","setHeatOp(40); return 'ok';")
    step(pg,"effacement","clearHeatmap(); return {couche:!!heatLayer};")

    print("=== 4. TRANSECT ENRICHI ===")
    step(pg,"transect avec T° + sédiments","""
      var nr=12,nc=14,la=[],lo=[],f=new Float32Array(nr*nc);
      for(var i=0;i<nr;i++) la.push(36.65+i*0.062); for(var j=0;j<nc;j++) lo.push(136.85+j*0.068);
      for(var k=0;k<nr*nc;k++) f[k]=0.8+(k%17)*0.12;
      renderScalar({nr:nr,nc:nc,la:la,lo:lo,flat:f},'🌡 T° eau à 651 m','°C');
      TRN_A=L.latLng(36.8,137.0); TRN_B=L.latLng(37.2,137.6);
      computeTransect();
      return {meta:$('trnMeta').textContent.slice(0,70),
              echantillon_T:sampleScalarAt(37.0,137.3), sol:sampleSoilAt(37.0,137.3)};""", wait=1500)
    step(pg,"profil dessiné (pixels non vides)","""
      var cv=$('trnCanvas'); if(!cv||!cv.width) return {__err:'canvas vide'};
      var px=cv.getContext('2d').getImageData(0,0,cv.width,cv.height).data;
      var n=0, rouge=0;
      for(var i=0;i<px.length;i+=4){ if(px[i+3]>0) n++; if(px[i]>180&&px[i+1]<130) rouge++; }
      return {pixels:n, pixels_temperature:rouge};""")

    print("=== 5. MES FICHIERS ===")
    step(pg,"liste des fichiers archivés","""
      await refreshFiles(document.querySelector("button[onclick='refreshFiles(this)']"));
      var n=$('filesList').querySelectorAll('button[onclick^=\\"reloadFile\\"]').length;
      return {fichiers:n, apercu:$('filesList').textContent.replace(/\\s+/g,' ').slice(0,90)};""", wait=1200)
    step(pg,"rechargement d'une bathymétrie","""
      // Le type est porté par l'attribut onclick : reloadFile(id,'kind',this)
      G=null; CUR=null; LITHO=null;
      var tous=[].slice.call($('filesList').querySelectorAll('button[onclick^="reloadFile"]'));
      function parType(k){ return tous.filter(function(b){
        return (b.getAttribute('onclick')||'').indexOf('"'+k+'"')>=0; })[0]; }
      var btn=parType('bathymetry');
      if(!btn) return {__err:'aucune bathymétrie archivée parmi '+tous.length+' fichiers'};
      btn.click();
      await new Promise(function(r){setTimeout(r,4000);});
      if(!G) return {__err:'bathymétrie non restaurée'};
      if(!(G.nr>1 && G.nc>1 && G.flat && G.flat.length===G.nr*G.nc))
        return {__err:'grille incohérente : nr='+G.nr+' nc='+G.nc+' flat='+(G.flat||[]).length};
      return {grille:G.nr+'x'+G.nc, valeurs:G.flat.length};""", wait=500)
    step(pg,"sédiments sans bathymétrie : erreur explicite","""
      G=null; LITHO=null;
      var btn=[].slice.call($('filesList').querySelectorAll('button[onclick^="reloadFile"]'))
        .filter(function(b){ return (b.getAttribute('onclick')||'').indexOf('"lithology"')>=0; })[0];
      if(!btn) return {__err:'aucun fichier de sédiments'};
      btn.click();
      await new Promise(function(r){setTimeout(r,2500);});
      var msg=$('tMsg').textContent;
      if(!/bathym/i.test(msg)) return {__err:'message peu clair : '+msg};
      return {message:msg};""", wait=500)
    step(pg,"rechargement des courants","""
      CUR=null;
      var btn=[].slice.call($('filesList').querySelectorAll('button[onclick^="reloadFile"]'))
        .filter(function(b){ return (b.getAttribute('onclick')||'').indexOf('"currents"')>=0; })[0];
      if(!btn) return {__err:'aucun fichier de courants'};
      btn.click();
      await new Promise(function(r){setTimeout(r,3000);});
      if(!CUR) return {__err:'courants non restaurés'};
      var n = CUR.length || (CUR.u && CUR.u.length) || Object.keys(CUR).length;
      if(!n) return {__err:'courants vides'};
      return {taille:n, cles:Object.keys(CUR).slice(0,5)};""", wait=500)

    print("=== 6. PARTAGE LECTURE SEULE ===")
    step(pg,"création du lien","""
      // Le projet doit contenir des couches, sinon le partage n'a rien à montrer.
      loadDemo();
      await new Promise(function(r){setTimeout(r,1200);});
      if(!G || !CUR) return {__err:'démo non chargée avant partage'};
      window.prompt=function(){ return 'ToyamaPartage'; };
      await saveProjectServer();
      var r=await fetch('/api/projects'); var l=await r.json();
      var proj=l.filter(function(x){return x.name==='ToyamaPartage';})[0];
      var sr=await fetch('/api/projects/'+proj.id+'/share',{method:'POST'});
      var sh=await sr.json();
      window.__share=sh.url;
      return {url:sh.url, statut:sr.status};""", wait=1500)

    print("=== 7. ANIMATION ===")
    step(pg,"démarrage/arrêt","""
      $('anTarget').value='curr'; $('anSteps').value=2;
      var btn=$('anBtn');
      var pr = toggleAnim(btn);
      await new Promise(function(r){setTimeout(r,900);});
      var enCours = ANIM_ON, libelle = btn.textContent;
      toggleAnim(btn);
      await new Promise(function(r){setTimeout(r,600);});
      return {demarre:enCours, libelle_pendant:libelle, arrete:!ANIM_ON};""", wait=800)

    print("\nerreurs JS :", [e for e in dict.fromkeys(errs)] or "aucune")
    share = pg.evaluate("window.__share")
    b.close()

# vérification du lien partagé dans un onglet neuf
if share:
    with sync_playwright() as p:
        b,pg = new_page(p); e2=[]
        pg.on("pageerror", lambda e: e2.append(str(e)[:200]))
        pg.goto("http://127.0.0.1:8011"+share, wait_until="load"); pg.wait_for_timeout(4000)
        r = pg.evaluate("""() => ({banniere: (document.body.innerText.match(/Consultation partagée[^\\n]*/)||[''])[0],
            overlay: getComputedStyle($('authOv')).display, G: !!G, CUR: !!CUR, MK: MK.length, zoom: M.getZoom()})""")
        print("\n=== CONSULTATION PARTAGÉE (sans compte) ===")
        print(" ", json.dumps(r, ensure_ascii=False))
        print("  erreurs:", e2 or "aucune")
        LOG.append(("partage lecture seule",
                    not (r.get("G") and r.get("CUR") and r.get("overlay") == "none"
                         and r.get("MK", 0) >= 1)))
        b.close()
bad=[n for n,x in LOG if x]
print("\nRÉSULTAT:", len(LOG)-len(bad),"/",len(LOG),"| échecs:", bad or "aucun")
