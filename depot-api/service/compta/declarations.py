"""Declarations sociales annuelles (DISA, DASC) et revue fiscale, calculees depuis la paie comptabilisee et le grand livre.

Les taux et plafonds viennent des regles de paie en vigueur. Preparation de la declaration : elle se depose sur e-DISA ou
au guichet de la CNPS, qui reste seule juge de la regularisation.
"""
from __future__ import annotations

import csv
import io
from datetime import date

from . import etats, liasse, paie


def _regles(conn, org: str, annee: int) -> dict:
    r = paie.charger_regles(conn, org, date(annee, 12, 31))
    return {"plafond_retraite": r["CNPS.retraite"]["plafond"], "plafond_pf_at": r["CNPS.prestations_familiales"]["plafond"],
            "taux_retraite": round(r["CNPS.retraite"]["taux_salarie"] + r["CNPS.retraite"]["taux_employeur"], 6),
            "taux_pf": r["CNPS.prestations_familiales"]["taux_employeur"], "taux_maternite": r["CNPS.maternite"]["taux_employeur"],
            "taux_at": None}


def _nom_prenoms(nom: str) -> tuple[str, str]:
    """Convention usuelle : le nom de famille d'abord, puis les prenoms."""
    morceaux = nom.split()
    return (morceaux[0], " ".join(morceaux[1:])) if morceaux else ("", "")


def disa(conn, org: str, annee: int) -> dict:
    """Une ligne par salarie, au modele de la DISA : base retraite (plafond mensuel), base PF/AT (plafond mensuel), duree d'activite."""
    reg = _regles(conn, org, annee)
    lignes = conn.execute(
        """select s.matricule, s.nom, s.numero_cnps, s.annee_naissance, s.sexe, s.date_embauche, s.date_sortie, s.expatrie,
                  array_agg(b.brut_imposable order by b.mois)
           from bulletins b join salaries s on s.id = b.salarie_id
           where b.organisation_id = %s and extract(year from b.mois) = %s and b.statut = 'comptabilise'
           group by s.id order by s.matricule""", (org, annee)).fetchall()
    sortie = []
    for i, (mat, nom, cnps, naiss, sexe, emb, dep, expat, bruts) in enumerate(lignes, 1):
        n, p = _nom_prenoms(nom)
        brut = sum(bruts)
        retraite = sum(min(b, reg["plafond_retraite"]) for b in bruts)
        pf_at = sum(min(b, reg["plafond_pf_at"]) for b in bruts)
        sortie.append({"ordre": i, "matricule": mat, "nom": n, "prenoms": p, "numero_cnps": cnps, "annee_naissance": naiss, "sexe": sexe or "",
                       "date_embauche": emb.isoformat(), "date_depart": dep.isoformat() if dep and dep.year == annee else "",
                       "type_salarie": "E" if expat else "M", "brut": brut, "duree": len(bruts), "base_pf_at": pf_at, "base_retraite": retraite, "regime": "123"})
    total = lambda c: sum(l[c] for l in sortie)
    anomalies = [f"{l['matricule']} : numéro CNPS absent" for l in sortie if not l["numero_cnps"]] + \
                [f"{l['matricule']} : année de naissance absente" for l in sortie if not l["annee_naissance"]]
    return {"annee": annee, "salaries": sortie, "totaux": {"brut": total("brut"), "base_pf_at": total("base_pf_at"), "base_retraite": total("base_retraite")},
            "anomalies": anomalies, "regles": reg}


def disa_csv(conn, org: str, annee: int) -> str:
    """Fichier a plat pour saisie ou reprise dans e-DISA (separateur point-virgule)."""
    d = disa(conn, org, annee)
    sortie = io.StringIO()
    w = csv.writer(sortie, delimiter=";", lineterminator="\r\n")
    w.writerow(["NUM ORDRE", "NOM", "PRENOM", "NUM CNPS", "ANNEE NAISS.", "DATE EMBAUCHE", "DATE DEPART", "TYPE SALARIE", "SALAIRE BRUT", "DUREE ACTIVITE", "MONTANT PF/AT", "MONTANT RETRAITE", "REGIME", "OBSERVATION"])
    for l in d["salaries"]:
        w.writerow([l["ordre"], l["nom"], l["prenoms"], l["numero_cnps"] or "", l["annee_naissance"] or "", l["date_embauche"], l["date_depart"], l["type_salarie"],
                    l["brut"], l["duree"], l["base_pf_at"], l["base_retraite"], l["regime"], ""])
    t = d["totaux"]
    w.writerow(["TOTAL", "", "", "", "", "", "", "", t["brut"], "", t["base_pf_at"], t["base_retraite"], "", ""])
    return sortie.getvalue()


def dasc(conn, org: str, annee: int) -> dict:
    """Regularisation annuelle : cotisations dues sur les bases de la DISA, moins les cotisations deja declarees mois par mois."""
    d = disa(conn, org, annee)
    reg, t = d["regles"], d["totaux"]
    mensuel = conn.execute(
        """select extract(month from b.mois)::int, sum(b.cnps_salarie + (select sum(v::bigint) from jsonb_each_text(b.detail->'cnps_employeur') as x(k, v)))::bigint
           from bulletins b where b.organisation_id = %s and extract(year from b.mois) = %s and b.statut = 'comptabilise' group by 1 order by 1""", (org, annee)).fetchall()
    # le taux accident du travail est propre a l'employeur : on le deduit des bulletins plutot que d'en supposer un
    at = conn.execute("""select coalesce(sum((detail->'cnps_employeur'->>'accidents_du_travail')::bigint), 0)::bigint from bulletins
                         where organisation_id = %s and extract(year from mois) = %s and statut = 'comptabilise'""", (org, annee)).fetchone()[0]
    lignes = [("Assurance maternité", reg["taux_maternite"], t["base_pf_at"], round(t["base_pf_at"] * reg["taux_maternite"])),
              ("Prestations familiales", reg["taux_pf"], t["base_pf_at"], round(t["base_pf_at"] * reg["taux_pf"])),
              ("Accidents du travail", round(at / t["base_pf_at"], 6) if t["base_pf_at"] else 0, t["base_pf_at"], at),
              ("Régime général de retraite", reg["taux_retraite"], t["base_retraite"], round(t["base_retraite"] * reg["taux_retraite"]))]
    declare = sum(m for _, m in mensuel)
    du = sum(l[3] for l in lignes)
    return {"annee": annee, "mensuel": [{"mois": m, "declare": v} for m, v in mensuel], "total_declare": declare,
            "regimes": [{"regime": a, "taux": b, "base": c, "cotisation": e} for a, b, c, e in lignes], "total_du": du, "regularisation": du - declare,
            "anomalies": d["anomalies"]}


def revue_fiscale(conn, org: str, annee: int) -> list[dict]:
    """Rapprochements entre la paie, la TVA et le grand livre, a la manière d'une revue fiscale et comptable de fin d'exercice."""
    debut, fin = date(annee, 1, 1), date(annee, 12, 31)
    bal = etats.balance(conn, org, debut, fin)
    s = lambda *p: sum(l.solde for l in bal if l.compte.startswith(p))
    bulletins = conn.execute(
        """select coalesce(sum(brut_imposable + indemnites_non_imposables), 0)::bigint, coalesce(sum((select sum(v::bigint) from jsonb_each_text(detail->'cnps_employeur') x(k, v)) + cmu_employeur), 0)::bigint,
                  coalesce(sum(its), 0)::bigint from bulletins where organisation_id = %s and extract(year from mois) = %s and statut = 'comptabilise'""", (org, annee)).fetchone()
    ca = -s("70")
    controles = []

    def ajouter(nom: str, attendu: int, constate: int, source: str, tolerance: int = 1000):
        ecart = constate - attendu
        controles.append({"controle": nom, "attendu": attendu, "constate": constate, "ecart": ecart, "source": source, "ok": abs(ecart) <= tolerance})

    ajouter("Masse salariale : rémunérations en comptabilité et bulletins", bulletins[0], s("661", "663"), "Comptes 661 et 663, et bulletins")
    ajouter("Charges sociales : compte 664, cotisations CNPS et CMU patronales des bulletins", bulletins[1], s("664"), "Compte 664 et bulletins")
    tva_collectee = -s("4431")
    ajouter("TVA collectée : 18 % du chiffre d'affaires et compte 4431", round(ca * 0.18), tva_collectee, "Comptes 70 et 4431 (si toutes les ventes sont à 18 %)", max(1000, round(ca * 0.02)))
    ajouter("Retenue ITS : bulletins et compte 447 sur l'exercice", bulletins[2], -s("447"), "Compte 447 (avant règlement)", max(1000, bulletins[2] // 10))
    sans_piece = conn.execute("""select count(*) from ecritures e
                                 where e.statut = 'validee' and e.organisation_id = %s and e.date_ecriture between %s and %s and coalesce(e.numero_piece, '') = ''""", (org, debut, fin)).fetchone()[0]
    controles.append({"controle": "Écritures validées sans numéro de pièce", "attendu": 0, "constate": sans_piece, "ecart": sans_piece, "source": "Journal", "ok": sans_piece == 0})
    return controles
