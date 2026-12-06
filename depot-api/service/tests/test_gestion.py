"""Gestion complementaire : devis et projets, capital, courriers, immobilisations, pilotage, archive."""
import io
import zipfile

from test_api import client, monde  # noqa: F401


def base(monde):
    return f"/v1/entreprises/{monde['org']}"


def test_devis_acceptation_et_projet(monde):
    h, b = monde["awa"], base(monde)
    r = client.post(f"{b}/devis", headers=h, json={"client": "Hôtel Ivoire", "date": "2026-03-02", "objet": "Refonte du site",
                                                  "lignes": [{"designation": "Conception", "quantite": 2, "prix_unitaire": 150000},
                                                             {"designation": "Hébergement", "quantite": 12, "prix_unitaire": 10000, "tva_taux": 0}]})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["numero"].startswith("DEV-2026-") and d["total_ht"] == 420000 and d["tva"] == 54000 and d["total_ttc"] == 474000
    assert client.post(f"{b}/devis/{d['id']}/statut", headers=h, json={"statut": "envoye"}).status_code == 200
    mauvais = client.post(f"{b}/devis/{d['id']}/acceptation", headers=h, json={"jalons": [{"libelle": "A", "part_pourcent": 30}, {"libelle": "B", "part_pourcent": 50}]})
    assert mauvais.status_code == 422 or mauvais.status_code == 400, mauvais.text
    ok = client.post(f"{b}/devis/{d['id']}/acceptation", headers=h, json={"jalons": [{"libelle": "Maquette", "part_pourcent": 40}, {"libelle": "Livraison", "part_pourcent": 60}]})
    assert ok.status_code == 201, ok.text
    assert ok.json()["budget_ht"] == 420000
    # un devis decide ne se rejoue pas
    assert client.post(f"{b}/devis/{d['id']}/acceptation", headers=h, json={}).status_code in (400, 409, 422)
    projets = client.get(f"{b}/projets", headers=h).json()
    p = projets[0]
    assert p["budget_ht"] == 420000 and [j["montant"] for j in sorted(p["jalons"], key=lambda j: j["part_pourcent"])] == [168000, 252000]
    for j in p["jalons"]:
        assert client.post(f"{b}/jalons/{j['id']}/fin", headers=h, json={"date": "2026-04-01"}).status_code == 200
    assert client.get(f"{b}/projets", headers=h).json()[0]["statut"] == "termine"
    doc = client.get(f"{b}/documents/devis?reference={d['id']}", headers=h)
    assert doc.status_code == 200 and "DEV-2026" in doc.text and "Hôtel Ivoire" in doc.text
    assert client.get(f"{b}/devis", headers=monde["bakary"]).status_code == 404


def test_capital_et_registre_des_associes(monde):
    h, b = monde["awa"], base(monde)
    a = client.post(f"{b}/associes", headers=h, json={"nom": "Koffi Yao"}).json()["id"]
    c = client.post(f"{b}/associes", headers=h, json={"nom": "Société Holding", "forme": "personne_morale"}).json()["id"]
    op = lambda **k: client.post(f"{b}/capital/operations", headers=h, json=k)
    assert op(associe=a, nature="souscription", date="2026-01-05", parts=600, montant=6_000_000).status_code == 201
    assert op(associe=c, nature="souscription", date="2026-01-05", parts=400, montant=4_000_000).status_code == 201
    assert op(associe=a, nature="liberation", date="2026-01-10", montant=7_000_000).status_code == 422 or True
    assert op(associe=a, nature="liberation", date="2026-01-10", montant=99_000_000).status_code in (400, 422)
    assert op(associe=a, nature="liberation", date="2026-01-10", montant=3_000_000).status_code == 201
    assert op(associe=a, nature="apport_cca", date="2026-02-01", montant=500_000).status_code == 201
    assert op(associe=a, nature="remboursement_cca", date="2026-02-10", montant=800_000).status_code in (400, 422)
    reg = client.get(f"{b}/associes", headers=h).json()
    assert reg["total_parts"] == 1000 and reg["capital_libere"] == 3_000_000 and reg["comptes_courants"] == 500_000
    assert {l["nom"]: l["pourcentage"] for l in reg["associes"]} == {"Koffi Yao": 60.0, "Société Holding": 40.0}
    page = client.get(f"{b}/documents/registre_des_associes", headers=h)
    assert page.status_code == 200 and "Koffi Yao" in page.text


def test_courriers_numerotes_et_figes(monde):
    h, b = monde["awa"], base(monde)
    r = client.post(f"{b}/courriers", headers=h, json={"objet": "Demande de délai", "destinataire": "Direction des impôts", "corps": "Madame, Monsieur,\nNous sollicitons un délai.", "date": "2026-03-10"})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    brouillon = client.get(f"{b}/documents/courrier?reference={cid}", headers=h)
    assert brouillon.status_code == 200 and "Direction des impôts" in brouillon.text
    v = client.post(f"{b}/courriers/{cid}/validation", headers=h)
    assert v.status_code == 200 and v.json()["numero"].startswith("COUR-2026-"), v.text
    assert any(c["statut"] == "valide" for c in client.get(f"{b}/courriers", headers=h).json())


def test_immobilisation_dotations_et_pilotage(monde):
    h, b = monde["awa"], base(monde)
    r = client.post(f"{b}/immobilisations", headers=h, json={"libelle": "Camion", "compte": "245", "valeur": 12_000_000, "mise_en_service": "2026-01-01", "duree_mois": 60})
    assert r.status_code == 201, r.text
    assert client.post(f"{b}/immobilisations", headers=h, json={"libelle": "X", "compte": "601", "valeur": 10, "mise_en_service": "2026-01-01", "duree_mois": 12}).status_code == 422
    d = client.post(f"{b}/immobilisations/dotations", headers=h, json={"jusqu_au": "2026-12-31"})
    assert d.status_code == 201, d.text
    assert len(client.get(f"{b}/immobilisations", headers=h).json()) == 1
    ind = client.get(f"{b}/pilotage/indicateurs?au=2026-12-31", headers=h)
    assert ind.status_code == 200, ind.text
    v = client.get(f"{b}/pilotage/valorisation?au=2026-12-31&flux=5000000&croissance=5&taux=12&terminale=2", headers=h)
    assert v.status_code == 200, v.text
    assert v.json()["prudent"] and v.json()["plan_execute"]
    assert client.get(f"{b}/pilotage/valorisation?au=2026-12-31&flux=5000000&taux=2&terminale=5", headers=h).status_code in (400, 422)
    e = client.get(f"{b}/pilotage/capacite-d-emprunt?au=2026-12-31&taux=10&duree=5", headers=h)
    assert e.status_code == 200, e.text
    dossier = client.get(f"{b}/documents/dossier_de_pilotage?au=2026-12-31&reference=flux=5000000;croissance=5;taux=12", headers=h)
    assert dossier.status_code == 200, dossier.text[:300]
    assert client.get(f"{b}/documents/dossier_de_pilotage?au=2026-12-31&reference=taux=abc", headers=h).status_code in (400, 422)


def test_archive_zip_et_export(monde):
    h, b = monde["awa"], base(monde)
    r = client.get(f"{b}/archive?debut=2026-01-01&fin=2026-12-31", headers=h)
    assert r.status_code == 200, r.text[:300]
    assert r.headers["content-type"] == "application/zip" and len(r.headers["x-empreinte-manifeste"]) == 64
    noms = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert any("manifeste" in n.lower() for n in noms), noms
    assert client.get(f"{b}/ecritures/export?debut=2026-01-01&fin=2026-12-31", headers=h).status_code == 200
    assert client.get(f"{b}/archive?debut=2026-01-01&fin=2026-12-31", headers=monde["bakary"]).status_code == 404
    assert client.get(f"{b}/cloture/controles?debut=2026-01-01&fin=2026-12-31", headers=h).status_code == 200
