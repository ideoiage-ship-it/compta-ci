"""Authentification des appels : le jeton emis par Supabase Auth est verifie, puis la base travaille au nom de l'utilisateur.

Le service ne decide jamais lui-meme de ce qu'un utilisateur a le droit de voir : il ouvre la connexion avec le role
des utilisateurs connectes et transmet son identifiant a la base. Ce sont les regles de la base (cloisonnement par
entreprise, roles, separation des taches) qui s'appliquent, exactement comme dans les tests.
"""
from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterator

import jwt
import psycopg
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

porteur = HTTPBearer(auto_error=False)
_cles_publiques: jwt.PyJWKClient | None = None


def _verifier(jeton: str) -> dict:
    """Verifie la signature, l'expiration et le public vise. Cle secrete partagee, ou cles publiques du projet Supabase."""
    secret, cles = os.environ.get("COMPTA_JWT_SECRET"), os.environ.get("COMPTA_JWKS_URL")
    if cles:
        global _cles_publiques
        _cles_publiques = _cles_publiques or jwt.PyJWKClient(cles, cache_keys=True)
        cle, algorithmes = _cles_publiques.get_signing_key_from_jwt(jeton).key, ["ES256", "RS256"]
    elif secret:
        cle, algorithmes = secret, ["HS256"]
    else:
        raise HTTPException(503, "Authentification non configurée sur le serveur")
    return jwt.decode(jeton, cle, algorithms=algorithmes, audience="authenticated", options={"require": ["exp", "sub"]})


def utilisateur(identite: HTTPAuthorizationCredentials | None = Depends(porteur)) -> str:
    if identite is None:
        raise HTTPException(401, "Connexion requise")
    try:
        revendications = _verifier(identite.credentials)
        return str(uuid.UUID(revendications["sub"]))
    except HTTPException:
        raise
    except Exception:
        # Jeton expire, falsifie, mal forme : la meme reponse, sans detail exploitable.
        raise HTTPException(401, "Session invalide ou expirée") from None


def courriel_session(identite: HTTPAuthorizationCredentials | None = Depends(porteur)) -> str:
    """Courriel du jeton deja verifie par utilisateur(). Sert a rattacher une personne aux entreprises qui l'ont invitee."""
    try:
        return str(_verifier(identite.credentials).get("email") or "").lower()
    except Exception:
        return ""


def connexion(request: Request, uid: str = Depends(utilisateur), courriel: str = Depends(courriel_session)) -> Iterator[psycopg.Connection]:
    """Une connexion par appel, ouverte au nom de l'utilisateur et refermee a la fin."""
    with psycopg.connect(os.environ.get("COMPTA_DATABASE_URL", "dbname=compta_test"), autocommit=True) as conn:
        conn.execute("set role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub', %s, false), set_config('request.jwt.claims', %s, false)",
                     (uid, json.dumps({"sub": uid, "role": "authenticated", "email": courriel})))
        yield conn


def org_accessible(org: uuid.UUID, conn: psycopg.Connection = Depends(connexion)) -> str:
    """L'entreprise demandee doit etre visible de l'utilisateur. Sinon elle n'existe pas pour lui."""
    if not conn.execute("select 1 from organisations where id = %s", (org,)).fetchone():
        raise HTTPException(404, "Entreprise introuvable")
    return str(org)
