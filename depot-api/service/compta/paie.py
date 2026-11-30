"""Paie ivoirienne : bulletin, ITS, CNPS, CMU, taxes sur salaires, ecriture de paie et etats declaratifs.

Le calcul est une fonction pure : il recoit les regles en vigueur et ne lit aucun taux ailleurs.
Simplifications a valider par un expert-comptable : pas de prorata d'entree ou de sortie en cours de mois,
pas d'heures supplementaires ni d'avantages en nature, ITS calcule mois par mois sans regularisation annuelle.
"""
from __future__ import annotations

import json

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal


def _arrondi(x) -> int:
    return int(Decimal(str(x)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _fin_de_mois(mois: date) -> date:
    return date(mois.year + (mois.month == 12), mois.month % 12 + 1, 1) - timedelta(days=1)


@dataclass
class Bulletin:
    brut_imposable: int
    indemnites_non_imposables: int
    its_brut: int
    reduction_famille: int
    its: int
    cnps_salarie: int
    cmu_salarie: int
    net_a_payer: int
    cnps_employeur: dict = field(default_factory=dict)
    cmu_employeur: int = 0
    taxes_employeur: dict = field(default_factory=dict)

    @property
    def total_cnps_employeur(self) -> int:
        return sum(self.cnps_employeur.values())

    @property
    def total_taxes_employeur(self) -> int:
        return sum(self.taxes_employeur.values())

    @property
    def cout_total(self) -> int:
        return (self.brut_imposable + self.indemnites_non_imposables + self.total_cnps_employeur
                + self.cmu_employeur + self.total_taxes_employeur)

    def en_json(self) -> dict:
        return {"its_brut": self.its_brut, "reduction_famille": self.reduction_famille,
                "cnps_employeur": self.cnps_employeur, "taxes_employeur": self.taxes_employeur, "cout_total": self.cout_total}


def charger_regles(conn, org: str, jour: date) -> dict:
    """Regles de paie en vigueur a une date, pour le pays de l'organisation."""
    lignes = conn.execute(
        """select r.impot || '.' || r.code, r.parametres from regles_fiscales r join organisations o on o.pays = r.pays
           where o.id = %s and r.impot in ('ITS', 'CNPS', 'CMU', 'TAXES_SALAIRES')
             and r.date_debut <= %s and (r.date_fin is null or r.date_fin >= %s)
           order by r.date_debut""", (org, jour, jour)).fetchall()
    regles = dict(lignes)   # la regle la plus recente l'emporte
    attendues = ("ITS.bareme_mensuel", "ITS.reduction_charges_famille", "CNPS.retraite", "CNPS.prestations_familiales",
                 "CNPS.maternite", "CNPS.accidents_du_travail", "CMU.cotisation", "TAXES_SALAIRES.employeur")
    manquantes = [r for r in attendues if r not in regles]
    if manquantes:
        raise ValueError("Regles de paie absentes au " + jour.isoformat() + " : " + ", ".join(manquantes))
    return regles


def its_brut(base: int, tranches: list[dict]) -> int:
    """Impot progressif par tranches sur la base mensuelle."""
    impot, bas = Decimal(0), 0
    for t in tranches:
        haut = t["jusqu_a"]
        dans_la_tranche = (base if haut is None else min(base, haut)) - bas
        if dans_la_tranche <= 0:
            break
        impot += Decimal(dans_la_tranche) * Decimal(str(t["taux"]))
        if haut is None:
            break
        bas = haut
    return _arrondi(impot)


def calculer_bulletin(regles: dict, salaire_base: int, primes_imposables: int = 0, indemnite_transport: int = 0,
                      parts: float = 1, personnes_cmu: int = 1, taux_accident_travail: float = 0.02, expatrie: bool = False) -> Bulletin:
    brut = salaire_base + primes_imposables

    brut_its = its_brut(brut, regles["ITS.bareme_mensuel"]["tranches"])
    famille = regles["ITS.reduction_charges_famille"]
    demi_parts = int((min(float(parts), famille["parts_max"]) - 1) * 2)
    reduction = min(brut_its, demi_parts * famille["par_demi_part"])
    its = brut_its - reduction

    retraite = regles["CNPS.retraite"]
    base_retraite = min(brut, retraite["plafond"])
    cnps_salarie = _arrondi(base_retraite * Decimal(str(retraite["taux_salarie"])))

    at = regles["CNPS.accidents_du_travail"]
    if not at["taux_min"] <= taux_accident_travail <= at["taux_max"]:
        raise ValueError(f"Taux d'accident du travail hors des bornes CNPS : {taux_accident_travail}")
    pf, mat = regles["CNPS.prestations_familiales"], regles["CNPS.maternite"]
    cnps_employeur = {
        "retraite": _arrondi(base_retraite * Decimal(str(retraite["taux_employeur"]))),
        "prestations_familiales": _arrondi(min(brut, pf["plafond"]) * Decimal(str(pf["taux_employeur"]))),
        "maternite": _arrondi(min(brut, mat["plafond"]) * Decimal(str(mat["taux_employeur"]))),
        "accidents_du_travail": _arrondi(min(brut, at["plafond"]) * Decimal(str(taux_accident_travail))),
    }

    cmu = regles["CMU.cotisation"]
    cmu_salarie = personnes_cmu * cmu["par_personne_salarie"]
    cmu_employeur = personnes_cmu * cmu["par_personne_employeur"]

    taxes = regles["TAXES_SALAIRES.employeur"]
    taxes_employeur = {
        "contribution_employeur": _arrondi(brut * Decimal(str(taxes["contribution_expatrie" if expatrie else "contribution_local"]))),
        "taxe_apprentissage": _arrondi(brut * Decimal(str(taxes["apprentissage"]))),
        "formation_continue": _arrondi(brut * Decimal(str(taxes["formation_continue"]))),
    }

    net = brut + indemnite_transport - its - cnps_salarie - cmu_salarie
    if net < 0:
        raise ValueError("Net a payer negatif : verifier les elements du bulletin")
    return Bulletin(brut, indemnite_transport, brut_its, reduction, its, cnps_salarie, cmu_salarie, net,
                    cnps_employeur, cmu_employeur, taxes_employeur)


def generer_paie(conn, org: str, mois: date, primes: dict[str, int] | None = None) -> dict:
    """Calcule les bulletins du mois pour les salaries presents et passe l'ecriture de paie.

    primes : primes imposables du mois par matricule. Refuse un mois deja comptabilise.
    """
    mois = mois.replace(day=1)
    fin = _fin_de_mois(mois)
    primes = primes or {}
    if conn.execute("select 1 from bulletins where organisation_id = %s and mois = %s and statut = 'comptabilise'", (org, mois)).fetchone():
        raise ValueError(f"La paie de {mois.strftime('%m/%Y')} est deja comptabilisee")
    regles = charger_regles(conn, org, fin)
    taux_at = float(conn.execute("select taux_accident_travail from organisations where id = %s", (org,)).fetchone()[0])
    salaries = conn.execute(
        """select id, matricule, nom, salaire_base, indemnite_transport, parts, personnes_cmu, expatrie from salaries
           where organisation_id = %s and date_embauche <= %s and (date_sortie is null or date_sortie >= %s)
           order by matricule""", (org, fin, mois)).fetchall()
    if not salaries:
        raise ValueError("Aucun salarie present sur ce mois")
    inconnus = set(primes) - {s[1] for s in salaries}
    if inconnus:
        raise ValueError("Primes pour des matricules inconnus ou absents : " + ", ".join(sorted(inconnus)))

    bulletins = [(s, calculer_bulletin(regles, s[3], primes.get(s[1], 0), s[4], float(s[5]), s[6], taux_at, s[7])) for s in salaries]
    t = {
        "661": sum(b.brut_imposable for _, b in bulletins),
        "663": sum(b.indemnites_non_imposables for _, b in bulletins),
        "664": sum(b.total_cnps_employeur + b.cmu_employeur for _, b in bulletins),
        "641": sum(b.total_taxes_employeur for _, b in bulletins),
    }
    credits = {
        "422": sum(b.net_a_payer for _, b in bulletins),
        "447": sum(b.its for _, b in bulletins),
        "431": sum(b.cnps_salarie + b.cmu_salarie + b.total_cnps_employeur + b.cmu_employeur for _, b in bulletins),
        "442": t["641"],
    }
    assert sum(t.values()) == sum(credits.values())

    with conn.transaction(), conn.cursor() as cur:
        cur.execute("delete from bulletins where organisation_id = %s and mois = %s", (org, mois))
        cur.execute("select id from journaux where organisation_id = %s and code = 'PAI'", (org,))
        journal = cur.fetchone()[0]
        cur.execute("select id from periodes where organisation_id = %s limit 1", (org,))
        cur.execute(
            """insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle, origine)
               values (%s, %s, %s, %s, %s, 'module') returning id""",
            (org, journal, cur.fetchone()[0], fin, f"Paie de {mois.strftime('%m/%Y')}"))
        eid = cur.fetchone()[0]
        for numero, debit, credit in [(c, m, 0) for c, m in t.items()] + [(c, 0, m) for c, m in credits.items()]:
            if debit or credit:
                cur.execute("select id from comptes where organisation_id = %s and numero = %s", (org, numero))
                r = cur.fetchone()
                if not r:
                    raise ValueError(f"Compte {numero} absent du plan de comptes")
                cur.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values (%s, %s, %s, %s, %s)",
                            (org, eid, r[0], debit, credit))
        cur.execute("update ecritures set statut = 'validee' where id = %s", (eid,))
        for s, b in bulletins:
            cur.execute(
                """insert into bulletins (organisation_id, salarie_id, mois, brut_imposable, indemnites_non_imposables, its, cnps_salarie,
                                          cmu_salarie, net_a_payer, cnps_employeur, cmu_employeur, taxes_employeur, detail, statut, ecriture_id)
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, 'comptabilise', %s)""",
                (org, s[0], mois, b.brut_imposable, b.indemnites_non_imposables, b.its, b.cnps_salarie, b.cmu_salarie, b.net_a_payer,
                 b.total_cnps_employeur, b.cmu_employeur, b.total_taxes_employeur, json.dumps(b.en_json()), eid))
    return {"ecriture_id": str(eid), "salaries": len(bulletins), "masse_salariale": t["661"] + t["663"],
            "net_a_payer": credits["422"], "its": credits["447"], "cnps_et_cmu": credits["431"], "taxes_employeur": credits["442"],
            "cout_total": sum(t.values())}


def livre_de_paie(conn, org: str, mois: date) -> list[dict]:
    lignes = conn.execute(
        """select s.matricule, s.nom, b.brut_imposable, b.indemnites_non_imposables, b.its, b.cnps_salarie, b.cmu_salarie, b.net_a_payer,
                  b.cnps_employeur, b.cmu_employeur, b.taxes_employeur
           from bulletins b join salaries s on s.id = b.salarie_id
           where b.organisation_id = %s and b.mois = %s order by s.matricule""", (org, mois.replace(day=1))).fetchall()
    cles = ("matricule", "nom", "brut_imposable", "indemnites", "its", "cnps_salarie", "cmu_salarie", "net_a_payer",
            "cnps_employeur", "cmu_employeur", "taxes_employeur")
    return [dict(zip(cles, l)) for l in lignes]


def etat_cnps(conn, org: str, mois: date) -> dict:
    """Bases et cotisations du mois par branche, pour preparer la declaration CNPS.

    Ce n'est pas le formulaire officiel : sa mise en page reste a reprendre du modele en vigueur de la CNPS.
    """
    mois = mois.replace(day=1)
    regles = charger_regles(conn, org, _fin_de_mois(mois))
    lignes = conn.execute(
        """select s.matricule, s.nom, s.numero_cnps, b.brut_imposable, b.cnps_salarie, b.detail->'cnps_employeur', b.cmu_salarie + b.cmu_employeur
           from bulletins b join salaries s on s.id = b.salarie_id
           where b.organisation_id = %s and b.mois = %s order by s.matricule""", (org, mois)).fetchall()
    plafond = regles["CNPS.retraite"]["plafond"]
    branches = {"retraite": 0, "prestations_familiales": 0, "maternite": 0, "accidents_du_travail": 0}
    salaries = []
    for matricule, nom, numero, brut, part_salarie, employeur, cmu in lignes:
        for b in branches:
            branches[b] += employeur[b]
        salaries.append({"matricule": matricule, "nom": nom, "numero_cnps": numero, "brut": brut, "base_retraite": min(brut, plafond)})
    part_salariale = sum(l[4] for l in lignes)
    branches["retraite"] += part_salariale
    return {"mois": mois.isoformat(), "effectif": len(lignes), "salaries": salaries, "cotisations": branches,
            "total_cnps": sum(branches.values()), "cmu": sum(l[6] for l in lignes),
            "sans_numero_cnps": [s["matricule"] for s in salaries if not s["numero_cnps"]]}


def etat_its(conn, org: str, mois: date) -> dict:
    """ITS retenu et taxes sur salaires du mois, pour preparer la declaration aux impots."""
    mois = mois.replace(day=1)
    r = conn.execute(
        """select count(*), coalesce(sum(brut_imposable), 0)::bigint, coalesce(sum(its), 0)::bigint,
                  coalesce(sum((detail->'taxes_employeur'->>'contribution_employeur')::bigint), 0)::bigint,
                  coalesce(sum((detail->'taxes_employeur'->>'taxe_apprentissage')::bigint), 0)::bigint,
                  coalesce(sum((detail->'taxes_employeur'->>'formation_continue')::bigint), 0)::bigint
           from bulletins where organisation_id = %s and mois = %s""", (org, mois)).fetchone()
    return {"mois": mois.isoformat(), "effectif": r[0], "base_imposable": r[1], "its_retenu": r[2],
            "contribution_employeur": r[3], "taxe_apprentissage": r[4], "formation_continue": r[5], "total_a_verser": sum(r[2:])}


def etat_annuel_des_salaires(conn, org: str, annee: int) -> dict:
    """Recapitulatif annuel par salarie, base de la declaration individuelle des salaires annuels (DISA) a la CNPS
    et de l'etat annuel des salaires aux impots. Ce n'est pas le formulaire officiel."""
    lignes = conn.execute(
        """select s.matricule, s.nom, s.numero_cnps, count(*)::int, sum(b.brut_imposable)::bigint, sum(b.indemnites_non_imposables)::bigint,
                  sum(b.cnps_salarie)::bigint, sum((b.detail->'cnps_employeur'->>'retraite')::bigint)::bigint, sum(b.its)::bigint, sum(b.net_a_payer)::bigint,
                  min(b.mois), max(b.mois)
           from bulletins b join salaries s on s.id = b.salarie_id
           where b.organisation_id = %s and extract(year from b.mois) = %s and b.statut = 'comptabilise'
           group by s.matricule, s.nom, s.numero_cnps order by s.matricule""", (org, annee)).fetchall()
    cles = ("matricule", "nom", "numero_cnps", "mois_payes", "brut_imposable", "indemnites", "retraite_salarie", "retraite_employeur",
            "its", "net_paye", "premier_mois", "dernier_mois")
    salaries = [dict(zip(cles, l)) for l in lignes]
    total = lambda c: sum(s[c] for s in salaries)
    return {"annee": annee, "effectif": len(salaries), "salaries": salaries,
            "totaux": {c: total(c) for c in ("brut_imposable", "indemnites", "retraite_salarie", "retraite_employeur", "its", "net_paye")},
            "anomalies": [f"{s['matricule']} : numero CNPS absent" for s in salaries if not s["numero_cnps"]]}
