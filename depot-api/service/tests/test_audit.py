"""Integrite des ecritures et outils d'audit."""
import os
from datetime import date

import psycopg
import pytest

from compta.audit import dossier_d_audit, echantillon, loi_de_benford, ruptures_de_numerotation, controles_sur_ecritures
from compta.ventes import CertificateurSimule, LigneVente, creer_facture, emettre_facture

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
UTILISATEUR = "00000000-0000-0000-0000-0000000000f8"
AUDITEUR = "00000000-0000-0000-0000-0000000000f9"
AN = (date(2026, 1, 1), date(2026, 12, 31))


def ecrire(conn, org, journal, jour, libelle, lignes, tiers=None):
    periode = conn.execute("select id from periodes where organisation_id = %s limit 1", (org,)).fetchone()[0]
    jid = conn.execute("select id from journaux where organisation_id = %s and code = %s", (org, journal)).fetchone()[0]
    eid = conn.execute("insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle) values (%s, %s, %s, %s, %s) returning id",
                       (org, jid, periode, jour, libelle)).fetchone()[0]
    for compte, debit, credit in lignes:
        cid = conn.execute("select id from comptes where organisation_id = %s and numero = %s", (org, compte)).fetchone()[0]
        conn.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, tiers_id, debit, credit) values (%s, %s, %s, %s, %s, %s)",
                     (org, eid, cid, tiers if compte in ("401", "411") else None, debit, credit))
    conn.execute("update ecritures set statut = 'validee' where id = %s", (eid,))
    return str(eid)


@pytest.fixture()
def base():
    with psycopg.connect(DSN, autocommit=True) as conn:
        for u in (UTILISATEUR, AUDITEUR):
            conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (u,))
        conn.execute("set role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (UTILISATEUR,))
        org = str(conn.execute("select creer_organisation('Audit Test', '8888888J', 'SA', 'reel_normal', 'entreprise', date '2026-01-01')").fetchone()[0])
        c401 = conn.execute("select id from comptes where organisation_id = %s and numero = '401'", (org,)).fetchone()[0]
        four = conn.execute("insert into tiers (organisation_id, type, nom, compte_id) values (%s, 'fournisseur', 'SIVOP', %s) returning id", (org, c401)).fetchone()[0]
        ids = [
            ecrire(conn, org, "BQ1", "2026-01-05", "Apport en capital", [("521", 5000000, 0), ("101", 0, 5000000)]),
            ecrire(conn, org, "ACH", "2026-02-03", "SIVOP facture 12", [("601", 236000, 0), ("401", 0, 236000)], four),
            ecrire(conn, org, "ACH", "2026-02-06", "SIVOP facture 12 bis", [("601", 236000, 0), ("401", 0, 236000)], four),
            ecrire(conn, org, "OD", "2026-03-14", "Produit divers", [("521", 2000000, 0), ("706", 0, 2000000)]),   # samedi, rond, manuel, sur un produit
            ecrire(conn, org, "CAI", "2026-03-18", "Retrait pour la caisse", [("571", 800000, 0), ("521", 0, 800000)]),
        ]
        yield conn, org, ids


def test_chaine_intacte_puis_falsification_detectee(base):
    conn, org, ids = base
    assert conn.execute("select ecritures_scellees, intacte from verifier_chaine(%s)", (org,)).fetchone() == (5, True)
    rangs = [r[0] for r in conn.execute("select rang from ecritures where organisation_id = %s order by rang", (org,))]
    assert rangs == [1, 2, 3, 4, 5]
    s = conn.execute("select sceau, sceau_precedent from ecritures where organisation_id = %s order by rang", (org,)).fetchall()
    assert s[0][1] == "" and all(s[i][1] == s[i - 1][0] for i in range(1, 5)) and len(s[0][0]) == 64

    # Quelqu'un contourne l'application et modifie un montant directement dans la base.
    conn.execute("reset role")
    conn.execute("alter table lignes_ecriture disable trigger user")
    conn.execute("update lignes_ecriture set debit = 2360000, credit = 0 where ecriture_id = %s and debit > 0", (ids[1],))
    conn.execute("update lignes_ecriture set credit = 2360000 where ecriture_id = %s and credit > 0", (ids[1],))
    conn.execute("alter table lignes_ecriture enable trigger user")
    conn.execute("set role authenticated")
    intacte, rang, motif = conn.execute("select intacte, rang_rupture, motif from verifier_chaine(%s)", (org,)).fetchone()
    assert intacte is False and rang == 2 and "contenu" in motif


def test_suppression_directe_detectee(base):
    conn, org, ids = base
    conn.execute("reset role")
    conn.execute("alter table ecritures disable trigger user")
    conn.execute("delete from ecritures where id = %s", (ids[2],))
    conn.execute("alter table ecritures enable trigger user")
    conn.execute("set role authenticated")
    intacte, rang, motif = conn.execute("select intacte, rang_rupture, motif from verifier_chaine(%s)", (org,)).fetchone()
    assert intacte is False and rang == 3 and "manquante" in motif


def test_controles_des_ecritures(base):
    conn, org, _ = base
    t = controles_sur_ecritures(conn, org, *AN)
    assert [x["libelle"] for x in t["doublons_possibles"]] == ["SIVOP facture 12 bis"]
    assert [x["libelle"] for x in t["week_end"]] == ["Produit divers"]
    assert [x["libelle"] for x in t["produits_saisis_a_la_main"]] == ["Produit divers"]
    assert {x["libelle"] for x in t["montants_ronds"]} == {"Apport en capital", "Produit divers", "Retrait pour la caisse"}
    assert [x["libelle"] for x in t["grosses_operations_de_caisse"]] == ["Retrait pour la caisse"]
    assert "antidatees" in t  # les ecritures de test sont datees de janvier a mars et saisies bien plus tard


def test_numerotation_et_echantillon(base):
    conn, org, _ = base
    for i in range(3):
        emettre_facture(conn, org, creer_facture(conn, org, "Client", date(2026, 4, 1 + i), [LigneVente("Vente", 1, 10000 * (i + 1))]), CertificateurSimule())
    assert ruptures_de_numerotation(conn, org) == []
    a, b = echantillon(conn, org, *AN, taille=4, graine=7), echantillon(conn, org, *AN, taille=4, graine=7)
    assert a == b and len(a) == 4  # meme graine, meme tirage
    assert echantillon(conn, org, *AN, taille=4, graine=8) != a
    assert len(echantillon(conn, org, *AN, taille=500)) == 8


def test_benford_refuse_de_conclure_sur_peu_de_donnees(base):
    conn, org, _ = base
    r = loi_de_benford(conn, org, *AN)
    assert r["population"] == 5 and r["exploitable"] is False and "trop petite" in r["conclusion"]
    assert abs(sum(l["attendu"] for l in r["lignes"]) - 1) < 0.001


def test_auditeur_commente_sans_modifier(base):
    conn, org, ids = base
    conn.execute("insert into membres (organisation_id, utilisateur_id, role) values (%s, %s, 'auditeur')", (org, AUDITEUR))
    conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (AUDITEUR,))
    conn.execute("insert into notes_revision (organisation_id, ecriture_id, texte) values (%s, %s, 'Justificatif du produit divers a fournir')", (org, ids[3]))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        ecrire(conn, org, "OD", "2026-04-01", "Tentative", [("601", 1, 0), ("401", 0, 1)])
    d = dossier_d_audit(conn, org, *AN)
    assert d["integrite"] == {"ecritures_scellees": 5, "chaine_intacte": True, "rang_rupture": None, "motif": None}
    assert d["balance_equilibree"] and d["notes_de_revision"] == {"ouvertes": 1, "total": 1}
    assert d["tests"]["doublons_possibles"] == 1 and d["journal_csv"].count("\n") == 11


def test_circularisation(base):
    from compta.audit import enregistrer_reponse, lettre_de_confirmation, preparer_circularisation, synthese_circularisation
    conn, org, _ = base
    c411 = conn.execute("select id from comptes where organisation_id = %s and numero = '411'", (org,)).fetchone()[0]
    client = conn.execute("insert into tiers (organisation_id, type, nom, compte_id) values (%s, 'client', 'Ivoire Négoce', %s) returning id", (org, c411)).fetchone()[0]
    ecrire(conn, org, "VTE", "2026-03-20", "Vente a credit", [("411", 900000, 0), ("706", 0, 900000)], client)
    arrete = date(2026, 3, 31)
    assert preparer_circularisation(conn, org, arrete, seuil=100000) == [
        {"tiers": "Ivoire Négoce", "type": "client", "solde": 900000, "part_du_total": 0.656},
        {"tiers": "SIVOP", "type": "fournisseur", "solde": -472000, "part_du_total": 0.344}]
    preparer_circularisation(conn, org, arrete, seuil=100000)   # relance : aucune demande en double
    lettre = lettre_de_confirmation(conn, org, "SIVOP", arrete)
    assert "472 000 F CFA en votre faveur" in lettre and "31/03/2026" in lettre and "Audit Test" in lettre

    assert enregistrer_reponse(conn, org, "Ivoire Négoce", arrete, 900000) == "confirmee"
    assert enregistrer_reponse(conn, org, "SIVOP", arrete, -708000, "Le fournisseur compte une troisieme facture") == "ecart"
    s = synthese_circularisation(conn, org, arrete)
    assert s["par_statut"] == {"confirmee": 1, "ecart": 1} and s["taux_de_confirmation"] == 0.656
    assert s["ecarts"] == [{"tiers": "SIVOP", "solde_comptable": -472000, "solde_confirme": -708000, "ecart": -236000}]
    # Personne ne declare conforme un solde qui ne l'est pas, ni ne retouche le solde comptable de la demande.
    conn.execute("update confirmations_soldes set statut = 'confirmee' where organisation_id = %s and solde_comptable < 0", (org,))
    assert synthese_circularisation(conn, org, arrete)["par_statut"] == {"confirmee": 1, "ecart": 1}
    with pytest.raises(psycopg.errors.RaiseException, match="fige"):
        conn.execute("update confirmations_soldes set solde_comptable = 1 where organisation_id = %s", (org,))


def test_pieces_a_fournir(base):
    from compta.audit import pieces_a_fournir
    conn, org, _ = base
    pieces = pieces_a_fournir(conn, org, *AN)
    codes = [p["code"] for p in pieces]
    assert {"G3", "T1", "T2", "T3", "F1", "K1", "J1"} <= set(codes)
    assert not {"S1", "P1", "I1", "E1"} & set(codes)      # ni stock, ni paie, ni immobilisation, ni emprunt dans ce dossier
    conn.execute("update pieces_demandees set statut = 'recue' where organisation_id = %s and code = 'T1'", (org,))
    assert [p["statut"] for p in pieces_a_fournir(conn, org, *AN) if p["code"] == "T1"] == ["recue"]
