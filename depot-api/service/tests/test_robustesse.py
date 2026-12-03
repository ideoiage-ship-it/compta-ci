"""Fonctions ajoutees a partir des retours d'utilisateurs de QuickBooks et de Sage."""
import json
import os
from datetime import date

import psycopg
import pytest

from compta.etats import balance, bilan
from compta.outils import (controles_avant_cloture, exporter_ecritures_csv, generer_recurrentes,
                           importer_ecritures_csv, valider_en_lot)
from compta.tresorerie import annuler_rapprochement, importer_releve, rapprocher

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
UTILISATEUR = "00000000-0000-0000-0000-0000000000f5"
AUDITEUR = "00000000-0000-0000-0000-0000000000f6"

OPERATIONS = [
    ("BQ1", "2026-01-05", "Apport en capital", "", [("521", 2000000, 0), ("101", 0, 2000000)]),
    ("ACH", "2026-01-10", "Achat SIVOP", "F-12", [("601", 400000, 0), ("4452", 72000, 0), ("401", 0, 472000)]),
    ("BQ1", "2026-01-14", "Paiement SIVOP par cheque", "CHQ-001", [("401", 472000, 0), ("521", 0, 472000)]),
    ("VTE", "2026-01-20", "Vente Bassam Market", "V-01", [("411", 590000, 0), ("701", 0, 500000), ("4431", 0, 90000)]),
    ("BQ1", "2026-01-27", "Encaissement Bassam Market", "", [("521", 590000, 0), ("411", 0, 590000)]),
    ("BQ1", "2026-01-30", "Cheque loyer emis", "CHQ-002", [("622", 100000, 0), ("521", 0, 100000)]),
]
RELEVE = """date;libelle;montant;reference
2026-01-05;VIREMENT APPORT;2000000;VIR1
2026-01-16;CHEQUE 001;-472000;CHQ-001
2026-01-28;REMISE BASSAM;590000;REM7
2026-01-31;FRAIS DE TENUE DE COMPTE;-5000;FR01
"""


def ecrire(conn, org, journal, jour, libelle, piece, lignes, valider=True):
    periode = conn.execute("select id from periodes where organisation_id = %s limit 1", (org,)).fetchone()[0]
    jid = conn.execute("select id from journaux where organisation_id = %s and code = %s", (org, journal)).fetchone()[0]
    eid = conn.execute(
        "insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle, numero_piece) values (%s, %s, %s, %s, %s, %s) returning id",
        (org, jid, periode, jour, libelle, piece or None)).fetchone()[0]
    for compte, debit, credit in lignes:
        cid = conn.execute("select id from comptes where organisation_id = %s and numero = %s", (org, compte)).fetchone()[0]
        conn.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values (%s, %s, %s, %s, %s)", (org, eid, cid, debit, credit))
    if valider:
        conn.execute("update ecritures set statut = 'validee' where id = %s", (eid,))
    return str(eid)


@pytest.fixture()
def base():
    with psycopg.connect(DSN, autocommit=True) as conn:
        for u in (UTILISATEUR, AUDITEUR):
            conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (u,))
        conn.execute("set role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (UTILISATEUR,))
        org = str(conn.execute("select creer_organisation('Robustesse Test', '6666666G', 'SARL', 'reel_normal', 'entreprise', date '2026-01-01')").fetchone()[0])
        ids = [ecrire(conn, org, *op) for op in OPERATIONS]
        yield conn, org, ids


# ------------------------------------------------------------------ Rapprochement bancaire
def test_rapprochement_explique_l_ecart(base):
    conn, org, _ = base
    assert importer_releve(conn, org, "521", RELEVE) == {"importees": 4, "deja_presentes": 0}
    assert importer_releve(conn, org, "521", RELEVE) == {"importees": 0, "deja_presentes": 4}  # reimport sans doublon

    # Solde du releve : 2 000 000 - 472 000 + 590 000 - 5 000
    r = rapprocher(conn, org, "521", date(2026, 1, 31), 2113000)
    assert r.rapprochees == 3
    assert [x["libelle"] for x in r.releve_sans_ecriture] == ["FRAIS DE TENUE DE COMPTE"]
    assert [x["libelle"] for x in r.ecritures_sans_releve] == ["Cheque loyer emis"]  # pas encore debite par la banque
    assert r.solde_comptable == 2018000
    assert r.ecart == 0 and r.statut == "valide"  # tout l'ecart est explique par les deux suspens


def test_solde_de_releve_faux_detecte(base):
    conn, org, _ = base
    importer_releve(conn, org, "521", RELEVE)
    r = rapprocher(conn, org, "521", date(2026, 1, 31), 2100000)
    assert r.ecart == -13000 and r.statut == "ouvert"


def test_annulation_du_rapprochement_en_bloc(base):
    conn, org, _ = base
    importer_releve(conn, org, "521", RELEVE)
    avant = {l.compte: (l.debit, l.credit) for l in balance(conn, org, date(2026, 1, 1), date(2026, 1, 31))}
    r = rapprocher(conn, org, "521", date(2026, 1, 31), 2113000)
    assert annuler_rapprochement(conn, org, r.id) == 3
    assert conn.execute("select count(*) from transactions_bancaires where organisation_id = %s and rapprochement_id is not null", (org,)).fetchone()[0] == 0
    assert conn.execute("select count(*) from lignes_ecriture where organisation_id = %s and rapprochement_id is not null", (org,)).fetchone()[0] == 0
    apres = {l.compte: (l.debit, l.credit) for l in balance(conn, org, date(2026, 1, 1), date(2026, 1, 31))}
    assert avant == apres  # aucune ecriture touchee
    assert rapprocher(conn, org, "521", date(2026, 1, 31), 2113000).rapprochees == 3  # on peut recommencer
    with pytest.raises(ValueError):
        annuler_rapprochement(conn, org, r.id)


def test_pointage_n_ouvre_pas_la_modification_des_montants(base):
    conn, org, ids = base
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("update lignes_ecriture set debit = debit + 1 where ecriture_id = %s and debit > 0", (ids[0],))


# ------------------------------------------------------------------ Recherche et historique
def test_recherche(base):
    conn, org, ids = base
    def chercher(**k):
        args = [org, k.get("texte"), k.get("montant"), k.get("debut"), k.get("fin")]
        return [r[4] for r in conn.execute("select * from rechercher_ecritures(%s, %s, %s, %s, %s)", args)]
    assert chercher(texte="sivop") == ["Paiement SIVOP par cheque", "Achat SIVOP"]
    assert chercher(montant=590000) == ["Encaissement Bassam Market", "Vente Bassam Market"]
    assert chercher(texte="CHQ-002") == ["Cheque loyer emis"]
    assert chercher(texte="622") == ["Cheque loyer emis"]  # par numero de compte
    assert chercher(texte="sivop", debut=date(2026, 1, 12)) == ["Paiement SIVOP par cheque"]


def test_historique_et_role_auditeur(base):
    conn, org, ids = base
    h = conn.execute("select action, nom_table from historique_ecriture(%s)", (ids[1],)).fetchall()
    assert ("INSERT", "ecritures") in h and ("UPDATE", "ecritures") in h and len([x for x in h if x[1] == "lignes_ecriture"]) == 3

    conn.execute("insert into membres (organisation_id, utilisateur_id, role) values (%s, %s, 'auditeur')", (org, AUDITEUR))
    conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (AUDITEUR,))
    assert conn.execute("select count(*) from grand_livre where organisation_id = %s", (org,)).fetchone()[0] > 0
    assert conn.execute("select count(*) from journal_audit where organisation_id = %s", (org,)).fetchone()[0] > 0
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        ecrire(conn, org, "OD", "2026-01-31", "Tentative", "", [("601", 1, 0), ("401", 0, 1)])
    assert conn.execute("update comptes set libelle = 'x' where organisation_id = %s", (org,)).rowcount == 0


# ------------------------------------------------------------------ Import, export, lot
def test_export_puis_import_redonne_la_meme_comptabilite(base):
    conn, org, _ = base
    fichier = exporter_ecritures_csv(conn, org, date(2026, 1, 1), date(2026, 12, 31))
    assert fichier.splitlines()[0] == "date;journal;piece;libelle;compte;debit;credit" and len(fichier.splitlines()) == 15

    autre = str(conn.execute("select creer_organisation('Reprise Test', null, 'SARL', 'reel_normal', 'entreprise', date '2026-01-01')").fetchone()[0])
    assert importer_ecritures_csv(conn, autre, fichier) == {"ecritures": 6, "lignes": 14, "statut": "validee"}
    soldes = lambda o: {l.compte: l.solde for l in balance(conn, o, date(2026, 1, 1), date(2026, 12, 31))}
    assert soldes(org) == soldes(autre)
    assert bilan(conn, autre, date(2026, 1, 31)).total_actif == bilan(conn, org, date(2026, 1, 31)).total_actif


def test_import_refuse_en_bloc_si_un_defaut(base):
    conn, org, _ = base
    mauvais = """date;journal;piece;libelle;compte;debit;credit
2026-02-01;OD;A1;Correcte;601;1000;0
2026-02-01;OD;A1;Correcte;401;0;1000
2026-02-02;OD;A2;Desequilibree;601;500;0
2026-02-02;OD;A2;Desequilibree;401;0;400
2026-02-03;OD;A3;Compte inconnu;999999;10;0
2026-02-03;OD;A3;Compte inconnu;401;0;10
"""
    avant = conn.execute("select count(*) from ecritures where organisation_id = %s", (org,)).fetchone()[0]
    with pytest.raises(ValueError) as e:
        importer_ecritures_csv(conn, org, mauvais)
    assert "desequilibree" in str(e.value) and "999999" in str(e.value)
    assert conn.execute("select count(*) from ecritures where organisation_id = %s", (org,)).fetchone()[0] == avant


def test_validation_en_lot(base):
    conn, org, _ = base
    bon = ecrire(conn, org, "OD", "2026-02-01", "Bon brouillon", "", [("601", 1000, 0), ("401", 0, 1000)], valider=False)
    faux = ecrire(conn, org, "OD", "2026-02-01", "Brouillon faux", "", [("601", 1000, 0), ("401", 0, 900)], valider=False)
    r = valider_en_lot(conn, org, [bon, faux])
    assert r["validees"] == [bon]
    assert r["refusees"][0][0] == faux and "desequilibree" in r["refusees"][0][1]


# ------------------------------------------------------------------ Ecritures recurrentes
def test_ecritures_recurrentes_avec_debut_et_fin(base):
    conn, org, _ = base
    jid = conn.execute("select id from journaux where organisation_id = %s and code = 'OD'", (org,)).fetchone()[0]
    lignes = json.dumps([{"compte": "622", "debit": 100000}, {"compte": "401", "credit": 100000}])
    conn.execute(
        """insert into ecritures_recurrentes (organisation_id, journal_id, libelle, lignes, jour_du_mois, date_debut, date_fin)
           values (%s, %s, 'Loyer du local', %s, 5, '2026-02-01', '2026-04-30')""", (org, jid, lignes))
    assert generer_recurrentes(conn, org, date(2026, 3, 31)) == 2   # fevrier et mars
    assert generer_recurrentes(conn, org, date(2026, 3, 31)) == 0   # jamais deux fois le meme mois
    assert generer_recurrentes(conn, org, date(2026, 12, 31)) == 1  # avril, puis la date de fin arrete la serie
    dates = [r[0].isoformat() for r in conn.execute(
        "select date_ecriture from ecritures where organisation_id = %s and libelle = 'Loyer du local' order by 1", (org,))]
    assert dates == ["2026-02-05", "2026-03-05", "2026-04-05"]


# ------------------------------------------------------------------ Controles avant cloture
def test_controles_avant_cloture(base):
    conn, org, _ = base
    importer_releve(conn, org, "521", RELEVE)
    ecrire(conn, org, "OD", "2026-01-31", "A finir", "", [("601", 1, 0), ("401", 0, 1)], valider=False)
    ecrire(conn, org, "CAI", "2026-01-15", "Sortie de caisse sans fonds", "", [("601", 20000, 0), ("571", 0, 20000)])
    codes = {a["code"]: a["bloquant"] for a in controles_avant_cloture(conn, org, date(2026, 1, 1), date(2026, 1, 31))}
    assert codes == {"brouillons": True, "releve_non_rapproche": True, "tva_non_liquidee": True, "caisse_negative": True}
