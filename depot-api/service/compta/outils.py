"""Outils de productivite et de controle : import et export des ecritures, validation en lot,
ecritures recurrentes, controles avant cloture.

L'export complet garantit au client qu'il reste proprietaire de ses donnees. L'import permet de reprendre
une comptabilite tenue jusque-la dans Sage, QuickBooks ou un tableur.
"""
from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from datetime import date

COLONNES = ["date", "journal", "piece", "libelle", "compte", "debit", "credit"]


def exporter_ecritures_csv(conn, org: str, debut: date, fin: date) -> str:
    """Toutes les ecritures validees de la periode, une ligne par mouvement, separateur point-virgule."""
    lignes = conn.execute(
        """select e.date_ecriture, j.code, coalesce(e.numero_piece, ''), e.libelle, c.numero, l.debit, l.credit
           from lignes_ecriture l
           join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
           join journaux j on j.id = e.journal_id
           join comptes c on c.id = l.compte_id
           where l.organisation_id = %s and e.date_ecriture between %s and %s
           order by e.date_ecriture, e.cree_le, e.id, l.credit, c.numero""",
        (org, debut, fin),
    ).fetchall()
    sortie = io.StringIO()
    ecrivain = csv.writer(sortie, delimiter=";", lineterminator="\n")
    ecrivain.writerow(COLONNES)
    for r in lignes:
        ecrivain.writerow([r[0].isoformat(), *r[1:]])
    return sortie.getvalue()


def importer_ecritures_csv(conn, org: str, contenu_csv: str) -> dict:
    """Importe des ecritures au format de l'export. Tout est verifie avant d'ecrire : un seul defaut annule l'import.

    Les lignes de meme date, journal, piece et libelle forment une ecriture.
    """
    lecteur = csv.DictReader(io.StringIO(contenu_csv.strip()), delimiter=";")
    if set(COLONNES) - set(lecteur.fieldnames or []):
        raise ValueError("Colonnes attendues : " + ";".join(COLONNES))

    groupes: dict[tuple, list[tuple[str, int, int]]] = defaultdict(list)
    erreurs: list[str] = []
    for n, l in enumerate(lecteur, start=2):
        try:
            jour = date.fromisoformat(l["date"].strip())
            debit, credit = int(l["debit"] or 0), int(l["credit"] or 0)
        except ValueError:
            erreurs.append(f"ligne {n} : date ou montant illisible")
            continue
        if (debit > 0) == (credit > 0):
            erreurs.append(f"ligne {n} : il faut un debit ou un credit, pas les deux ni aucun")
            continue
        groupes[(jour, l["journal"].strip(), l["piece"].strip(), l["libelle"].strip())].append((l["compte"].strip(), debit, credit))

    return enregistrer_ecritures(conn, org, [
        {"date": jour, "journal": journal, "piece": piece, "libelle": libelle, "lignes": [(c, d, k, None) for c, d, k in lignes]}
        for (jour, journal, piece, libelle), lignes in sorted(groupes.items(), key=lambda g: g[0][:3])])


def enregistrer_ecritures(conn, org: str, ecritures: list[dict]) -> dict:
    """Enregistre des ecritures importees : {date, journal, piece, libelle, lignes: [(compte, debit, credit, libelle)]}.

    Tout est verifie avant d'ecrire : un seul defaut annule l'import. Quand la separation des taches est active,
    les ecritures restent en brouillon pour etre validees par une autre personne que celle qui importe.
    """
    comptes = dict(conn.execute("select numero, id from comptes where organisation_id = %s and actif", (org,)).fetchall())
    journaux = dict(conn.execute("select code, id from journaux where organisation_id = %s", (org,)).fetchall())
    periodes = conn.execute("select date_debut, date_fin, statut::text from periodes where organisation_id = %s", (org,)).fetchall()
    erreurs: list[str] = []
    for e in ecritures:
        nom = f"{e['date']} {e['journal']} {e['piece'] or e['libelle']}"
        if e["journal"] not in journaux:
            erreurs.append(f"{nom} : journal {e['journal']} inconnu")
        for compte, debit, credit, _ in e["lignes"]:
            if compte not in comptes:
                erreurs.append(f"{nom} : compte {compte} absent du plan de comptes")
            if (debit > 0) == (credit > 0):
                erreurs.append(f"{nom} : chaque ligne porte un debit ou un credit, pas les deux ni aucun")
        if sum(l[1] for l in e["lignes"]) != sum(l[2] for l in e["lignes"]):
            erreurs.append(f"{nom} : ecriture desequilibree")
        if len(e["lignes"]) < 2:
            erreurs.append(f"{nom} : une seule ligne")
        periode = next((p for p in periodes if p[0] <= e["date"] <= p[1]), None)
        if periode is None:
            erreurs.append(f"{nom} : aucun exercice ouvert ne contient cette date")
        elif periode[2] == "cloturee":
            erreurs.append(f"{nom} : periode cloturee")
    if erreurs:
        raise ValueError("Import refuse, rien n'a ete enregistre :\n" + "\n".join(sorted(set(erreurs))))

    separation = conn.execute("select separation_des_taches from organisations where id = %s", (org,)).fetchone()[0]
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("select id from periodes where organisation_id = %s limit 1", (org,))
        periode = cur.fetchone()[0]
        for e in ecritures:
            cur.execute(
                """insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, numero_piece, libelle, origine)
                   values (%s, %s, %s, %s, %s, %s, %s) returning id""",
                (org, journaux[e["journal"]], periode, e["date"], e["piece"] or None, e["libelle"], "manuel" if separation else "module"),
            )
            eid = cur.fetchone()[0]
            for compte, debit, credit, libelle in e["lignes"]:
                cur.execute(
                    "insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, libelle, debit, credit) values (%s, %s, %s, %s, %s, %s)",
                    (org, eid, comptes[compte], libelle, debit, credit),
                )
            if not separation:
                cur.execute("update ecritures set statut = 'validee' where id = %s", (eid,))
    return {"ecritures": len(ecritures), "lignes": sum(len(e["lignes"]) for e in ecritures),
            "statut": "brouillon, a valider par une autre personne" if separation else "validee"}


def valider_en_lot(conn, org: str, ecriture_ids: list[str]) -> dict:
    """Valide plusieurs brouillons d'un coup. Un brouillon refuse n'empeche pas les autres de passer."""
    validees, refusees = [], []
    for eid in ecriture_ids:
        try:
            with conn.transaction():
                n = conn.execute(
                    "update ecritures set statut = 'validee' where id = %s and organisation_id = %s and statut = 'brouillon'", (eid, org)
                ).rowcount
            (validees if n else refusees).append(eid if n else (eid, "introuvable ou deja validee"))
        except Exception as e:  # la base explique le refus : desequilibre, periode cloturee
            refusees.append((eid, str(e).splitlines()[0]))
    return {"validees": validees, "refusees": refusees}


def generer_recurrentes(conn, org: str, jusqu_au: date) -> int:
    """Cree les ecritures recurrentes dues jusqu'a une date, sans jamais en creer deux pour le meme mois."""
    creees = 0
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """select id, journal_id, libelle, lignes, jour_du_mois, date_debut, date_fin, derniere_generation
               from ecritures_recurrentes where organisation_id = %s and actif""",
            (org,),
        )
        modeles = cur.fetchall()
        cur.execute("select id from periodes where organisation_id = %s limit 1", (org,))
        periode = cur.fetchone()[0]
        for rid, journal, libelle, lignes, jour_mois, debut, fin, derniere in modeles:
            lignes = lignes if isinstance(lignes, list) else json.loads(lignes)
            annee, mois = debut.year, debut.month
            derniere_date = derniere
            while True:
                echeance = date(annee, mois, jour_mois)
                if echeance > jusqu_au or (fin and echeance > fin):
                    break
                if echeance >= debut and (derniere is None or echeance > derniere):
                    cur.execute(
                        """insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle, origine)
                           values (%s, %s, %s, %s, %s, 'module') returning id""",
                        (org, journal, periode, echeance, libelle),
                    )
                    eid = cur.fetchone()[0]
                    for l in lignes:
                        cur.execute("select id from comptes where organisation_id = %s and numero = %s", (org, l["compte"]))
                        cur.execute(
                            "insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values (%s, %s, %s, %s, %s)",
                            (org, eid, cur.fetchone()[0], l.get("debit", 0), l.get("credit", 0)),
                        )
                    cur.execute("update ecritures set statut = 'validee' where id = %s", (eid,))
                    derniere_date = echeance
                    creees += 1
                annee, mois = (annee + 1, 1) if mois == 12 else (annee, mois + 1)
            if derniere_date != derniere:
                cur.execute("update ecritures_recurrentes set derniere_generation = %s where id = %s", (derniere_date, rid))
    return creees


def controles_avant_cloture(conn, org: str, debut: date, fin: date) -> list[dict]:
    """Liste ce qui doit etre regle avant de cloturer une periode. Une periode cloturee ne se rouvre pas a la legere."""
    alertes: list[dict] = []

    def ajouter(code: str, message: str, bloquant: bool) -> None:
        alertes.append({"code": code, "message": message, "bloquant": bloquant})

    n = conn.execute(
        "select count(*) from ecritures where organisation_id = %s and statut = 'brouillon' and date_ecriture between %s and %s",
        (org, debut, fin)).fetchone()[0]
    if n:
        ajouter("brouillons", f"{n} ecriture(s) en brouillon sur la periode", True)

    n = conn.execute(
        "select count(*) from documents where organisation_id = %s and statut in ('recu', 'en_lecture', 'a_reviser')", (org,)).fetchone()[0]
    if n:
        ajouter("pieces_en_attente", f"{n} piece(s) televersee(s) non comptabilisee(s)", True)

    n = conn.execute(
        """select count(*) from transactions_bancaires
           where organisation_id = %s and rapprochement_id is null and date_operation between %s and %s""",
        (org, debut, fin)).fetchone()[0]
    if n:
        ajouter("releve_non_rapproche", f"{n} ligne(s) de releve sans ecriture correspondante", True)

    if conn.execute("select 1 from inventaires where organisation_id = %s and statut = 'en_cours'", (org,)).fetchone():
        ajouter("inventaire_en_cours", "Un inventaire physique est ouvert et n'est pas valide", True)
    if conn.execute("select 1 from mouvements_stock where organisation_id = %s and date_mouvement <= %s limit 1", (org, fin)).fetchone() \
            and not conn.execute("select 1 from variations_stock where organisation_id = %s and date_arrete = %s", (org, fin)).fetchone():
        ajouter("variation_de_stock", f"La variation des stocks au {fin} n'est pas comptabilisee", True)

    soldes = dict(conn.execute(
        """select c.numero, sum(l.debit - l.credit)::bigint from lignes_ecriture l
           join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
           join comptes c on c.id = l.compte_id
           where l.organisation_id = %s and e.date_ecriture <= %s group by c.numero""",
        (org, fin)).fetchall())
    if any(soldes.get(c) for c in ("4431", "4451", "4452", "4453", "4454")):
        ajouter("tva_non_liquidee", "La TVA de la periode n'est pas liquidee", True)
    for compte, solde in soldes.items():
        if compte.startswith("57") and solde < 0:
            ajouter("caisse_negative", f"La caisse {compte} est crediteuse de {-solde} F CFA, ce qui est impossible", True)
        if compte.startswith("47") and solde != 0:
            ajouter("compte_d_attente", f"Le compte d'attente {compte} n'est pas solde ({solde} F CFA)", False)
        if compte.startswith("585") and solde != 0:
            ajouter("virement_interne", f"Virements internes non soldes ({solde} F CFA)", False)
    return alertes
