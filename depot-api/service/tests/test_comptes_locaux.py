"""Comptes locaux : jamais de blocage, code de recuperation, reinitialisation du mot de passe."""
import os, uuid
os.environ.setdefault("COMPTA_JWT_SECRET", "secretdetest-secretdetest-1234567890")
from pathlib import Path
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from api import local

_app = FastAPI(); _app.include_router(local.routeur)
c = TestClient(_app)


@pytest.fixture(scope="module", autouse=True)
def tables_locales():
    dossier = Path(__file__).resolve().parents[2] / "supabase" / "local"
    with psycopg.connect(local._dsn(), autocommit=True) as conn:
        for f in sorted(dossier.glob("*.sql")):
            conn.execute(f.read_text())


def _cree():
    mel = f"u{uuid.uuid4().hex[:8]}@exemple.ci"
    r = c.post("/v1/local/inscription", json={"email": mel, "password": "MotDePasse2026"})
    assert r.status_code == 201, r.text
    return mel, r.json()["code_recuperation"]


def test_aucun_blocage_apres_plusieurs_echecs(monkeypatch):
    monkeypatch.setattr(local.time, "sleep", lambda s: None)
    mel, _ = _cree()
    for _ in range(8):
        assert c.post("/v1/local/connexion", json={"email": mel, "password": "mauvais-mot-2"}).status_code == 400
    assert c.post("/v1/local/connexion", json={"email": mel, "password": "MotDePasse2026"}).status_code == 200


def test_reinitialisation_par_code(monkeypatch):
    monkeypatch.setattr(local.time, "sleep", lambda s: None)
    mel, code = _cree()
    assert c.post("/v1/local/reinitialiser", json={"email": mel, "code": "AAAA-BBBB-CCCC-DDDD", "password": "NouveauMot2026"}).status_code == 400
    r = c.post("/v1/local/reinitialiser", json={"email": mel, "code": code.lower(), "password": "NouveauMot2026"})
    assert r.status_code == 200 and r.json()["code_recuperation"] != code
    assert c.post("/v1/local/connexion", json={"email": mel, "password": "MotDePasse2026"}).status_code == 400
    assert c.post("/v1/local/connexion", json={"email": mel, "password": "NouveauMot2026"}).status_code == 200
    # l'ancien code ne sert plus
    assert c.post("/v1/local/reinitialiser", json={"email": mel, "code": code, "password": "AutreMot2026"}).status_code == 400


def test_inscription_remet_les_compteurs_a_zero(monkeypatch):
    monkeypatch.setattr(local.time, "sleep", lambda s: None)
    mel, _ = _cree()
    for _ in range(3):
        c.post("/v1/local/connexion", json={"email": mel, "password": "mauvais-mot-2"})
    _cree()
    with psycopg.connect(local._dsn()) as conn:
        assert conn.execute("select max(echecs) from local_auth.comptes").fetchone()[0] == 0
