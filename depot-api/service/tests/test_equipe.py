"""Deux plateformes sur les memes donnees : profil a l'inscription, invitation, cloisonnement du role RH."""
import time
import uuid

import jwt
import psycopg
import pytest

from test_api import DSN, SECRET, client


def personne(courriel):
    uid = str(uuid.uuid4())
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("insert into auth.users (id) values (%s)", (uid,))
    jeton = jwt.encode({"sub": uid, "aud": "authenticated", "email": courriel, "exp": int(time.time()) + 600}, SECRET, algorithm="HS256")
    return {"uid": uid, "h": {"Authorization": f"Bearer {jeton}"}}


@pytest.fixture(scope="module")
def duo():
    suffixe = uuid.uuid4().hex[:6]
    comptable, rh = personne(f"compta-{suffixe}@exemple.ci"), personne(f"rh-{suffixe}@exemple.ci")
    assert client.post("/v1/moi/profil", headers=comptable["h"], json={"profil": "comptable"}).status_code == 201
    assert client.post("/v1/moi/profil", headers=rh["h"], json={"profil": "rh"}).status_code == 201
    org = client.post("/v1/entreprises", headers=comptable["h"], json={"raison_sociale": "Duo SARL", "ncc": "2601111Z", "forme_juridique": "SARL", "debut_exercice": "2026-01-01"}).json()["id"]
    return {"comptable": comptable, "rh": rh, "org": org, "suffixe": suffixe}


def test_le_profil_se_choisit_une_fois(duo):
    h = duo["comptable"]["h"]
    assert client.get("/v1/moi", headers=h).json() == {"profil": "comptable"}
    assert client.post("/v1/moi/profil", headers=h, json={"profil": "rh"}).json() == {"profil": "comptable"}
    assert client.post("/v1/moi/profil", headers=h, json={"profil": "pirate"}).status_code == 422
    assert client.get("/v1/moi", headers=personne("sans-profil@exemple.ci")["h"]).json() == {"profil": "comptable"}


def test_le_rh_rejoint_l_entreprise_par_invitation(duo):
    comptable, rh, org = duo["comptable"], duo["rh"], duo["org"]
    assert client.get("/v1/entreprises", headers=rh["h"]).json() == []                      # pas invite : rien
    assert client.post(f"/v1/entreprises/{org}/invitations", headers=rh["h"], json={"courriel": "x@exemple.ci", "role": "rh"}).status_code == 404
    r = client.post(f"/v1/entreprises/{org}/invitations", headers=comptable["h"], json={"courriel": f"RH-{duo['suffixe']}@Exemple.ci ", "role": "rh"})
    assert r.status_code == 201 and r.json()["courriel"] == f"rh-{duo['suffixe']}@exemple.ci"
    assert client.post(f"/v1/entreprises/{org}/invitations", headers=comptable["h"], json={"courriel": "nul", "role": "rh"}).status_code == 400
    assert client.post(f"/v1/entreprises/{org}/invitations", headers=comptable["h"], json={"courriel": "a@b.ci", "role": "proprietaire"}).status_code == 422
    mes = client.get("/v1/entreprises", headers=rh["h"]).json()
    assert [(e["id"], e["role"]) for e in mes] == [(org, "rh")]
    equipe = client.get(f"/v1/entreprises/{org}/equipe", headers=comptable["h"]).json()
    assert equipe["mon_role"] == "proprietaire" and equipe["membres"] == {"proprietaire": 1, "rh": 1} and equipe["invitations"][0]["acceptee"] is True


def test_le_rh_fait_sa_paie_sans_voir_la_comptabilite(duo):
    comptable, rh, org = duo["comptable"]["h"], duo["rh"]["h"], duo["org"]
    base = f"/v1/entreprises/{org}"
    r = client.post(f"{base}/rh/salaries", headers=rh, json={"matricule": "R001", "nom": "Kone Fanta", "date_embauche": "2026-01-05", "salaire_base": 300000})
    assert r.status_code == 201, r.text
    assert len(client.get(f"{base}/rh/salaries?au=2026-03-01", headers=rh).json()) == 1
    p = client.post(f"{base}/paie/2026/3", headers=rh, json={"primes": {}})
    assert p.status_code == 201 and p.json()["salaries"] == 1, p.text
    assert client.get(f"{base}/paie/2026/3", headers=rh).json()[0]["matricule"] == "R001"
    assert client.get(f"{base}/documents/bulletin?matricule=R001&mois=2026-03-01", headers=rh).status_code == 200
    assert client.get(f"{base}/documents/attestation_de_travail?matricule=R001", headers=rh).status_code == 200
    # Cloisonnement : ni journal, ni balance, ni etats ; pas d'ecriture a la main ; pas de reglement.
    assert client.get(f"{base}/ecritures", headers=rh).json() == []
    assert client.get(f"{base}/balance?debut=2026-01-01&fin=2026-12-31", headers=rh).json() == []
    ecriture = {"date": "2026-03-31", "journal": "OD", "libelle": "Intrus", "lignes": [{"compte": "521", "debit": 5, "credit": 0}, {"compte": "101", "debit": 0, "credit": 5}]}
    assert client.post(f"{base}/ecritures", headers=rh, json=ecriture).status_code >= 400
    assert client.post(f"{base}/rh/paie/2026/3/reglements", headers=rh, json={"date": "2026-03-31", "elements": ["salaires"], "mode": "banque"}).status_code >= 400
    # Le comptable voit la meme paie, et l'ecriture qu'elle a produite.
    assert client.get(f"{base}/paie/2026/3", headers=comptable).json()[0]["matricule"] == "R001"
    libelles = [e["libelle"] for e in client.get(f"{base}/ecritures", headers=comptable).json()]
    assert "Paie de 03/2026" in libelles
    assert client.post(f"{base}/rh/paie/2026/3/reglements", headers=comptable, json={"date": "2026-03-31", "elements": ["salaires"], "mode": "banque"}).status_code == 201


def test_une_entreprise_creee_par_un_rh_lui_donne_le_role_rh():
    rh = personne(f"rh2-{uuid.uuid4().hex[:6]}@exemple.ci")
    client.post("/v1/moi/profil", headers=rh["h"], json={"profil": "rh"})
    org = client.post("/v1/entreprises", headers=rh["h"], json={"raison_sociale": "Cree par RH", "ncc": "2602222Z", "forme_juridique": "SARL", "debut_exercice": "2026-01-01"}).json()["id"]
    assert client.get("/v1/entreprises", headers=rh["h"]).json()[0]["role"] == "rh"
    assert client.get("/v1/moi", headers=rh["h"]).json() == {"profil": "rh"}
    assert client.post(f"/v1/entreprises/{org}/invitations", headers=rh["h"], json={"courriel": "futur.comptable@exemple.ci", "role": "comptable"}).status_code == 201
    futur = personne("futur.comptable@exemple.ci")
    assert [e["role"] for e in client.get("/v1/entreprises", headers=futur["h"]).json()] == ["comptable"]
