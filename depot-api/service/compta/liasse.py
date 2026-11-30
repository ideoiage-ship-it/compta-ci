"""Etats financiers annuels selon les modeles du SYSCOHADA revise (systeme normal).

Bilan, compte de resultat et tableau des flux de tresorerie, poste par poste avec leurs references,
pour l'exercice et l'exercice precedent. Les modeles sont lus dans la base : ce module ne connait aucun poste.
Chaque etat se controle lui-meme : tout compte mouvemente doit trouver un poste, l'actif egale le passif,
le resultat du compte de resultat egale celui du bilan, et le tableau des flux retombe sur la tresorerie du bilan.
"""
from __future__ import annotations

from datetime import date, timedelta


def _modele(conn, org: str, type_: str, jour: date) -> list[dict]:
    r = conn.execute(
        """select m.lignes from modeles_declarations m join organisations o on m.pays in (o.pays, 'OHADA')
           where o.id = %s and m.type = %s and m.date_debut <= %s and (m.date_fin is null or m.date_fin >= %s)
           order by (m.pays <> 'OHADA') desc, m.date_debut desc limit 1""", (org, type_, jour, jour)).fetchone()
    if not r:
        raise ValueError(f"Aucun modele {type_} en vigueur au {jour}")
    return r[0]


def _exercice(conn, org: str, jour: date) -> tuple[date, date]:
    r = conn.execute("select date_debut, date_fin from exercices where organisation_id = %s and %s between date_debut and date_fin",
                     (org, jour)).fetchone()
    if not r:
        raise ValueError(f"Aucun exercice ne contient le {jour}")
    return r


def _mouvements(conn, org: str, debut: date, fin: date, a_nouveaux: bool | None = None) -> dict[str, tuple[int, int]]:
    """Total debit et credit par compte. a_nouveaux : True pour l'ouverture seule, False pour l'activite seule."""
    filtre = {None: "", True: "and j.type = 'a_nouveaux'", False: "and j.type <> 'a_nouveaux'"}[a_nouveaux]
    return {c: (d, k) for c, d, k in conn.execute(
        f"""select c.numero, sum(l.debit)::bigint, sum(l.credit)::bigint from lignes_ecriture l
            join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
            join journaux j on j.id = e.journal_id join comptes c on c.id = l.compte_id
            where l.organisation_id = %s and e.date_ecriture between %s and %s {filtre}
            group by c.numero""", (org, debut, fin)).fetchall()}


def _soldes(mouvements: dict[str, tuple[int, int]]) -> dict[str, int]:
    return {c: d - k for c, (d, k) in mouvements.items() if d != k}


def _plus_long_prefixe(compte: str, prefixes: list[str], sauf: list[str]) -> int:
    if any(compte.startswith(s) for s in sauf):
        return 0
    return max((len(p) for p in prefixes if compte.startswith(p)), default=0)


def _ventiler(modeles: list[list[dict]], soldes: dict[str, int], classes: str) -> tuple[dict[str, dict[str, int]], list[str]]:
    """Range chaque compte dans le poste au prefixe le plus long. Retourne les montants par reference et les comptes sans poste."""
    postes = [l for m in modeles for l in m if "comptes" in l]
    montants = {l["ref"]: {"brut": 0, "amort": 0} for l in postes}
    orphelins = []
    for compte, solde in sorted(soldes.items()):
        if compte[0] not in classes:
            continue
        meilleur, score, colonne = None, 0, "brut"
        for l in postes:
            sens = l.get("sens")
            if not sens or (sens == "debiteur") == (solde > 0):
                n = _plus_long_prefixe(compte, l["comptes"], l.get("sauf", []))
                if n > score:
                    meilleur, score, colonne = l, n, "brut"
            n = _plus_long_prefixe(compte, l.get("amort", []), [])
            if n > score:
                meilleur, score, colonne = l, n, "amort"
        if meilleur is None:
            orphelins.append(compte)
        else:
            montants[meilleur["ref"]][colonne] += solde
    return montants, orphelins


def _totaliser(modele: list[dict], valeurs: dict[str, int]) -> dict[str, int]:
    """Calcule les lignes de total, qui peuvent s'appuyer sur d'autres totaux quel que soit leur ordre."""
    totaux = {l["ref"]: l["total"] for l in modele if "total" in l}
    def valeur(ref: str) -> int:
        if ref not in valeurs:
            valeurs[ref] = sum(valeur(r) for r in totaux[ref])
        return valeurs[ref]
    for ref in totaux:
        valeur(ref)
    return valeurs


def _bilan_a(conn, org: str, jour: date) -> tuple[dict, dict]:
    debut, _ = _exercice(conn, org, jour)
    soldes = _soldes(_mouvements(conn, org, debut, jour))
    m_actif, m_passif = _modele(conn, org, "BILAN_ACTIF", jour), _modele(conn, org, "BILAN_PASSIF", jour)
    montants, orphelins = _ventiler([m_actif, m_passif], soldes, "12345")
    if orphelins:
        raise ValueError("Comptes de bilan sans poste dans le modele : " + ", ".join(orphelins))
    resultat = -sum(s for c, s in soldes.items() if c[0] in "678")

    actif = {}
    for l in m_actif:
        if "comptes" in l:
            brut, amort = montants[l["ref"]]["brut"], -montants[l["ref"]]["amort"]
            actif[l["ref"]] = {"brut": brut, "amort": amort, "net": brut - amort}
    postes = dict(actif)
    for colonne in ("brut", "amort", "net"):
        for ref, v in _totaliser(m_actif, {r: a[colonne] for r, a in postes.items()}).items():
            actif.setdefault(ref, {})[colonne] = v

    passif = {l["ref"]: -montants[l["ref"]]["brut"] + (resultat if l.get("resultat") else 0) for l in m_passif if "comptes" in l}
    _totaliser(m_passif, passif)
    if actif["BZ"]["net"] != passif["DZ"]:
        raise ValueError(f"Bilan desequilibre : actif {actif['BZ']['net']}, passif {passif['DZ']}")
    return actif, passif


def _exercice_precedent(conn, org: str, debut: date) -> tuple[date, date] | None:
    return conn.execute("select date_debut, date_fin from exercices where organisation_id = %s and date_fin = %s",
                        (org, debut - timedelta(days=1))).fetchone()


def bilan_officiel(conn, org: str, jour: date) -> dict:
    """Bilan au modele SYSCOHADA : actif en brut, amortissements et net ; passif ; colonne de l'exercice precedent."""
    debut, _ = _exercice(conn, org, jour)
    actif, passif = _bilan_a(conn, org, jour)
    precedent = _exercice_precedent(conn, org, debut)
    actif_n1, passif_n1 = _bilan_a(conn, org, precedent[1]) if precedent else ({}, {})
    return {
        "date_arrete": jour.isoformat(),
        "actif": [{"ref": l["ref"], "libelle": l["libelle"], "total": "total" in l, **actif[l["ref"]],
                   "net_n1": actif_n1.get(l["ref"], {}).get("net")} for l in _modele(conn, org, "BILAN_ACTIF", jour)],
        "passif": [{"ref": l["ref"], "libelle": l["libelle"], "total": "total" in l, "montant": passif[l["ref"]],
                    "montant_n1": passif_n1.get(l["ref"])} for l in _modele(conn, org, "BILAN_PASSIF", jour)],
    }


def _resultat_sur(conn, org: str, debut: date, fin: date) -> dict[str, int]:
    soldes = _soldes(_mouvements(conn, org, debut, fin, a_nouveaux=False))
    modele = _modele(conn, org, "COMPTE_RESULTAT", fin)
    montants, orphelins = _ventiler([modele], soldes, "678")
    if orphelins:
        raise ValueError("Comptes de gestion sans poste dans le modele : " + ", ".join(orphelins))
    # Produits en positif, charges en negatif, comme dans le modele officiel.
    valeurs = _totaliser(modele, {ref: -m["brut"] for ref, m in montants.items()})
    if valeurs["XI"] != -sum(s for c, s in soldes.items() if c[0] in "678"):
        raise ValueError("Compte de resultat incoherent avec la balance")
    return valeurs


def compte_de_resultat_officiel(conn, org: str, debut: date, fin: date) -> dict:
    """Compte de resultat au modele SYSCOHADA, avec l'exercice precedent quand la periode est un exercice entier."""
    valeurs = _resultat_sur(conn, org, debut, fin)
    precedent = _exercice_precedent(conn, org, debut) if (debut, fin) == tuple(_exercice(conn, org, fin)) else None
    n1 = _resultat_sur(conn, org, *precedent) if precedent else {}
    return {"debut": debut.isoformat(), "fin": fin.isoformat(),
            "lignes": [{"ref": l["ref"], "libelle": l["libelle"], "total": "total" in l, "montant": valeurs[l["ref"]],
                        "montant_n1": n1.get(l["ref"])} for l in _modele(conn, org, "COMPTE_RESULTAT", fin)]}


def tableau_des_flux(conn, org: str, jour: date) -> dict:
    """Tableau des flux de tresorerie de l'exercice, de son ouverture a la date demandee.

    Methode indirecte a partir des soldes d'ouverture (a-nouveaux) et des mouvements de l'exercice.
    Simplifications a valider : les dettes sur immobilisations restent dans le passif circulant, la tresorerie
    est prise avant depreciation, et le partage des cessions entre corporel et financier est approche.
    """
    debut, _ = _exercice(conn, org, jour)
    ouverture = _soldes(_mouvements(conn, org, debut, jour, a_nouveaux=True))
    mouvements = _mouvements(conn, org, debut, jour, a_nouveaux=False)
    cloture = _soldes(_mouvements(conn, org, debut, jour))

    def solde(soldes: dict[str, int], prefixes: tuple[str, ...], sauf: tuple[str, ...] = (), sens: str | None = None) -> int:
        return sum(s for c, s in soldes.items() if c.startswith(prefixes) and not c.startswith(sauf or ("#",))
                   and (sens is None or (sens == "debiteur") == (s > 0)))

    def variation(prefixes, sauf=(), sens=None) -> int:
        return solde(cloture, prefixes, sauf, sens) - solde(ouverture, prefixes, sauf, sens)

    def debits(*prefixes: str) -> int:
        return sum(d for c, (d, _) in mouvements.items() if c.startswith(prefixes))

    def credits(*prefixes: str) -> int:
        return sum(k for c, (_, k) in mouvements.items() if c.startswith(prefixes))

    def charge(*prefixes: str) -> int:
        return debits(*prefixes) - credits(*prefixes)

    resultat = -charge("6", "7", "8")
    dotations = charge("681", "691", "697", "85")
    reprises = -charge("791", "797", "798", "799", "86")
    valeur_cedee, prix_cession = charge("81"), -charge("82")
    subventions = credits("14")

    # Amortissements et depreciations sortis avec les biens cedes : ce que les dotations nettes n'expliquent pas
    # dans la variation des comptes d'amortissement, de depreciation et de provision.
    cumul = -(variation(("28", "29", "39", "49", "59", "15", "19")) + variation(("14",))) - subventions
    amortissements_sortis = dotations - reprises - cumul
    cessions = prix_cession + credits("21", "22", "23", "24", "25", "26", "27") - amortissements_sortis - valeur_cedee
    cessions_financieres = min(credits("26", "27"), max(cessions, 0))

    capital = -variation(("10",))
    reserves = -variation(("11", "12", "13"))
    autres_dettes = -variation(("18",))
    v = {
        "tresorerie_ouverture": solde(ouverture, ("5",), ("59",)),
        "cafg": resultat + dotations - reprises + valeur_cedee - prix_cession,
        "variation_actif_hao": -variation(("48",), (), "debiteur"),
        "variation_stocks": -variation(("3",), ("39",)),
        "variation_creances": -variation(("40", "41", "42", "43", "44", "45", "46", "47"), (), "debiteur"),
        "variation_passif_circulant": -variation(("4",), ("49",), "crediteur"),
        "acquisitions_incorporelles": -debits("21"),
        "acquisitions_corporelles": -debits("22", "23", "24", "25"),
        "acquisitions_financieres": -debits("26", "27"),
        "cessions_corporelles": cessions - cessions_financieres,
        "cessions_financieres": cessions_financieres,
        "augmentation_capital": max(capital, 0) + max(reserves, 0),
        "subventions_recues": subventions,
        "prelevements_capital": min(capital, 0),
        "dividendes": min(reserves, 0),
        "emprunts": credits("16", "17"),
        "autres_dettes_financieres": max(autres_dettes, 0),
        "remboursements": -debits("16", "17") + min(autres_dettes, 0),
    }
    modele = _modele(conn, org, "TFT", jour)
    valeurs = _totaliser(modele, {l["ref"]: v[l["cle"]] for l in modele if "cle" in l})
    tresorerie = solde(cloture, ("5",), ("59",))
    if valeurs["ZH"] != tresorerie:
        raise ValueError(f"Tableau des flux incoherent : {valeurs['ZH']} calcule, {tresorerie} en tresorerie au bilan")
    return {"debut": debut.isoformat(), "fin": jour.isoformat(),
            "lignes": [{"ref": l["ref"], "libelle": l["libelle"], "total": "total" in l, "montant": valeurs[l["ref"]]} for l in modele]}


def liasse(conn, org: str, jour: date) -> dict:
    """Les trois etats de l'exercice, controles entre eux."""
    debut, _ = _exercice(conn, org, jour)
    b, cr, tft = bilan_officiel(conn, org, jour), compte_de_resultat_officiel(conn, org, debut, jour), tableau_des_flux(conn, org, jour)
    resultat_bilan = next(l["montant"] for l in b["passif"] if l["ref"] == "CJ")
    resultat_cr = next(l["montant"] for l in cr["lignes"] if l["ref"] == "XI")
    report = sum(s for c, s in _soldes(_mouvements(conn, org, debut, jour)).items() if c.startswith("13"))
    if resultat_bilan + report != resultat_cr:
        raise ValueError("Le resultat du bilan ne correspond pas a celui du compte de resultat")
    return {"bilan": b, "compte_de_resultat": cr, "tableau_des_flux": tft}
