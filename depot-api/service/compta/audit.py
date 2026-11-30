"""Outils pour l'auditeur et le reviseur : tests sur les ecritures, echantillonnage, dossier d'audit.

Ces tests signalent des ecritures a examiner. Ils ne prouvent ni une erreur ni une fraude : la conclusion
appartient au professionnel. Les seuils sont des reglages a adapter a la taille de l'entite auditee.
"""
from __future__ import annotations

import math
import random
from collections import Counter, defaultdict
from datetime import date

from .etats import balance, bilan, compte_de_resultat
from .outils import exporter_ecritures_csv


def _ecritures(conn, org: str, debut: date, fin: date) -> list[dict]:
    lignes = conn.execute(
        """select e.id, e.rang, e.date_ecriture, j.code, e.numero_piece, e.libelle, e.origine, e.cree_le::date, e.contrepasse_id,
                  (select coalesce(sum(l.debit), 0)::bigint from lignes_ecriture l where l.ecriture_id = e.id),
                  (select array_agg(c.numero order by c.numero) from lignes_ecriture l join comptes c on c.id = l.compte_id where l.ecriture_id = e.id),
                  (select min(l.tiers_id::text) from lignes_ecriture l where l.ecriture_id = e.id and l.tiers_id is not null)
           from ecritures e join journaux j on j.id = e.journal_id
           where e.organisation_id = %s and e.statut = 'validee' and e.date_ecriture between %s and %s
           order by e.rang""",
        (org, debut, fin),
    ).fetchall()
    cles = ("id", "rang", "date", "journal", "piece", "libelle", "origine", "saisie_le", "contrepasse", "montant", "comptes", "tiers")
    return [dict(zip(cles, (str(r[0]), *r[1:]))) for r in lignes]


def controles_sur_ecritures(conn, org: str, debut: date, fin: date, seuil_rond: int = 500000, delai_antidate_jours: int = 45) -> dict[str, list[dict]]:
    """Ecritures qui meritent un examen, classees par test."""
    ecritures = _ecritures(conn, org, debut, fin)
    resume = lambda e, motif: {"rang": e["rang"], "date": e["date"].isoformat(), "journal": e["journal"], "libelle": e["libelle"], "montant": e["montant"], "motif": motif}
    r: dict[str, list[dict]] = defaultdict(list)

    for e in ecritures:
        m = e["montant"]
        if m >= seuil_rond and m % 100000 == 0 and e["origine"] == "manuel":
            r["montants_ronds"].append(resume(e, "Montant rond saisi a la main"))
        if e["date"].weekday() >= 5:
            r["week_end"].append(resume(e, "Datee d'un " + ("samedi" if e["date"].weekday() == 5 else "dimanche")))
        if (e["saisie_le"] - e["date"]).days > delai_antidate_jours:
            r["antidatees"].append(resume(e, f"Saisie {(e['saisie_le'] - e['date']).days} jours apres sa date"))
        if e["origine"] == "manuel" and any(c.startswith("7") for c in e["comptes"]):
            r["produits_saisis_a_la_main"].append(resume(e, "Produit enregistre sans facture emise par l'application"))
        if e["contrepasse"]:
            r["contre_passations"].append(resume(e, "Annule une ecriture anterieure"))
        if any(c.startswith("57") for c in e["comptes"]) and m >= seuil_rond:
            r["grosses_operations_de_caisse"].append(resume(e, "Mouvement d'especes important"))

    # Doublons possibles : meme tiers, meme montant, meme journal, a moins de dix jours.
    par_cle: dict[tuple, list[dict]] = defaultdict(list)
    for e in ecritures:
        if e["tiers"] and e["journal"] in ("ACH", "VTE"):
            par_cle[(e["tiers"], e["montant"], e["journal"])].append(e)
    for groupe in par_cle.values():
        groupe.sort(key=lambda e: e["date"])
        for a, b in zip(groupe, groupe[1:]):
            if (b["date"] - a["date"]).days <= 10:
                r["doublons_possibles"].append(resume(b, f"Meme tiers et meme montant que l'ecriture de rang {a['rang']}"))
    return dict(r)


def ruptures_de_numerotation(conn, org: str) -> list[str]:
    """Numeros de facture manquants dans chaque serie. La numerotation de l'application est sans trou :
    un resultat non vide indique une intervention hors de l'application."""
    numeros = [r[0] for r in conn.execute(
        "select numero from factures where organisation_id = %s and numero is not null order by numero", (org,))]
    series: dict[str, list[int]] = defaultdict(list)
    for n in numeros:
        prefixe, _, rang = n.rpartition("-")
        series[prefixe].append(int(rang))
    return [f"{p}-{i:04d}" for p, rangs in series.items() for i in range(1, max(rangs) + 1) if i not in set(rangs)]


def loi_de_benford(conn, org: str, debut: date, fin: date) -> dict:
    """Compare la frequence du premier chiffre des montants a la loi de Benford. Indicatif, et seulement
    sur une population suffisante : un ecart oriente l'echantillonnage, il ne prouve rien."""
    montants = [r[0] for r in conn.execute(
        """select l.debit from lignes_ecriture l join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
           where l.organisation_id = %s and l.debit >= 10 and e.date_ecriture between %s and %s""",
        (org, debut, fin))]
    n = len(montants)
    observe = Counter(int(str(m)[0]) for m in montants)
    lignes = [{"chiffre": d, "observe": round(observe.get(d, 0) / n, 4) if n else 0.0, "attendu": round(math.log10(1 + 1 / d), 4)} for d in range(1, 10)]
    khi2 = sum((observe.get(d, 0) - n * math.log10(1 + 1 / d)) ** 2 / (n * math.log10(1 + 1 / d)) for d in range(1, 10)) if n else 0.0
    exploitable = n >= 300
    return {"population": n, "exploitable": exploitable, "lignes": lignes, "khi2": round(khi2, 2),
            # 15,51 : seuil du khi-deux a 8 degres de liberte, au risque de 5 %.
            "conclusion": "Population trop petite pour conclure" if not exploitable else
                          ("Distribution conforme" if khi2 <= 15.51 else "Distribution atypique, a examiner par sondage")}


def echantillon(conn, org: str, debut: date, fin: date, taille: int, graine: int = 2026) -> list[dict]:
    """Echantillon aleatoire d'ecritures, reproductible : la meme graine redonne le meme tirage,
    ce qui permet a un reviseur de refaire le controle."""
    population = _ecritures(conn, org, debut, fin)
    tirage = random.Random(graine).sample(population, min(taille, len(population)))
    return [{"rang": e["rang"], "date": e["date"].isoformat(), "journal": e["journal"], "piece": e["piece"], "libelle": e["libelle"], "montant": e["montant"]}
            for e in sorted(tirage, key=lambda e: e["rang"])]


def dossier_d_audit(conn, org: str, debut: date, fin: date) -> dict:
    """Tout ce qu'un auditeur demande en premier : integrite, etats, journal exportable, points d'attention."""
    chaine = conn.execute("select ecritures_scellees, intacte, rang_rupture, motif from verifier_chaine(%s)", (org,)).fetchone()
    b = bilan(conn, org, fin)
    cr = compte_de_resultat(conn, org, debut, fin)
    bal = balance(conn, org, debut, fin)
    notes = conn.execute("select count(*) filter (where not resolue), count(*) from notes_revision where organisation_id = %s", (org,)).fetchone()
    return {
        "periode": [debut.isoformat(), fin.isoformat()],
        "integrite": {"ecritures_scellees": chaine[0], "chaine_intacte": chaine[1], "rang_rupture": chaine[2], "motif": chaine[3]},
        "balance_equilibree": sum(l.debit for l in bal) == sum(l.credit for l in bal),
        "total_bilan": b.total_actif, "resultat_net": cr.resultat_net, "chiffre_affaires": cr.chiffre_affaires,
        "tests": {k: len(v) for k, v in controles_sur_ecritures(conn, org, debut, fin).items()},
        "ruptures_de_numerotation": ruptures_de_numerotation(conn, org),
        "notes_de_revision": {"ouvertes": notes[0], "total": notes[1]},
        "journal_csv": exporter_ecritures_csv(conn, org, debut, fin),
    }


def preparer_circularisation(conn, org: str, arrete: date, seuil: int = 0, nombre_max: int | None = None) -> list[dict]:
    """Selectionne les tiers a confirmer : les plus gros soldes au-dessus d'un seuil, clients et fournisseurs.

    Cree une demande par tiers avec le solde comptable fige. Relancer la fonction ne duplique rien.
    """
    soldes = conn.execute(
        """select t.id, t.nom, t.type::text, sum(l.debit - l.credit)::bigint
           from lignes_ecriture l join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
           join tiers t on t.id = l.tiers_id
           where l.organisation_id = %s and e.date_ecriture <= %s
           group by t.id, t.nom, t.type having abs(sum(l.debit - l.credit)) > %s
           order by abs(sum(l.debit - l.credit)) desc, t.nom""", (org, arrete, seuil)).fetchall()
    retenus = soldes[:nombre_max] if nombre_max else soldes
    for tid, _, _, solde in retenus:
        conn.execute(
            """insert into confirmations_soldes (organisation_id, tiers_id, date_arrete, solde_comptable)
               values (%s, %s, %s, %s) on conflict (organisation_id, tiers_id, date_arrete) do nothing""", (org, tid, arrete, solde))
    total = sum(abs(s[3]) for s in soldes)
    return [{"tiers": nom, "type": type_, "solde": solde,
             "part_du_total": round(abs(solde) / total, 4) if total else 0} for _, nom, type_, solde in retenus]


def lettre_de_confirmation(conn, org: str, tiers: str, arrete: date) -> str:
    """Texte de la demande de confirmation de solde a envoyer au tiers. La reponse va directement a l'auditeur."""
    r = conn.execute(
        """select o.raison_sociale, t.nom, c.solde_comptable from confirmations_soldes c
           join tiers t on t.id = c.tiers_id join organisations o on o.id = c.organisation_id
           where c.organisation_id = %s and t.nom = %s and c.date_arrete = %s""", (org, tiers, arrete)).fetchone()
    if not r:
        raise ValueError(f"Aucune demande de confirmation pour {tiers} au {arrete}")
    societe, nom, solde = r
    montant = f"{abs(solde):,}".replace(",", " ")
    sens = "en notre faveur" if solde > 0 else "en votre faveur"
    jour = arrete.strftime("%d/%m/%Y")
    return (
        f"{societe}\n\nA l'attention de {nom}\n\nObjet : confirmation de solde au {jour}\n\n"
        f"Madame, Monsieur,\n\nDans le cadre du controle de nos comptes annuels, nous vous prions de bien vouloir confirmer "
        f"directement a nos auditeurs le solde de votre compte dans nos livres au {jour}.\n\n"
        f"Selon notre comptabilite, ce solde s'eleve a {montant} F CFA {sens}.\n\n"
        f"Si ce montant correspond a vos propres livres, merci de le confirmer. Dans le cas contraire, merci d'indiquer "
        f"le solde que vous constatez et de joindre un releve de compte.\n\n"
        f"Cette lettre n'est pas une demande de paiement.\n\nNous vous remercions de votre concours."
    )


def enregistrer_reponse(conn, org: str, tiers: str, arrete: date, solde_confirme: int | None, commentaire: str | None = None) -> str:
    """Note la reponse du tiers. Sans solde communique, la demande passe en sans reponse."""
    r = conn.execute(
        """update confirmations_soldes c set solde_confirme = %s, commentaire = coalesce(%s, c.commentaire),
                  statut = case when %s::bigint is null then 'sans_reponse'::statut_confirmation else c.statut end
           from tiers t where t.id = c.tiers_id and c.organisation_id = %s and t.nom = %s and c.date_arrete = %s
           returning c.statut::text""", (solde_confirme, commentaire, solde_confirme, org, tiers, arrete)).fetchone()
    if not r:
        raise ValueError(f"Aucune demande de confirmation pour {tiers} au {arrete}")
    return r[0]


def synthese_circularisation(conn, org: str, arrete: date) -> dict:
    """Taux de reponse et ecarts, en nombre et en valeur."""
    lignes = conn.execute(
        """select t.nom, c.statut::text, c.solde_comptable, c.solde_confirme from confirmations_soldes c
           join tiers t on t.id = c.tiers_id where c.organisation_id = %s and c.date_arrete = %s order by t.nom""", (org, arrete)).fetchall()
    demande = sum(abs(l[2]) for l in lignes)
    confirme = sum(abs(l[2]) for l in lignes if l[1] == "confirmee")
    return {
        "demandes": len(lignes),
        "par_statut": dict(Counter(l[1] for l in lignes)),
        "valeur_demandee": demande,
        "valeur_confirmee": confirme,
        "taux_de_confirmation": round(confirme / demande, 4) if demande else 0,
        "ecarts": [{"tiers": n, "solde_comptable": s, "solde_confirme": k, "ecart": k - s} for n, st, s, k in lignes if st == "ecart"],
        "a_relancer": [n for n, st, _, _ in lignes if st in ("a_envoyer", "envoyee", "sans_reponse")],
    }


# Pieces a demander au client pour l'audit. Chaque piece n'est demandee que si le cycle existe dans les comptes.
_PIECES = [
    ("general", "G1", "Statuts a jour, registre du commerce et declaration fiscale d'existence", None),
    ("general", "G2", "Proces-verbaux des assemblees et des conseils de l'exercice", None),
    ("general", "G3", "Balance generale, grand livre et journaux de l'exercice", None),
    ("general", "G4", "Etats financiers de l'exercice precedent et rapport du commissaire aux comptes", None),
    ("tresorerie", "T1", "Releves bancaires de l'exercice et releve du premier mois suivant", ("52", "53")),
    ("tresorerie", "T2", "Etats de rapprochement bancaire a la date de cloture", ("52", "53")),
    ("tresorerie", "T3", "Proces-verbal d'arrete de caisse signe a la date de cloture", ("57",)),
    ("tresorerie", "T4", "Releves des comptes de monnaie electronique a la date de cloture", ("55",)),
    ("immobilisations", "I1", "Fichier des immobilisations et tableau des amortissements", ("2",)),
    ("immobilisations", "I2", "Factures d'acquisition et actes de cession de l'exercice", ("2",)),
    ("stocks", "S1", "Proces-verbal et feuilles de comptage de l'inventaire physique", ("3",)),
    ("stocks", "S2", "Etat valorise des stocks et justification des depreciations", ("3",)),
    ("clients", "C1", "Balance agee des clients et justification des creances douteuses", ("41",)),
    ("clients", "C2", "Factures de vente et avoirs des deux mois autour de la cloture", ("70",)),
    ("fournisseurs", "F1", "Balance des fournisseurs et releves des principaux fournisseurs", ("40",)),
    ("fournisseurs", "F2", "Factures recues apres la cloture concernant l'exercice", ("40",)),
    ("personnel", "P1", "Livre de paie, bulletins de decembre et contrats des nouveaux salaries", ("66",)),
    ("personnel", "P2", "Declarations CNPS et etat annuel des salaires (DISA)", ("66",)),
    ("fiscal", "X1", "Declarations de TVA de l'exercice et justificatifs de paiement", ("443", "444", "445")),
    ("fiscal", "X2", "Declarations d'ITS et de taxes sur salaires de l'exercice", ("447",)),
    ("fiscal", "X3", "Declaration de resultat, avis d'imposition et courriers de l'administration fiscale", None),
    ("financement", "E1", "Contrats de pret et tableaux d'amortissement des emprunts", ("16", "17")),
    ("capitaux", "K1", "Decision d'affectation du resultat et justificatifs des mouvements de capital", ("10", "11", "12", "13")),
    ("juridique", "J1", "Liste des litiges en cours et lettres des avocats", None),
]


def pieces_a_fournir(conn, org: str, debut: date, fin: date) -> list[dict]:
    """Liste des pieces demandees au client pour l'audit de l'exercice, adaptee aux cycles reellement mouvementes."""
    comptes = [l.compte for l in balance(conn, org, debut, fin)]
    for cycle, code, libelle, prefixes in _PIECES:
        if prefixes is None or any(c.startswith(prefixes) for c in comptes):
            conn.execute(
                """insert into pieces_demandees (organisation_id, date_arrete, code, cycle, libelle) values (%s, %s, %s, %s, %s)
                   on conflict (organisation_id, date_arrete, code) do nothing""", (org, fin, code, cycle, libelle))
    lignes = conn.execute(
        "select code, cycle, libelle, statut::text from pieces_demandees where organisation_id = %s and date_arrete = %s order by code",
        (org, fin)).fetchall()
    return [dict(zip(("code", "cycle", "libelle", "statut"), l)) for l in lignes]
