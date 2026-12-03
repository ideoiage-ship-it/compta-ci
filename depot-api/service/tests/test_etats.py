"""Etats financiers sur un petit exercice dont tous les chiffres sont calcules a la main."""
import os
from datetime import date

import psycopg
import pytest

from compta.etats import balance, bilan, compte_de_resultat, imprimer

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
UTILISATEUR = "00000000-0000-0000-0000-0000000000f2"

# (journal, date, libelle, [(compte, debit, credit), ...])
OPERATIONS = [
    ("BQ1", "2026-01-05", "Apport en capital", [("521", 1000000, 0), ("101", 0, 1000000)]),
    ("ACH", "2026-01-12", "Achat de marchandises", [("601", 400000, 0), ("4452", 72000, 0), ("401", 0, 472000)]),
    ("VTE", "2026-02-03", "Vente de marchandises", [("411", 826000, 0), ("701", 0, 700000), ("4431", 0, 126000)]),
    ("PAI", "2026-02-28", "Salaires de fevrier", [("661", 100000, 0), ("422", 0, 100000)]),
    ("BQ1", "2026-03-02", "Paiement fournisseur", [("401", 472000, 0), ("521", 0, 472000)]),
    ("ACH", "2026-03-10", "Achat de materiel", [("244", 200000, 0), ("4451", 36000, 0), ("481", 0, 236000)]),
    ("OD", "2026-03-31", "Dotation aux amortissements", [("681", 20000, 0), ("284", 0, 20000)]),
    ("OD", "2026-03-31", "Stock final de marchandises", [("31", 50000, 0), ("6031", 0, 50000)]),
]


@pytest.fixture()
def exercice():
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (UTILISATEUR,))
        conn.execute("set role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (UTILISATEUR,))
        org = str(conn.execute("select creer_organisation('Negoce Test', '3333333D', 'SARL', 'reel_normal', 'entreprise', date '2026-01-01')").fetchone()[0])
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


def test_balance_equilibree(exercice):
    conn, org = exercice
    bal = balance(conn, org, date(2026, 1, 1), date(2026, 3, 31))
    assert sum(l.debit for l in bal) == sum(l.credit for l in bal) == 3176000
    assert {l.compte: l.solde for l in bal}["521"] == 528000


def test_compte_de_resultat(exercice):
    conn, org = exercice
    cr = compte_de_resultat(conn, org, date(2026, 1, 1), date(2026, 3, 31))
    assert cr.chiffre_affaires == 700000
    assert cr.marge_commerciale == 350000  # 700 000 - (400 000 - 50 000 de stock final)
    assert cr.valeur_ajoutee == 350000
    assert cr.excedent_brut_exploitation == 250000  # moins 100 000 de salaires
    assert cr.resultat_exploitation == 230000  # moins 20 000 d'amortissement
    assert cr.resultat_net == 230000


def test_resultat_par_periode(exercice):
    conn, org = exercice
    janvier = compte_de_resultat(conn, org, date(2026, 1, 1), date(2026, 1, 31))
    assert janvier.resultat_net == -400000  # achat sans vente ni stock constate
    fevrier = compte_de_resultat(conn, org, date(2026, 2, 1), date(2026, 2, 28))
    assert fevrier.resultat_net == 600000


def test_bilan(exercice):
    conn, org = exercice
    b = bilan(conn, org, date(2026, 3, 31))
    assert b.immobilisations_nettes == 180000
    assert b.stocks == 50000
    assert b.creances == 934000  # client 826 000, TVA recuperable 72 000 et 36 000
    assert b.tresorerie_actif == 528000
    assert b.capitaux_propres_hors_resultat == 1000000
    assert b.resultat_net == 230000
    assert b.passif_circulant == 462000  # personnel 100 000, fournisseur d'investissement 236 000, TVA facturee 126 000
    assert b.total_actif == b.total_passif == 1692000


def test_bilan_a_une_date_intermediaire(exercice):
    conn, org = exercice
    b = bilan(conn, org, date(2026, 1, 31))
    assert b.total_actif == b.total_passif
    assert b.resultat_net == -400000


def test_brouillons_exclus(exercice):
    conn, org = exercice
    periode = conn.execute("select id from periodes where organisation_id = %s limit 1", (org,)).fetchone()[0]
    jid = conn.execute("select id from journaux where organisation_id = %s and code = 'OD'", (org,)).fetchone()[0]
    conn.execute("insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle) values (%s, %s, %s, '2026-03-15', 'Brouillon')",
                 (org, jid, periode))
    assert bilan(conn, org, date(2026, 3, 31)).total_actif == 1692000


def test_rendu_texte(exercice):
    conn, org = exercice
    texte = imprimer(compte_de_resultat(conn, org, date(2026, 1, 1), date(2026, 3, 31)), bilan(conn, org, date(2026, 3, 31)))
    assert "230 000" in texte and "1 692 000" in texte
    print("\n" + texte)
