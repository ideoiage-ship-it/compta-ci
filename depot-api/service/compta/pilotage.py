"""Pilotage : equilibre financier (fonds de roulement, BFR, tresorerie), valorisation prospective, capacite d'emprunt.

Les chiffres de depart viennent de la balance. Les hypotheses (croissance, taux, multiple) sont toujours saisies par
l'utilisateur : aucune valeur sectorielle n'est inventee ici. Resultats indicatifs, a faire valider avant tout usage externe.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from . import etats, liasse


def _arr(x) -> int:
    return int(Decimal(x).quantize(Decimal(1)))


def indicateurs(conn, org: str, au: date) -> dict:
    debut, _ = liasse._exercice(conn, org, au)
    bal = etats.balance(conn, org, debut, au)

    def s(*prefixes: str) -> int:
        """Solde debiteur net des comptes commencant par l'un des prefixes."""
        return sum(l.solde for l in bal if l.compte.startswith(prefixes))

    ca = -s("70")
    resultat = -(s("6") + s("7") + s("8"))
    dotations = s("68", "69")
    caf = resultat + dotations
    capitaux = -s("1") + resultat
    amortissements = -(s("28") + s("29"))
    immobilisations_brutes = s("2") - s("28") - s("29")
    fonds_de_roulement = capitaux + amortissements - immobilisations_brutes
    tresorerie = s("5")
    bfr = fonds_de_roulement - tresorerie
    creances = s("41")
    dettes_fournisseurs = -s("40")
    achats = s("60")
    dettes_financieres = -(s("16") + s("17"))
    return {
        "du": debut.isoformat(), "au": au.isoformat(), "chiffre_d_affaires": ca, "resultat_net": resultat, "caf": caf,
        "capitaux_propres": capitaux, "fonds_de_roulement": fonds_de_roulement, "besoin_en_fonds_de_roulement": bfr, "tresorerie_nette": tresorerie,
        "stocks": s("3"), "creances_clients": creances, "dettes_fournisseurs": dettes_fournisseurs, "dettes_financieres": dettes_financieres,
        "jours_de_clients": round(creances * 365 / ca) if ca > 0 else None,
        "jours_de_fournisseurs": round(dettes_fournisseurs * 365 / achats) if achats > 0 else None,
        "endettement": round(dettes_financieres / capitaux, 2) if capitaux > 0 else None,
        "dette_nette": dettes_financieres - tresorerie,
    }


def valorisation(flux_initial: int, croissance: float, taux: float, croissance_terminale: float, horizon: int = 5,
                 dette_nette: int = 0, multiple: float | None = None) -> dict:
    """Valeur par actualisation des flux (DCF) en deux scenarios : prudent (croissance reduite de moitie) et plan execute."""
    if not 1 <= horizon <= 15:
        raise ValueError("L'horizon doit etre entre 1 et 15 ans")
    if taux <= 0 or taux >= 100:
        raise ValueError("Le taux d'actualisation doit etre entre 0 et 100 %")
    if croissance_terminale >= taux:
        raise ValueError("La croissance terminale doit rester inferieure au taux d'actualisation")
    r, gt = Decimal(str(taux)) / 100, Decimal(str(croissance_terminale)) / 100

    def scenario(g: Decimal) -> dict:
        flux, total = [], Decimal(0)
        for t in range(1, horizon + 1):
            f = Decimal(flux_initial) * (1 + g) ** t
            flux.append(_arr(f))
            total += f / (1 + r) ** t
        terminale = Decimal(flux[-1]) * (1 + gt) / (r - gt) / (1 + r) ** horizon
        ve = total + terminale
        return {"flux": flux, "valeur_flux": _arr(total), "valeur_terminale": _arr(terminale), "valeur_entreprise": _arr(ve),
                "capitaux_propres": _arr(ve) - dette_nette}

    g = Decimal(str(croissance)) / 100
    resultat = {"prudent": scenario(g / 2), "plan_execute": scenario(g), "hypotheses": {
        "flux_initial": flux_initial, "croissance": croissance, "taux": taux, "croissance_terminale": croissance_terminale, "horizon": horizon, "dette_nette": dette_nette}}
    if multiple:
        valeur = _arr(Decimal(max(flux_initial, 0)) * Decimal(str(multiple)))
        resultat["multiple"] = {"coefficient": multiple, "valeur_entreprise": valeur, "capitaux_propres": valeur - dette_nette}
    return resultat


def capacite_d_emprunt(caf: int, annuites_existantes: int, taux: float, duree_annees: int, part_maximale: float = 60) -> dict:
    """Montant empruntable : la part de la CAF disponible apres les annuites deja dues finance des annuites constantes."""
    if not 1 <= duree_annees <= 30:
        raise ValueError("La duree doit etre entre 1 et 30 ans")
    if taux < 0 or taux >= 100:
        raise ValueError("Le taux doit etre entre 0 et 100 %")
    if not 0 < part_maximale <= 100:
        raise ValueError("La part maximale de la CAF doit etre entre 0 et 100 %")
    disponible = max(_arr(Decimal(max(caf, 0)) * Decimal(str(part_maximale)) / 100) - annuites_existantes, 0)
    r = Decimal(str(taux)) / 100
    facteur = Decimal(duree_annees) if r == 0 else (1 - (1 + r) ** -duree_annees) / r
    return {"annuite_disponible": disponible, "mensualite_disponible": disponible // 12, "capacite": _arr(Decimal(disponible) * facteur),
            "hypotheses": {"caf": caf, "annuites_existantes": annuites_existantes, "taux": taux, "duree_annees": duree_annees, "part_maximale": part_maximale}}
