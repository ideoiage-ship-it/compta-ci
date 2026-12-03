"""Stocks : cout moyen pondere, inventaire physique et variation de stock."""
import os
from datetime import date
from decimal import Decimal

import psycopg
import pytest

from compta.outils import controles_avant_cloture
from compta.stocks import (compter, comptabiliser_variation, creer_article, ecarts_d_inventaire, entrer, etat_du_stock,
                           fiche_de_stock, sortir)

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
UTILISATEUR = "00000000-0000-0000-0000-0000000000b1"
LECTEUR = "00000000-0000-0000-0000-0000000000b2"


def soldes(conn, org):
    return dict(conn.execute(
        """select c.numero, sum(l.debit - l.credit)::bigint from lignes_ecriture l
           join ecritures e on e.id = l.ecriture_id and e.statut = 'validee' join comptes c on c.id = l.compte_id
           where l.organisation_id = %s group by c.numero""", (org,)).fetchall())


@pytest.fixture()
def base():
    with psycopg.connect(DSN, autocommit=True) as conn:
        for u in (UTILISATEUR, LECTEUR):
            conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (u,))
        conn.execute("set role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (UTILISATEUR,))
        org = str(conn.execute("select creer_organisation('Stock Test', '6666666L', 'SARL', 'reel_normal', 'entreprise', date '2026-01-01')").fetchone()[0])
        riz = creer_article(conn, org, "RIZ25", "Riz parfumé sac 25 kg", "sac", seuil_alerte=20)
        yield conn, org, riz


def test_cout_moyen_pondere(base):
    conn, org, riz = base
    entrer(conn, riz, date(2026, 1, 5), 100, 12000, "BL 001")
    entrer(conn, riz, date(2026, 1, 20), 50, 15000, "BL 002")       # 150 sacs pour 1 950 000 : cout moyen 13 000
    sortir(conn, riz, date(2026, 1, 25), 60, "Ventes de la semaine")
    assert etat_du_stock(conn, org) == [{"code": "RIZ25", "libelle": "Riz parfumé sac 25 kg", "unite": "sac", "quantite": Decimal("90.000"),
                                         "valeur": 1170000, "cout_moyen": 13000, "a_reapprovisionner": False}]
    fiche = fiche_de_stock(conn, riz)
    assert [(f["type"], f["quantite"], f["valeur"], f["valeur_stock"]) for f in fiche] == [
        ("entree", 100, 1200000, 1200000), ("entree", 50, 750000, 1950000), ("sortie", -60, -780000, 1170000)]


def test_la_derniere_sortie_emporte_le_reliquat_d_arrondi(base):
    conn, org, riz = base
    entrer(conn, riz, date(2026, 1, 5), 3, 3333)
    sortir(conn, riz, date(2026, 1, 6), 1)
    sortir(conn, riz, date(2026, 1, 7), 2)
    assert conn.execute("select quantite, valeur from articles where id = %s", (riz,)).fetchone() == (0, 0)
    assert etat_du_stock(conn, org)[0]["a_reapprovisionner"] is True


def test_regles_garanties_par_la_base(base):
    conn, org, riz = base
    entrer(conn, riz, date(2026, 2, 10), 10, 12000)
    with pytest.raises(psycopg.errors.RaiseException, match="Stock insuffisant"):
        sortir(conn, riz, date(2026, 2, 11), 11)
    with pytest.raises(psycopg.errors.RaiseException, match="plus recent"):
        entrer(conn, riz, date(2026, 2, 1), 5, 12000)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("update articles set quantite = 999 where id = %s", (riz,))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("insert into mouvements_stock (organisation_id, article_id, date_mouvement, type, quantite, valeur) values (%s, %s, '2026-02-12', 'entree', 5, 1)", (org, riz))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("insert into articles (organisation_id, code, libelle, quantite) values (%s, 'X', 'X', 50)", (org,))
    with pytest.raises(psycopg.errors.RaiseException, match="ne se supprime pas"):
        conn.execute("delete from articles where id = %s", (riz,))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("delete from mouvements_stock where article_id = %s", (riz,))
    assert conn.execute("select quantite from articles where id = %s", (riz,)).fetchone()[0] == 10

    # Un membre sans droit d'ecriture ne mouvemente pas le stock, meme en appelant la fonction.
    conn.execute("insert into membres (organisation_id, utilisateur_id, role) values (%s, %s, 'lecteur')", (org, LECTEUR))
    conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (LECTEUR,))
    with pytest.raises(psycopg.errors.RaiseException, match="Droits insuffisants"):
        entrer(conn, riz, date(2026, 2, 12), 1, 1)


def test_inventaire_physique(base):
    conn, org, riz = base
    huile = creer_article(conn, org, "HUILE5", "Huile bidon 5 L", "bidon")
    entrer(conn, riz, date(2026, 3, 1), 100, 12000)
    entrer(conn, huile, date(2026, 3, 1), 40, 5000)
    inv = conn.execute("select ouvrir_inventaire(%s, date '2026-03-31')", (org,)).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException, match="deja en cours"):
        conn.execute("select ouvrir_inventaire(%s, date '2026-03-31')", (org,))
    compter(conn, inv, "RIZ25", 97)
    with pytest.raises(psycopg.errors.RaiseException, match="incomplet"):
        conn.execute("select valider_inventaire(%s)", (inv,))
    compter(conn, inv, "HUILE5", 40)
    assert ecarts_d_inventaire(conn, inv) == [{"code": "RIZ25", "libelle": "Riz parfumé sac 25 kg", "theorique": 100, "compte": 97, "ecart": -3, "valeur_ecart": -36000}]
    assert conn.execute("select valider_inventaire(%s)", (inv,)).fetchone()[0] == 1
    assert conn.execute("select quantite, valeur from articles where id = %s", (riz,)).fetchone() == (97, 1164000)
    with pytest.raises(psycopg.errors.RaiseException, match="ne se modifie pas"):
        compter(conn, inv, "RIZ25", 100)
    with pytest.raises(ValueError):
        compter(conn, inv, "INCONNU", 1)


def test_variation_de_stock_en_comptabilite(base):
    conn, org, riz = base
    pagne = creer_article(conn, org, "PF01", "Pagne tissé fini", "piece", compte_stock="36", compte_variation="736")
    entrer(conn, riz, date(2026, 1, 5), 100, 12000)
    entrer(conn, pagne, date(2026, 1, 15), 10, 20000)
    r = comptabiliser_variation(conn, org, date(2026, 1, 31))
    assert r["ecarts"] == {"31": 1200000, "36": 200000} and r["valeur_du_stock"] == 1400000
    assert soldes(conn, org) == {"31": 1200000, "6031": -1200000, "36": 200000, "736": -200000}
    with pytest.raises(ValueError, match="deja comptabilisee"):
        comptabiliser_variation(conn, org, date(2026, 1, 31))

    sortir(conn, riz, date(2026, 2, 20), 40)             # il reste 60 sacs, soit 720 000
    r = comptabiliser_variation(conn, org, date(2026, 2, 28))
    assert r["ecarts"] == {"31": -480000}
    s = soldes(conn, org)
    assert s["31"] == 720000 and s["6031"] == -720000 and s["36"] == 200000

    r = comptabiliser_variation(conn, org, date(2026, 3, 31))   # rien n'a bouge : aucune ecriture, mais la date est notee
    assert r["ecriture_id"] is None and r["ecarts"] == {}


def test_la_cloture_attend_l_inventaire_et_la_variation(base):
    conn, org, riz = base
    entrer(conn, riz, date(2026, 1, 5), 100, 12000)
    inv = conn.execute("select ouvrir_inventaire(%s, date '2026-01-31')", (org,)).fetchone()[0]
    codes = lambda: {a["code"] for a in controles_avant_cloture(conn, org, date(2026, 1, 1), date(2026, 1, 31)) if a["bloquant"]}
    assert codes() == {"inventaire_en_cours", "variation_de_stock"}
    with pytest.raises(ValueError, match="inventaire est en cours"):
        comptabiliser_variation(conn, org, date(2026, 1, 31))
    compter(conn, inv, "RIZ25", 100)
    conn.execute("select valider_inventaire(%s)", (inv,))
    comptabiliser_variation(conn, org, date(2026, 1, 31))
    assert codes() == set()


def test_un_stock_repris_sans_mouvement_n_est_pas_remis_a_zero(base):
    conn, org, riz = base
    periode = conn.execute("select id from periodes where organisation_id = %s limit 1", (org,)).fetchone()[0]
    jid = conn.execute("select id from journaux where organisation_id = %s and code = 'AN'", (org,)).fetchone()[0]
    eid = conn.execute("insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle) values (%s, %s, %s, '2026-01-01', 'Reprise') returning id", (org, jid, periode)).fetchone()[0]
    for compte, debit, credit in (("31", 300000, 0), ("101", 0, 300000)):
        cid = conn.execute("select id from comptes where organisation_id = %s and numero = %s", (org, compte)).fetchone()[0]
        conn.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values (%s, %s, %s, %s, %s)", (org, eid, cid, debit, credit))
    conn.execute("update ecritures set statut = 'validee' where id = %s", (eid,))
    r = comptabiliser_variation(conn, org, date(2026, 1, 31))      # l'article existe mais n'a aucun mouvement
    assert r["ecarts"] == {} and soldes(conn, org)["31"] == 300000
