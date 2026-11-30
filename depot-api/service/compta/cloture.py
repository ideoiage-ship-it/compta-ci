"""Amortissements et cloture d'exercice.

La cloture ne passe aucune ecriture dans l'exercice cloture : ses etats restent lisibles tels quels.
Elle ouvre l'exercice suivant avec une ecriture d'a-nouveaux qui reprend les soldes du bilan et le resultat.
"""
from __future__ import annotations

from datetime import date, timedelta

from .etats import balance
from .outils import controles_avant_cloture


def _compte(cur, org: str, numero: str) -> str:
    cur.execute("select id from comptes where organisation_id = %s and numero = %s", (org, numero))
    r = cur.fetchone()
    if not r:
        raise ValueError(f"Compte {numero} absent du plan de comptes")
    return r[0]


def generer_dotations(conn, org: str, jusqu_au: date) -> int:
    """Passe les dotations mensuelles lineaires dues jusqu'a une date. Le dernier mois absorbe l'arrondi.

    Simplification a valider : la dotation commence le mois de mise en service, sans prorata en jours.
    """
    creees = 0
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """select id, libelle, compte_amortissement, compte_dotation, valeur_origine, date_mise_en_service, duree_mois, sortie_le
               from immobilisations where organisation_id = %s""",
            (org,),
        )
        biens = cur.fetchall()
        cur.execute("select id from journaux where organisation_id = %s and code = 'OD'", (org,))
        journal = cur.fetchone()[0]
        cur.execute("select id from periodes where organisation_id = %s limit 1", (org,))
        periode = cur.fetchone()[0]
        for iid, libelle, c_amort, c_dot, valeur, debut, duree, sortie in biens:
            mensualite = valeur // duree
            annee, mois = debut.year, debut.month
            for rang in range(1, duree + 1):
                premier = date(annee, mois, 1)
                fin_mois = (date(annee + (mois == 12), mois % 12 + 1, 1)) - timedelta(days=1)
                if fin_mois > jusqu_au or (sortie and premier > sortie):
                    break
                cur.execute("select 1 from dotations where immobilisation_id = %s and mois = %s", (iid, premier))
                if not cur.fetchone():
                    montant = valeur - mensualite * (duree - 1) if rang == duree else mensualite
                    cur.execute(
                        """insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle, origine)
                           values (%s, %s, %s, %s, %s, 'module') returning id""",
                        (org, journal, periode, fin_mois, f"Dotation aux amortissements : {libelle}"),
                    )
                    eid = cur.fetchone()[0]
                    cur.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values (%s, %s, %s, %s, 0)",
                                (org, eid, _compte(cur, org, c_dot), montant))
                    cur.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values (%s, %s, %s, 0, %s)",
                                (org, eid, _compte(cur, org, c_amort), montant))
                    cur.execute("update ecritures set statut = 'validee' where id = %s", (eid,))
                    cur.execute("insert into dotations (immobilisation_id, organisation_id, mois, montant, ecriture_id) values (%s, %s, %s, %s, %s)",
                                (iid, org, premier, montant, eid))
                    creees += 1
                annee, mois = (annee + 1, 1) if mois == 12 else (annee, mois + 1)
    return creees


def cloturer_exercice(conn, org: str, jour_dans_exercice: date) -> dict:
    """Cloture l'exercice et ouvre le suivant avec ses a-nouveaux. Refuse tant qu'un controle bloquant subsiste."""
    r = conn.execute(
        "select id, date_debut, date_fin, statut from exercices where organisation_id = %s and %s between date_debut and date_fin",
        (org, jour_dans_exercice),
    ).fetchone()
    if not r:
        raise ValueError("Exercice introuvable")
    exercice, debut, fin, statut = r
    if statut == "cloturee":
        raise ValueError("Cet exercice est deja cloture")

    bloquants = [a for a in controles_avant_cloture(conn, org, debut, fin) if a["bloquant"]]
    if bloquants:
        raise ValueError("Cloture impossible :\n" + "\n".join("- " + a["message"] for a in bloquants))

    soldes = {l.compte: l.solde for l in balance(conn, org, debut, fin)}
    resultat = -sum(s for c, s in soldes.items() if c[0] in "678")
    reports = [(c, s) for c, s in sorted(soldes.items()) if c[0] in "12345" and s != 0]
    if sum(s for _, s in reports) != resultat:
        raise ValueError("Balance incoherente : les comptes de bilan ne correspondent pas au resultat")

    with conn.transaction(), conn.cursor() as cur:
        ouverture = fin + timedelta(days=1)
        cur.execute("select id from exercices where organisation_id = %s and date_debut = %s", (org, ouverture))
        if not cur.fetchone():
            cur.execute("select creer_exercice(%s, %s, %s)", (org, ouverture, date(ouverture.year + 1, ouverture.month, ouverture.day) - timedelta(days=1)))

        cur.execute("select id from journaux where organisation_id = %s and code = 'AN'", (org,))
        journal = cur.fetchone()[0]
        cur.execute("select id from periodes where organisation_id = %s limit 1", (org,))
        cur.execute(
            """insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle, origine)
               values (%s, %s, %s, %s, %s, 'module') returning id""",
            (org, journal, cur.fetchone()[0], ouverture, f"A-nouveaux de l'exercice clos le {fin}"),
        )
        eid = cur.fetchone()[0]
        lignes = list(reports)
        if resultat:
            # Le resultat de l'exercice clos attend son affectation : 131 pour un benefice, 139 pour une perte.
            lignes.append(("131" if resultat > 0 else "139", -resultat))
        for compte, solde in lignes:
            cur.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values (%s, %s, %s, %s, %s)",
                        (org, eid, _compte(cur, org, compte), max(solde, 0), max(-solde, 0)))
        cur.execute("update ecritures set statut = 'validee' where id = %s", (eid,))
        cur.execute("update exercices set statut = 'cloturee' where id = %s", (exercice,))
    return {"resultat": resultat, "exercice_suivant": ouverture.isoformat(), "comptes_reportes": len(lignes)}
