"""Mode ordinateur : comptes locaux, application web servie par le service lui-meme, aucune dependance a Internet.

Active seulement si COMPTA_MODE=local. Les donnees restent dans la base PostgreSQL de l'ordinateur ; les droits par
entreprise et par role restent ceux de la base, exactement comme en ligne.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
import uuid
from pathlib import Path

import jwt
import psycopg
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

DUREE_SESSION = 30 * 24 * 3600
# La page n'a le droit de parler qu'a son propre moteur : aucun script, image ou connexion venant d'ailleurs.
POLITIQUE = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; "
             "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
routeur = APIRouter(prefix="/v1/local")


def _dsn() -> str:
    return os.environ.get("COMPTA_DATABASE_URL", "dbname=compta_test")


def _empreinte(mot_de_passe: str, sel: bytes | None = None) -> str:
    sel = sel or secrets.token_bytes(16)
    h = hashlib.scrypt(mot_de_passe.encode(), salt=sel, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${sel.hex()}${h.hex()}"


def _verifie(mot_de_passe: str, empreinte: str) -> bool:
    try:
        _, sel, h = empreinte.split("$")
        return hmac.compare_digest(_empreinte(mot_de_passe, bytes.fromhex(sel)).split("$")[2], h)
    except Exception:
        return False


def _session(uid: str, courriel: str) -> dict:
    maintenant = int(time.time())
    jeton = jwt.encode({"sub": uid, "aud": "authenticated", "role": "authenticated", "email": courriel,
                        "iat": maintenant, "exp": maintenant + DUREE_SESSION},
                       os.environ["COMPTA_JWT_SECRET"], algorithm="HS256")
    return {"access_token": jeton, "expires_at": maintenant + DUREE_SESSION, "user": {"id": uid, "email": courriel}}


class Identifiants(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=8, max_length=200)


def _nouveau_code() -> str:
    brut = secrets.token_hex(8).upper()
    return "-".join(brut[k:k + 4] for k in range(0, 16, 4))


def _norme(code: str) -> str:
    return "".join(c for c in code.upper() if c.isalnum())


def _attendre(echecs: int) -> None:
    """Ralentit les essais repetes sans jamais bloquer l'acces : 0,4 s par echec, au plus 2 s."""
    if echecs > 0:
        time.sleep(min(echecs, 5) * 0.4)


@routeur.post("/inscription", status_code=201)
def inscription(corps: Identifiants):
    courriel = corps.email.strip().lower()
    if "@" not in courriel[1:]:
        raise HTTPException(400, "Adresse courriel invalide")
    uid = str(uuid.uuid4()); code = _nouveau_code()
    with psycopg.connect(_dsn(), autocommit=False) as conn:
        if conn.execute("select 1 from local_auth.comptes where courriel = %s", (courriel,)).fetchone():
            raise HTTPException(409, "Un compte existe déjà avec cette adresse")
        conn.execute("insert into auth.users (id) values (%s)", (uid,))
        conn.execute("insert into local_auth.comptes (id, courriel, empreinte, code_recuperation) values (%s, %s, %s, %s)",
                     (uid, courriel, _empreinte(corps.password), _empreinte(_norme(code))))
        # Remise a zero pour la personne suivante : aucun compte n'est ralenti par des essais anterieurs.
        conn.execute("update local_auth.comptes set echecs = 0, bloque_jusqua = null")
    return {"session": _session(uid, courriel), "code_recuperation": code}


@routeur.post("/connexion")
def connexion_locale(corps: Identifiants):
    courriel = corps.email.strip().lower()
    refus = HTTPException(400, "Adresse ou mot de passe incorrect")
    with psycopg.connect(_dsn(), autocommit=True) as conn:
        ligne = conn.execute("select id, empreinte, echecs, code_recuperation from local_auth.comptes where courriel = %s",
                             (courriel,)).fetchone()
        if not ligne:
            _empreinte("temps constant")  # meme duree de traitement qu'un vrai compte
            raise refus
        uid, empreinte, echecs, code_stocke = ligne
        _attendre(echecs)
        if not _verifie(corps.password, empreinte):
            conn.execute("update local_auth.comptes set echecs = echecs + 1 where id = %s", (uid,))
            raise refus
        reponse = {}
        if not code_stocke:  # compte cree avant l'existence du code : on le remet une fois, a la connexion
            code = _nouveau_code(); reponse["code_recuperation"] = code
            conn.execute("update local_auth.comptes set code_recuperation = %s where id = %s", (_empreinte(_norme(code)), uid))
        conn.execute("update local_auth.comptes set echecs = 0, bloque_jusqua = null where id = %s", (uid,))
    return {"session": _session(str(uid), courriel), **reponse}


class Reinitialisation(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    code: str = Field(min_length=8, max_length=60)
    password: str = Field(min_length=8, max_length=200)


@routeur.post("/reinitialiser")
def reinitialiser(corps: Reinitialisation):
    """Nouveau mot de passe a partir du code de recuperation ; un nouveau code est remis."""
    courriel = corps.email.strip().lower()
    refus = HTTPException(400, "Adresse ou code de récupération incorrect")
    with psycopg.connect(_dsn(), autocommit=True) as conn:
        ligne = conn.execute("select id, code_recuperation, echecs from local_auth.comptes where courriel = %s", (courriel,)).fetchone()
        if not ligne or not ligne[1]:
            _empreinte("temps constant"); raise refus
        uid, code_stocke, echecs = ligne
        _attendre(echecs)
        if not _verifie(_norme(corps.code), code_stocke):
            conn.execute("update local_auth.comptes set echecs = echecs + 1 where id = %s", (uid,))
            raise refus
        code = _nouveau_code()
        conn.execute("update local_auth.comptes set empreinte = %s, code_recuperation = %s, echecs = 0, bloque_jusqua = null where id = %s",
                     (_empreinte(corps.password), _empreinte(_norme(code)), uid))
    return {"session": _session(str(uid), courriel), "code_recuperation": code}


def activer(app) -> None:
    """Ajoute les routes locales, la protection contre les pages tierces et la distribution de l'application web."""
    racine = Path(os.environ.get("COMPTA_WEB", Path(__file__).resolve().parents[2] / "web")).resolve()
    port = os.environ.get("COMPTA_PORT", "")

    @app.middleware("http")
    async def _hote_local_seulement(request: Request, appel):
        # Protege contre le « DNS rebinding » : seule l'adresse locale est acceptee comme destination.
        hote = request.headers.get("host", "").split(":")[0]
        if hote not in ("127.0.0.1", "localhost", "[::1]"):
            return Response("Adresse refusée", status_code=403)
        reponse = await appel(request)
        reponse.headers["X-Content-Type-Options"] = "nosniff"
        reponse.headers["Referrer-Policy"] = "no-referrer"
        return reponse

    app.include_router(routeur)

    @app.get("/config.js", include_in_schema=False)
    def config():
        return Response("window.COMPTA_CONFIG = " + JSONResponse({"mode": "local", "api": "/v1"}).body.decode() + ";",
                        media_type="text/javascript", headers={"Cache-Control": "no-store"})

    @app.get("/{chemin:path}", include_in_schema=False)
    def application(chemin: str):
        if chemin.startswith("v1/"):
            raise HTTPException(404, "Introuvable")
        cible = (racine / (chemin or "index.html")).resolve()
        if not str(cible).startswith(str(racine)) or not cible.is_file():
            cible = racine / "index.html"
        entetes = {"Cache-Control": "no-cache"}
        if cible.suffix == ".html":
            entetes["Content-Security-Policy"] = POLITIQUE
        return FileResponse(cible, headers=entetes)
