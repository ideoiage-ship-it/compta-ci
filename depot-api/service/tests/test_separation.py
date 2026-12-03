"""Separation des taches : saisie, validation et cloture par des personnes differentes."""
import os
from datetime import date

import psycopg
import pytest

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
PROPRIETAIRE = "00000000-0000-0000-0000-0000000000a1"
COMPTABLE_1 = "00000000-0000-0000-0000-0000000000a2"
COMPTABLE_2 = "00000000-0000-0000-0000-0000000000a3"


def en_tant_que(conn, utilisateur):
    conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (utilisateur,))


def brouillon(conn, org, jour, libelle, montant, origine="manuel"):
    periode = conn.execute("select id from periodes where organisation_id = %s limit 1", (org,)).fetchone()[0]
    jid = conn.execute("select id from journaux where organisation_id = %s and code = 'OD'", (org,)).fetchone()[0]
    eid = conn.execute("insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle, origine) values (%s, %s, %s, %s, %s, %s) returning id",
                       (org, jid, periode, jour, libelle, origine)).fetchone()[0]
    for compte, debit, credit in (("521", montant, 0), ("101", 0, montant)):
        cid = conn.execute("select id from comptes where organisation_id = %s and numero = %s", (org, compte)).fetchone()[0]
        conn.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values (%s, %s, %s, %s, %s)", (org, eid, cid, debit, credit))
    return eid


def valider(conn, eid):
    conn.execute("update ecritures set statut = 'validee' where id = %s", (eid,))


@pytest.fixture()
def base():
    with psycopg.connect(DSN, autocommit=True) as conn:
        for u in (PROPRIETAIRE, COMPTABLE_1, COMPTABLE_2):
            conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (u,))
        conn.execute("set role authenticated")
        en_tant_que(conn, PROPRIETAIRE)
        org = str(conn.execute("select creer_organisation('Separation Test', '7777777K', 'SA', 'reel_normal', 'entreprise', date '2026-01-01')").fetchone()[0])
        for u in (COMPTABLE_1, COMPTABLE_2):
            conn.execute("insert into membres (organisation_id, utilisateur_id, role) values (%s, %s, 'comptable')", (org, u))
        yield conn, org


def test_sans_la_regle_la_validation_par_l_auteur_passe_mais_se_voit(base):
    conn, org = base
    en_tant_que(conn, COMPTABLE_1)
    eid = brouillon(conn, org, "2026-01-10", "Apport", 1000000)
    valider(conn, eid)
    constat = conn.execute("select ecriture_id, utilisateur_id::text, montant from conflits_de_taches where organisation_id = %s", (org,)).fetchall()
    assert constat == [(eid, COMPTABLE_1, 1000000)]


def test_l_auteur_ne_valide_pas_sa_saisie(base):
    conn, org = base
    conn.execute("update organisations set separation_des_taches = true where id = %s", (org,))
    en_tant_que(conn, COMPTABLE_1)
    eid = brouillon(conn, org, "2026-01-10", "Apport", 1000000)
    with pytest.raises(psycopg.errors.RaiseException, match="Separation des taches"):
        valider(conn, eid)
    en_tant_que(conn, COMPTABLE_2)
    valider(conn, eid)
    assert conn.execute("select statut::text, validee_par::text, cree_par::text from ecritures where id = %s", (eid,)).fetchone() == ("validee", COMPTABLE_2, COMPTABLE_1)
    assert conn.execute("select count(*) from conflits_de_taches where organisation_id = %s", (org,)).fetchone()[0] == 0


def test_les_ecritures_de_module_restent_possibles_et_l_origine_est_figee(base):
    conn, org = base
    conn.execute("update organisations set separation_des_taches = true where id = %s", (org,))
    en_tant_que(conn, COMPTABLE_1)
    valider(conn, brouillon(conn, org, "2026-01-31", "Dotation du mois", 50000, origine="module"))
    eid = brouillon(conn, org, "2026-02-05", "Saisie manuelle", 70000)
    with pytest.raises(psycopg.errors.RaiseException, match="origine"):
        conn.execute("update ecritures set origine = 'module' where id = %s", (eid,))


def test_la_cloture_releve_du_proprietaire(base):
    conn, org = base
    conn.execute("update organisations set separation_des_taches = true where id = %s", (org,))
    janvier = conn.execute("select id from periodes where organisation_id = %s and date_debut = date '2026-01-01'", (org,)).fetchone()[0]
    en_tant_que(conn, COMPTABLE_1)
    with pytest.raises(psycopg.errors.RaiseException, match="cloture"):
        conn.execute("update periodes set statut = 'cloturee' where id = %s", (janvier,))
    en_tant_que(conn, PROPRIETAIRE)
    conn.execute("update periodes set statut = 'cloturee' where id = %s", (janvier,))
    assert conn.execute("select statut::text from periodes where id = %s", (janvier,)).fetchone()[0] == "cloturee"


def test_seul_le_proprietaire_active_la_regle_et_c_est_trace(base):
    conn, org = base
    en_tant_que(conn, COMPTABLE_1)
    conn.execute("update organisations set separation_des_taches = true where id = %s", (org,))   # filtre par les droits : aucune ligne touchee
    en_tant_que(conn, PROPRIETAIRE)
    assert conn.execute("select separation_des_taches from organisations where id = %s", (org,)).fetchone()[0] is False
    conn.execute("update organisations set separation_des_taches = true where id = %s", (org,))
    trace = conn.execute("select utilisateur_id::text, apres from journal_audit where organisation_id = %s and nom_table = 'organisations'", (org,)).fetchall()
    assert trace == [(PROPRIETAIRE, {"separation_des_taches": True})]


def test_contre_passation_sous_separation_et_jamais_deux_fois(base):
    conn, org = base
    en_tant_que(conn, COMPTABLE_1)
    eid = brouillon(conn, org, "2026-01-10", "Apport saisi par erreur", 1000000)
    valider(conn, eid)
    en_tant_que(conn, PROPRIETAIRE)
    conn.execute("update organisations set separation_des_taches = true where id = %s", (org,))
    en_tant_que(conn, COMPTABLE_1)
    cp = conn.execute("select contrepasser_ecriture(%s, date '2026-01-15')", (eid,)).fetchone()[0]
    assert conn.execute("select statut::text from ecritures where id = %s", (cp,)).fetchone()[0] == "brouillon"
    with pytest.raises(psycopg.errors.RaiseException, match="deja une contre-passation"):
        conn.execute("select contrepasser_ecriture(%s, date '2026-01-16')", (eid,))
    en_tant_que(conn, COMPTABLE_2)
    valider(conn, cp)
    assert conn.execute("select coalesce(sum(debit - credit), 0) from grand_livre where organisation_id = %s and compte = '521'", (org,)).fetchone()[0] == 0
