"""Declaration de TVA sur trois mois d'activite calcules a la main."""
import os
from datetime import date

import psycopg
import pytest

from compta.etats import balance, bilan
from compta.fiscalite import declaration_tva, justification, liquider_tva

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
UTILISATEUR = "00000000-0000-0000-0000-0000000000f4"

OPERATIONS = [
    ("BQ1", "2026-01-05", "Apport en capital", [("521", 2000000, 0), ("101", 0, 2000000)]),
    # Janvier : gros achat, petite vente -> credit de TVA
    ("ACH", "2026-01-10", "Achat de marchandises", [("601", 1000000, 0), ("4452", 180000, 0), ("401", 0, 1180000)]),
    ("VTE", "2026-01-25", "Vente", [("411", 590000, 0), ("701", 0, 500000), ("4431", 0, 90000)]),
    # Fevrier : vente plus forte, un service et une immobilisation
    ("VTE", "2026-02-12", "Vente", [("411", 1416000, 0), ("701", 0, 1200000), ("4431", 0, 216000)]),
    ("ACH", "2026-02-15", "Honoraires", [("632", 100000, 0), ("4454", 18000, 0), ("401", 0, 118000)]),
    ("ACH", "2026-02-20", "Ordinateur", [("244", 300000, 0), ("4451", 54000, 0), ("481", 0, 354000)]),
    # Mars : un avoir sur vente
    ("VTE", "2026-03-05", "Vente", [("411", 236000, 0), ("701", 0, 200000), ("4431", 0, 36000)]),
    ("VTE", "2026-03-18", "Avoir client", [("701", 50000, 0), ("4431", 9000, 0), ("411", 0, 59000)]),
]


@pytest.fixture()
def exercice():
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (UTILISATEUR,))
        conn.execute("set role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (UTILISATEUR,))
        org = str(conn.execute("select creer_organisation('TVA Test', '4444444F', 'SARL', 'reel_normal', 'entreprise', date '2026-01-01')").fetchone()[0])
        periode = conn.execute("select id from periodes where organisation_id = %s limit 1", (org,)).fetchone()[0]
        for journal, jour, libelle, lignes in OPERATIONS:
            jid = conn.execute("select id from journaux where organisation_id = %s and code = %s", (org, journal)).fetchone()[0]
            eid = conn.execute(
                "insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle) values (%s, %s, %s, %s, %s) returning id",
                (org, jid, periode, jour, libelle)).fetchone()[0]
            for compte, debit, credit in lignes:
                cid = conn.execute("select id from comptes where organisation_id = %s and numero = %s", (org, compte)).fetchone()[0]
                conn.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values (%s, %s, %s, %s, %s)",
                             (org, eid, cid, debit, credit))
            conn.execute("update ecritures set statut = 'validee' where id = %s", (eid,))
        yield conn, org


JAN = (date(2026, 1, 1), date(2026, 1, 31))
FEV = (date(2026, 2, 1), date(2026, 2, 28))
MAR = (date(2026, 3, 1), date(2026, 3, 31))


def test_mois_en_credit(exercice):
    conn, org = exercice
    d = declaration_tva(conn, org, *JAN)
    assert (d.chiffre_affaires_ht, d.tva_facturee, d.total_recuperable) == (500000, 90000, 180000)
    assert d.tva_a_payer == 0 and d.credit_a_reporter == 90000


def test_credit_reporte_puis_tva_a_payer(exercice):
    conn, org = exercice
    liquider_tva(conn, org, *JAN)
    d = declaration_tva(conn, org, *FEV)
    assert d.credit_anterieur == 90000
    assert d.tva_recuperable == {"immobilisations": 54000, "achats": 0, "transport": 0, "services_et_autres_charges": 18000}
    assert d.tva_a_payer == 216000 - 72000 - 90000 == 54000


def test_avoir_reduit_la_tva_facturee(exercice):
    conn, org = exercice
    liquider_tva(conn, org, *JAN)
    liquider_tva(conn, org, *FEV)
    d = declaration_tva(conn, org, *MAR)
    assert d.chiffre_affaires_ht == 150000 and d.tva_facturee == 27000
    assert d.credit_anterieur == 0 and d.tva_a_payer == 27000


def test_liquidation_solde_les_comptes_de_tva(exercice):
    conn, org = exercice
    for mois in (JAN, FEV, MAR):
        liquider_tva(conn, org, *mois)
    soldes = {l.compte: l.solde for l in balance(conn, org, date(2026, 1, 1), date(2026, 3, 31))}
    for compte in ("4431", "4451", "4452", "4454", "4449"):
        assert soldes[compte] == 0
    assert soldes["4441"] == -(54000 + 27000)  # dette envers l'Etat
    b = bilan(conn, org, date(2026, 3, 31))
    assert b.total_actif == b.total_passif


def test_double_liquidation_refusee(exercice):
    conn, org = exercice
    liquider_tva(conn, org, *JAN)
    with pytest.raises(ValueError):
        liquider_tva(conn, org, *JAN)


def test_justification_par_piece(exercice):
    conn, org = exercice
    lignes = justification(conn, org, *FEV)
    assert [(l["compte"], l["debit"], l["credit"]) for l in lignes] == [("4431", 0, 216000), ("4454", 18000, 0), ("4451", 54000, 0)]


def test_declaration_enregistree(exercice):
    conn, org = exercice
    d, ecriture = liquider_tva(conn, org, *JAN)
    statut, montants = conn.execute("select statut, montants from declarations where organisation_id = %s", (org,)).fetchone()
    assert statut == "liquidee" and montants["credit_a_reporter"] == 90000


def test_formulaire_officiel_dgi(exercice):
    from compta.fiscalite import formulaire_officiel
    conn, org = exercice
    liquider_tva(conn, org, *JAN)
    f = formulaire_officiel(conn, org, "TVA", *FEV)
    assert f["administration"] == "DGI"
    m = {l["code"]: l["montant"] for l in f["lignes"]}
    assert (m["1.1"], m["1.8"], m["2.1"], m["2.4"], m["4.1"]) == (1200000, 1200000, 1200000, 216000, 216000)
    assert (m["5.1"], m["5.2"], m["5.3"], m["6.1"], m["6.2"]) == (72000, 90000, 162000, 54000, 0)
    assert [l["code"] for l in f["lignes"]][:3] == ["1.1", "1.2", "1.3"] and "1.2" in f["a_completer"]
    with pytest.raises(ValueError):
        formulaire_officiel(conn, org, "ITS", *FEV)
