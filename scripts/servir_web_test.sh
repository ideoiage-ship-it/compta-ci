#!/usr/bin/env bash
# Copie le client web avec une config pointant sur l'API locale (port 8000) et le sert sur le port 8080.
set -e
RACINE="$(cd "$(dirname "$0")/.." && pwd)"
D=/tmp/pgl/webtest; rm -rf "$D"; mkdir -p "$D"; cp -r "$RACINE"/web/* "$D"/
sed -i 's#https://compta-ci-api.onrender.com/v1#http://localhost:8000/v1#' "$D/config.js"
grep -q localhost:8000 "$D/config.js"
pkill -f "serveur_test.py 8080" 2>/dev/null || true
(nohup python3 "$RACINE/scripts/serveur_test.py" 8080 "$D" >/tmp/pgl/http.log 2>&1 &)
sleep 1
