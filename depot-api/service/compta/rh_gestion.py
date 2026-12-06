"""Gestion du personnel et passage en comptabilite : fiches salaries, reglement de la paie, controle paie / comptabilite.

La paie elle-meme (calcul des bulletins et ecriture du journal PAI) est dans paie.py. Ce module ajoute ce qui manquait pour
que les ressources humaines alimentent la comptabilite de bout en bout : salaires verses, cotisations et impots reverses.
"""
from __future__ import annotations

from datetime import date

from . import outils, rh

CHAMPS_MODIFIABLES = {"nom": str, "numero_cnps": str, "emploi": str, "salaire_base": int, "indemnite_transport": int, "parts": float,
                      "personnes_cmu": int, "expatrie": bool, "date_sortie": date, "annee_naissance": int, "sexe": str}
TRESORERIE = {"banque": ("521", "BQ1"), "caisse": ("571", "CAI"), "mobile_money": ("552", "MOB")}
ELEMENTS = {"salaires": "422", "cnps_cmu": "431", "its": "447", "taxes_employeur": "442"}
LIBELLES = {"salaires": "Salaires nets", "cnps_cmu": "CNPS et CMU", "its": "Impot sur traitements et salaires", "taxes_employeur": "Taxes a la charge de l'employeur"}


def creer_salarie(conn, org: str, matricule: str, nom: str, date_embauche: date, salaire_base: int, *, numero_cnps: str | None = None,
                  emploi: str | None = None, indemnite_transport: int = 0, parts: float = 1, personnes_cmu: int = 1, expatrie: bool = False,
                  annee_naissance: int | None = None, sexe: str | None = None) -> str:
    if salaire_base <= 0:
        raise ValueError("Le salaire de base doit etre positif")
    if conn.execute("select 1 from salaries where organisation_id = %s and matricule = %s", (org, matricule)).fetchone():
        raise ValueError(f"Le matricule {matricule} existe deja")
    return str(conn.execute(
        """insert into salaries (organisation_id, matricule, nom, numero_cnps, emploi, date_embauche, salaire_base, indemnite_transport, parts, personnes_cmu, expatrie, annee_naissance, sexe)
           values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id""",
        (org, matricule, nom, numero_cnps, emploi, date_embauche, salaire_base, indemnite_transport, parts, personnes_cmu, expatrie, annee_naissance, sexe)).fetchone()[0])


def modifier_salarie(conn, org: str, matricule: str, /, **champs) -> None:
    """Modifie une fiche. Les bulletins deja comptabilises ne changent jamais : la modification joue sur les paies a venir."""
    inconnus = set(champs) - set(CHAMPS_MODIFIABLES)
    if inconnus:
        raise ValueError("Champ non modifiable : " + ", ".join(sorted(inconnus)))
    if not champs:
        raise ValueError("Rien a modifier")
    if "salaire_base" in champs and champs["salaire_base"] <= 0:
        raise ValueError("Le salaire de base doit etre positif")
    sets = ", ".join(f"{c} = %s" for c in champs)
    if not conn.execute(f"update salaries set {sets} where organisation_id = %s and matricule = %s", (*champs.values(), org, matricule)).rowcount:
        raise ValueError(f"Salarie {matricule} introuvable")


def liste_salaries(conn, org: str, jour: date) -> list[dict]:
    lignes = conn.execute(
        """select s.matricule, s.nom, s.emploi, s.date_embauche, s.date_sortie, s.salaire_base, s.indemnite_transport, s.numero_cnps,
                  (select c.type::text from contrats c where c.salarie_id = s.id and c.date_debut <= %s and (c.date_fin is null or c.date_fin >= %s)
                   order by c.date_debut desc limit 1)
           from salaries s where s.organisation_id = %s order by s.matricule""", (jour, jour, org)).fetchall()
    return [{"matricule": m, "nom": n, "emploi": e, "date_embauche": d, "date_sortie": ds, "salaire_base": sb, "indemnite_transport": it,
             "numero_cnps": cn, "contrat": ct, "present": d <= jour and (ds is None or ds >= jour)} for m, n, e, d, ds, sb, it, cn, ct in lignes]


def fiche_salarie(conn, org: str, matricule: str, jour: date) -> dict:
    sid, _, _ = rh._salarie(conn, org, matricule)
    base = next(s for s in liste_salaries(conn, org, jour) if s["matricule"] == matricule)
    contrats = [{"type": t, "debut": d, "fin": f, "fin_essai": e} for t, d, f, e in conn.execute(
        "select type::text, date_debut, date_fin, fin_periode_essai from contrats where salarie_id = %s order by date_debut desc", (sid,))]
    conges = [{"id": str(i), "type": t, "debut": d, "fin": f, "jours": float(j), "statut": s, "motif": m} for i, t, d, f, j, s, m in conn.execute(
        "select id, type::text, date_debut, date_fin, jours, statut::text, motif from conges where salarie_id = %s order by date_debut desc", (sid,))]
    bulletins = [{"mois": m, "brut_imposable": b, "indemnites": i, "its": its, "cnps_salarie": c, "cmu_salarie": cm, "net_a_payer": n}
                 for m, b, i, its, c, cm, n in conn.execute(
        """select mois, brut_imposable, indemnites_non_imposables, its, cnps_salarie, cmu_salarie, net_a_payer
           from bulletins where salarie_id = %s order by mois desc""", (sid,))]
    return {**base, "contrats": contrats, "conges": conges, "bulletins": bulletins, "solde_conges": rh.solde_conges(conn, org, matricule, jour)}


def liste_conges(conn, org: str, statut: str | None = None) -> list[dict]:
    return [{"id": str(i), "matricule": m, "nom": n, "type": t, "debut": d, "fin": f, "jours": float(j), "statut": s, "motif": mo}
            for i, m, n, t, d, f, j, s, mo in conn.execute(
        """select c.id, s.matricule, s.nom, c.type::text, c.date_debut, c.date_fin, c.jours, c.statut::text, c.motif
           from conges c join salaries s on s.id = c.salarie_id where c.organisation_id = %s and (%s::text is null or c.statut::text = %s)
           order by c.date_debut desc, s.matricule""", (org, statut, statut))]


def _montants_du_mois(conn, org: str, mois: date) -> dict[str, int]:
    r = conn.execute(
        """select coalesce(sum(net_a_payer), 0), coalesce(sum(cnps_salarie + cmu_salarie + cnps_employeur + cmu_employeur), 0),
                  coalesce(sum(its), 0), coalesce(sum(taxes_employeur), 0), count(*)
           from bulletins where organisation_id = %s and mois = %s and statut = 'comptabilise'""", (org, mois)).fetchone()
    if not r[4]:
        raise ValueError(f"Aucune paie comptabilisee pour {mois.strftime('%m/%Y')}")
    return {"salaires": int(r[0]), "cnps_cmu": int(r[1]), "its": int(r[2]), "taxes_employeur": int(r[3])}


def reglements_de_paie(conn, org: str, mois: date) -> list[dict]:
    """Ce qui reste a payer pour chaque element de la paie du mois, et ce qui est deja regle."""
    mois = mois.replace(day=1)
    dus = _montants_du_mois(conn, org, mois)
    faits = dict(conn.execute(
        """select split_part(e.numero_piece, '-', 3), sum(l.debit)::bigint from ecritures e join lignes_ecriture l on l.ecriture_id = e.id
           join comptes c on c.id = l.compte_id and c.numero = any(%s) where e.organisation_id = %s and e.numero_piece like %s and e.statut = 'validee' group by 1""",
        (list(ELEMENTS.values()), org, f"PAIE-{mois:%Y%m}-%")).fetchall())
    return [{"element": k, "libelle": LIBELLES[k], "compte": ELEMENTS[k], "du": dus[k], "regle": int(faits.get(k, 0)), "reste": dus[k] - int(faits.get(k, 0))} for k in ELEMENTS]


def regler_paie(conn, org: str, mois: date, jour: date, elements: list[str], mode: str = "banque") -> dict:
    """Passe les ecritures de reglement : le compte de dette (422, 431, 447, 442) est solde par la tresorerie. Un element ne se regle qu'une fois."""
    mois = mois.replace(day=1)
    if mode not in TRESORERIE:
        raise ValueError("Mode de reglement inconnu")
    if not elements or set(elements) - set(ELEMENTS):
        raise ValueError("Elements a regler : " + ", ".join(ELEMENTS))
    etat = {e["element"]: e for e in reglements_de_paie(conn, org, mois)}
    compte_t, journal = TRESORERIE[mode]
    ecritures = []
    for el in dict.fromkeys(elements):
        if etat[el]["reste"] <= 0:
            raise ValueError(f"{LIBELLES[el]} : deja regle pour {mois.strftime('%m/%Y')}")
        m = etat[el]["reste"]
        ecritures.append({"date": jour, "journal": journal, "piece": f"PAIE-{mois:%Y%m}-{el}", "libelle": f"Reglement : {LIBELLES[el].lower()} de {mois:%m/%Y}",
                          "lignes": [(ELEMENTS[el], m, 0, None), (compte_t, 0, m, None)]})
    return {**outils.enregistrer_ecritures(conn, org, ecritures), "montant": sum(e["lignes"][0][1] for e in ecritures)}


def controle_paie_comptabilite(conn, org: str, annee: int) -> dict:
    """Les bulletins de l'annee doivent correspondre exactement aux comptes de charges de personnel et de dettes sociales."""
    b = conn.execute(
        """select coalesce(sum(brut_imposable), 0), coalesce(sum(indemnites_non_imposables), 0), coalesce(sum(cnps_employeur + cmu_employeur), 0),
                  coalesce(sum(taxes_employeur), 0), coalesce(sum(net_a_payer), 0), coalesce(sum(its), 0),
                  coalesce(sum(cnps_salarie + cmu_salarie + cnps_employeur + cmu_employeur), 0), count(distinct mois)
           from bulletins where organisation_id = %s and statut = 'comptabilise' and extract(year from mois) = %s""", (org, annee)).fetchone()
    attendu = {"661": int(b[0]), "663": int(b[1]), "664": int(b[2]), "641": int(b[3])}
    credits = {"422": int(b[4]), "447": int(b[5]), "431": int(b[6]), "442": int(b[3])}
    lignes = dict(conn.execute(
        """select c.numero, sum(l.debit - l.credit)::bigint from lignes_ecriture l join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
           join comptes c on c.id = l.compte_id join journaux j on j.id = e.journal_id and j.code = 'PAI'
           where l.organisation_id = %s and extract(year from e.date_ecriture) = %s group by c.numero""", (org, annee)).fetchall())
    ecarts = [{"compte": c, "bulletins": v, "comptabilite": int(lignes.get(c, 0)), "ecart": int(lignes.get(c, 0)) - v} for c, v in attendu.items()]
    ecarts += [{"compte": c, "bulletins": v, "comptabilite": -int(lignes.get(c, 0)), "ecart": -int(lignes.get(c, 0)) - v} for c, v in credits.items()]
    return {"annee": annee, "mois_comptabilises": int(b[7]), "lignes": ecarts, "concordant": all(l["ecart"] == 0 for l in ecarts)}


def synthese_rh(conn, org: str, jour: date) -> dict:
    sal = liste_salaries(conn, org, jour)
    presents = [s for s in sal if s["present"]]
    par_mois = [{"mois": m, "salaries": n, "masse_salariale": int(b + i), "charges_patronales": int(cp), "cout_total": int(b + i + cp + t)}
                for m, n, b, i, cp, t in conn.execute(
        """select mois, count(*), sum(brut_imposable), sum(indemnites_non_imposables), sum(cnps_employeur + cmu_employeur), sum(taxes_employeur)
           from bulletins where organisation_id = %s and statut = 'comptabilise' and extract(year from mois) = %s group by mois order by mois""", (org, jour.year))]
    return {"effectif": len(presents), "masse_salariale_mensuelle": sum(s["salaire_base"] + s["indemnite_transport"] for s in presents),
            "alertes": len(rh.alertes_rh(conn, org, jour)), "conges_en_attente": len(liste_conges(conn, org, "demande")), "mois": par_mois}
