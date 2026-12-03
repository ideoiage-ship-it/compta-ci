"""Le meme moteur, parametre selon le secteur de l'entreprise."""
import json
import os

import psycopg
import pytest

from compta.imputation import COMPTES_PAR_NATURE
from compta.lecture import consigne, depuis_json
from compta.pipeline import traiter_document

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
UTILISATEUR = "00000000-0000-0000-0000-0000000000f3"
SECTEURS = [
    "general", "commerce_detail", "supermarche", "usine", "clinique", "hopital", "cabinet_juridique",
    "micro_commerce", "negoce_import_export", "cooperative_agricole", "exploitation_agricole", "agro_industrie",
    "btp", "transport_logistique", "restauration", "hotellerie", "ecole_privee", "pharmacie", "ong_association",
    "immobilier", "services_numeriques", "mobile_money",
]


class LecteurFactice:
    nom_modele = "factice"

    def lire(self, contenu, nom_fichier, natures=None):
        return depuis_json(json.loads(contenu), natures)


@pytest.fixture()
def conn():
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute("insert into auth.users (id) values (%s) on conflict do nothing", (UTILISATEUR,))
        c.execute("set role authenticated")
        c.execute("select set_config('request.jwt.claim.sub', %s, false)", (UTILISATEUR,))
        yield c


def creer(conn, secteur):
    return str(conn.execute(
        "select creer_organisation(%s, null, 'SARL', 'reel_normal', 'entreprise', date '2026-01-01', %s)",
        (f"Test {secteur}", secteur)).fetchone()[0])


def facture(**champs) -> bytes:
    base = dict(fournisseur="Fournisseur Test", ncc="5555555E", numero="X-1", date_facture="2026-04-02",
                montant_ht=200000, montant_tva=36000, montant_ttc=236000, numero_fne="FNE-1",
                libelle="Achat", confiance_lecture=0.97)
    return json.dumps(base | champs).encode()


def lignes(conn, ecriture_id):
    return {r[0]: (r[1], r[2]) for r in conn.execute(
        "select c.numero, l.debit, l.credit from lignes_ecriture l join comptes c on c.id = l.compte_id where l.ecriture_id = %s",
        (ecriture_id,))}


@pytest.mark.parametrize("secteur", SECTEURS)
def test_chaque_profil_s_installe_et_reste_coherent(conn, secteur):
    org = creer(conn, secteur)
    # Tous les comptes cites par les correspondances existent dans le plan de l'organisation.
    manquants = conn.execute(
        """select n.nature, x.numero from correspondances_nature n
           cross join lateral (values (n.compte_charge), (n.compte_tva), (n.compte_fournisseur)) x(numero)
           where n.organisation_id = %s
             and not exists (select 1 from comptes c where c.organisation_id = n.organisation_id and c.numero = x.numero)""",
        (org,)).fetchall()
    assert manquants == []
    natures = {r[0] for r in conn.execute("select nature from correspondances_nature where organisation_id = %s", (org,))}
    assert set(COMPTES_PAR_NATURE) <= natures  # le socle general est toujours la


def test_profil_general_identique_a_la_table_python(conn):
    org = creer(conn, "general")
    en_base = {r[0]: (r[1], r[2], r[3]) for r in conn.execute(
        "select nature, compte_charge, compte_tva, compte_fournisseur from correspondances_nature where organisation_id = %s", (org,))}
    assert en_base == COMPTES_PAR_NATURE


def test_clinique(conn):
    org = creer(conn, "clinique")
    comptes = {r[0] for r in conn.execute("select numero from comptes where organisation_id = %s", (org,))}
    assert {"70611", "70612", "41111", "41112"} <= comptes  # actes par type, part patient et part assurance
    axes = {r[0] for r in conn.execute("select code from axes_analytiques where organisation_id = %s", (org,))}
    assert {"CONS", "HOSP", "LABO", "BLOC", "PHAR"} == axes
    modules = conn.execute("select modules from organisations where id = %s", (org,)).fetchone()[0]
    assert "tiers_payant" in modules and "comptabilite" in modules

    r = traiter_document(conn, org, facture(nature="consommables_medicaux", libelle="Gants et seringues"), "c1.json", LecteurFactice())
    assert r.statut == "comptabilise"
    assert lignes(conn, r.ecriture_id) == {"604": (200000, 0), "4452": (36000, 0), "401": (0, 236000)}

    r = traiter_document(conn, org, facture(numero="X-2", nature="materiel_medical", libelle="Echographe"), "c2.json", LecteurFactice())
    assert lignes(conn, r.ecriture_id) == {"241": (200000, 0), "4451": (36000, 0), "481": (0, 236000)}


def test_usine(conn):
    org = creer(conn, "usine")
    r = traiter_document(conn, org, facture(nature="sous_traitance", libelle="Sechage du bois"), "u1.json", LecteurFactice())
    assert lignes(conn, r.ecriture_id) == {"621": (200000, 0), "4454": (36000, 0), "401": (0, 236000)}
    assert conn.execute("select count(*) from journaux where organisation_id = %s and code = 'PRD'", (org,)).fetchone()[0] == 1


def test_cabinet_juridique(conn):
    org = creer(conn, "cabinet_juridique")
    r = traiter_document(conn, org, facture(nature="debours_clients", montant_tva=0, montant_ttc=200000, numero_fne=None, libelle="Frais avances dossier"), "j1.json", LecteurFactice())
    assert lignes(conn, r.ecriture_id) == {"47191": (200000, 0), "401": (0, 200000)}


def test_nature_d_un_autre_secteur_non_reconnue(conn):
    org = creer(conn, "commerce_detail")
    r = traiter_document(conn, org, facture(nature="consommables_medicaux"), "d1.json", LecteurFactice())
    assert r.statut == "a_reviser"  # ramenee a "autre", donc un humain decide
    assert "638" in lignes(conn, r.ecriture_id)


def test_consigne_de_lecture_adaptee(conn):
    org = creer(conn, "supermarche")
    natures = tuple(r[0] for r in conn.execute("select nature from correspondances_nature where organisation_id = %s", (org,)))
    assert "emballages" in consigne(natures) and "consommables_medicaux" not in consigne(natures)


def test_secteur_inconnu_refuse(conn):
    with pytest.raises(psycopg.errors.RaiseException):
        creer(conn, "astronautique")


def test_changement_de_secteur_apres_coup(conn):
    org = creer(conn, "general")
    conn.execute("select appliquer_profil(%s, 'usine')", (org,))
    natures = {r[0] for r in conn.execute("select nature from correspondances_nature where organisation_id = %s", (org,))}
    assert "sous_traitance" in natures


def test_tous_les_profils_de_la_base_sont_testes(conn):
    en_base = {r[0] for r in conn.execute("select code from profils_sectoriels")}
    assert en_base == set(SECTEURS)


def test_cooperative_paie_ses_producteurs(conn):
    org = creer(conn, "cooperative_agricole")
    r = traiter_document(conn, org, facture(nature="achats_aux_producteurs", montant_tva=0, montant_ttc=200000, numero_fne=None, libelle="Cacao bord champ"), "k1.json", LecteurFactice())
    assert lignes(conn, r.ecriture_id) == {"601": (200000, 0), "40111": (0, 200000)}


def test_btp_et_transport(conn):
    org = creer(conn, "btp")
    r = traiter_document(conn, org, facture(nature="location_d_engins", libelle="Pelle hydraulique"), "b1.json", LecteurFactice())
    assert lignes(conn, r.ecriture_id) == {"622": (200000, 0), "4454": (36000, 0), "401": (0, 236000)}
    assert {"CH1", "CH2", "SIEGE"} == {x[0] for x in conn.execute("select code from axes_analytiques where organisation_id = %s", (org,))}

    org = creer(conn, "transport_logistique")
    r = traiter_document(conn, org, facture(nature="vehicules", libelle="Camion"), "t1.json", LecteurFactice())
    assert lignes(conn, r.ecriture_id) == {"245": (200000, 0), "4451": (36000, 0), "481": (0, 236000)}
