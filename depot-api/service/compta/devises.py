"""Operations en devises : conversion au cours du jour, ecarts de change au reglement, reevaluation a la cloture.

La comptabilite reste en francs CFA. Chaque ligne en devise garde son montant d'origine, ce qui permet de
connaitre a tout moment la position ouverte avec un tiers et de calculer les ecarts de change.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal


def _fcfa(x) -> int:
    return int(Decimal(str(x)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def enregistrer_cours(conn, org: str, devise: str, jour: date, cours, source: str | None = None) -> None:
    conn.execute(
        """insert into cours_devises (organisation_id, devise, date_cours, cours, source) values (%s, %s, %s, %s, %s)
           on conflict (organisation_id, devise, date_cours) do update set cours = excluded.cours, source = excluded.source""",
        (org, devise, jour, Decimal(str(cours)), source))


def cours(conn, org: str, devise: str, jour: date) -> Decimal:
    """Cours applicable a une date : la parite fixe quand elle existe, sinon le dernier cours saisi jusqu'a cette date."""
    r = conn.execute(
        """select (r.parametres->>'cours')::numeric from regles_fiscales r join organisations o on o.pays = r.pays
           where o.id = %s and r.impot = 'CHANGE' and r.code = %s and r.date_debut <= %s and (r.date_fin is null or r.date_fin >= %s)""",
        (org, devise, jour, jour)).fetchone()
    if not r:
        r = conn.execute(
            "select cours from cours_devises where organisation_id = %s and devise = %s and date_cours <= %s order by date_cours desc limit 1",
            (org, devise, jour)).fetchone()
    if not r:
        raise ValueError(f"Aucun cours du {devise} connu au {jour} : le saisir avant de comptabiliser")
    return Decimal(r[0])


def _compte(cur, org: str, numero: str) -> str:
    cur.execute("select id from comptes where organisation_id = %s and numero = %s", (org, numero))
    r = cur.fetchone()
    if not r:
        raise ValueError(f"Compte {numero} absent du plan de comptes")
    return r[0]


def _ecrire(cur, org: str, journal: str, jour: date, libelle: str, lignes: list[tuple]) -> str:
    """lignes : (compte, debit, credit, tiers_id, devise, montant_devise). Ecriture de module, validee."""
    cur.execute("select id from journaux where organisation_id = %s and code = %s", (org, journal))
    j = cur.fetchone()
    if not j:
        raise ValueError(f"Journal {journal} inconnu")
    cur.execute("select id from periodes where organisation_id = %s limit 1", (org,))
    cur.execute(
        """insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle, origine)
           values (%s, %s, %s, %s, %s, 'module') returning id""", (org, j[0], cur.fetchone()[0], jour, libelle))
    eid = cur.fetchone()[0]
    for compte, debit, credit, tiers, devise, montant in lignes:
        if debit or credit:
            cur.execute(
                """insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, tiers_id, debit, credit, devise, montant_devise)
                   values (%s, %s, %s, %s, %s, %s, %s, %s)""", (org, eid, _compte(cur, org, compte), tiers, debit, credit, devise, montant))
    cur.execute("update ecritures set statut = 'validee' where id = %s", (eid,))
    return str(eid)


def comptabiliser_facture_en_devise(conn, org: str, tiers_id: str, jour: date, devise: str, montant_devise, compte_contrepartie: str,
                                    libelle: str, sens: str = "achat") -> dict:
    """Facture d'achat (dette au 401) ou de vente (creance au 411) libellee en devise, convertie au cours du jour. Sans TVA."""
    if sens not in ("achat", "vente"):
        raise ValueError("sens : achat ou vente")
    montant = Decimal(str(montant_devise))
    c = cours(conn, org, devise, jour)
    valeur = _fcfa(montant * c)
    with conn.transaction(), conn.cursor() as cur:
        if sens == "achat":
            lignes = [(compte_contrepartie, valeur, 0, None, None, None), ("401", 0, valeur, tiers_id, devise, montant)]
        else:
            lignes = [("411", valeur, 0, tiers_id, devise, montant), (compte_contrepartie, 0, valeur, None, None, None)]
        eid = _ecrire(cur, org, "ACH" if sens == "achat" else "VTE", jour, libelle, lignes)
    return {"ecriture_id": eid, "cours": float(c), "valeur": valeur}


def positions_en_devise(conn, org: str, jour: date) -> list[dict]:
    """Creances et dettes en devise encore ouvertes : montant en devise et valeur comptable en francs CFA."""
    lignes = conn.execute(
        """select t.id, t.nom, c.numero, l.devise,
                  sum(case when l.debit > 0 then l.montant_devise else -l.montant_devise end),
                  sum(l.debit - l.credit)::bigint
           from lignes_ecriture l join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
           join comptes c on c.id = l.compte_id join tiers t on t.id = l.tiers_id
           where l.organisation_id = %s and l.devise is not null and e.date_ecriture <= %s
           group by t.id, t.nom, c.numero, l.devise
           having sum(case when l.debit > 0 then l.montant_devise else -l.montant_devise end) <> 0 or sum(l.debit - l.credit) <> 0
           order by t.nom, c.numero, l.devise""", (org, jour)).fetchall()
    return [{"tiers_id": str(i), "tiers": n, "compte": c, "devise": d, "solde_devise": s, "valeur_comptable": v} for i, n, c, d, s, v in lignes]


def regler_en_devise(conn, org: str, tiers_id: str, compte_tiers: str, jour: date, devise: str, montant_devise,
                     compte_tresorerie: str = "521") -> dict:
    """Regle tout ou partie d'une dette (401) ou d'une creance (411) en devise et constate l'ecart de change.

    La part reglee sort au cours d'origine moyen de la position ; la tresorerie bouge au cours du jour.
    La difference est une perte (676) ou un gain (776) de change.
    """
    montant = Decimal(str(montant_devise))
    position = next((p for p in positions_en_devise(conn, org, jour)
                     if p["tiers_id"] == str(tiers_id) and p["compte"] == compte_tiers and p["devise"] == devise), None)
    if not position or montant <= 0 or montant > abs(position["solde_devise"]):
        raise ValueError("Reglement superieur a la position ouverte avec ce tiers dans cette devise")
    dette = position["solde_devise"] < 0
    solde_total = montant == abs(position["solde_devise"])
    # Le dernier reglement emporte le reliquat : le compte du tiers finit exactement a zero.
    sortie = abs(position["valeur_comptable"]) if solde_total else _fcfa(abs(position["valeur_comptable"]) * montant / abs(position["solde_devise"]))
    tresorerie = _fcfa(montant * cours(conn, org, devise, jour))
    ecart = (sortie - tresorerie) if dette else (tresorerie - sortie)       # positif : gain
    with conn.transaction(), conn.cursor() as cur:
        if dette:
            lignes = [(compte_tiers, sortie, 0, tiers_id, devise, montant), (compte_tresorerie, 0, tresorerie, None, None, None)]
        else:
            lignes = [(compte_tresorerie, tresorerie, 0, None, None, None), (compte_tiers, 0, sortie, tiers_id, devise, montant)]
        lignes.append(("776", 0, ecart, None, None, None) if ecart > 0 else ("676", -ecart, 0, None, None, None))
        eid = _ecrire(cur, org, "BQ1", jour, f"Règlement en {devise}", lignes)
    return {"ecriture_id": eid, "tresorerie": tresorerie, "ecart_de_change": ecart, "soldee": solde_total}


def reevaluer_a_la_cloture(conn, org: str, jour: date) -> dict:
    """Ramene les creances et dettes en devise au cours de cloture par les comptes d'ecart de conversion.

    Perte latente : ecart de conversion-Actif (478). Gain latent : ecart de conversion-Passif (479).
    L'ecriture est contre-passee le lendemain quand la periode suivante existe. Les pertes latentes sont
    retournees pour que le comptable constitue la provision correspondante, qui n'est pas passee ici.
    """
    lignes, pertes, gains = [], 0, 0
    for p in positions_en_devise(conn, org, jour):
        if not p["solde_devise"]:
            continue
        cible = _fcfa(p["solde_devise"] * cours(conn, org, p["devise"], jour))
        ecart = cible - p["valeur_comptable"]          # positif : le compte du tiers augmente au debit
        if not ecart:
            continue
        favorable = ecart > 0                           # creance qui monte ou dette qui baisse
        lignes.append((p["compte"], max(ecart, 0), max(-ecart, 0), p["tiers_id"], p["devise"], Decimal(0)))
        lignes.append(("479", 0, ecart, None, None, None) if favorable else ("478", -ecart, 0, None, None, None))
        gains, pertes = gains + max(ecart, 0), pertes + max(-ecart, 0)
    if not lignes:
        return {"ecriture_id": None, "pertes_latentes": 0, "gains_latents": 0, "contre_passee": False}
    lendemain = jour + timedelta(days=1)
    with conn.transaction(), conn.cursor() as cur:
        eid = _ecrire(cur, org, "OD", jour, f"Écarts de conversion au {jour.strftime('%d/%m/%Y')}", lignes)
        cur.execute("select 1 from periodes where organisation_id = %s and %s between date_debut and date_fin and statut = 'ouverte'", (org, lendemain))
        contre_passee = bool(cur.fetchone())
        if contre_passee:
            _ecrire(cur, org, "OD", lendemain, f"Extourne des écarts de conversion au {jour.strftime('%d/%m/%Y')}",
                    [(c, k, d, t, dv, m) for c, d, k, t, dv, m in lignes])
    return {"ecriture_id": eid, "pertes_latentes": pertes, "gains_latents": gains, "contre_passee": contre_passee}
