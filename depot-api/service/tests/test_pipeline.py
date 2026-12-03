"""Tests de bout en bout sur une base PostgreSQL locale, avec un lecteur factice a la place du modele d'IA."""
import json
import os
from datetime import date

import psycopg
import pytest

from compta.controles import controler
from compta.imputation import imputer
from compta.lecture import depuis_json
from compta.modeles import FactureExtraite
from compta.pipeline import corriger_et_valider, traiter_document

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
UTILISATEUR = "00000000-0000-0000-0000-0000000000f1"


class LecteurFactice:
    """Rend la facture decrite en JSON dans le fichier : aucun appel a un modele."""

    nom_modele = "factice"

    def lire(self, contenu: bytes, nom_fichier: str, natures=None) -> FactureExtraite:
        return depuis_json(json.loads(contenu), natures) if natures else depuis_json(json.loads(contenu))


def piece(**champs) -> bytes:
    base = dict(fournisseur="SIVOP Distribution", ncc="7654321B", numero="F-001", date_facture="2026-03-10",
                montant_ht=100000, montant_tva=18000, montant_ttc=118000, numero_fne="FNE-2026-000123",
                nature="marchandises", libelle="Cartons de savon", confiance_lecture=0.97)
    return json.dumps(base | champs).encode()


@pytest.fixture()
def base():
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (UTILISATEUR,))
        conn.execute("set role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (UTILISATEUR,))
        org = conn.execute("select creer_organisation('Boutique Test', '1111111A', 'SARL', 'reel_normal', 'entreprise', date '2026-01-01')").fetchone()[0]
        yield conn, str(org)


def comptes_de(conn, ecriture_id):
    return {r[0]: (r[1], r[2]) for r in conn.execute(
        "select c.numero, l.debit, l.credit from lignes_ecriture l join comptes c on c.id = l.compte_id where l.ecriture_id = %s",
        (ecriture_id,))}


def test_facture_claire_validee_sans_intervention(base):
    conn, org = base
    r = traiter_document(conn, org, piece(), "f1.json", LecteurFactice())
    assert r.statut == "comptabilise" and r.confiance >= 0.90
    assert comptes_de(conn, r.ecriture_id) == {"601": (100000, 0), "4452": (18000, 0), "401": (0, 118000)}
    assert conn.execute("select statut from ecritures where id = %s", (r.ecriture_id,)).fetchone()[0] == "validee"
    assert conn.execute("select count(*) from grand_livre where organisation_id = %s", (org,)).fetchone()[0] == 3


def test_meme_fichier_refuse(base):
    conn, org = base
    traiter_document(conn, org, piece(), "f1.json", LecteurFactice())
    assert traiter_document(conn, org, piece(), "copie.json", LecteurFactice()).statut == "doublon"
    assert conn.execute("select count(*) from ecritures where organisation_id = %s", (org,)).fetchone()[0] == 1


def test_meme_numero_autre_fichier_part_en_revision(base):
    conn, org = base
    traiter_document(conn, org, piece(), "f1.json", LecteurFactice())
    r = traiter_document(conn, org, piece(libelle="Meme facture rescannee"), "f1-bis.json", LecteurFactice())
    assert r.statut == "a_reviser"
    assert any(a.code == "facture_deja_saisie" for a in r.anomalies)


def test_total_incoherent_part_en_revision(base):
    conn, org = base
    r = traiter_document(conn, org, piece(numero="F-002", montant_ttc=120000), "f2.json", LecteurFactice())
    assert r.statut == "a_reviser" and r.confiance <= 0.30
    assert any(a.code == "total_incoherent" for a in r.anomalies)
    assert conn.execute("select statut from ecritures where id = %s", (r.ecriture_id,)).fetchone()[0] == "brouillon"


def test_facture_illisible_sans_ecriture(base):
    conn, org = base
    r = traiter_document(conn, org, piece(numero="F-003", date_facture=None, montant_ttc=None, montant_ht=None, montant_tva=None), "f3.json", LecteurFactice())
    assert r.statut == "a_reviser" and r.ecriture_id is None


def test_correction_apprise_pour_le_fournisseur(base):
    conn, org = base
    lecteur = LecteurFactice()
    r1 = traiter_document(conn, org, piece(numero="G-1", fournisseur="Garage Kone", ncc="2222222C", nature="autre"), "g1.json", lecteur)
    assert r1.statut == "a_reviser"  # nature inconnue : un humain decide
    corriger_et_valider(conn, org, r1.ecriture_id, "624")
    assert "624" in comptes_de(conn, r1.ecriture_id)

    r2 = traiter_document(conn, org, piece(numero="G-2", fournisseur="Garage Kone", ncc="2222222C", nature="autre", montant_ht=50000, montant_tva=9000, montant_ttc=59000), "g2.json", lecteur)
    assert r2.statut == "comptabilise"  # la regle apprise suffit desormais
    assert comptes_de(conn, r2.ecriture_id) == {"624": (50000, 0), "4454": (9000, 0), "401": (0, 59000)}


def test_immobilisation(base):
    conn, org = base
    r = traiter_document(conn, org, piece(numero="M-1", nature="materiel_immobilise", montant_ht=1000000, montant_tva=180000, montant_ttc=1180000), "m1.json", LecteurFactice())
    assert comptes_de(conn, r.ecriture_id) == {"244": (1000000, 0), "4451": (180000, 0), "481": (0, 1180000)}


def test_facture_sans_tva(base):
    conn, org = base
    r = traiter_document(conn, org, piece(numero="S-1", montant_tva=0, montant_ttc=100000, numero_fne=None), "s1.json", LecteurFactice())
    assert comptes_de(conn, r.ecriture_id) == {"601": (100000, 0), "401": (0, 100000)}


def test_balance_toujours_equilibree(base):
    conn, org = base
    for i in range(5):
        traiter_document(conn, org, piece(numero=f"B-{i}", montant_ht=10000 * (i + 1), montant_tva=1800 * (i + 1), montant_ttc=11800 * (i + 1)), f"b{i}.json", LecteurFactice())
    d, c = conn.execute("select sum(total_debit), sum(total_credit) from balance where organisation_id = %s", (org,)).fetchone()
    assert d == c == sum(11800 * (i + 1) for i in range(5))


def test_controles_unitaires():
    f = FactureExtraite(fournisseur="X", ncc="12AB", date_facture=date(2026, 1, 5), montant_ht=1000, montant_tva=100, montant_ttc=1100, nature="eau")
    codes = {a.code for a in controler(f, [0.18])}
    assert codes == {"taux_tva_inhabituel", "ncc_format", "fne_absente"}
    assert imputer(f, controler(f, [0.18])).confiance < 0.90  # trois alertes : sous le seuil


def test_reponse_du_modele_mal_formee():
    f = depuis_json({"montant_ttc": "abc", "date_facture": "32/13/2026", "nature": "n'importe quoi", "confiance_lecture": "haut"})
    assert f.montant_ttc is None and f.date_facture is None and f.nature == "autre" and f.confiance_lecture == 0.5


def test_avec_la_separation_des_taches_une_facture_claire_attend_un_second_regard(base):
    conn, org = base
    conn.execute("update organisations set separation_des_taches = true where id = %s", (org,))
    r = traiter_document(conn, org, piece(numero="F-900"), "f900.json", LecteurFactice())
    assert r.statut == "a_reviser"
    assert conn.execute("select statut::text from ecritures where id = %s", (r.ecriture_id,)).fetchone()[0] == "brouillon"
