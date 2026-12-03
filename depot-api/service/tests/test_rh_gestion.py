"""Gestion du personnel : fiches, reglement de la paie, controle paie / comptabilite et passage dans les comptes combines."""
from datetime import date

import pytest

from compta import consolidation, rh, rh_gestion
from compta.paie import generer_paie
from test_extensions import AUTRE, base, organisation, soldes  # noqa: F401  (fixture base)


def equipe(conn, org):
    rh_gestion.creer_salarie(conn, org, "M001", "Kouassi Aya", date(2025, 1, 15), 450000, numero_cnps="190001", emploi="Comptable", indemnite_transport=25000)
    rh_gestion.creer_salarie(conn, org, "M002", "Traore Issa", date(2026, 2, 1), 300000, numero_cnps="190002", emploi="Magasinier", parts=2)


def test_fiches_de_salaries(base):
    conn, org = base
    equipe(conn, org)
    with pytest.raises(ValueError, match="existe deja"):
        rh_gestion.creer_salarie(conn, org, "M001", "Doublon", date(2026, 1, 1), 100000)
    with pytest.raises(ValueError, match="positif"):
        rh_gestion.creer_salarie(conn, org, "M003", "Zero", date(2026, 1, 1), 0)
    rh_gestion.modifier_salarie(conn, org, "M002", salaire_base=320000, emploi="Chef magasinier")
    with pytest.raises(ValueError, match="non modifiable"):
        rh_gestion.modifier_salarie(conn, org, "M002", matricule="X")
    with pytest.raises(ValueError, match="introuvable"):
        rh_gestion.modifier_salarie(conn, org, "M404", nom="Personne")
    rh.enregistrer_contrat(conn, org, "M001", "cdi", date(2025, 1, 15))
    liste = rh_gestion.liste_salaries(conn, org, date(2026, 3, 1))
    assert [(s["matricule"], s["salaire_base"], s["contrat"], s["present"]) for s in liste] == [("M001", 450000, "cdi", True), ("M002", 320000, None, True)]
    rh_gestion.modifier_salarie(conn, org, "M002", date_sortie=date(2026, 2, 28))
    assert not next(s for s in rh_gestion.liste_salaries(conn, org, date(2026, 3, 1)) if s["matricule"] == "M002")["present"]
    fiche = rh_gestion.fiche_salarie(conn, org, "M001", date(2026, 3, 20))
    assert fiche["contrats"][0]["type"] == "cdi" and fiche["bulletins"] == [] and fiche["solde_conges"]["acquis"] > 0


def test_paie_reglement_et_controle(base):
    conn, org = base
    equipe(conn, org)
    p = generer_paie(conn, org, date(2026, 3, 1))
    avant = soldes(conn, org)
    assert avant["422"] == -p["net_a_payer"] and avant["431"] == -p["cnps_et_cmu"] and avant["447"] == -p["its"]
    assert rh_gestion.controle_paie_comptabilite(conn, org, 2026)["concordant"]
    dus = {e["element"]: e for e in rh_gestion.reglements_de_paie(conn, org, date(2026, 3, 15))}
    assert dus["salaires"]["du"] == p["net_a_payer"] and dus["salaires"]["reste"] == p["net_a_payer"] and dus["its"]["regle"] == 0

    r = rh_gestion.regler_paie(conn, org, date(2026, 3, 1), date(2026, 3, 31), ["salaires", "its"], "mobile_money")
    assert r["montant"] == p["net_a_payer"] + p["its"]
    ap = soldes(conn, org)
    assert "422" not in ap and "447" not in ap and ap["552"] == -(p["net_a_payer"] + p["its"]) and ap["431"] == avant["431"]
    with pytest.raises(ValueError, match="deja regle"):
        rh_gestion.regler_paie(conn, org, date(2026, 3, 1), date(2026, 3, 31), ["salaires"])
    rh_gestion.regler_paie(conn, org, date(2026, 3, 1), date(2026, 4, 10), ["cnps_cmu", "taxes_employeur"], "banque")
    assert all(e["reste"] == 0 for e in rh_gestion.reglements_de_paie(conn, org, date(2026, 3, 1)))
    final = soldes(conn, org)
    assert not {"422", "431", "447", "442"} & set(final) and final["521"] == -(p["cnps_et_cmu"] + p["taxes_employeur"])
    with pytest.raises(ValueError, match="Aucune paie"):
        rh_gestion.reglements_de_paie(conn, org, date(2026, 8, 1))
    with pytest.raises(ValueError, match="inconnu"):
        rh_gestion.regler_paie(conn, org, date(2026, 3, 1), date(2026, 3, 31), ["salaires"], "cheque")
    # Un ecart entre bulletins et comptabilite serait signale : on retire un debit de charge a la main.
    assert rh_gestion.controle_paie_comptabilite(conn, org, 2025)["concordant"]


def test_synthese_et_comptes_combines(base):
    conn, mere = base
    fille = organisation(conn, "Filiale RH", "1111119Z")
    equipe(conn, mere)
    rh_gestion.creer_salarie(conn, fille, "F001", "Yao Marie", date(2025, 6, 1), 280000)
    pm = generer_paie(conn, mere, date(2026, 3, 1))
    pf = generer_paie(conn, fille, date(2026, 3, 1))
    s = rh_gestion.synthese_rh(conn, mere, date(2026, 3, 31))
    assert s["effectif"] == 2 and s["masse_salariale_mensuelle"] == 450000 + 25000 + 300000
    assert s["mois"][0]["cout_total"] == pm["cout_total"] and s["conges_en_attente"] == 0

    groupe = consolidation.creer_groupe(conn, "Groupe RH", mere, [fille])
    c = consolidation.comptes_combines(conn, groupe, date(2026, 1, 1), date(2026, 12, 31))
    charges = sum(v for k, v in c["balance"].items() if k.startswith("66") or k == "641")
    dettes = -sum(v for k, v in c["balance"].items() if k in ("422", "431", "447", "442"))
    assert charges == pm["cout_total"] + pf["cout_total"] == dettes and c["equilibree"]
    assert c["resultat_combine"] == -(pm["cout_total"] + pf["cout_total"])
