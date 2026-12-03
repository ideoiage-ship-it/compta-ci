"""Profil de la personne connectee (comptable ou RH) et equipe de l'entreprise : qui peut entrer, avec quel role."""
from __future__ import annotations

from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .securite import connexion, org_accessible

router = APIRouter(prefix="/v1")


def _profil(conn) -> str | None:
    r = conn.execute("select profil from profils_utilisateurs where utilisateur_id = auth.uid()").fetchone()
    if r:
        return r[0]
    roles = {x[0] for x in conn.execute("select role::text from membres where utilisateur_id = auth.uid()").fetchall()}
    return "rh" if roles == {"rh"} else None


class Profil(BaseModel):
    profil: Literal["comptable", "rh"]


@router.get("/moi")
def moi(conn=Depends(connexion)):
    """Le profil decide de la plateforme ouverte. Sans profil enregistre (comptes anterieurs), c'est l'espace comptable."""
    return {"profil": _profil(conn) or "comptable"}


@router.post("/moi/profil", status_code=201)
def choisir_profil(p: Profil, conn=Depends(connexion)):
    """Le profil se choisit une fois, a l'inscription. Un profil deja enregistre n'est pas remplace."""
    conn.execute("insert into profils_utilisateurs (utilisateur_id, profil) values (auth.uid(), %s) on conflict do nothing", (p.profil,))
    return {"profil": _profil(conn)}


class Invitation(BaseModel):
    courriel: str = Field(min_length=3, max_length=200)
    role: Literal["comptable", "rh"]


@router.get("/entreprises/{org}/equipe")
def equipe(org: str = Depends(org_accessible), conn=Depends(connexion)):
    mon_role = conn.execute("select role::text from membres where organisation_id = %s and utilisateur_id = auth.uid()", (org,)).fetchone()
    membres = conn.execute("select role::text, count(*) from membres where organisation_id = %s group by 1 order by 1", (org,)).fetchall()
    invitations = conn.execute("select courriel, role, acceptee_le is not null, cree_le from invitations where organisation_id = %s order by cree_le desc",
                               (org,)).fetchall()
    return {"mon_role": mon_role[0] if mon_role else None, "membres": {r: n for r, n in membres},
            "invitations": [{"courriel": c, "role": r, "acceptee": a, "le": d.isoformat()} for c, r, a, d in invitations]}


@router.post("/entreprises/{org}/invitations", status_code=201)
def inviter(i: Invitation, org: str = Depends(org_accessible), conn=Depends(connexion)):
    try:
        conn.execute("select inviter(%s, %s, %s)", (org, i.courriel, i.role))
    except psycopg.Error as e:
        raise HTTPException(400, str(e).splitlines()[0].replace("ERROR:  ", "")) from None
    return {"courriel": i.courriel.strip().lower(), "role": i.role}
