"""Notes annexes : tableaux calcules sur l'entreprise de demonstration, verifies a la main."""
import os
from datetime import date

import psycopg
import pytest

from compta import annexes
from jeu_demo import construire

DSN = os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test")
UTILISATEUR = "00000000-0000-0000-0000-0000000000e1"
JOUR = date(2026, 3, 31)


@pytest.fixture(scope="module")
def demo():
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (UTILISATEUR,))
        conn.execute("set role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (UTILISATEUR,))
        d = construire(conn, "Annexes Test SARL", "2601299C")
        yield conn, d["org"]


def test_tableau_des_immobilisations(demo):
    conn, org = demo
    conn.execute(
        """insert into immobilisations (organisation_id, libelle, compte_immobilisation, compte_amortissement, valeur_origine, date_mise_en_service, duree_mois)
           values (%s, 'Camionnette', '245', '2845', 6000000, '2026-02-01', 60), (%s, 'Ordinateur', '2444', '28444', 600000, '2025-06-01', 36)""", (org, org))
    ids = dict(conn.execute("select libelle, id from immobilisations where organisation_id = %s", (org,)).fetchall())
    conn.execute("insert into dotations (immobilisation_id, organisation_id, mois, montant) values (%s, %s, '2026-02-01', 100000), (%s, %s, '2026-03-01', 100000)",
                 (ids["Camionnette"], org, ids["Camionnette"], org))
    t = annexes.immobilisations(conn, org, JOUR)
    assert [l["libelle"] for l in t["lignes"]] == ["Ordinateur", "Camionnette"]
    camion = t["lignes"][1]
    assert (camion["valeur_brute"], camion["amortissements"], camion["valeur_nette"], camion["acquise_dans_l_exercice"]) == (6000000, 200000, 5800000, True)
    assert t["total"] == {"valeur_brute": 6600000, "amortissements": 200000, "valeur_nette": 6400000}
    assert annexes.immobilisations(conn, org, date(2026, 1, 31))["total"]["valeur_brute"] == 600000      # le camion n'existe pas encore


def test_creances_dettes_capital_et_notes_a_rediger(demo):
    conn, org = demo
    cd = annexes.creances_et_dettes(conn, org, JOUR)
    for nature in ("creances_clients", "dettes_fournisseurs"):
        assert cd[nature]["total"] == sum(v for k, v in cd[nature].items() if k != "total")
    # Les memes ecritures, vues un an plus tard, passent dans la tranche la plus ancienne.
    plus_tard = annexes.creances_et_dettes(conn, org, date(2027, 6, 30))
    assert plus_tard["creances_clients"]["total"] == cd["creances_clients"]["total"]
    assert plus_tard["creances_clients"]["plus_d_un_an"] == cd["creances_clients"]["total"]
    ce = annexes.capital_et_effectif(conn, org, JOUR)
    assert set(ce) == {"capital_social", "effectif_a_la_cloture", "charges_de_personnel"} and ce["effectif_a_la_cloture"] >= 1
    complet = annexes.notes_annexes(conn, org, JOUR, {"methodes_comptables": "Coût historique, amortissement linéaire."})
    notes = {n["code"]: n for n in complet["notes"]}
    assert not notes["methodes_comptables"]["a_rediger"] and notes["engagements_hors_bilan"]["a_rediger"] and notes["engagements_hors_bilan"]["texte"] is None
