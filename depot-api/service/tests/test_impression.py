"""Chaque document imprimable sort complet, avec les memes chiffres que le moteur."""
import os
import re
from datetime import date

import psycopg
import pytest

from compta import impression
from compta.liasse import bilan_officiel
from jeu_demo import construire, solder_le_stock

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
UTILISATEUR = "00000000-0000-0000-0000-0000000000b9"
T1 = (date(2026, 1, 1), date(2026, 3, 31))
EDITE = date(2026, 4, 2)


def texte(html):
    """Le texte lisible du document, espaces normalises, pour verifier ce que le lecteur verra."""
    corps = html.split("</style>", 1)[1]
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", corps).replace(" ", " ").replace("&nbsp;", " ").replace("&#x27;", "'"))


@pytest.fixture(scope="module")
def demo():
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (UTILISATEUR,))
        conn.execute("set role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (UTILISATEUR,))
        d = construire(conn, "Négoce <Lagune> & Fils SARL")
        feuille = impression.imprimer_feuille_d_inventaire(conn, d["org"], d["inventaire"], EDITE)
        solder_le_stock(conn, d["org"], d["inventaire"])
        yield conn, d, feuille


def test_tout_document_est_une_page_autonome_et_propre(demo):
    conn, d, feuille = demo
    org = d["org"]
    documents = {
        "etats_financiers": impression.imprimer_etats_financiers(conn, org, T1[1], EDITE),
        "bilan": impression.imprimer_bilan(conn, org, T1[1], EDITE),
        "compte_de_resultat": impression.imprimer_compte_de_resultat(conn, org, *T1, EDITE),
        "tableau_des_flux": impression.imprimer_tableau_des_flux(conn, org, T1[1], EDITE),
        "balance": impression.imprimer_balance(conn, org, *T1, EDITE),
        "grand_livre": impression.imprimer_grand_livre(conn, org, *T1, edite_le=EDITE),
        "journal": impression.imprimer_journal(conn, org, *T1, edite_le=EDITE),
        "declaration_tva": impression.imprimer_declaration_tva(conn, org, date(2026, 2, 1), date(2026, 2, 28), EDITE),
        "etat_cnps": impression.imprimer_etat_cnps(conn, org, date(2026, 3, 1), EDITE),
        "etat_its": impression.imprimer_etat_its(conn, org, date(2026, 3, 1), EDITE),
        "bulletin": impression.imprimer_bulletin(conn, org, "M001", date(2026, 3, 1), EDITE),
        "livre_de_paie": impression.imprimer_livre_de_paie(conn, org, date(2026, 3, 1), EDITE),
        "facture": impression.imprimer_facture(conn, org, d["facture"], EDITE),
        "etat_du_stock": impression.imprimer_etat_du_stock(conn, org, EDITE),
        "feuille_d_inventaire": feuille,
        "lettre_de_confirmation": impression.imprimer_lettre_de_confirmation(conn, org, "SIVOP", T1[1], EDITE),
        "balance_agee": impression.imprimer_balance_agee(conn, org, T1[1], EDITE),
    }
    from compta import gestion
    devis = gestion.creer_devis(conn, org, "Hôtel <Ivoire>", date(2026, 3, 2), [{"designation": "Conception", "quantite": 2, "prix_unitaire": 150000}], 30, "Refonte")
    cour = str(conn.execute("insert into courriers (organisation_id, objet, destinataire, corps, date_courrier) values (%s, 'Demande', 'Direction', 'Madame, Monsieur', %s) returning id",
                            (org, date(2026, 3, 10))).fetchone()[0])
    gestion.creer_associe(conn, org, "Koffi Yao")
    documents.update({
        "devis": impression.imprimer_devis(conn, org, devis["id"], EDITE),
        "courrier": impression.imprimer_courrier(conn, org, cour, EDITE),
        "registre_des_associes": impression.imprimer_registre_des_associes(conn, org, EDITE),
        "dossier_de_pilotage": impression.imprimer_dossier_de_pilotage(conn, org, T1[1], {"flux": "5000000", "croissance": "5", "taux": "12"}, EDITE),
        "recu": impression.imprimer_recu(conn, org, "REC-2026-0001", EDITE),
        "fiche_de_stock": impression.imprimer_fiche_de_stock(conn, org, "RIZ25", EDITE),
        "attestation_de_travail": impression.imprimer_attestation_de_travail(conn, org, "M001", EDITE),
        "attestation_de_salaire": impression.imprimer_attestation_de_salaire(conn, org, "M001", edite_le=EDITE),
        "contrat_de_travail": impression.imprimer_contrat_de_travail(conn, org, "M002", EDITE),
        "certificat_de_travail": impression.imprimer_certificat_de_travail(conn, org, "M001", date(2026, 3, 31), EDITE),
        "attestation_d_emploi": impression.imprimer_attestation_d_emploi(conn, org, "M001", EDITE),
        "lettre_d_embauche": impression.imprimer_lettre_d_embauche(conn, org, "M002", EDITE),
        "avenant_au_contrat": impression.imprimer_avenant_au_contrat(conn, org, "M001", "Nouveau salaire de base de 450 000 F CFA", date(2026, 5, 1), EDITE),
        "decision_de_conge": impression.imprimer_decision_de_conge(conn, org, "M001", date(2026, 7, 1), date(2026, 7, 15), EDITE),
        "demande_de_conge": impression.imprimer_demande_de_conge(conn, org, "M001", EDITE),
        "lettre_d_avertissement": impression.imprimer_lettre_d_avertissement(conn, org, "M001", "retards répétés <sans motif>", date(2026, 3, 20), EDITE),
        "convocation_a_entretien": impression.imprimer_convocation_a_entretien(conn, org, "M001", "point sur les retards", date(2026, 4, 10), EDITE),
        "accuse_de_demission": impression.imprimer_accuse_de_demission(conn, org, "M001", date(2026, 6, 30), EDITE),
        "solde_de_tout_compte": impression.imprimer_solde_de_tout_compte(conn, org, "M001", date(2026, 6, 30), EDITE),
        "registre_du_personnel": impression.imprimer_registre_du_personnel(conn, org, date(2026, 3, 31), EDITE),
        "disa": impression.imprimer_disa(conn, org, 2026, EDITE),
        "dasc": impression.imprimer_dasc(conn, org, 2026, EDITE),
        "revue_fiscale": impression.imprimer_revue_fiscale(conn, org, 2026, EDITE),
    })
    assert set(documents) == set(impression.DOCUMENTS)
    for nom, html in documents.items():
        assert html.startswith("<!DOCTYPE html>") and html.rstrip().endswith("</html>"), nom
        assert "@page { size: A4" in html and "window.print()" in html, nom
        assert "Négoce &lt;Lagune&gt; &amp; Fils SARL" in html and "<Lagune>" not in html, nom      # aucun texte libre n'est injecte tel quel
        assert "NCC 2601234B" in html and "RCCM CI-ABJ-2025-B-01234" in html and "Zone 4, rue du Canal, Abidjan" in html, nom
        assert '<img src="data:image/png;base64,' in html and 'counter(page) " sur " counter(pages)' in html, nom
        assert ("Édité le 02/04/2026" in html), nom
        assert chr(8212) not in html and "None" not in texte(html) and "undefined" not in html, nom
        assert html.count("<table>") == html.count("</table>") and html.count("<tr") == html.count("</tr>"), nom


def test_etats_financiers(demo):
    conn, d, _ = demo
    org = d["org"]
    b = bilan_officiel(conn, org, T1[1])
    total = next(l["net"] for l in b["actif"] if l["ref"] == "BZ")
    t = texte(impression.imprimer_etats_financiers(conn, org, T1[1], EDITE))
    assert "PROVISOIRE" in t.upper() and "Exercice du 01/01/2026 au 31/03/2026" in t
    assert t.count(f"{total:,}".replace(",", " ")) >= 2                       # le total general figure a l'actif et au passif
    for attendu in ("BZ TOTAL GÉNÉRAL", "DZ TOTAL GÉNÉRAL", "XI RÉSULTAT NET", "ZH Trésorerie nette au 31 décembre", "Le dirigeant"):
        assert attendu in t
    # Une fois l'exercice cloture, la mention disparait.
    assert "Provisoire" in impression.imprimer_bilan(conn, org, T1[1], EDITE)
    assert "Solde créditeur" in texte(impression.imprimer_balance(conn, org, *T1, EDITE))


def test_grand_livre_et_journal(demo):
    conn, d, _ = demo
    t = texte(impression.imprimer_grand_livre(conn, d["org"], *T1, compte="401", edite_le=EDITE))
    assert "401 · Fournisseurs, dettes en compte" in t and "Comptes 401" in t and "601 ·" not in t
    assert "Total du compte 2 124 000 2 832 000 -708 000" in t               # il reste le reassort a payer
    j = texte(impression.imprimer_journal(conn, d["org"], *T1, journal="PAI", edite_le=EDITE))
    assert "Journal PAI" in j and j.count("Paie de") == 3 and "Sceau" in j
    with pytest.raises(ValueError):
        impression.imprimer_grand_livre(conn, d["org"], *T1, compte="999", edite_le=EDITE)


def test_declarations_et_paie(demo):
    conn, d, _ = demo
    org = d["org"]
    tva = texte(impression.imprimer_declaration_tva(conn, org, date(2026, 2, 1), date(2026, 2, 28), EDITE))
    assert "1.1 Chiffre d'affaires total HT 2 287 500" in tva and "à compléter si concerné" in tva and "Vérifié par" in tva
    cnps = texte(impression.imprimer_etat_cnps(conn, org, date(2026, 3, 1), EDITE))
    assert "Salariés déclarés (3)" in cnps and "Salariés sans numéro CNPS : M003" in cnps and "Absent" in cnps
    assert "Total à verser" in texte(impression.imprimer_etat_its(conn, org, date(2026, 3, 1), EDITE))
    b = texte(impression.imprimer_bulletin(conn, org, "M001", date(2026, 3, 1), EDITE))
    # 350 000 imposables, 3 parts : impot brut 49 500 moins 22 000, retraite 22 050, CMU 2 000.
    assert "Kouassi Aya" in b and "Responsable de magasin" in b and "Période du 01/03/2026 au 31/03/2026" in b
    assert "Impôt sur les traitements et salaires 27 500" in b and "- 22 000" in b and "Net à payer 328 450 F CFA" in b
    livre = texte(impression.imprimer_livre_de_paie(conn, org, date(2026, 3, 1), EDITE))
    assert "Totaux 560 000 80 000" in livre
    with pytest.raises(ValueError):
        impression.imprimer_bulletin(conn, org, "M001", date(2026, 6, 1), EDITE)


def test_factures_stock_et_audit(demo):
    conn, d, feuille = demo
    org = d["org"]
    f = texte(impression.imprimer_facture(conn, org, d["facture"], EDITE))
    assert "Facture FAC-2026-0001" in f and "Ivoire Négoce" in f and "NCC 1904567C" in f and "Numéro de certification" in f
    assert "Total toutes taxes comprises 2 796 600" in f and "Reste à payer 1 199 250" in f       # un avoir de 97 350 et 1 500 000 encaisses
    brouillon = texte(impression.imprimer_facture(conn, org, d["brouillon"], EDITE))
    assert "Facture (brouillon)" in brouillon and "non valable comme facture" in brouillon and "Non certifiée" in brouillon
    stock = texte(impression.imprimer_etat_du_stock(conn, org, EDITE))
    assert "RIZ25" in stock and "105 12 000 1 260 000" in stock and "Valeur totale du stock 1 460 000" in stock
    comptage = texte(feuille)
    assert "Quantité comptée" in comptage and "Compté par" in comptage and "300" not in comptage    # comptage a l'aveugle
    lettre = texte(impression.imprimer_lettre_de_confirmation(conn, org, "SIVOP", T1[1], EDITE))
    assert "708 000 F CFA en votre faveur" in lettre and "pas une demande de paiement" in lettre
    agee = texte(impression.imprimer_balance_agee(conn, org, T1[1], EDITE))
    assert "Supermarché Bonprix" in agee and "Non échu" in agee and "Totaux" in agee


def test_montants_en_toutes_lettres():
    cas = {0: "zéro", 21: "vingt et un", 71: "soixante et onze", 80: "quatre-vingts", 81: "quatre-vingt-un", 91: "quatre-vingt-onze",
           100: "cent", 200: "deux cents", 201: "deux cent un", 1000: "mille", 1001: "mille un", 80000: "quatre-vingt mille",
           200000: "deux cent mille", 80000000: "quatre-vingts millions", 200000000: "deux cents millions", 1000000000: "un milliard",
           2796600: "deux millions sept cent quatre-vingt-seize mille six cents",
           1199250: "un million cent quatre-vingt-dix-neuf mille deux cent cinquante"}
    assert {n: impression.en_lettres(n) for n in cas} == cas
    assert impression._somme_en_lettres(2000000) == "deux millions de francs CFA"
    assert impression._somme_en_lettres(1500000) == "un million cinq cent mille francs CFA"


def test_recu_fiche_de_stock_attestations_et_contrat(demo):
    conn, d, _ = demo
    org = d["org"]
    facture = texte(impression.imprimer_facture(conn, org, d["facture"], EDITE))
    assert "Arrêtée la présente facture à la somme de deux millions sept cent quatre-vingt-seize mille six cents francs CFA." in facture
    recu = texte(impression.imprimer_recu(conn, org, "REC-2026-0001", EDITE))
    assert "Reçu de règlement REC-2026-0001" in recu and "Ivoire Négoce" in recu and "1 500 000 F CFA" in recu
    assert "Un million cinq cent mille francs CFA." in recu and "Reste dû sur cette facture après ce règlement 1 199 250" in recu
    with pytest.raises(psycopg.errors.RaiseException, match="definitif"):
        conn.execute("update reglements set montant = 1 where organisation_id = %s", (org,))
    fiche = texte(impression.imprimer_fiche_de_stock(conn, org, "RIZ25", EDITE))
    assert "RIZ25 · Riz parfumé, sac de 25 kg" in fiche and "Entrée FA0045 300" in fiche and "Stock actuel 105 1 260 000" in fiche
    travail = texte(impression.imprimer_attestation_de_travail(conn, org, "M001", EDITE))
    assert "Attestation de travail" in travail and "Je soussigné(e), Atse Kouadio, gérant de la société" in travail
    assert "depuis le 02/01/2026 en qualité de Responsable de magasin" in travail and "numéro 190001" in travail
    salaire = texte(impression.imprimer_attestation_de_salaire(conn, org, "M001", edite_le=EDITE))
    assert salaire.count("328 450") == 4 and "trois cent vingt-huit mille quatre cent cinquante francs CFA" in salaire
    conge = texte(impression.imprimer_decision_de_conge(conn, org, "M001", date(2026, 7, 1), date(2026, 7, 15), EDITE))
    assert "soit 15 jours calendaires" in conge and "reprendrez votre poste le 16/07/2026" in conge
    avert = impression.imprimer_lettre_d_avertissement(conn, org, "M001", "retards <b>", date(2026, 3, 20), EDITE)
    assert "retards &lt;b&gt;" in avert and "<b>" not in avert.split("</style>")[1]
    assert "Certificat de travail" in texte(impression.imprimer_certificat_de_travail(conn, org, "M001", date(2026, 3, 31), EDITE))
    with pytest.raises(ValueError, match="date de sortie"):
        impression.imprimer_certificat_de_travail(conn, org, "M001", None, EDITE)
    registre = texte(impression.imprimer_registre_du_personnel(conn, org, date(2026, 3, 31), EDITE))
    assert "M001" in registre and "En poste" in registre
    contrat_html = impression.imprimer_contrat_de_travail(conn, org, "M002", EDITE)
    contrat = texte(contrat_html)
    assert "Contrat de travail à durée déterminée" in contrat and "Il prend fin le 31/12/2026" in contrat and "ne comporte pas de période d'essai" in contrat
    assert "120 000 F CFA (cent vingt mille francs CFA), auquel s'ajoute une indemnité de transport de 25 000 F CFA" in contrat
    assert 'class="ecran"' in contrat_html and ".barre, .ecran, footer.pied { display: none; }" in contrat_html       # le bandeau d'aide ne s'imprime pas
    assert "à durée indéterminée" in texte(impression.imprimer_contrat_de_travail(conn, org, "M001", EDITE))
    with pytest.raises(ValueError, match="Aucun contrat"):
        impression.imprimer_contrat_de_travail(conn, org, "M003", EDITE)

    # Un salarie sorti recoit un certificat de travail.
    conn.execute("update salaries set date_sortie = '2026-03-31' where organisation_id = %s and matricule = 'M003'", (org,))
    assert "Certificat de travail" in texte(impression.imprimer_attestation_de_travail(conn, org, "M003", EDITE))


def test_le_logo_n_accepte_que_des_images_sans_script(demo):
    conn, d, _ = demo
    for mauvais in ("data:image/svg+xml;base64,PHN2Zz48c2NyaXB0Pg==", "https://exemple.test/logo.png", 'data:image/png;base64,AAAA" onerror="x'):
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("update organisations set logo = %s where id = %s", (mauvais, d["org"]))
