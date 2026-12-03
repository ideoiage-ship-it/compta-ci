"""L'API vue par une application cliente : connexion, cloisonnement, parcours complets, erreurs lisibles."""
import io
import json
import os
import time
import uuid

import jwt
import psycopg
import pytest
from fastapi.testclient import TestClient

SECRET = "secret-de-test-uniquement-0123456789abcdef"
os.environ["COMPTA_JWT_SECRET"] = SECRET
os.environ.pop("COMPTA_JWKS_URL", None)
os.environ.pop("ANTHROPIC_API_KEY", None)

from api.app import app, lecteur_de_pieces  # noqa: E402
from test_pipeline import LecteurFactice, piece  # noqa: E402

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
client = TestClient(app)


def jeton(uid, **autres):
    return jwt.encode({"sub": uid, "aud": "authenticated", "exp": int(time.time()) + 600, **autres}, autres.pop("cle", SECRET), algorithm="HS256")


def en_tete(uid):
    return {"Authorization": f"Bearer {jeton(uid)}"}


@pytest.fixture(scope="module")
def monde():
    """Deux utilisateurs : Awa possede une entreprise, Bakary n'en est pas membre."""
    awa, bakary = str(uuid.uuid4()), str(uuid.uuid4())
    with psycopg.connect(DSN, autocommit=True) as conn:
        for u in (awa, bakary):
            conn.execute("insert into auth.users (id) values (%s)", (u,))
    r = client.post("/v1/entreprises", headers=en_tete(awa), json={
        "raison_sociale": "Awa Distribution", "ncc": "2609999Z", "forme_juridique": "SARL", "debut_exercice": "2026-01-01", "secteur": "commerce_detail"})
    assert r.status_code == 201, r.text
    return {"awa": en_tete(awa), "bakary": en_tete(bakary), "org": r.json()["id"], "uid_bakary": bakary}


def test_sans_jeton_valide_rien_ne_passe(monde):
    url = f"/v1/entreprises/{monde['org']}/balance?debut=2026-01-01&fin=2026-12-31"
    assert client.get("/v1/sante").json() == {"etat": "en service"}
    assert client.get(url).status_code == 401
    uid = str(uuid.uuid4())
    mauvais = {
        "signature": jwt.encode({"sub": uid, "aud": "authenticated", "exp": int(time.time()) + 600}, "autre-secret-0123456789abcdef0123456789", algorithm="HS256"),
        "expire": jwt.encode({"sub": uid, "aud": "authenticated", "exp": int(time.time()) - 5}, SECRET, algorithm="HS256"),
        "public": jwt.encode({"sub": uid, "aud": "autre", "exp": int(time.time()) + 600}, SECRET, algorithm="HS256"),
        "sans_identite": jwt.encode({"aud": "authenticated", "exp": int(time.time()) + 600}, SECRET, algorithm="HS256"),
        "identite_forgee": jwt.encode({"sub": "x'; drop table ecritures; --", "aud": "authenticated", "exp": int(time.time()) + 600}, SECRET, algorithm="HS256"),
        "non_signe": jwt.encode({"sub": uid, "aud": "authenticated", "exp": int(time.time()) + 600}, None, algorithm="none"),
    }
    for cas, j in mauvais.items():
        r = client.get(url, headers={"Authorization": f"Bearer {j}"})
        assert r.status_code == 401 and r.json() == {"detail": "Session invalide ou expirée"}, cas


def test_cloisonnement_entre_entreprises(monde):
    org = monde["org"]
    assert [e["raison_sociale"] for e in client.get("/v1/entreprises", headers=monde["awa"]).json()] == ["Awa Distribution"]
    assert client.get("/v1/entreprises", headers=monde["bakary"]).json() == []
    for url in (f"/v1/entreprises/{org}/synthese?au=2026-03-31", f"/v1/entreprises/{org}/stock", f"/v1/entreprises/{org}/documents/bilan?au=2026-03-31"):
        assert client.get(url, headers=monde["bakary"]).status_code == 404, url
    r = client.post(f"/v1/entreprises/{org}/factures", headers=monde["bakary"], json={"client": "X", "date": "2026-02-01", "lignes": [{"designation": "a", "quantite": 1, "prix_unitaire": 1}]})
    assert r.status_code == 404
    assert client.get("/v1/entreprises/pas-un-identifiant/stock", headers=monde["awa"]).status_code == 422


def test_parcours_vente_encaissement_et_documents(monde):
    org, h = monde["org"], monde["awa"]
    base = f"/v1/entreprises/{org}"
    r = client.post(f"{base}/factures", headers=h, json={"client": "Maquis du Plateau", "date": "2026-02-03", "ncc_client": "1900001A",
                                                        "lignes": [{"designation": "Riz, sac de 25 kg", "quantite": 10, "prix_unitaire": 16500}]})
    assert r.status_code == 201
    facture = r.json()["id"]
    e = client.post(f"{base}/factures/{facture}/emission", headers=h).json()
    assert e["numero"] == "FAC-2026-0001" and e["certification"] == "simulee"
    assert client.post(f"{base}/factures/{facture}/encaissements", headers=h, json={"date": "2026-02-20", "montant": 100000, "mode": "caisse"}).json() == \
        {"reste_a_encaisser": 94700, "soldee": False}
    assert client.get(f"{base}/creances?au=2026-03-31", headers=h).json()[0]["total"] == 94700
    s = client.get(f"{base}/synthese?au=2026-03-31", headers=h).json()
    assert (s["chiffre_d_affaires"], s["resultat_net"], s["tresorerie"], s["creances"]) == (165000, 165000, 100000, 94700)

    # Refus lisibles : saisie invalide, regle du moteur, parametre manquant.
    assert client.post(f"{base}/factures", headers=h, json={"client": "X", "date": "2026-02-01", "lignes": [{"designation": "a", "quantite": -1, "prix_unitaire": 1}]}).status_code == 422
    r = client.post(f"{base}/factures/{facture}/encaissements", headers=h, json={"date": "2026-02-21", "montant": 999999999})
    assert r.status_code == 422 and "erreur" in r.json()
    assert client.post(f"{base}/factures/{facture}/encaissements", headers=h, json={"date": "2026-02-21", "montant": 10, "mode": "troc"}).status_code == 422

    d = client.get(f"{base}/documents/facture?reference={facture}", headers=h)
    assert d.status_code == 200 and "Facture FAC-2026-0001" in d.text and "Maquis du Plateau" in d.text
    assert d.headers["content-security-policy"].startswith("default-src 'none'") and d.headers["cache-control"] == "no-store"
    assert "REC-2026-0001" in client.get(f"{base}/documents/recu?reference=REC-2026-0001", headers=h).text
    assert "TOTAL GÉNÉRAL" in client.get(f"{base}/documents/etats_financiers?au=2026-03-31", headers=h).text
    r = client.get(f"{base}/documents/bilan", headers=h)
    assert r.status_code == 422 and r.json() == {"erreur": "Paramètres manquants : au"}
    assert client.get(f"{base}/documents/inconnu", headers=h).status_code == 404
    lignes = client.get(f"{base}/etats-financiers?au=2026-03-31", headers=h).json()["compte_de_resultat"]["lignes"]
    assert next(l["montant"] for l in lignes if l["ref"] == "XI") == 165000
    assert client.get(f"{base}/audit/chaine", headers=h).json()["intacte"] is True


def test_piece_recue_lue_et_comptabilisee(monde):
    org, h = monde["org"], monde["awa"]
    fichier = {"fichier": ("facture.json", piece(numero="F-API-1"), "application/json")}
    r = client.post(f"/v1/entreprises/{org}/pieces", headers=h, files=fichier)
    assert r.status_code == 503 and "pas encore activée" in r.json()["detail"]       # aucune cle de lecture posee sur le serveur
    app.dependency_overrides[lecteur_de_pieces] = LecteurFactice
    try:
        r = client.post(f"/v1/entreprises/{org}/pieces", headers=h, files=fichier)
        assert r.status_code == 201 and r.json()["statut"] == "comptabilise"
        assert client.post(f"/v1/entreprises/{org}/pieces", headers=h, files=fichier).json()["statut"] == "doublon"
        trouvees = client.get(f"/v1/entreprises/{org}/ecritures?texte=savon", headers=h).json()
        assert len(trouvees) == 1 and trouvees[0]["montant"] == 118000 and trouvees[0]["statut"] == "validee"
        gros = {"fichier": ("gros.pdf", b"0" * (10 * 1024 * 1024 + 1), "application/pdf")}
        assert client.post(f"/v1/entreprises/{org}/pieces", headers=h, files=gros).status_code == 413
    finally:
        app.dependency_overrides.clear()


def test_releve_bancaire_et_rapprochement(monde):
    org, h = monde["org"], monde["awa"]
    releve = "Date;Libellé;Débit;Crédit\n20/02/2026;VERSEMENT ESPECES;;100 000\n25/02/2026;FRAIS DE TENUE DE COMPTE;2 500;\n"
    r = client.post(f"/v1/entreprises/{org}/banque/releves?compte=571", headers=h, files={"fichier": ("releve.csv", releve.encode(), "text/csv")})
    assert r.status_code == 201 and r.json()["importees"] == 2
    assert client.post(f"/v1/entreprises/{org}/banque/releves?compte=411", headers=h, files={"fichier": ("r.csv", releve.encode(), "text/csv")}).status_code == 422
    r = client.post(f"/v1/entreprises/{org}/banque/rapprochements", headers=h, json={"compte": "571", "date_fin": "2026-02-28", "solde_releve": 97500})
    assert r.status_code == 201
    rapprochement = r.json()
    assert rapprochement["rapprochees"] == 1 and [x["montant"] for x in rapprochement["releve_sans_ecriture"]] == [-2500]


def test_stock_paie_et_regles_de_la_base(monde):
    org, h = monde["org"], monde["awa"]
    base = f"/v1/entreprises/{org}"
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("insert into articles (organisation_id, code, libelle) values (%s, 'RIZ25', 'Riz, sac de 25 kg')", (org,))
        conn.execute("insert into salaries (organisation_id, matricule, nom, numero_cnps, salaire_base, date_embauche) values (%s, 'M001', 'Kouassi Aya', '190001', 200000, '2026-01-02')", (org,))
        conn.execute("insert into membres (organisation_id, utilisateur_id, role) values (%s, %s, 'lecteur')", (org, monde["uid_bakary"]))
    entree = {"code_article": "RIZ25", "type": "entree", "date": "2026-01-10", "quantite": 50, "cout_unitaire": 12000}
    assert client.post(f"{base}/stock/mouvements", headers=h, json=entree).status_code == 201
    r = client.post(f"{base}/stock/mouvements", headers=h, json={"code_article": "RIZ25", "type": "sortie", "date": "2026-01-11", "quantite": 80})
    assert r.status_code == 409 and r.json()["erreur"].startswith("Stock insuffisant")           # la regle vient de la base
    assert client.post(f"{base}/stock/mouvements", headers=h, json={**entree, "code_article": "ABSENT"}).status_code == 404
    assert client.get(f"{base}/stock", headers=h).json()[0]["valeur"] == 600000

    p = client.post(f"{base}/paie/2026/1", headers=h, json={"primes": {}})
    assert p.status_code == 201 and p.json()["salaries"] == 1
    assert client.post(f"{base}/paie/2026/1", headers=h, json={}).status_code == 422                 # deja comptabilisee
    assert client.get(f"{base}/paie/2026/1", headers=h).json()[0]["brut_imposable"] == 200000
    assert "Kouassi Aya" in client.get(f"{base}/documents/bulletin?matricule=M001&mois=2026-01-01", headers=h).text

    # Bakary est maintenant simple lecteur : il consulte, mais ne modifie rien et ne voit pas la paie.
    lecteur = monde["bakary"]
    assert client.get(f"{base}/stock", headers=lecteur).status_code == 200
    r = client.post(f"{base}/stock/mouvements", headers=lecteur, json={**entree, "date": "2026-01-12"})
    assert r.status_code == 409 and "Droits insuffisants" in r.json()["erreur"]
    r = client.post(f"{base}/factures", headers=lecteur, json={"client": "X", "date": "2026-02-01", "lignes": [{"designation": "a", "quantite": 1, "prix_unitaire": 1}]})
    assert r.status_code == 403 and r.json() == {"erreur": "Vous n'avez pas les droits pour cette opération"}
    assert client.get(f"{base}/paie/2026/1", headers=lecteur).json() == []
    assert client.get(f"{base}/declarations/tva?debut=2026-02-01&fin=2026-02-28", headers=h).json()["lignes"][0]["code"] == "1.1"
