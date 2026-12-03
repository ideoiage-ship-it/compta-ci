"""Ventes, encaissements, amortissements et cloture d'exercice."""
import os
from datetime import date

import psycopg
import pytest

from compta.cloture import cloturer_exercice, generer_dotations
from compta.etats import balance, bilan, compte_de_resultat
from compta.ventes import CertificateurFNE, CertificateurSimule, LigneVente, balance_agee, creer_avoir, creer_facture, emettre_facture, encaisser

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
UTILISATEUR = "00000000-0000-0000-0000-0000000000f7"
SIMU = CertificateurSimule()


@pytest.fixture()
def base():
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (UTILISATEUR,))
        conn.execute("set role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (UTILISATEUR,))
        org = str(conn.execute("select creer_organisation('Ventes Test', '7777777H', 'SARL', 'reel_normal', 'entreprise', date '2026-01-01')").fetchone()[0])
        yield conn, org


def soldes(conn, org, fin=date(2026, 12, 31), debut=date(2026, 1, 1)):
    return {l.compte: l.solde for l in balance(conn, org, debut, fin)}


def ecrire(conn, org, journal, jour, libelle, lignes):
    periode = conn.execute("select id from periodes where organisation_id = %s limit 1", (org,)).fetchone()[0]
    jid = conn.execute("select id from journaux where organisation_id = %s and code = %s", (org, journal)).fetchone()[0]
    eid = conn.execute("insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle) values (%s, %s, %s, %s, %s) returning id",
                       (org, jid, periode, jour, libelle)).fetchone()[0]
    for compte, debit, credit in lignes:
        cid = conn.execute("select id from comptes where organisation_id = %s and numero = %s", (org, compte)).fetchone()[0]
        conn.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values (%s, %s, %s, %s, %s)", (org, eid, cid, debit, credit))
    conn.execute("update ecritures set statut = 'validee' where id = %s", (eid,))


# ------------------------------------------------------------------ Ventes
def test_facture_emise_numerotee_certifiee_comptabilisee(base):
    conn, org = base
    fid = creer_facture(conn, org, "Bassam Market", date(2026, 3, 2),
                        [LigneVente("Cartons de savon", 10, 50000), LigneVente("Livraison", 1, 20000, compte_produit="706")])
    assert conn.execute("select total_ht, total_tva, total_ttc, statut, numero from factures where id = %s", (fid,)).fetchone() == (520000, 93600, 613600, "brouillon", None)
    assert soldes(conn, org) == {}  # un brouillon ne touche pas la comptabilite

    r = emettre_facture(conn, org, fid, SIMU)
    assert r["numero"] == "FAC-2026-0001" and r["numero_fne"] == "SIMULATION-FAC-2026-0001"
    assert soldes(conn, org) == {"411": 613600, "701": -500000, "706": -20000, "4431": -93600}

    f2 = creer_facture(conn, org, "Bassam Market", date(2026, 3, 5), [LigneVente("Savon", 1, 1000)])
    assert emettre_facture(conn, org, f2, SIMU)["numero"] == "FAC-2026-0002"


def test_certification_refusee_rien_n_est_enregistre(base):
    conn, org = base
    fid = creer_facture(conn, org, "Client Test", date(2026, 3, 2), [LigneVente("Article", 1, 100000)])
    with pytest.raises(NotImplementedError):
        emettre_facture(conn, org, fid, CertificateurFNE())
    assert conn.execute("select statut, numero from factures where id = %s", (fid,)).fetchone() == ("brouillon", None)
    assert soldes(conn, org) == {}
    assert emettre_facture(conn, org, fid, SIMU)["numero"] == "FAC-2026-0001"  # le numero n'a pas ete consomme


def test_facture_emise_intangible(base):
    conn, org = base
    fid = creer_facture(conn, org, "Client Test", date(2026, 3, 2), [LigneVente("Article", 1, 100000)])
    emettre_facture(conn, org, fid, SIMU)
    for requete in ("update factures set total_ttc = 1 where id = %s", "delete from factures where id = %s",
                    "update lignes_facture set prix_unitaire = 1 where facture_id = %s"):
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute(requete, (fid,))
    with pytest.raises(ValueError):
        emettre_facture(conn, org, fid, SIMU)


def test_encaissement_partiel_puis_total_avec_lettrage(base):
    conn, org = base
    fid = creer_facture(conn, org, "Ivoire Négoce", date(2026, 3, 2), [LigneVente("Lot", 1, 1000000)])
    emettre_facture(conn, org, fid, SIMU)
    assert encaisser(conn, org, fid, date(2026, 3, 10), 500000, "mobile_money") == {"reste_a_encaisser": 680000, "soldee": False}
    with pytest.raises(ValueError):
        encaisser(conn, org, fid, date(2026, 3, 11), 700000)  # plus que le reste du
    assert encaisser(conn, org, fid, date(2026, 3, 20), 680000, "banque") == {"reste_a_encaisser": 0, "soldee": True}
    s = soldes(conn, org)
    assert s["411"] == 0 and s["552"] == 500000 and s["521"] == 680000
    assert conn.execute("select statut from factures where id = %s", (fid,)).fetchone()[0] == "payee"
    assert conn.execute("select count(*) from lignes_ecriture where organisation_id = %s and lettrage = 'FAC-2026-0001'", (org,)).fetchone()[0] == 3


def test_avoir_annule_la_vente(base):
    conn, org = base
    fid = creer_facture(conn, org, "Client Test", date(2026, 3, 2), [LigneVente("Article", 2, 100000)])
    emettre_facture(conn, org, fid, SIMU)
    assert creer_avoir(conn, org, fid, date(2026, 3, 8), SIMU)["numero"] == "AV-2026-0001"
    assert all(v == 0 for v in soldes(conn, org).values())
    assert balance_agee(conn, org, date(2026, 6, 30)) == []
    with pytest.raises(ValueError):
        creer_avoir(conn, org, fid, date(2026, 3, 9), SIMU)


def test_balance_agee(base):
    conn, org = base
    for client, jour, montant in (("Client A", date(2026, 1, 5), 100000), ("Client A", date(2026, 3, 20), 50000), ("Client B", date(2026, 2, 1), 200000)):
        emettre_facture(conn, org, creer_facture(conn, org, client, jour, [LigneVente("Vente", 1, montant, taux_tva=0)]), SIMU)
    # Au 15 avril : A a 100 000 echus le 4 fevrier (70 jours) et 50 000 non echus ; B a 200 000 echus le 3 mars (43 jours)
    assert balance_agee(conn, org, date(2026, 4, 15)) == [
        {"client": "Client B", "non_echu": 0, "retard_1_30": 0, "retard_31_60": 200000, "retard_61_90": 0, "retard_plus_90": 0, "total": 200000},
        {"client": "Client A", "non_echu": 50000, "retard_1_30": 0, "retard_31_60": 0, "retard_61_90": 100000, "retard_plus_90": 0, "total": 150000},
    ]


# ------------------------------------------------------------------ Amortissements et cloture
def test_dotations_lineaires(base):
    conn, org = base
    conn.execute(
        """insert into immobilisations (organisation_id, libelle, compte_immobilisation, compte_amortissement, valeur_origine, date_mise_en_service, duree_mois)
           values (%s, 'Ordinateur', '244', '284', 1000000, '2026-01-15', 36)""", (org,))
    assert generer_dotations(conn, org, date(2026, 3, 31)) == 3
    assert generer_dotations(conn, org, date(2026, 3, 31)) == 0
    assert soldes(conn, org) == {"284": -83331, "681": 83331}  # 27 777 par mois
    for annee in (2027, 2028):
        conn.execute("select creer_exercice(%s, %s, %s)", (org, date(annee, 1, 1), date(annee, 12, 31)))
    generer_dotations(conn, org, date(2028, 12, 31))
    total = conn.execute("select sum(montant), count(*) from dotations where organisation_id = %s", (org,)).fetchone()
    assert total == (1000000, 36)  # le dernier mois absorbe l'arrondi


def test_cloture_et_a_nouveaux(base):
    conn, org = base
    ecrire(conn, org, "BQ1", "2026-01-05", "Apport", [("521", 3000000, 0), ("101", 0, 3000000)])
    ecrire(conn, org, "BQ1", "2026-02-01", "Achat ordinateur", [("244", 1200000, 0), ("521", 0, 1200000)])
    conn.execute(
        """insert into immobilisations (organisation_id, libelle, compte_immobilisation, compte_amortissement, valeur_origine, date_mise_en_service, duree_mois)
           values (%s, 'Ordinateur', '244', '284', 1200000, '2026-02-01', 24)""", (org,))
    fid = creer_facture(conn, org, "Client Test", date(2026, 6, 1), [LigneVente("Prestation", 1, 2000000, compte_produit="706", taux_tva=0)])
    emettre_facture(conn, org, fid, SIMU)
    encaisser(conn, org, fid, date(2026, 6, 20), 1500000)
    ecrire(conn, org, "BQ1", "2026-09-30", "Loyers", [("622", 600000, 0), ("521", 0, 600000)])

    # Un brouillon bloque la cloture
    periode = conn.execute("select id from periodes where organisation_id = %s limit 1", (org,)).fetchone()[0]
    jid = conn.execute("select id from journaux where organisation_id = %s and code = 'OD'", (org,)).fetchone()[0]
    brouillon = conn.execute("insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle) values (%s, %s, %s, '2026-12-01', 'Oubli') returning id",
                             (org, jid, periode)).fetchone()[0]
    with pytest.raises(ValueError) as e:
        cloturer_exercice(conn, org, date(2026, 12, 31))
    assert "brouillon" in str(e.value)
    conn.execute("delete from ecritures where id = %s", (brouillon,))

    assert generer_dotations(conn, org, date(2026, 12, 31)) == 11  # fevrier a decembre, 50 000 par mois
    cr = compte_de_resultat(conn, org, date(2026, 1, 1), date(2026, 12, 31))
    assert cr.resultat_net == 2000000 - 600000 - 550000 == 850000
    cloture = bilan(conn, org, date(2026, 12, 31))

    r = cloturer_exercice(conn, org, date(2026, 12, 31))
    assert r["resultat"] == 850000 and r["exercice_suivant"] == "2027-01-01"

    # Le bilan d'ouverture reprend exactement le bilan de cloture, resultat compris
    ouverture = bilan(conn, org, date(2027, 1, 1))
    assert ouverture.total_actif == cloture.total_actif == ouverture.total_passif
    assert ouverture.resultat_net == 0 and ouverture.capitaux_propres_hors_resultat == 3850000
    s = soldes(conn, org, fin=date(2027, 1, 1), debut=date(2027, 1, 1))
    assert s["131"] == -850000 and s["411"] == 500000 and s["284"] == -550000 and "706" not in s

    # L'exercice clos reste lisible et verrouille
    assert compte_de_resultat(conn, org, date(2026, 1, 1), date(2026, 12, 31)).resultat_net == 850000
    with pytest.raises(psycopg.errors.RaiseException):
        ecrire(conn, org, "OD", "2026-12-15", "Trop tard", [("622", 1, 0), ("521", 0, 1)])
    with pytest.raises(ValueError):
        cloturer_exercice(conn, org, date(2026, 12, 31))
    assert conn.execute("select count(*) from periodes where organisation_id = %s and date_debut >= '2027-01-01'", (org,)).fetchone()[0] == 12
