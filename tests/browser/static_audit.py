import re, sys, collections
path = sys.argv[1]
html = open(path, encoding='utf-8').read()

scripts = re.findall(r'<script>(.*?)</script>', html, re.S)
js = '\n;\n'.join(scripts)
open('/tmp/app.js','w').write(js)

# 1. IDs dupliqués
ids = re.findall(r'\bid="([^"]+)"', html)
dup = [k for k,v in collections.Counter(ids).items() if v > 1]
print("IDs dupliqués:", dup or "aucun")

# 2. Handlers inline → fonctions appelées
handlers = re.findall(r'on(?:click|input|change|keydown)="([^"]+)"', html)
called = set()
for h in handlers:
    for m in re.findall(r'([A-Za-z_$][\w$]*)\s*\(', h):
        called.add(m)
defined = set(re.findall(r'(?:^|\s)(?:async\s+)?function\s+([A-Za-z_$][\w$]*)', js))
defined |= set(re.findall(r'(?:var|let|const)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:function|\()', js))
builtin = {'if','for','while','return','event','parseInt','parseFloat','alert','confirm','Math','JSON','Number','String'}
missing = sorted(c for c in called if c not in defined and c not in builtin)
print("Fonctions appelées en HTML mais non définies:", missing or "aucune")

# 3. getElementById('x') → l'ID existe-t-il ?
refs = set(re.findall(r"\$\('([^']+)'\)", js)) | set(re.findall(r"getElementById\('([^']+)'\)", js))
idset = set(ids)
ghost = sorted(r for r in refs if r not in idset)
print("$('id') sans élément correspondant:", ghost or "aucun")

# 4. IDs présents jamais référencés (info)
print("nb IDs:", len(idset), "| nb refs JS:", len(refs))
