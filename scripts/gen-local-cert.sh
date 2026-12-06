#!/usr/bin/env bash
# Génère une autorité de certification (CA) locale et un certificat serveur
# signé par elle, pour un HTTPS local SANS avertissement navigateur.
#
# Usage :  ./scripts/gen-local-cert.sh [domaine-supplémentaire ...]
# Sortie : certs/marinedata-ca.crt   ← racine à importer dans Windows/OS
#          certs/local.crt           ← certificat serveur (utilisé par Caddy)
#          certs/local.key           ← clé privée serveur (ne jamais partager)
#
# Import de la racine sous Windows : double-cliquer marinedata-ca.crt
# → Installer le certificat → Ordinateur local → Placer dans
# « Autorités de certification racines de confiance ». Ou en admin :
#   certutil -addstore -f Root marinedata-ca.crt
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p certs && cd certs

DAYS_CA=1825      # racine : 5 ans
DAYS_LEAF=825     # serveur : 825 j (maximum accepté par Chrome/Apple)

# ── 1. Autorité racine (créée une seule fois) ──
if [[ ! -f marinedata-ca.key ]]; then
  openssl genrsa -out marinedata-ca.key 4096
  openssl req -x509 -new -key marinedata-ca.key -sha256 -days "$DAYS_CA" \
    -subj "/CN=MarineData Local CA/O=MarineData Dev" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -out marinedata-ca.crt
  chmod 600 marinedata-ca.key
  echo "✓ Racine CA créée : certs/marinedata-ca.crt (à importer dans l'OS)"
fi

# ── 2. Certificat serveur avec SANs (localhost + IP + domaines passés en argument) ──
SAN="DNS:localhost,DNS:marinedata.local,IP:127.0.0.1,IP:::1"
for extra in "$@"; do SAN="$SAN,DNS:$extra"; done

openssl genrsa -out local.key 2048
openssl req -new -key local.key -subj "/CN=localhost/O=MarineData" -out local.csr
openssl x509 -req -in local.csr -CA marinedata-ca.crt -CAkey marinedata-ca.key \
  -CAcreateserial -days "$DAYS_LEAF" -sha256 \
  -extfile <(printf "subjectAltName=%s\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE" "$SAN") \
  -out local.crt
rm -f local.csr
chmod 600 local.key

echo "✓ Certificat serveur : certs/local.crt (SANs : $SAN)"
openssl verify -CAfile marinedata-ca.crt local.crt
