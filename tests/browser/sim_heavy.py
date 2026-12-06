import os as _os

_ICI = _os.path.dirname(_os.path.abspath(__file__))


def FIX(nom):
    """Jeu de données de test livré avec le dépôt."""
    return _os.path.join(_ICI, "fixtures", nom)


import sys, json; sys.path.insert(0, _ICI)
from playwright.sync_api import sync_playwright
from simlib import new_page

LOG=[]
def step(pg, name, js, wait=0):
    try:
        r = pg.evaluate("async () => { try { " + js + " } catch(e) { return {__err: e.message+' @ '+(e.stack||'').split('\\n')[1]}; } }")
    except Exception as e:
        r = {"__err": f"EXC {e}"[:200]}
    bad = isinstance(r, dict) and "__err" in r
    LOG.append((name, bad))
    print(("  ✗ " if bad else "  ✓ ") + name + " → " + json.dumps(r, ensure_ascii=False)[:260])
    if wait: pg.wait_for_timeout(wait)
    return r

errors, pagefails = [], []
with sync_playwright() as p:
    b, pg = new_page(p)
    pg.on("console", lambda m: errors.append(m.text[:200]) if m.type=="error" else None)
    pg.on("pageerror", lambda e: pagefails.append(str(e)[:250]))
    pg.goto("http://127.0.0.1:8011/", wait_until="load"); pg.wait_for_timeout(2000)
    pg.fill("#authU","maxtest"); pg.fill("#authP","onepiece651")
    pg.click("#authOv button[onclick*='login']"); pg.wait_for_timeout(1200)
    pg.evaluate("M.setView([37.0,137.3],9)"); pg.wait_for_timeout(400)
    pg.set_input_files("#fIn",FIX("bathy.csv")); pg.wait_for_timeout(3500)
    pg.set_input_files("#fInC",FIX("curr.csv")); pg.wait_for_timeout(2000)
    pg.set_input_files("#fInL",FIX("litho.csv")); pg.wait_for_timeout(2500)
    pg.evaluate("""() => {
      var nr=12,nc=14,la=[],lo=[],flat=new Float32Array(nr*nc);
      for(var i=0;i<nr;i++) la.push(36.6+i*0.066);
      for(var j=0;j<nc;j++) lo.push(136.8+j*0.07);
      for(var k=0;k<nr*nc;k++) flat[k]=0.8+(k%17)*0.12;
      renderScalar({nr:nr,nc:nc,la:la,lo:lo,flat:flat},'🌡 T° eau à 651 m','°C');
      addMarker(37.05,137.25,'Sphère estimée',true);
    }"""); pg.wait_for_timeout(600)

    print("=== A. Bug ID dupliqué oSC (opacité courants) ===")
    step(pg, "nb d'éléments #oSC dans le DOM", "return {count: document.querySelectorAll('#oSC').length, premier_oninput: document.querySelectorAll('#oSC')[0].getAttribute('oninput'), second_oninput: (document.querySelectorAll('#oSC')[1]||{getAttribute:()=>null}).getAttribute('oninput')};")

    print("\n=== B. Vue 3D ===")
    step(pg, "open3D", "await open3D(); return {visible: $('v3d').style.display!=='none', V3D: !!V3D, titre:$('v3dTitle').textContent};", wait=2500)
    step(pg, "canvas WebGL présent", "var c=$('v3dCanvas').querySelector('canvas'); return c? {w:c.width,h:c.height} : {__err:'pas de canvas'};")
    step(pg, "exagération live", "set3DExaggeration(60); return {label:$('v3dExV').textContent, ok:!!V3D};", wait=600)
    step(pg, "fermeture", "close3D(); return {visible:$('v3d').style.display, V3D_detruit: V3D===null};")

    print("\n=== C. Export PNG ===")
    step(pg, "exportPNG (capture)", """
      var origClick = HTMLAnchorElement.prototype.click, captured=null;
      HTMLAnchorElement.prototype.click = function(){ captured = {href:(this.href||'').slice(0,30), name:this.download}; };
      await exportPNG();
      HTMLAnchorElement.prototype.click = origClick;
      return captured || {__err:'aucun téléchargement déclenché'};""", wait=1500)

    print("\n=== D. Rapport PDF (appel serveur réel) ===")
    step(pg, "cocher toutes les couches disponibles", """
      updatePdfAvailability();
      ['pdfBathy','pdfWT','pdfCurr','pdfMk','pdfLitho','pdfClouds','pdfEez','pdfB3d'].forEach(function(i){var e=$(i); if(e&&!e.disabled) e.checked=true;});
      return {coches: ['pdfBathy','pdfWT','pdfCurr','pdfMk','pdfLitho','pdfClouds','pdfEez','pdfB3d'].filter(function(i){return $(i)&&$(i).checked;})};""")
    step(pg, "generatePDF", """
      var origClick = HTMLAnchorElement.prototype.click, cap=null;
      HTMLAnchorElement.prototype.click = function(){ cap={name:this.download, href:(this.href||'').slice(0,20)}; };
      await generatePDF($('pdfInfo').previousElementSibling);
      HTMLAnchorElement.prototype.click = origClick;
      return {telecharge:cap, info:$('pdfInfo').textContent};""", wait=1000)

    print("\n=== E. Projet serveur (aller-retour) ===")
    step(pg, "buildProjectGeoJSON", "var gj=buildProjectGeoJSON? buildProjectGeoJSON() : (typeof buildProject==='function'? buildProject():null); return gj? {types: gj.features.map(function(f){return f.properties._type;})} : {__err:'fonction de construction introuvable'};")

    print("\n=== F. Effacement global ===")
    step(pg, "clearAllData", """
      window.confirm = function(){ return true; };
      clearAllData();
      return {G:!!G, CUR:!!CUR, LITHO:!!LITHO, CLOUDS:!!CLOUDS, SCALAR:!!SCALAR, marqueurs:MK.length};""", wait=800)

    print("\n=== erreurs console ===")
    for e in dict.fromkeys(errors+pagefails): print("  ", e)
    if not errors and not pagefails: print("   aucune")
    b.close()
bad=[n for n,x in LOG if x]
print("\nRÉSULTAT:", len(LOG)-len(bad), "ok /", len(LOG), "| échecs:", bad or "aucun")
