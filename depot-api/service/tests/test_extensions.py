"""Avoirs partiels, devises, comptes combines, ressources humaines, production et creation d'entreprise."""
import os
from datetime import date
from decimal import Decimal

import psycopg
import pytest

from compta import consolidation, creation, devises, production, rh
from compta.paie import etat_annuel_des_salaires, generer_paie
from compta.stocks import comptabiliser_variation, creer_article, entrer, etat_du_stock
from compta.ventes import CertificateurSimule, LigneVente, balance_agee, creer_avoir_partiel, creer_facture, emettre_facture, encaisser

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
UTILISATEUR = "00000000-0000-0000-0000-0000000000aa"
AUTRE = "00000000-0000-0000-0000-0000000000ab"
SIMU = CertificateurSimule()


def soldes(conn, org):
    return dict(conn.execute(
        """select c.numero, sum(l.debit - l.credit)::bigint from lignes_ecriture l
           join ecritures e on e.id = l.ecriture_id and e.statut = 'validee' join comptes c on c.id = l.compte_id
           where l.organisation_id = %s group by c.numero having sum(l.debit - l.credit) <> 0""", (org,)).fetchall())


def organisation(conn, nom, ncc):
    return str(conn.execute("select creer_organisation(%s, %s, 'SARL', 'reel_normal', 'entreprise', date '2026-01-01')", (nom, ncc)).fetchone()[0])


def tiers(conn, org, type_, nom, compte):
    cid = conn.execute("select id from comptes where organisation_id = %s and numero = %s", (org, compte)).fetchone()[0]
    return str(conn.execute("insert into tiers (organisation_id, type, nom, compte_id) values (%s, %s, %s, %s) returning id", (org, type_, nom, cid)).fetchone()[0])


@pytest.fixture()
def base():
    with psycopg.connect(DSN, autocommit=True) as conn:
        for u in (UTILISATEUR, AUTRE):
            conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (u,))
        conn.execute("set role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (UTILISATEUR,))
        yield conn, organisation(conn, "Extensions Test", "1111111Q")


# --- Avoirs partiels -------------------------------------------------------------------------------------------------

def test_avoir_partiel_puis_reglement_du_reste(base):
    conn, org = base
    fid = creer_facture(conn, org, "Ivoire Négoce", date(2026, 3, 2), [LigneVente("Sacs de riz", 10, 100000)])     # 1 180 000 TTC
    emettre_facture(conn, org, fid, SIMU)
    r = creer_avoir_partiel(conn, org, fid, date(2026, 3, 9), [LigneVente("Retour de 2 sacs abimes", 2, 100000)], SIMU)
    assert (r["numero"], r["montant"], r["reste_a_encaisser"], r["soldee"]) == ("AV-2026-0001", 236000, 944000, False)
    assert soldes(conn, org) == {"411": 944000, "701": -800000, "4431": -144000}
    assert balance_agee(conn, org, date(2026, 3, 10))[0]["total"] == 944000
    with pytest.raises(ValueError, match="depasse"):
        creer_avoir_partiel(conn, org, fid, date(2026, 3, 10), [LigneVente("Remise", 1, 900000)], SIMU)
    assert encaisser(conn, org, fid, date(2026, 3, 20), 944000) == {"reste_a_encaisser": 0, "soldee": True}
    # La facture, l'avoir et le reglement sont lettres ensemble.
    assert conn.execute("select count(*), sum(debit - credit) from lignes_ecriture where organisation_id = %s and lettrage = 'FAC-2026-0001'", (org,)).fetchone() == (3, 0)
    with pytest.raises(ValueError):
        creer_avoir_partiel(conn, org, fid, date(2026, 3, 21), [LigneVente("Trop tard", 1, 1000)], SIMU)


def test_avoirs_partiels_successifs_jusqu_a_solder(base):
    conn, org = base
    fid = creer_facture(conn, org, "Client B", date(2026, 3, 2), [LigneVente("Prestation", 1, 200000, "706", 0)])
    emettre_facture(conn, org, fid, SIMU)
    creer_avoir_partiel(conn, org, fid, date(2026, 3, 5), [LigneVente("Remise", 1, 50000, "706", 0)], SIMU)
    r = creer_avoir_partiel(conn, org, fid, date(2026, 3, 6), [LigneVente("Annulation du solde", 1, 150000, "706", 0)], SIMU)
    assert r["soldee"] and soldes(conn, org) == {}
    assert conn.execute("select statut::text from factures where id = %s", (fid,)).fetchone()[0] == "payee"


# --- Devises ---------------------------------------------------------------------------------------------------------

def test_dette_en_dollars_reglee_en_deux_fois_avec_ecarts_de_change(base):
    conn, org = base
    four = tiers(conn, org, "fournisseur", "Shenzhen Trading", "401")
    with pytest.raises(ValueError, match="Aucun cours"):
        devises.comptabiliser_facture_en_devise(conn, org, four, date(2026, 2, 1), "USD", 10000, "601", "Import")
    devises.enregistrer_cours(conn, org, "USD", date(2026, 2, 1), 600)
    devises.enregistrer_cours(conn, org, "USD", date(2026, 3, 1), 620)
    devises.enregistrer_cours(conn, org, "USD", date(2026, 4, 1), 590)
    assert devises.comptabiliser_facture_en_devise(conn, org, four, date(2026, 2, 10), "USD", 10000, "601", "Import de marchandises")["valeur"] == 6000000
    assert devises.positions_en_devise(conn, org, date(2026, 2, 28)) == [
        {"tiers_id": four, "tiers": "Shenzhen Trading", "compte": "401", "devise": "USD", "solde_devise": Decimal("-10000.00"), "valeur_comptable": -6000000}]
    # 4 000 USD payes a 620 : la dette sort pour 2 400 000, la banque paie 2 480 000, perte de 80 000.
    r = devises.regler_en_devise(conn, org, four, "401", date(2026, 3, 15), "USD", 4000)
    assert (r["tresorerie"], r["ecart_de_change"], r["soldee"]) == (2480000, -80000, False)
    # 6 000 USD payes a 590 : la dette sort pour 3 600 000, la banque paie 3 540 000, gain de 60 000.
    r = devises.regler_en_devise(conn, org, four, "401", date(2026, 4, 20), "USD", 6000)
    assert (r["tresorerie"], r["ecart_de_change"], r["soldee"]) == (3540000, 60000, True)
    assert soldes(conn, org) == {"601": 6000000, "521": -6020000, "676": 80000, "776": -60000}
    assert devises.positions_en_devise(conn, org, date(2026, 4, 30)) == []
    with pytest.raises(ValueError, match="position ouverte"):
        devises.regler_en_devise(conn, org, four, "401", date(2026, 4, 21), "USD", 1)


def test_reevaluation_a_la_cloture_et_parite_fixe_de_l_euro(base):
    conn, org = base
    client = tiers(conn, org, "client", "Paris Import", "411")
    four = tiers(conn, org, "fournisseur", "Shenzhen Trading", "401")
    assert devises.cours(conn, org, "EUR", date(2026, 6, 1)) == Decimal("655.957")
    assert devises.comptabiliser_facture_en_devise(conn, org, client, date(2026, 6, 1), "EUR", 1000, "701", "Export", sens="vente")["valeur"] == 655957
    devises.enregistrer_cours(conn, org, "USD", date(2026, 6, 1), 600)
    devises.enregistrer_cours(conn, org, "USD", date(2026, 6, 30), 615)
    devises.comptabiliser_facture_en_devise(conn, org, four, date(2026, 6, 5), "USD", 2000, "601", "Import")
    r = devises.reevaluer_a_la_cloture(conn, org, date(2026, 6, 30))
    assert (r["pertes_latentes"], r["gains_latents"], r["contre_passee"]) == (30000, 0, True)      # l'euro ne bouge pas
    au_30 = dict(conn.execute(
        """select c.numero, sum(l.debit - l.credit)::bigint from lignes_ecriture l join ecritures e on e.id = l.ecriture_id
           join comptes c on c.id = l.compte_id where l.organisation_id = %s and e.date_ecriture <= '2026-06-30' group by 1""", (org,)).fetchall())
    assert au_30["401"] == -1230000 and au_30["478"] == 30000
    assert soldes(conn, org)["401"] == -1200000 and "478" not in soldes(conn, org)        # extourne au 1er juillet
    assert devises.reevaluer_a_la_cloture(conn, org, date(2026, 6, 1))["ecriture_id"] is None


# --- Comptes combines ------------------------------------------------------------------------------------------------

def test_comptes_combines_avec_elimination_des_operations_internes(base):
    conn, mere = base
    fille = organisation(conn, "Filiale Distribution", "1111112R")
    periode = lambda o: conn.execute("select id from periodes where organisation_id = %s limit 1", (o,)).fetchone()[0]

    def ecrire(org, journal, jour, lignes):
        jid = conn.execute("select id from journaux where organisation_id = %s and code = %s", (org, journal)).fetchone()[0]
        eid = conn.execute("insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle) values (%s, %s, %s, %s, 'Test') returning id",
                           (org, jid, periode(org), jour)).fetchone()[0]
        for compte, debit, credit, t in lignes:
            cid = conn.execute("select id from comptes where organisation_id = %s and numero = %s", (org, compte)).fetchone()[0]
            conn.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, tiers_id, debit, credit) values (%s, %s, %s, %s, %s, %s)", (org, eid, cid, t, debit, credit))
        conn.execute("update ecritures set statut = 'validee' where id = %s", (eid,))

    c_fille = tiers(conn, mere, "client", "Filiale Distribution", "411")
    f_mere = tiers(conn, fille, "fournisseur", "Extensions Test", "401")
    c_ext = tiers(conn, fille, "client", "Client final", "411")
    consolidation.lier_tiers(conn, mere, "Filiale Distribution", fille)
    consolidation.lier_tiers(conn, fille, "Extensions Test", mere)
    ecrire(mere, "VTE", "2026-02-01", [("411", 1000000, 0, c_fille), ("702", 0, 1000000, None)])       # la mere vend a sa filiale
    ecrire(fille, "ACH", "2026-02-02", [("601", 1000000, 0, None), ("401", 0, 1000000, f_mere)])
    ecrire(fille, "VTE", "2026-03-01", [("411", 1500000, 0, c_ext), ("701", 0, 1500000, None)])        # la filiale revend dehors
    groupe = consolidation.creer_groupe(conn, "Groupe Test", mere, [fille])

    c = consolidation.comptes_combines(conn, groupe, date(2026, 1, 1), date(2026, 12, 31))
    assert c["societes"] == ["Extensions Test", "Filiale Distribution"] and c["equilibree"] and c["ecarts_intragroupe"] == []
    assert c["balance"] == {"411": 1500000, "701": -1500000}
    assert c["eliminations"] == {"401": 1000000, "411": -1000000, "601": -1000000, "702": 1000000}
    assert c["chiffre_d_affaires_combine"] == 1500000 and c["resultat_combine"] == 1500000

    # La filiale regle 400 000 mais la mere ne l'a pas encore saisi : l'ecart est signale, pas masque.
    ecrire(fille, "BQ1", "2026-03-10", [("401", 400000, 0, f_mere), ("521", 0, 400000, None)])
    c = consolidation.comptes_combines(conn, groupe, date(2026, 1, 1), date(2026, 12, 31))
    assert not c["equilibree"] and c["ecarts_intragroupe"] == [
        {"societes": "Extensions Test / Filiale Distribution", "nature": "soldes reciproques", "ecart": 400000}]

    # Un utilisateur qui n'a pas acces a toutes les societes n'obtient rien.
    conn.execute("insert into membres (organisation_id, utilisateur_id, role) values (%s, %s, 'comptable')", (mere, AUTRE))
    conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (AUTRE,))
    with pytest.raises(ValueError, match="acces manquant"):
        consolidation.comptes_combines(conn, groupe, date(2026, 1, 1), date(2026, 12, 31))


# --- Ressources humaines ---------------------------------------------------------------------------------------------

def salarie(conn, org, matricule, nom, base_, embauche, cnps="190000"):
    conn.execute("insert into salaries (organisation_id, matricule, nom, numero_cnps, salaire_base, date_embauche) values (%s, %s, %s, %s, %s, %s)",
                 (org, matricule, nom, cnps, base_, embauche))


def test_conges_contrats_et_alertes(base):
    conn, org = base
    salarie(conn, org, "M001", "Kouassi Aya", 300000, "2025-01-15")
    salarie(conn, org, "M002", "Koné Ibrahim", 150000, "2026-02-01", cnps=None)
    rh.enregistrer_contrat(conn, org, "M001", "cdi", date(2025, 1, 15))
    rh.enregistrer_contrat(conn, org, "M002", "cdd", date(2026, 2, 1), fin=date(2026, 7, 31), fin_essai=date(2026, 3, 1))
    with pytest.raises(psycopg.errors.CheckViolation):
        rh.enregistrer_contrat(conn, org, "M002", "cdd", date(2026, 8, 1))          # un CDD sans terme

    # Au 20 mars 2026 : 14 mois de service revolus, soit 30,8 jours acquis.
    assert rh.solde_conges(conn, org, "M001", date(2026, 3, 20)) == {"mois_de_service": 14, "acquis": 30.8, "pris": 0.0, "en_attente": 0.0, "restant": 30.8}
    assert rh.jours_ouvrables(date(2026, 4, 6), date(2026, 4, 18)) == 12             # deux semaines, dimanche exclu
    cid = rh.demander_conge(conn, org, "M001", "annuel", date(2026, 4, 6), date(2026, 4, 18))
    with pytest.raises(psycopg.errors.RaiseException, match="deja une absence"):
        rh.demander_conge(conn, org, "M001", "permission", date(2026, 4, 10), date(2026, 4, 11))
    with pytest.raises(ValueError, match="Solde insuffisant"):
        rh.demander_conge(conn, org, "M001", "annuel", date(2026, 5, 4), date(2026, 5, 30))    # 24 jours, il n'en reste que 21
    rh.decider_conge(conn, cid, True)
    with pytest.raises(psycopg.errors.RaiseException, match="deja decidee"):
        rh.decider_conge(conn, cid, False)
    assert rh.solde_conges(conn, org, "M001", date(2026, 4, 30))["restant"] == pytest.approx(33.0 - 12)
    assert rh.absences_du_mois(conn, org, date(2026, 4, 1)) == [{"matricule": "M001", "nom": "Kouassi Aya", "type": "annuel", "jours_dans_le_mois": 12}]
    with pytest.raises(ValueError, match="Solde insuffisant"):
        rh.demander_conge(conn, org, "M002", "annuel", date(2026, 2, 16), date(2026, 2, 21))   # pas encore de droit acquis

    codes = [(a["code"], a["matricule"]) for a in rh.alertes_rh(conn, org, date(2026, 2, 10))]
    assert codes == [("fin_d_essai", "M002"), ("sans_numero_cnps", "M002")]
    assert ("fin_de_contrat", "M002") in [(a["code"], a["matricule"]) for a in rh.alertes_rh(conn, org, date(2026, 7, 10))]


def test_etat_annuel_des_salaires(base):
    conn, org = base
    salarie(conn, org, "M001", "Kouassi Aya", 500000, "2025-01-15")
    salarie(conn, org, "M002", "Koné Ibrahim", 100000, "2026-02-01", cnps=None)
    for mois in (1, 2, 3):
        generer_paie(conn, org, date(2026, mois, 1))
    e = etat_annuel_des_salaires(conn, org, 2026)
    assert e["effectif"] == 2 and e["anomalies"] == ["M002 : numero CNPS absent"]
    assert [(s["matricule"], s["mois_payes"], s["brut_imposable"], s["retraite_salarie"], s["its"]) for s in e["salaries"]] == [
        ("M001", 3, 1500000, 94500, 243000), ("M002", 2, 200000, 12600, 8000)]
    assert e["totaux"]["brut_imposable"] == 1700000 and e["totaux"]["retraite_employeur"] == 130900


# --- Production ------------------------------------------------------------------------------------------------------

def test_ordre_de_fabrication_et_cout_de_revient(base):
    conn, org = base
    farine = creer_article(conn, org, "FARINE", "Farine de blé", "kg", "32", "6032")
    sucre = creer_article(conn, org, "SUCRE", "Sucre", "kg", "32", "6032")
    creer_article(conn, org, "PAIN", "Pain sucré", "piece", "36", "736")
    entrer(conn, farine, date(2026, 3, 1), 500, 400)        # 200 000
    entrer(conn, sucre, date(2026, 3, 1), 100, 700)         # 70 000
    production.definir_nomenclature(conn, org, "PAIN", 100, {"FARINE": 20, "SUCRE": 2})
    with pytest.raises(ValueError, match="propre composant"):
        production.definir_nomenclature(conn, org, "PAIN", 100, {"PAIN": 1})
    assert production.besoins(conn, org, "PAIN", 3000) == [
        {"code": "FARINE", "libelle": "Farine de blé", "besoin": 600, "en_stock": 500, "manque": 100},
        {"code": "SUCRE", "libelle": "Sucre", "besoin": 60, "en_stock": 100, "manque": 0}]

    trop = production.lancer_ordre(conn, org, "PAIN", 3000, date(2026, 3, 5))
    with pytest.raises(psycopg.errors.RaiseException, match="Stock insuffisant"):
        production.terminer_ordre(conn, trop, date(2026, 3, 5), 3000)
    assert etat_du_stock(conn, org)[0]["quantite"] == 500      # rien n'a ete consomme : tout ou rien

    ordre = production.lancer_ordre(conn, org, "PAIN", 1000, date(2026, 3, 6))
    # 200 kg de farine (80 000) et 20 kg de sucre (14 000), plus 30 000 de main-d'oeuvre ; 980 pains sortent du four.
    r = production.terminer_ordre(conn, ordre, date(2026, 3, 6), 980, autres_couts=30000)
    assert r == {"cout_matieres": 94000, "autres_couts": 30000, "cout_total": 124000, "cout_unitaire": 127, "rendement": 0.98}
    stock = {a["code"]: (a["quantite"], a["valeur"]) for a in etat_du_stock(conn, org)}
    assert stock == {"FARINE": (300, 120000), "PAIN": (980, 124000), "SUCRE": (80, 56000)}
    with pytest.raises(psycopg.errors.RaiseException, match="deja traite"):
        production.terminer_ordre(conn, ordre, date(2026, 3, 7), 10)
    comptabiliser_variation(conn, org, date(2026, 3, 31))
    assert soldes(conn, org) == {"32": 176000, "6032": -176000, "36": 124000, "736": -124000}


# --- Creation d'entreprise -------------------------------------------------------------------------------------------

def test_creation_d_une_sarl_de_a_a_z(base):
    conn, _ = base
    associes = [{"nom": "Atse Kouadio", "apport": 600000}, {"nom": "Yao Marie", "apport": 400000}]
    with pytest.raises(ValueError, match="somme des apports"):
        creation.ouvrir_dossier(conn, "Akwaba Services", "SARL", 2000000, associes)
    with pytest.raises(ValueError, match="Capital insuffisant"):
        creation.ouvrir_dossier(conn, "Akwaba Industries", "SA", 1000000, associes)
    dossier = creation.ouvrir_dossier(conn, "Akwaba Services", "SARL", 1000000, associes, secteur="services_numeriques", siege="Abidjan, Cocody")
    etat = creation.avancement(conn, dossier)
    assert len(etat["etapes"]) == 9 and etat["prochaine"]["code"] == "forme" and etat["progression"] == 0
    with pytest.raises(ValueError, match="hors sequence"):
        creation.valider_etape(conn, dossier, "statuts", date(2026, 1, 5))
    with pytest.raises(ValueError, match="guichet unique"):
        creation.immatriculer(conn, dossier, "CI-ABJ-2026-B-00001", "2600001A", date(2026, 1, 20))
    for n, code in enumerate(("forme", "denomination", "statuts", "capital", "guichet")):
        etat = creation.valider_etape(conn, dossier, code, date(2026, 1, 5 + n))
    assert etat["prochaine"]["code"] == "annonce" and "Extrait des statuts" in etat["prochaine"]["pieces"]

    r = creation.immatriculer(conn, dossier, "CI-ABJ-2026-B-00001", "2600001A", date(2026, 1, 20))
    org = r["organisation_id"]
    assert soldes(conn, org) == {"521": 1000000, "101": -1000000}
    assert conn.execute("select raison_sociale, ncc, forme_juridique, secteur from organisations where id = %s", (org,)).fetchone() == \
        ("Akwaba Services", "2600001A", "SARL", "services_numeriques")
    assert [l[0] for l in conn.execute("select l.libelle from lignes_ecriture l where l.organisation_id = %s and l.credit > 0 order by l.credit desc", (org,))] == \
        ["Apport de Atse Kouadio", "Apport de Yao Marie"]
    with pytest.raises(ValueError, match="deja immatriculee"):
        creation.immatriculer(conn, dossier, "X", "Y", date(2026, 1, 21))
    # Les dernieres demarches se poursuivent apres l'immatriculation, jusqu'au bout.
    for n, code in enumerate(("annonce", "banque", "impots", "cnps")):
        etat = creation.valider_etape(conn, dossier, code, date(2026, 1, 25 + n))
    assert etat["progression"] == 1 and etat["prochaine"] is None and etat["statut"] == "immatriculee"

    # Un dossier n'est visible que de son auteur.
    conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (AUTRE,))
    assert conn.execute("select count(*) from dossiers_creation").fetchone()[0] == 0
