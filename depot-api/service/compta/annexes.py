"""Notes annexes de la liasse : les chiffres que les etats financiers renvoient en notes.

Le moteur calcule les tableaux a partir des ecritures validees. Le texte des notes (methodes comptables,
evenements posterieurs, engagements hors bilan) reste a la charge du dirigeant ou de son comptable : une note
non renseignee est signalee comme telle, jamais inventee.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from . import liasse


def immobilisations(conn, org: str, jour: date) -> dict:
    """Tableau des immobilisations : valeur brute, amortissements cumules et valeur nette, au jour donne."""
    debut, _ = liasse._exercice(conn, org, jour)
    lignes = []
    lot = conn.execute(
        """select libelle, compte_immobilisation, valeur_origine, date_mise_en_service, duree_mois from immobilisations
           where organisation_id = %s and date_mise_en_service <= %s and (sortie_le is null or sortie_le > %s)
           order by compte_immobilisation, date_mise_en_service""", (org, jour, debut)).fetchall()
    for lib, compte, origine, service, duree in lot:
        cumul = conn.execute(
            "select coalesce(sum(d.montant), 0)::bigint from dotations d join immobilisations i on i.id = d.immobilisation_id "
            "where i.organisation_id = %s and i.libelle = %s and i.date_mise_en_service = %s and d.mois <= %s",
            (org, lib, service, jour)).fetchone()[0]
        lignes.append({"libelle": lib, "compte": compte, "date_de_mise_en_service": service, "duree_mois": duree,
                       "valeur_brute": origine, "amortissements": cumul, "valeur_nette": origine - cumul,
                       "acquise_dans_l_exercice": service >= debut})
    total = {k: sum(l[k] for l in lignes) for k in ("valeur_brute", "amortissements", "valeur_nette")}
    return {"au": jour, "lignes": lignes, "total": total}


def creances_et_dettes(conn, org: str, jour: date) -> dict:
    """Creances clients et dettes fournisseurs non lettrees, classees par anciennete de l'ecriture."""
    def tranche(age: int) -> str:
        return "moins_de_3_mois" if age <= 90 else ("3_a_12_mois" if age <= 365 else "plus_d_un_an")

    resultat = {}
    for nature, compte, signe in (("creances_clients", "411", 1), ("dettes_fournisseurs", "401", -1)):
        tranches = {"moins_de_3_mois": 0, "3_a_12_mois": 0, "plus_d_un_an": 0}
        for ecr, montant in conn.execute(
                """select e.date_ecriture, (l.debit - l.credit)::bigint from lignes_ecriture l
                   join ecritures e on e.id = l.ecriture_id and e.statut = 'validee' join comptes c on c.id = l.compte_id
                   where l.organisation_id = %s and c.numero like %s and l.lettrage is null and e.date_ecriture <= %s""",
                (org, compte + "%", jour)).fetchall():
            tranches[tranche((jour - ecr).days)] += signe * montant
        resultat[nature] = {**tranches, "total": sum(tranches.values())}
    return resultat


def capital_et_effectif(conn, org: str, jour: date) -> dict:
    debut, _ = liasse._exercice(conn, org, jour)
    capital = conn.execute(
        """select coalesce(sum(l.credit - l.debit), 0)::bigint from lignes_ecriture l
           join ecritures e on e.id = l.ecriture_id and e.statut = 'validee' join comptes c on c.id = l.compte_id
           where l.organisation_id = %s and c.numero like '101%%' and e.date_ecriture <= %s""", (org, jour)).fetchone()[0]
    effectif = conn.execute(
        "select count(*) from salaries where organisation_id = %s and date_embauche <= %s and (date_sortie is null or date_sortie > %s)",
        (org, jour, jour)).fetchone()[0]
    personnel = conn.execute(
        """select coalesce(sum(l.debit - l.credit), 0)::bigint from lignes_ecriture l
           join ecritures e on e.id = l.ecriture_id and e.statut = 'validee' join comptes c on c.id = l.compte_id
           where l.organisation_id = %s and c.numero like '66%%' and e.date_ecriture between %s and %s""", (org, debut, jour)).fetchone()[0]
    return {"capital_social": capital, "effectif_a_la_cloture": effectif, "charges_de_personnel": personnel}


NOTES_A_REDIGER = [
    ("methodes_comptables", "Règles et méthodes comptables appliquées"),
    ("evenements_posterieurs", "Événements postérieurs à la clôture"),
    ("engagements_hors_bilan", "Engagements donnés et reçus"),
    ("parties_liees", "Informations sur les parties liées"),
]


def notes_annexes(conn, org: str, jour: date, textes: dict[str, str] | None = None) -> dict:
    """Annexe complete : tableaux calcules, et notes redigees ou signalees comme a rediger."""
    textes = textes or {}
    return {
        "immobilisations": immobilisations(conn, org, jour),
        "creances_et_dettes": creances_et_dettes(conn, org, jour),
        "capital_et_effectif": capital_et_effectif(conn, org, jour),
        "notes": [{"code": c, "titre": t, "texte": textes.get(c), "a_rediger": not textes.get(c)} for c, t in NOTES_A_REDIGER],
    }
