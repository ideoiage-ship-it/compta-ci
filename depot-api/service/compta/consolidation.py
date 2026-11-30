"""Comptes combines d'un groupe : cumul des balances des societes et elimination des operations reciproques.

Ce module ne fait pas une consolidation complete : pas de partage avec les minoritaires, pas d'ecart d'acquisition,
pas de retraitement des marges internes sur stocks. Il donne la vision d'ensemble d'un groupe detenu a 100 %
et signale tout ecart entre ce que deux societes du groupe declarent l'une sur l'autre.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date


def creer_groupe(conn, nom: str, organisation_tete: str, membres: list[str]) -> str:
    gid = conn.execute("insert into groupes (nom, organisation_tete_id) values (%s, %s) returning id", (nom, organisation_tete)).fetchone()[0]
    for org in dict.fromkeys([organisation_tete, *membres]):
        conn.execute("insert into groupes_membres (groupe_id, organisation_id) values (%s, %s)", (gid, org))
    return str(gid)


def lier_tiers(conn, org: str, nom_tiers: str, organisation_liee: str) -> None:
    """Declare qu'un client ou un fournisseur est une autre societe du groupe."""
    if not conn.execute("update tiers set organisation_liee_id = %s where organisation_id = %s and nom = %s", (organisation_liee, org, nom_tiers)).rowcount:
        raise ValueError(f"Tiers {nom_tiers} introuvable")


def comptes_combines(conn, groupe: str, debut: date, fin: date) -> dict:
    """Balance combinee du groupe apres elimination des soldes et des flux entre societes du groupe."""
    membres = conn.execute(
        """select o.id, o.raison_sociale from groupes_membres m join organisations o on o.id = m.organisation_id
           where m.groupe_id = %s order by o.raison_sociale""", (groupe,)).fetchall()
    attendus = conn.execute("select count(*) from groupes_membres where groupe_id = %s", (groupe,)).fetchone()[0]
    if not membres or len(membres) != attendus:
        raise ValueError("Groupe introuvable, ou acces manquant a l'une de ses societes")
    ids = [m[0] for m in membres]
    noms = dict(membres)

    cumul: dict[str, int] = defaultdict(int)
    for compte, solde in conn.execute(
            """select c.numero, sum(l.debit - l.credit)::bigint from lignes_ecriture l
               join ecritures e on e.id = l.ecriture_id and e.statut = 'validee' join comptes c on c.id = l.compte_id
               where l.organisation_id = any(%s) and e.date_ecriture between %s and %s group by c.numero""", (ids, debut, fin)):
        cumul[compte] += solde

    # Soldes reciproques : lignes portees sur un tiers qui est une societe du groupe.
    eliminations: dict[str, int] = defaultdict(int)
    reciproques: dict[tuple, int] = defaultdict(int)
    for org, liee, compte, solde in conn.execute(
            """select l.organisation_id, t.organisation_liee_id, c.numero, sum(l.debit - l.credit)::bigint
               from lignes_ecriture l join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
               join comptes c on c.id = l.compte_id join tiers t on t.id = l.tiers_id
               where l.organisation_id = any(%s) and t.organisation_liee_id = any(%s) and e.date_ecriture between %s and %s
               group by 1, 2, 3""", (ids, ids, debut, fin)):
        eliminations[compte] -= solde
        reciproques[tuple(sorted((str(org), str(liee))))] += solde

    # Flux reciproques : charges et produits des ecritures passees avec une societe du groupe.
    flux: dict[tuple, int] = defaultdict(int)
    for org, liee, compte, solde in conn.execute(
            """select l.organisation_id, x.liee, c.numero, sum(l.debit - l.credit)::bigint
               from lignes_ecriture l join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
               join comptes c on c.id = l.compte_id
               join lateral (select min(t.organisation_liee_id::text)::uuid as liee from lignes_ecriture l2 join tiers t on t.id = l2.tiers_id
                             where l2.ecriture_id = e.id and t.organisation_liee_id = any(%s)) x on x.liee is not null
               where l.organisation_id = any(%s) and left(c.numero, 1) in ('6', '7') and e.date_ecriture between %s and %s
               group by 1, 2, 3""", (ids, ids, debut, fin)):
        eliminations[compte] -= solde
        flux[tuple(sorted((str(org), str(liee))))] += solde

    balance = {c: cumul[c] + eliminations.get(c, 0) for c in sorted(cumul) if cumul[c] + eliminations.get(c, 0) != 0}
    nom = lambda paire: " / ".join(sorted(noms[next(i for i in ids if str(i) == p)] for p in paire))
    ecarts = [{"societes": nom(p), "nature": "soldes reciproques", "ecart": v} for p, v in sorted(reciproques.items()) if v] \
           + [{"societes": nom(p), "nature": "achats et ventes internes", "ecart": v} for p, v in sorted(flux.items()) if v]
    return {
        "societes": [m[1] for m in membres],
        "balance": balance,
        "eliminations": {c: v for c, v in sorted(eliminations.items()) if v},
        "ecarts_intragroupe": ecarts,
        # Tant qu'un ecart subsiste, la balance combinee ne s'equilibre pas : il faut le lever chez les societes.
        "equilibree": sum(balance.values()) == 0,
        "resultat_combine": -sum(v for c, v in balance.items() if c[0] in "678"),
        "chiffre_d_affaires_combine": -sum(v for c, v in balance.items() if c.startswith("70")),
    }
