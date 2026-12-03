#!/usr/bin/env bash
# Reconstruit une base de test locale et rejoue tous les tests.
# A lancer en root sur une machine avec PostgreSQL 16 : bash scripts/test_local.sh
set -euo pipefail
RACINE="$(cd "$(dirname "$0")/.." && pwd)"
BASE=compta_test

pg_ctlcluster 16 main start 2>/dev/null || true
for _ in $(seq 1 20); do su postgres -c "pg_isready -q" && break; sleep 0.5; done

sql() { su postgres -c "psql -v ON_ERROR_STOP=1 -q -d $BASE -f '$1'"; }

su postgres -c "psql -q -c 'drop database if exists $BASE' -c 'create database $BASE'" 2>/dev/null
sql "$RACINE/tests/stub_supabase.sql"
for f in "$RACINE"/supabase/migrations/*.sql; do sql "$f"; done

echo "== Tests SQL du socle"
sql "$RACINE/tests/test_socle.sql" 2>&1 | grep -E "OK|ERROR|erreur" || true

echo "== Tests du pipeline"
su postgres -c "cd '$RACINE/service' && PYTHONPATH=.:tests PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider tests"
