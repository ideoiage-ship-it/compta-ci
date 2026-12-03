"""Modules complementaires vus par une application cliente : stocks avances, production, devises, groupes, RH, audit, creation."""
import psycopg

from test_api import DSN, client, en_tete, monde  # noqa: F401  (monde : fixture partagee)


def test_inventaire_production_et_variation(monde):
    org, h = monde["org"], monde["awa"]
    base = f"/v1/entreprises/{org}"
    for code, lib in (("FARINE", "Farine"), ("SUCRE", "Sucre"), ("PAIN", "Pain")):
        compte = "31" if code != "PAIN" else "36"
        assert client.post(f"{base}/stock/articles", headers=h, json={"code": code, "libelle": lib, "compte_stock": compte}).status_code == 201
    assert client.post(f"{base}/stock/articles", headers=h, json={"code": "FARINE", "libelle": "Doublon"}).status_code == 409
    assert client.post(f"{base}/stock/articles", headers=h, json={"code": "X", "libelle": "Y", "compte_stock": "601"}).status_code == 422
    for code, q, c in (("FARINE", 1000, 500), ("SUCRE", 100, 800)):
        assert client.post(f"{base}/stock/mouvements", headers=h, json={"code_article": code, "type": "entree", "date": "2026-03-01", "quantite": q, "cout_unitaire": c}).status_code == 201
    assert len(client.get(f"{base}/stock/articles/FARINE/fiche", headers=h).json()) == 1
    assert client.get(f"{base}/stock/articles/ABSENT/fiche", headers=h).status_code == 404

    r = client.post(f"{base}/production/nomenclatures", headers=h, json={"code_produit": "PAIN", "quantite_de_base": 100, "composants": {"FARINE": 20, "SUCRE": 2}})
    assert r.status_code == 201
    assert client.post(f"{base}/production/nomenclatures", headers=h, json={"code_produit": "PAIN", "quantite_de_base": 100, "composants": {"FARINE": 0}}).status_code == 422
    besoins = client.get(f"{base}/production/besoins?code_produit=PAIN&quantite=1000", headers=h).json()
    assert {b["code"]: b["besoin"] for b in besoins} == {"FARINE": 200, "SUCRE": 20}
    ordre = client.post(f"{base}/production/ordres", headers=h, json={"code_produit": "PAIN", "quantite": 1000, "date": "2026-03-06"}).json()["id"]
    r = client.post(f"{base}/production/ordres/{ordre}/fin", headers=h, json={"date": "2026-03-06", "quantite_produite": 980, "autres_couts": 30000})
    assert r.status_code == 200 and r.json()["cout_matieres"] == 116000 and r.json()["cout_total"] == 146000
    assert client.post(f"{base}/production/ordres/{ordre}/fin", headers=h, json={"date": "2026-03-07", "quantite_produite": 10}).status_code in (409, 422)
    assert client.post(f"{base}/production/ordres/{monde['uid_bakary']}/fin", headers=h, json={"date": "2026-03-07", "quantite_produite": 10}).status_code == 404

    inv = client.post(f"{base}/stock/inventaires", headers=h, json={"date": "2026-03-31"}).json()["id"]
    assert client.post(f"{base}/stock/inventaires/{inv}/comptages", headers=h, json={"code_article": "FARINE", "quantite": 790}).status_code == 201
    ecarts = client.get(f"{base}/stock/inventaires/{inv}/ecarts", headers=h).json()
    assert any(e["code"] == "FARINE" for e in ecarts)
    assert client.get(f"{base}/stock/inventaires/{monde['uid_bakary']}/ecarts", headers=h).status_code == 404
    assert client.get(f"{base}/stock/inventaires/{inv}/ecarts", headers=monde["bakary"]).status_code == 404
    assert client.post(f"{base}/stock/inventaires/{inv}/validation", headers=h).status_code in (200, 409)


def test_devises_de_la_facture_a_la_reevaluation(monde):
    org, h = monde["org"], monde["awa"]
    base = f"/v1/entreprises/{org}"
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("insert into tiers (organisation_id, type, nom, compte_id) select %s, 'fournisseur', 'Shenzhen Trading', id from comptes where organisation_id = %s and numero = '401'", (org, org))
    for jour, cours in (("2026-02-01", 600), ("2026-03-01", 620), ("2026-04-01", 590)):
        assert client.post(f"{base}/devises/cours", headers=h, json={"devise": "USD", "date": jour, "cours": cours}).status_code == 201
    f = {"tiers": "Shenzhen Trading", "date": "2026-02-10", "devise": "USD", "montant_devise": 10000, "compte_contrepartie": "601", "libelle": "Import"}
    assert client.post(f"{base}/devises/factures", headers=h, json=f).json()["valeur"] == 6000000
    assert client.post(f"{base}/devises/factures", headers=h, json={**f, "tiers": "Inconnu"}).status_code == 404
    assert client.post(f"{base}/devises/factures", headers=h, json={**f, "devise": "dollar"}).status_code == 422
    assert client.get(f"{base}/devises/positions?au=2026-02-28", headers=h).json()[0]["devise"] == "USD"
    r = client.post(f"{base}/devises/reglements", headers=h, json={"tiers": "Shenzhen Trading", "compte_tiers": "401", "date": "2026-03-15", "devise": "USD", "montant_devise": 4000}).json()
    assert (r["tresorerie"], r["ecart_de_change"], r["soldee"]) == (2480000, -80000, False)
    assert client.post(f"{base}/devises/reevaluation", headers=h, json={"date": "2026-03-31"}).status_code == 201
    assert client.post(f"{base}/devises/cours", headers=monde["bakary"], json={"devise": "USD", "date": "2026-05-01", "cours": 1}).status_code == 404


def test_rh_audit_et_groupe(monde):
    org, h = monde["org"], monde["awa"]
    base = f"/v1/entreprises/{org}"
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("insert into salaries (organisation_id, matricule, nom, numero_cnps, salaire_base, date_embauche) values (%s, 'M001', 'Kouassi Aya', '190001', 200000, '2025-01-15')", (org,))
    assert client.post(f"{base}/rh/contrats", headers=h, json={"matricule": "M001", "type": "cdi", "debut": "2025-01-15"}).status_code == 201
    assert client.post(f"{base}/rh/contrats", headers=h, json={"matricule": "M999", "type": "cdi", "debut": "2025-01-15"}).status_code in (404, 422)
    assert client.get(f"{base}/rh/salaries/M001/conges/solde?au=2026-03-20", headers=h).json()["acquis"] == 30.8
    c = client.post(f"{base}/rh/conges", headers=h, json={"matricule": "M001", "type": "annuel", "debut": "2026-04-06", "fin": "2026-04-18"})
    assert c.status_code == 201
    conge = c.json()["id"]
    assert client.post(f"{base}/rh/conges", headers=h, json={"matricule": "M001", "type": "annuel", "debut": "2026-05-04", "fin": "2026-12-30"}).status_code == 422
    assert client.post(f"{base}/rh/conges/{conge}/decision", headers=h, json={"approuve": True}).json() == {"statut": "approuve"}
    assert client.post(f"{base}/rh/conges/{conge}/decision", headers=h, json={"approuve": False}).status_code in (409, 422)
    assert client.get(f"{base}/rh/absences?mois=2026-04-01", headers=h).json()[0]["jours_dans_le_mois"] == 12
    assert client.get(f"{base}/rh/alertes?au=2026-03-01", headers=h).status_code == 200
    assert client.get(f"{base}/rh/alertes?au=2026-03-01", headers=monde["bakary"]).status_code == 404

    d = client.get(f"{base}/audit/dossier?debut=2026-01-01&fin=2026-12-31", headers=h)
    assert d.status_code == 200
    assert client.get(f"{base}/audit/echantillon?debut=2026-01-01&fin=2026-12-31&taille=5", headers=h).status_code == 200
    assert client.get(f"{base}/audit/echantillon?debut=2026-01-01&fin=2026-12-31&taille=0", headers=h).status_code == 422
    assert client.get(f"{base}/audit/pieces-a-fournir?debut=2026-01-01&fin=2026-12-31", headers=h).status_code == 200
    assert client.post(f"{base}/audit/circularisation", headers=h, json={"date": "2026-12-31"}).status_code == 201
    assert client.get(f"{base}/audit/circularisation/synthese?au=2026-12-31", headers=h).status_code == 200

    autre = client.post("/v1/entreprises", headers=h, json={"raison_sociale": "Filiale Awa", "forme_juridique": "SARL", "debut_exercice": "2026-01-01"}).json()["id"]
    g = client.post("/v1/groupes", headers=h, json={"nom": "Groupe Awa", "organisation_tete": org, "membres": [autre]})
    assert g.status_code == 201
    groupe = g.json()["id"]
    cc = client.get(f"/v1/groupes/{groupe}/comptes-combines?debut=2026-01-01&fin=2026-12-31", headers=h)
    assert cc.status_code == 200 and cc.json()["societes"]
    assert client.get(f"/v1/groupes/{groupe}/comptes-combines?debut=2026-01-01&fin=2026-12-31", headers=monde["bakary"]).status_code == 404
    assert client.post(f"{base}/tiers/liens-de-groupe", headers=h, json={"tiers": "Inconnu", "organisation_liee": autre}).status_code == 422


def test_creation_d_entreprise_par_l_api(monde):
    h = monde["awa"]
    associes = [{"nom": "Atse Kouadio", "apport": 600000}, {"nom": "Yao Marie", "apport": 400000}]
    d = {"denomination": "Akwaba Services", "forme": "SARL", "capital": 1000000, "associes": associes, "siege": "Abidjan, Cocody"}
    assert client.post("/v1/creation/dossiers", headers=h, json={**d, "capital": 2000000}).status_code == 422
    assert client.post("/v1/creation/dossiers", headers=h, json={**d, "forme": "SNC"}).status_code == 422
    dossier = client.post("/v1/creation/dossiers", headers=h, json=d).json()["id"]
    assert client.get(f"/v1/creation/dossiers/{dossier}", headers=h).json()["prochaine"]["code"] == "forme"
    assert client.get(f"/v1/creation/dossiers/{dossier}", headers=monde["bakary"]).status_code == 404       # dossier prive
    assert client.post(f"/v1/creation/dossiers/{dossier}/etapes", headers=h, json={"code": "statuts", "date": "2026-01-05"}).status_code == 422
    im = {"rccm": "CI-ABJ-2026-B-00001", "ncc": "2600001A", "date": "2026-01-20"}
    assert client.post(f"/v1/creation/dossiers/{dossier}/immatriculation", headers=h, json=im).status_code == 422
    for n, code in enumerate(("forme", "denomination", "statuts", "capital", "guichet")):
        assert client.post(f"/v1/creation/dossiers/{dossier}/etapes", headers=h, json={"code": code, "date": f"2026-01-{5 + n:02d}"}).status_code == 200
    r = client.post(f"/v1/creation/dossiers/{dossier}/immatriculation", headers=h, json=im)
    assert r.status_code == 201
    org = r.json()["organisation_id"]
    assert client.get(f"/v1/entreprises/{org}/balance?debut=2026-01-01&fin=2026-12-31", headers=h).status_code == 200
    assert client.get(f"/v1/entreprises/{org}/balance?debut=2026-01-01&fin=2026-12-31", headers=monde["bakary"]).status_code == 404


def test_liste_des_secteurs_et_creation_avec_secteur(monde):
    h = monde["awa"]
    s = client.get("/v1/secteurs", headers=h).json()
    assert s[0]["code"] == "general" and any(x["code"] == "usine" for x in s)
    r = client.post("/v1/entreprises", headers=h, json={"raison_sociale": "Atelier Test", "forme_juridique": "SARL", "debut_exercice": "2026-01-01", "secteur": "usine"})
    assert r.status_code == 201


def test_saisie_manuelle_et_listes(monde):
    h = monde["awa"]
    org = client.get("/v1/entreprises", headers=h).json()[0]["id"]
    comptes = client.get(f"/v1/entreprises/{org}/comptes", headers=h).json()
    assert any(c["numero"] == "521" for c in comptes)
    journaux = client.get(f"/v1/entreprises/{org}/journaux", headers=h).json()
    assert journaux
    j = journaux[0]["code"]
    base = {"date": "2026-02-10", "journal": j, "piece": "T-1", "libelle": "Test de saisie"}
    ok = client.post(f"/v1/entreprises/{org}/ecritures", headers=h, json={**base, "lignes": [{"compte": "521", "debit": 5000}, {"compte": "701", "credit": 5000}]})
    assert ok.status_code == 201, ok.text
    mauvais = client.post(f"/v1/entreprises/{org}/ecritures", headers=h, json={**base, "lignes": [{"compte": "521", "debit": 5000}, {"compte": "701", "credit": 4000}]})
    assert mauvais.status_code == 422 and "desequilibree" in mauvais.text
    assert client.post(f"/v1/entreprises/{org}/ecritures", headers=monde["bakary"], json={**base, "lignes": [{"compte": "521", "debit": 1}, {"compte": "701", "credit": 1}]}).status_code in (403, 404)
    assert isinstance(client.get(f"/v1/entreprises/{org}/factures", headers=h).json(), list)


def test_rh_gestion_par_l_api(monde):
    org, h = monde["org"], monde["awa"]
    base = f"/v1/entreprises/{org}"
    s = client.post(f"{base}/rh/salaries", headers=h, json={"matricule": "A01", "nom": "Kone Awa", "date_embauche": "2025-02-01", "salaire_base": 400000, "indemnite_transport": 20000})
    assert s.status_code == 201
    assert client.post(f"{base}/rh/salaries", headers=h, json={"matricule": "A01", "nom": "Doublon", "date_embauche": "2025-02-01", "salaire_base": 1}).status_code == 422
    assert client.post(f"{base}/rh/salaries", headers=h, json={"matricule": "A02", "nom": "Neg", "date_embauche": "2025-02-01", "salaire_base": -5}).status_code == 422
    assert client.patch(f"{base}/rh/salaries/A01", headers=h, json={"emploi": "Caissiere", "salaire_base": 420000}).status_code == 200
    assert client.patch(f"{base}/rh/salaries/A99", headers=h, json={"emploi": "X"}).status_code == 422
    liste = client.get(f"{base}/rh/salaries?au=2026-03-01", headers=h).json()
    assert liste[0]["matricule"] == "A01" and liste[0]["salaire_base"] == 420000
    assert client.get(f"{base}/rh/salaries/A01?au=2026-03-01", headers=h).json()["emploi"] == "Caissiere"
    assert client.get(f"{base}/rh/salaries/A99?au=2026-03-01", headers=h).status_code == 404
    assert client.get(f"{base}/rh/salaries?au=2026-03-01", headers=monde["bakary"]).status_code == 404

    assert client.get(f"{base}/rh/paie/2026/3/reglements", headers=h).status_code == 404
    p = client.post(f"{base}/paie/2026/3", headers=h, json={"primes": {}})
    assert p.status_code == 201
    net = p.json()["net_a_payer"]
    r = client.get(f"{base}/rh/paie/2026/3/reglements", headers=h).json()
    assert {e["element"]: e["reste"] for e in r}["salaires"] == net
    ok = client.post(f"{base}/rh/paie/2026/3/reglements", headers=h, json={"date": "2026-03-31", "elements": ["salaires"], "mode": "banque"})
    assert ok.status_code == 201 and ok.json()["montant"] == net
    assert client.post(f"{base}/rh/paie/2026/3/reglements", headers=h, json={"date": "2026-03-31", "elements": ["salaires"]}).status_code == 422
    assert client.post(f"{base}/rh/paie/2026/3/reglements", headers=h, json={"date": "2026-03-31", "elements": ["autre"]}).status_code == 422
    assert client.get(f"{base}/rh/controle/2026", headers=h).json()["concordant"] is True
    sy = client.get(f"{base}/rh/synthese?au=2026-03-31", headers=h).json()
    assert sy["effectif"] == len(liste) and sy["mois"][0]["salaries"] == len(liste)
    tous = client.get(f"{base}/rh/conges", headers=h).json()
    assert all({"matricule", "nom", "statut", "jours"} <= set(c) for c in tous)
    assert all(c["statut"] == "approuve" for c in client.get(f"{base}/rh/conges?statut=approuve", headers=h).json())
    assert client.get(f"{base}/rh/conges?statut=nimporte", headers=h).status_code == 422
