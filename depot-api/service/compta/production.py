"""Production : nomenclatures, ordres de fabrication et cout de revient. Les mouvements passent par le stock."""
from __future__ import annotations

from datetime import date
from decimal import Decimal


def _article(conn, org: str, code: str) -> str:
    r = conn.execute("select id from articles where organisation_id = %s and code = %s", (org, code)).fetchone()
    if not r:
        raise ValueError(f"Article {code} introuvable")
    return r[0]


def definir_nomenclature(conn, org: str, code_produit: str, quantite_de_base, composants: dict[str, float], libelle: str | None = None) -> str:
    """Recette d'un produit : composants necessaires pour fabriquer la quantite de base. Remplace la recette active."""
    if not composants:
        raise ValueError("Une nomenclature comporte au moins un composant")
    if code_produit in composants:
        raise ValueError("Un produit ne peut pas etre son propre composant")
    with conn.transaction():
        produit = _article(conn, org, code_produit)
        conn.execute("update nomenclatures set active = false where article_id = %s and active", (produit,))
        nid = conn.execute("insert into nomenclatures (organisation_id, article_id, quantite_de_base, libelle) values (%s, %s, %s, %s) returning id",
                           (org, produit, Decimal(str(quantite_de_base)), libelle)).fetchone()[0]
        for code, quantite in composants.items():
            conn.execute("insert into lignes_nomenclature (organisation_id, nomenclature_id, composant_id, quantite) values (%s, %s, %s, %s)",
                         (org, nid, _article(conn, org, code), Decimal(str(quantite))))
    return str(nid)


def besoins(conn, org: str, code_produit: str, quantite) -> list[dict]:
    """Matieres necessaires pour une quantite a produire, comparees au stock disponible."""
    lignes = conn.execute(
        """select a.code, a.libelle, round(l.quantite * %s / n.quantite_de_base, 3), a.quantite
           from nomenclatures n join lignes_nomenclature l on l.nomenclature_id = n.id join articles a on a.id = l.composant_id
           where n.article_id = %s and n.active order by a.code""", (Decimal(str(quantite)), _article(conn, org, code_produit))).fetchall()
    if not lignes:
        raise ValueError(f"Aucune nomenclature active pour {code_produit}")
    return [{"code": c, "libelle": l, "besoin": b, "en_stock": s, "manque": max(b - s, 0)} for c, l, b, s in lignes]


def lancer_ordre(conn, org: str, code_produit: str, quantite, jour: date) -> str:
    r = conn.execute("select id from nomenclatures where article_id = %s and active", (_article(conn, org, code_produit),)).fetchone()
    if not r:
        raise ValueError(f"Aucune nomenclature active pour {code_produit}")
    with conn.transaction():
        numero = conn.execute("select prochain_numero(%s, 'OF')", (org,)).fetchone()[0]
        return str(conn.execute(
            "insert into ordres_fabrication (organisation_id, numero, nomenclature_id, quantite_prevue, date_prevue) values (%s, %s, %s, %s, %s) returning id",
            (org, numero, r[0], Decimal(str(quantite)), jour)).fetchone()[0])


def terminer_ordre(conn, ordre: str, jour: date, quantite_produite, autres_couts: int = 0) -> dict:
    """Consomme les matieres, entre le produit fini et rend le cout de revient."""
    with conn.transaction():
        total = conn.execute("select terminer_ordre(%s, %s, %s, %s)", (ordre, jour, Decimal(str(quantite_produite)), autres_couts)).fetchone()[0]
    matieres, prevue = conn.execute("select cout_matieres, quantite_prevue from ordres_fabrication where id = %s", (ordre,)).fetchone()
    q = Decimal(str(quantite_produite))
    return {"cout_matieres": matieres, "autres_couts": autres_couts, "cout_total": total, "cout_unitaire": round(total / q),
            "rendement": float(round(q / prevue, 4))}
