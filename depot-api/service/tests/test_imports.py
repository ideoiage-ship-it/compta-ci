"""Reprise de donnees : releves de toutes formes et ecritures venues d'un autre logiciel."""
import io
import os
from datetime import date

import openpyxl
import psycopg
import pytest

from compta.imports import (analyser_date, analyser_montant, convertir_releve, importer_depuis_logiciel, importer_releve_fichier)

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
UTILISATEUR = "00000000-0000-0000-0000-0000000000e1"
COLLEGUE = "00000000-0000-0000-0000-0000000000e2"


def soldes(conn, org):
    return dict(conn.execute(
        """select c.numero, sum(l.debit - l.credit)::bigint from lignes_ecriture l
           join ecritures e on e.id = l.ecriture_id and e.statut = 'validee' join comptes c on c.id = l.compte_id
           where l.organisation_id = %s group by c.numero""", (org,)).fetchall())


@pytest.fixture()
def base():
    with psycopg.connect(DSN, autocommit=True) as conn:
        for u in (UTILISATEUR, COLLEGUE):
            conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (u,))
        conn.execute("set role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (UTILISATEUR,))
        org = str(conn.execute("select creer_organisation('Import Test', '2222222P', 'SARL', 'reel_normal', 'entreprise', date '2026-01-01')").fetchone()[0])
        yield conn, org


def test_montants_et_dates_de_toutes_formes():
    assert [analyser_montant(v) for v in ("1 250 000", "1.250.000", "1,250,000.00", "1 250 000,00", "-25 000", "(25 000)", "25000-",
                                          "12 500 FCFA", "1.250", "1250,50", 1250.4, "", None, "-")] == \
        [1250000, 1250000, 1250000, 1250000, -25000, -25000, -25000, 12500, 1250, 1251, 1250, None, None, None]
    with pytest.raises(ValueError):
        analyser_montant("douze")
    assert [analyser_date(v) for v in ("05/03/2026", "5-3-26", "2026-03-05", "20260305", "05.03.2026 14:32", "5 mars 2026", "05 févr. 2026")] == \
        [date(2026, 3, 5)] * 6 + [date(2026, 2, 5)]
    assert analyser_date("03/05/2026", mois_d_abord=True) == date(2026, 3, 5)
    with pytest.raises(ValueError):
        analyser_date("31/02/2026")


RELEVE_BANQUE = """BANQUE EXEMPLE CI;;;;;
Releve de compte du 01/03/2026 au 31/03/2026;;;;;
Titulaire : IMPORT TEST SARL;;;;;
;;;;;
Date opération;Date valeur;Libellé;Débit;Crédit;Solde
;;SOLDE PRECEDENT;;;1 500 000
02/03/2026;02/03/2026;VIREMENT RECU IVOIRE NEGOCE;;826 000;2 326 000
05/03/2026;04/03/2026;CHEQUE 0012345;472 000;;1 854 000
05/03/2026;05/03/2026;FRAIS DE TENUE DE COMPTE;5 900;;1 848 100
18/03/2026;18/03/2026;RETRAIT GUICHET;800 000;;1 048 100
;;TOTAL DES MOUVEMENTS;1 277 900;826 000;
"""


def test_releve_bancaire_avec_en_tete_et_colonnes_debit_credit(base):
    conn, org = base
    r = convertir_releve(RELEVE_BANQUE, "releve.csv")
    assert r["colonnes"]["date"] == "Date opération" and r["colonnes"]["debit"] == "Débit"
    assert [(o["date"].day, o["montant"]) for o in r["operations"]] == [(2, 826000), (5, -472000), (5, -5900), (18, -800000)]
    assert r["total_entrees"] == 826000 and r["total_sorties"] == 1277900 and r["ruptures_de_solde"] == []
    assert len(r["ignorees"]) == 1 and r["ignorees"][0]["ligne"] == 11      # la ligne de total

    assert importer_releve_fichier(conn, org, "521", RELEVE_BANQUE.encode("cp1252"), "releve.csv")["importees"] == 4
    assert importer_releve_fichier(conn, org, "521", RELEVE_BANQUE, "releve.csv") == {
        "importees": 0, "deja_presentes": 4, "ignorees": r["ignorees"], "ruptures_de_solde": [], "colonnes": r["colonnes"]}


def test_ligne_manquante_reperee_par_le_solde():
    lignes = RELEVE_BANQUE.splitlines()
    del lignes[7]                                   # le cheque disparait du fichier
    assert convertir_releve("\n".join(lignes), "releve.csv")["ruptures_de_solde"] == [8]


def test_releve_de_monnaie_electronique_en_excel_avec_frais_et_correspondance(base):
    conn, org = base
    classeur = openpyxl.Workbook()
    f = classeur.active
    f.append(["Historique des transactions"])
    f.append(["Horodatage", "Type", "Contrepartie", "Valeur", "Frais", "Solde après", "ID transaction"])
    from datetime import datetime
    f.append([datetime(2026, 3, 3, 9, 15), "Paiement reçu", "Client Koffi", 50000, 0, 150000, "T001"])
    f.append([datetime(2026, 3, 3, 16, 40), "Transfert envoyé", "Fournisseur Awa", 30000, 300, 119700, "T002"])
    f.append([datetime(2026, 3, 4, 8, 5), "Retrait", "Agent 4471", 100000, 1000, 18700, "T003"])
    tampon = io.BytesIO()
    classeur.save(tampon)
    with pytest.raises(ValueError, match="En-tete introuvable"):
        convertir_releve(tampon.getvalue(), "historique.xlsx")
    correspondance = {"libelle": "Contrepartie", "montant": "Valeur", "sens": "Type", "sorties": ["Transfert envoyé", "Retrait"]}
    r = importer_releve_fichier(conn, org, "552", tampon.getvalue(), "historique.xlsx", correspondance, profil="Monnaie electronique")
    assert r["importees"] == 5 and r["ruptures_de_solde"] == []
    lignes = conn.execute("select date_operation, libelle, montant, reference from transactions_bancaires where organisation_id = %s order by date_operation, montant desc", (org,)).fetchall()
    assert lignes == [(date(2026, 3, 3), "Client Koffi", 50000, "T001"), (date(2026, 3, 3), "Frais : Fournisseur Awa", -300, "T002"),
                      (date(2026, 3, 3), "Fournisseur Awa", -30000, "T002"), (date(2026, 3, 4), "Frais : Agent 4471", -1000, "T003"),
                      (date(2026, 3, 4), "Agent 4471", -100000, "T003")]
    # Le mois suivant, le nom du profil suffit.
    assert importer_releve_fichier(conn, org, "552", tampon.getvalue(), "historique.xlsx", profil="Monnaie electronique")["deja_presentes"] == 5


FEC = "\n".join("\t".join(l) for l in [
    ["JournalCode", "JournalLib", "EcritureNum", "EcritureDate", "CompteNum", "CompteLib", "CompAuxNum", "CompAuxLib", "PieceRef", "PieceDate", "EcritureLib", "Debit", "Credit"],
    ["AC", "Achats", "1", "20260112", "60110000", "Achats de marchandises", "", "", "FA0045", "20260112", "SIVOP FA0045", "400000,00", "0,00"],
    ["AC", "Achats", "1", "20260112", "44520000", "TVA recuperable", "", "", "FA0045", "20260112", "SIVOP FA0045 TVA", "72000,00", "0,00"],
    ["AC", "Achats", "1", "20260112", "40110000", "Fournisseurs", "SIVOP", "SIVOP", "FA0045", "20260112", "SIVOP FA0045", "0,00", "472000,00"],
    ["VT", "Ventes", "2", "20260203", "41110000", "Clients", "IVNEG", "Ivoire Negoce", "FC0001", "20260203", "Ivoire Negoce FC0001", "826000,00", "0,00"],
    ["VT", "Ventes", "2", "20260203", "70110000", "Ventes de marchandises", "", "", "FC0001", "20260203", "Ventes", "0,00", "700000,00"],
    ["VT", "Ventes", "2", "20260203", "44310000", "TVA facturee", "", "", "FC0001", "20260203", "TVA", "0,00", "126000,00"],
    ["BQ", "Banque", "3", "20260302", "40110000", "Fournisseurs", "SIVOP", "SIVOP", "CHQ12", "20260302", "Reglement SIVOP", "472000,00", "0,00"],
    ["BQ", "Banque", "3", "20260302", "52110000", "Banque", "", "", "CHQ12", "20260302", "Reglement SIVOP", "0,00", "472000,00"],
])


def test_reprise_d_un_fichier_des_ecritures_comptables(base):
    conn, org = base
    apercu = importer_depuis_logiciel(conn, org, FEC, "fec.txt", simulation=True)
    assert apercu["importable"] and apercu["ecritures_lues"] == 3 and soldes(conn, org) == {}
    assert apercu["comptes_rattaches"] == {"60110000": "601", "44520000": "4452", "40110000": "401", "41110000": "411",
                                           "70110000": "701", "44310000": "4431", "52110000": "521"}
    r = importer_depuis_logiciel(conn, org, FEC, "fec.txt")
    assert (r["ecritures"], r["lignes"], r["statut"]) == (3, 8, "validee")
    assert soldes(conn, org) == {"601": 400000, "4452": 72000, "401": 0, "411": 826000, "701": -700000, "4431": -126000, "521": -472000}
    journaux = [j for (j,) in conn.execute("select j.code from ecritures e join journaux j on j.id = e.journal_id where e.organisation_id = %s order by e.date_ecriture", (org,))]
    assert journaux == ["ACH", "VTE", "BQ1"]


def test_un_compte_ou_un_journal_inconnu_bloque_tout(base):
    conn, org = base
    fichier = FEC.replace("60110000", "99990000").replace("BQ\tBanque", "ZZ\tJournal maison")
    apercu = importer_depuis_logiciel(conn, org, fichier, "fec.txt", simulation=True)
    assert not apercu["importable"] and apercu["comptes_inconnus"] == {"99990000": "Achats de marchandises"} and apercu["journaux_inconnus"] == ["ZZ"]
    with pytest.raises(ValueError, match="99990000"):
        importer_depuis_logiciel(conn, org, fichier, "fec.txt")
    assert soldes(conn, org) == {}
    r = importer_depuis_logiciel(conn, org, fichier, "fec.txt", comptes={"99990000": "601"}, codes_journaux={"ZZ": "BQ1"})
    assert r["ecritures"] == 3 and soldes(conn, org)["601"] == 400000
    with pytest.raises(ValueError, match="desequilibree"):
        importer_depuis_logiciel(conn, org, FEC.replace("126000,00", "125000,00"), "fec.txt")
    with pytest.raises(ValueError, match="aucun exercice"):
        importer_depuis_logiciel(conn, org, FEC.replace("2026", "2019"), "fec.txt")


JOURNAL_QUICKBOOKS = """Journal
Import Test SARL
January - March, 2026

Date,Transaction Type,Num,Name,Memo/Description,Account,Debit,Credit
01/12/2026,Bill,FA0045,SIVOP,Marchandises,Purchases,"400,000.00",
,,,,TVA,VAT Receivable,"72,000.00",
,,,,,Accounts Payable (A/P),,"472,000.00"
,,,,,,"472,000.00","472,000.00"
02/03/2026,Invoice,1001,Ivoire Negoce,,Accounts Receivable (A/R),"826,000.00",
,,,,Vente,Sales,,"700,000.00"
,,,,TVA,VAT Payable,,"126,000.00"
,,,,,,"826,000.00","826,000.00"
TOTAL,,,,,,"1,298,000.00","1,298,000.00"
"""


def test_reprise_d_un_journal_quickbooks(base):
    conn, org = base
    apercu = importer_depuis_logiciel(conn, org, JOURNAL_QUICKBOOKS, "journal.csv", mois_d_abord=True, simulation=True)
    assert sorted(apercu["comptes_inconnus"]) == ["Accounts Payable (A/P)", "Accounts Receivable (A/R)", "Purchases", "Sales", "VAT Payable", "VAT Receivable"]
    comptes = {"Purchases": "601", "VAT Receivable": "4452", "Accounts Payable (A/P)": "401",
               "Accounts Receivable (A/R)": "411", "Sales": "701", "VAT Payable": "4431"}
    r = importer_depuis_logiciel(conn, org, JOURNAL_QUICKBOOKS, "journal.csv", comptes=comptes, mois_d_abord=True)
    assert r["ecritures"] == 2 and r["lignes"] == 6
    assert soldes(conn, org) == {"601": 400000, "4452": 72000, "401": -472000, "411": 826000, "701": -700000, "4431": -126000}
    ecritures = conn.execute("select e.date_ecriture, j.code, e.numero_piece from ecritures e join journaux j on j.id = e.journal_id where e.organisation_id = %s order by 1", (org,)).fetchall()
    assert ecritures == [(date(2026, 1, 12), "ACH", "FA0045"), (date(2026, 2, 3), "VTE", "1001")]


def test_avec_la_separation_des_taches_rien_ne_se_valide_tout_seul(base):
    conn, org = base
    conn.execute("insert into membres (organisation_id, utilisateur_id, role) values (%s, %s, 'comptable')", (org, COLLEGUE))
    conn.execute("update organisations set separation_des_taches = true where id = %s", (org,))
    r = importer_depuis_logiciel(conn, org, FEC, "fec.txt")
    assert r["statut"].startswith("brouillon") and soldes(conn, org) == {}
    ids = [i for (i,) in conn.execute("select id from ecritures where organisation_id = %s", (org,))]
    with pytest.raises(psycopg.errors.RaiseException, match="Separation des taches"):
        conn.execute("update ecritures set statut = 'validee' where id = %s", (ids[0],))
    conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (COLLEGUE,))
    for i in ids:
        conn.execute("update ecritures set statut = 'validee' where id = %s", (i,))
    assert soldes(conn, org)["521"] == -472000
