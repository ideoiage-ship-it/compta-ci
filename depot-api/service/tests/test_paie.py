"""Paie : ITS, CNPS, CMU, taxes sur salaires, ecriture de paie et etats declaratifs."""
import os
from datetime import date

import psycopg
import pytest

from compta.paie import calculer_bulletin, charger_regles, etat_cnps, etat_its, generer_paie, its_brut, livre_de_paie

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
UTILISATEUR = "00000000-0000-0000-0000-0000000000c1"
COLLABORATEUR = "00000000-0000-0000-0000-0000000000c2"


def soldes(conn, org):
    return dict(conn.execute(
        """select c.numero, sum(l.debit - l.credit)::bigint from lignes_ecriture l
           join ecritures e on e.id = l.ecriture_id and e.statut = 'validee' join comptes c on c.id = l.compte_id
           where l.organisation_id = %s group by c.numero""", (org,)).fetchall())


@pytest.fixture()
def base():
    with psycopg.connect(DSN, autocommit=True) as conn:
        for u in (UTILISATEUR, COLLABORATEUR):
            conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (u,))
        conn.execute("set role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (UTILISATEUR,))
        org = str(conn.execute("select creer_organisation('Paie Test', '5555555M', 'SARL', 'reel_normal', 'entreprise', date '2026-01-01')").fetchone()[0])
        for matricule, nom, cnps, base_, transport, parts, cmu, embauche in (
                ("M001", "Kouassi Aya", "190001", 500000, 30000, 3, 4, "2024-02-01"),
                ("M002", "Koné Ibrahim", None, 75000, 0, 1, 1, "2025-06-01"),
                ("M003", "Yao Serge", "190003", 4000000, 0, 1, 1, "2026-02-15")):
            conn.execute(
                """insert into salaries (organisation_id, matricule, nom, numero_cnps, salaire_base, indemnite_transport, parts, personnes_cmu, date_embauche)
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s)""", (org, matricule, nom, cnps, base_, transport, parts, cmu, embauche))
        yield conn, org, charger_regles(conn, org, date(2026, 1, 31))


def test_bareme_its(base):
    _, _, regles = base
    tranches = regles["ITS.bareme_mensuel"]["tranches"]
    # Valeurs de controle publiees par plusieurs guides de paie pour le bareme en vigueur depuis 2024.
    assert [its_brut(b, tranches) for b in (75000, 150000, 240000, 300000, 500000, 800000, 1000000)] == [0, 12000, 26400, 39000, 81000, 144000, 192000]
    assert its_brut(2400000, tranches) == 528000 and its_brut(9000000, tranches) == 528000 + 1568000 + 320000


def test_bulletin_d_un_cadre_marie_deux_enfants(base):
    _, _, regles = base
    b = calculer_bulletin(regles, 500000, indemnite_transport=30000, parts=3, personnes_cmu=4)
    assert (b.its_brut, b.reduction_famille, b.its) == (81000, 22000, 59000)
    assert b.cnps_salarie == 31500 and b.cmu_salarie == 2000
    assert b.net_a_payer == 500000 + 30000 - 59000 - 31500 - 2000
    assert b.cnps_employeur == {"retraite": 38500, "prestations_familiales": 3750, "maternite": 563, "accidents_du_travail": 1500}
    assert b.taxes_employeur == {"contribution_employeur": 6000, "taxe_apprentissage": 2000, "formation_continue": 6000}
    assert b.cout_total == 530000 + 44313 + 2000 + 14000


def test_cas_limites(base):
    _, _, regles = base
    smig = calculer_bulletin(regles, 75000)
    assert smig.its == 0 and smig.cnps_salarie == 4725 and smig.net_a_payer == 75000 - 4725 - 500
    # La reduction pour charges de famille ne rend jamais l'impot negatif, et les parts sont plafonnees.
    assert calculer_bulletin(regles, 150000, parts=5).its == 0
    # Au-dessus du plafond, la retraite se calcule sur le plafond.
    haut = calculer_bulletin(regles, 4000000)
    assert haut.cnps_salarie == 212625 and haut.cnps_employeur["retraite"] == 259875
    assert calculer_bulletin(regles, 1000000, expatrie=True).taxes_employeur["contribution_employeur"] == 104000
    with pytest.raises(ValueError):
        calculer_bulletin(regles, 300000, taux_accident_travail=0.08)


def test_paie_du_mois_et_ecriture(base):
    conn, org, _ = base
    r = generer_paie(conn, org, date(2026, 1, 15), primes={"M002": 25000})
    assert r["salaries"] == 2          # M003 n'est pas encore embauche en janvier
    livre = {l["matricule"]: l for l in livre_de_paie(conn, org, date(2026, 1, 1))}
    assert livre["M001"]["net_a_payer"] == 437500 and livre["M002"]["brut_imposable"] == 100000
    assert livre["M002"]["its"] == 4000 and livre["M002"]["net_a_payer"] == 100000 - 4000 - 6300 - 500

    s = soldes(conn, org)
    assert s["661"] == 600000 and s["663"] == 30000
    assert s["422"] == -(437500 + 89200) and s["447"] == -63000
    assert s["641"] == -s["442"] == 16800
    assert s["664"] + s["661"] + s["663"] + s["641"] == -(s["422"] + s["447"] + s["431"] + s["442"])
    assert r["cout_total"] == s["661"] + s["663"] + s["664"] + s["641"]
    ecriture = conn.execute("select j.code, e.date_ecriture, e.origine::text from ecritures e join journaux j on j.id = e.journal_id where e.id = %s", (r["ecriture_id"],)).fetchone()
    assert ecriture == ("PAI", date(2026, 1, 31), "module")

    with pytest.raises(ValueError, match="deja comptabilisee"):
        generer_paie(conn, org, date(2026, 1, 1))
    with pytest.raises(psycopg.errors.RaiseException, match="comptabilise"):
        conn.execute("update bulletins set net_a_payer = 1 where organisation_id = %s", (org,))
    with pytest.raises(ValueError, match="matricules inconnus"):
        generer_paie(conn, org, date(2026, 2, 1), primes={"M999": 1})


def test_etats_declaratifs(base):
    conn, org, _ = base
    generer_paie(conn, org, date(2026, 2, 1))
    cnps = etat_cnps(conn, org, date(2026, 2, 1))
    assert cnps["effectif"] == 3 and cnps["sans_numero_cnps"] == ["M002"]
    assert [s["base_retraite"] for s in cnps["salaries"]] == [500000, 75000, 3375000]
    # Retraite : 14 % de la base plafonnee, parts salariale et patronale reunies.
    assert cnps["cotisations"]["retraite"] == 70000 + 10500 + 472500
    assert cnps["cotisations"]["prestations_familiales"] == 3750 * 3 and cnps["cmu"] == 6000
    its = etat_its(conn, org, date(2026, 2, 1))
    assert its["its_retenu"] == 59000 + 0 + its_brut(4000000, base[2]["ITS.bareme_mensuel"]["tranches"])
    assert its["base_imposable"] == 4575000 and its["contribution_employeur"] == 54900
    assert its["total_a_verser"] == its["its_retenu"] + 54900 + 18300 + 54900
    s = soldes(conn, org)
    assert -s["431"] == cnps["total_cnps"] + cnps["cmu"] and -s["447"] == its["its_retenu"]


def test_la_paie_est_confidentielle(base):
    conn, org, _ = base
    conn.execute("insert into membres (organisation_id, utilisateur_id, role) values (%s, %s, 'collaborateur')", (org, COLLABORATEUR))
    conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (COLLABORATEUR,))
    assert conn.execute("select count(*) from salaries where organisation_id = %s", (org,)).fetchone()[0] == 0
