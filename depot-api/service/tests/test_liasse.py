"""Etats financiers au modele SYSCOHADA sur un exercice dont chaque poste est calcule a la main."""
import os
from datetime import date

import psycopg
import pytest

from compta.cloture import cloturer_exercice
from compta.liasse import bilan_officiel, compte_de_resultat_officiel, liasse, tableau_des_flux

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
UTILISATEUR = "00000000-0000-0000-0000-0000000000d1"

OPERATIONS = [
    ("AN", "2026-01-01", "A-nouveaux", [("521", 1000000, 0), ("244", 600000, 0), ("284", 0, 200000), ("31", 300000, 0), ("411", 400000, 0),
                                        ("401", 0, 500000), ("101", 0, 1000000), ("131", 0, 300000), ("162", 0, 300000)]),
    ("VTE", "2026-02-01", "Ventes de l'annee", [("411", 2000000, 0), ("701", 0, 2000000)]),
    ("BQ1", "2026-03-01", "Encaissements clients", [("521", 1900000, 0), ("411", 0, 1900000)]),
    ("ACH", "2026-03-05", "Achats de l'annee", [("601", 1200000, 0), ("401", 0, 1200000)]),
    ("BQ1", "2026-04-01", "Paiements fournisseurs", [("401", 1300000, 0), ("521", 0, 1300000)]),
    ("BQ1", "2026-04-30", "Salaires", [("661", 300000, 0), ("521", 0, 300000)]),
    ("BQ1", "2026-05-10", "Achat de materiel", [("244", 400000, 0), ("521", 0, 400000)]),
    ("OD", "2026-06-15", "Sortie du materiel cede", [("284", 60000, 0), ("81", 40000, 0), ("244", 0, 100000)]),
    ("BQ1", "2026-06-15", "Prix de cession", [("521", 70000, 0), ("82", 0, 70000)]),
    ("OD", "2026-06-30", "Affectation du resultat 2025", [("131", 300000, 0), ("118", 0, 100000), ("465", 0, 200000)]),
    ("BQ1", "2026-07-05", "Paiement des dividendes", [("465", 200000, 0), ("521", 0, 200000)]),
    ("BQ1", "2026-08-01", "Nouvel emprunt", [("521", 500000, 0), ("162", 0, 500000)]),
    ("BQ1", "2026-09-01", "Augmentation de capital", [("521", 250000, 0), ("101", 0, 250000)]),
    ("BQ1", "2026-12-01", "Echeance d'emprunt", [("162", 100000, 0), ("671", 30000, 0), ("521", 0, 130000)]),
    ("OD", "2026-12-31", "Dotation aux amortissements", [("681", 150000, 0), ("284", 0, 150000)]),
    ("OD", "2026-12-31", "Variation du stock de marchandises", [("31", 50000, 0), ("6031", 0, 50000)]),
]
FIN = date(2026, 12, 31)


def ecrire(conn, org, journal, jour, libelle, lignes):
    periode = conn.execute("select id from periodes where organisation_id = %s limit 1", (org,)).fetchone()[0]
    jid = conn.execute("select id from journaux where organisation_id = %s and code = %s", (org, journal)).fetchone()[0]
    eid = conn.execute("insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle) values (%s, %s, %s, %s, %s) returning id",
                       (org, jid, periode, jour, libelle)).fetchone()[0]
    for compte, debit, credit in lignes:
        cid = conn.execute("select id from comptes where organisation_id = %s and numero = %s", (org, compte)).fetchone()[0]
        conn.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values (%s, %s, %s, %s, %s)", (org, eid, cid, debit, credit))
    conn.execute("update ecritures set statut = 'validee' where id = %s", (eid,))


@pytest.fixture()
def exercice():
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (UTILISATEUR,))
        conn.execute("set role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (UTILISATEUR,))
        org = str(conn.execute("select creer_organisation('Liasse Test', '4444444N', 'SA', 'reel_normal', 'entreprise', date '2026-01-01')").fetchone()[0])
        for op in OPERATIONS:
            ecrire(conn, org, *op)
        yield conn, org


def par_ref(lignes, cle="montant"):
    return {l["ref"]: l[cle] for l in lignes if l[cle]}


def test_bilan(exercice):
    conn, org = exercice
    b = bilan_officiel(conn, org, FIN)
    actif = {l["ref"]: (l["brut"], l["amort"], l["net"]) for l in b["actif"] if l["brut"] or l["amort"]}
    assert actif == {
        "AM": (900000, 290000, 610000), "AI": (900000, 290000, 610000), "AZ": (900000, 290000, 610000),
        "BB": (350000, 0, 350000), "BI": (500000, 0, 500000), "BG": (500000, 0, 500000), "BK": (850000, 0, 850000),
        "BS": (1390000, 0, 1390000), "BT": (1390000, 0, 1390000), "BZ": (3140000, 290000, 2850000)}
    assert par_ref(b["passif"]) == {"CA": 1250000, "CG": 100000, "CJ": 400000, "CP": 1750000, "DA": 700000, "DD": 700000,
                                    "DF": 2450000, "DJ": 400000, "DP": 400000, "DZ": 2850000}
    assert [l["ref"] for l in b["actif"]][:5] == ["AE", "AF", "AG", "AH", "AD"] and b["actif"][-1]["ref"] == "BZ"


def test_compte_de_resultat(exercice):
    conn, org = exercice
    cr = compte_de_resultat_officiel(conn, org, date(2026, 1, 1), FIN)
    assert par_ref(cr["lignes"]) == {
        "TA": 2000000, "RA": -1200000, "RB": 50000, "XA": 850000, "XB": 2000000, "XC": 850000, "RK": -300000, "XD": 550000,
        "RL": -150000, "XE": 400000, "RM": -30000, "XF": -30000, "XG": 370000, "TN": 70000, "RO": -40000, "XH": 30000, "XI": 400000}


def test_tableau_des_flux(exercice):
    conn, org = exercice
    tft = tableau_des_flux(conn, org, FIN)
    assert par_ref(tft["lignes"]) == {
        "ZA": 1000000, "FA": 520000, "FC": -50000, "FD": -100000, "FE": -100000, "ZB": 270000,
        "FG": -400000, "FI": 70000, "ZC": -330000,
        "FK": 250000, "FN": -200000, "ZD": 50000, "FO": 500000, "FQ": -100000, "ZE": 400000, "ZF": 450000,
        "ZG": 390000, "ZH": 1390000}


def test_compte_sans_poste_signale(exercice):
    conn, org = exercice
    conn.execute("insert into comptes (organisation_id, numero, libelle) values (%s, '699', 'Compte hors modele')", (org,))
    ecrire(conn, org, "OD", "2026-12-31", "Charge inclassable", [("699", 1000, 0), ("521", 0, 1000)])
    with pytest.raises(ValueError, match="699"):
        compte_de_resultat_officiel(conn, org, date(2026, 1, 1), FIN)


def test_exercice_suivant_avec_colonne_n_1(exercice):
    conn, org = exercice
    assert set(liasse(conn, org, FIN)) == {"bilan", "compte_de_resultat", "tableau_des_flux"}
    cloturer_exercice(conn, org, FIN)
    ecrire(conn, org, "VTE", "2027-01-20", "Vente", [("411", 300000, 0), ("701", 0, 300000)])
    ecrire(conn, org, "BQ1", "2027-02-10", "Decouvert pour payer un fournisseur", [("401", 400000, 0), ("521", 0, 400000)])
    etats = liasse(conn, org, date(2027, 12, 31))
    passif = {l["ref"]: (l["montant"], l["montant_n1"]) for l in etats["bilan"]["passif"]}
    assert passif["CJ"] == (700000, 400000)      # resultat 2026 non encore affecte et resultat 2027
    assert passif["DZ"] == (2750000, 2850000) and passif["DJ"] == (0, 400000)
    actif = {l["ref"]: (l["net"], l["net_n1"]) for l in etats["bilan"]["actif"]}
    assert actif["BI"] == (800000, 500000) and actif["BS"] == (990000, 1390000)
    cr = {l["ref"]: (l["montant"], l["montant_n1"]) for l in etats["compte_de_resultat"]["lignes"]}
    assert cr["XI"] == (300000, 400000) and cr["TA"] == (300000, 2000000)
    tft = par_ref(etats["tableau_des_flux"]["lignes"])
    assert tft == {"ZA": 1390000, "FA": 300000, "FD": -300000, "FE": -400000, "ZB": -400000, "ZG": -400000, "ZH": 990000}
