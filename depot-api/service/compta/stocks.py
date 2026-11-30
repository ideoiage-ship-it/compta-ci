"""Stocks : mouvements au cout moyen pondere, inventaire physique et ecriture de variation de stock.

Les regles (stock jamais negatif, mouvements definitifs, cout moyen) sont garanties par la base.
Ce module ajoute les etats et l'ecriture comptable de fin de periode.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal


def creer_article(conn, org: str, code: str, libelle: str, unite: str = "unite",
                  compte_stock: str = "31", compte_variation: str = "6031", seuil_alerte: float | None = None) -> str:
    return str(conn.execute(
        """insert into articles (organisation_id, code, libelle, unite, compte_stock, compte_variation, seuil_alerte)
           values (%s, %s, %s, %s, %s, %s, %s) returning id""",
        (org, code, libelle, unite, compte_stock, compte_variation, seuil_alerte)).fetchone()[0])


def entrer(conn, article: str, jour: date, quantite, cout_unitaire: int, reference: str | None = None) -> str:
    return str(conn.execute("select mouvementer_stock(%s, %s, 'entree', %s, %s, %s)",
                            (article, jour, Decimal(str(quantite)), cout_unitaire, reference)).fetchone()[0])


def sortir(conn, article: str, jour: date, quantite, reference: str | None = None) -> str:
    return str(conn.execute("select mouvementer_stock(%s, %s, 'sortie', %s, null, %s)",
                            (article, jour, Decimal(str(quantite)), reference)).fetchone()[0])


def etat_du_stock(conn, org: str) -> list[dict]:
    """Quantite, valeur et cout moyen de chaque article, avec l'alerte de reapprovisionnement."""
    lignes = conn.execute(
        """select code, libelle, unite, quantite, valeur, seuil_alerte from articles
           where organisation_id = %s and actif order by code""", (org,)).fetchall()
    return [{"code": c, "libelle": l, "unite": u, "quantite": q, "valeur": v,
             "cout_moyen": round(v / q) if q else 0,
             "a_reapprovisionner": s is not None and q <= s}
            for c, l, u, q, v, s in lignes]


def fiche_de_stock(conn, article: str) -> list[dict]:
    """Historique d'un article avec le stock apres chaque mouvement."""
    lignes = conn.execute(
        """select date_mouvement, type::text, quantite, valeur, reference,
                  sum(quantite) over w, sum(valeur) over w
           from mouvements_stock where article_id = %s
           window w as (order by date_mouvement, cree_le, id)
           order by date_mouvement, cree_le, id""", (article,)).fetchall()
    return [{"date": d, "type": t, "quantite": q, "valeur": v, "reference": r, "stock": sq, "valeur_stock": sv}
            for d, t, q, v, r, sq, sv in lignes]


def compter(conn, inventaire: str, code_article: str, quantite) -> None:
    n = conn.execute(
        """update lignes_inventaire li set quantite_comptee = %s from articles a
           where a.id = li.article_id and li.inventaire_id = %s and a.code = %s""",
        (Decimal(str(quantite)), inventaire, code_article)).rowcount
    if not n:
        raise ValueError(f"Article {code_article} absent de cet inventaire")


def ecarts_d_inventaire(conn, inventaire: str) -> list[dict]:
    """Ecarts entre le compte physique et le stock theorique, valorises au cout moyen."""
    lignes = conn.execute(
        """select a.code, a.libelle, li.quantite_theorique, li.quantite_comptee,
                  case when a.quantite > 0 then a.valeur / a.quantite else 0 end
           from lignes_inventaire li join articles a on a.id = li.article_id
           where li.inventaire_id = %s and li.quantite_comptee is not null and li.quantite_comptee <> li.quantite_theorique
           order by a.code""", (inventaire,)).fetchall()
    return [{"code": c, "libelle": l, "theorique": t, "compte": q, "ecart": q - t, "valeur_ecart": round((q - t) * cmp)}
            for c, l, t, q, cmp in lignes]


def comptabiliser_variation(conn, org: str, arrete: date) -> dict:
    """Aligne les comptes de stock sur la valeur reelle du stock a la date d'arrete.

    Inventaire intermittent : pour chaque compte de stock, l'ecart entre la valeur du stock et le solde
    comptable passe par le compte de variation (603 pour les achats, 73 pour la production).
    """
    if conn.execute("select 1 from variations_stock where organisation_id = %s and date_arrete = %s", (org, arrete)).fetchone():
        raise ValueError(f"La variation de stock au {arrete} est deja comptabilisee")
    if conn.execute("select 1 from inventaires where organisation_id = %s and statut = 'en_cours'", (org,)).fetchone():
        raise ValueError("Un inventaire est en cours : le valider avant de comptabiliser la variation")

    valeurs = conn.execute("select compte_stock, compte_variation, valeur from valeur_stock(%s, %s)", (org, arrete)).fetchall()
    soldes = dict(conn.execute(
        """select c.numero, sum(l.debit - l.credit)::bigint from lignes_ecriture l
           join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
           join comptes c on c.id = l.compte_id
           where l.organisation_id = %s and e.date_ecriture <= %s group by c.numero""", (org, arrete)).fetchall())

    par_compte: dict[str, int] = {}
    variation_de: dict[str, str] = {}
    for stock, variation, valeur in valeurs:
        if variation_de.setdefault(stock, variation) != variation:
            raise ValueError(f"Le compte de stock {stock} est rattache a plusieurs comptes de variation")
        par_compte[stock] = par_compte.get(stock, 0) + valeur
    ecarts = {c: v - soldes.get(c, 0) for c, v in par_compte.items() if v != soldes.get(c, 0)}

    with conn.transaction(), conn.cursor() as cur:
        eid = None
        if ecarts:
            def compte(numero: str) -> str:
                cur.execute("select id from comptes where organisation_id = %s and numero = %s", (org, numero))
                r = cur.fetchone()
                if not r:
                    raise ValueError(f"Compte {numero} absent du plan de comptes")
                return r[0]

            cur.execute("select id from journaux where organisation_id = %s and code = 'OD'", (org,))
            journal = cur.fetchone()[0]
            cur.execute("select id from periodes where organisation_id = %s limit 1", (org,))
            cur.execute(
                """insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle, origine)
                   values (%s, %s, %s, %s, %s, 'module') returning id""",
                (org, journal, cur.fetchone()[0], arrete, f"Variation des stocks au {arrete.strftime('%d/%m/%Y')}"))
            eid = cur.fetchone()[0]
            for stock, ecart in sorted(ecarts.items()):
                # Stock en hausse : debit du stock, credit de la variation. Stock en baisse : l'inverse.
                for numero, montant in ((stock, ecart), (variation_de[stock], -ecart)):
                    cur.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values (%s, %s, %s, %s, %s)",
                                (org, eid, compte(numero), max(montant, 0), max(-montant, 0)))
            cur.execute("update ecritures set statut = 'validee' where id = %s", (eid,))
        cur.execute("insert into variations_stock (organisation_id, date_arrete, ecriture_id) values (%s, %s, %s)", (org, arrete, eid))
    return {"ecriture_id": str(eid) if eid else None, "ecarts": ecarts, "valeur_du_stock": sum(par_compte.values())}
