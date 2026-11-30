"""Import de releves (banque, mobile money) et rapprochement avec le grand livre.

Deux points repris des plaintes d'utilisateurs d'autres logiciels :
- l'import se fait par fichier, sans connexion bancaire fragile a entretenir ;
- un rapprochement se defait en entier, en une operation, sans toucher aux ecritures.
"""
from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass, field
from datetime import date


def _compte_id(cur, org: str, numero: str) -> str:
    cur.execute("select id from comptes where organisation_id = %s and numero = %s", (org, numero))
    r = cur.fetchone()
    if not r:
        raise ValueError(f"Compte {numero} absent du plan de comptes")
    return r[0]


def enregistrer_transactions(cur, org: str, numero_compte: str, operations: list[dict]) -> dict:
    """Enregistre des operations de releve {date, libelle, montant, reference}. Une operation deja presente est ignoree."""
    compte = _compte_id(cur, org, numero_compte)
    importees = ignorees = 0
    vues: dict[str, int] = {}
    for o in operations:
        if not o["montant"]:
            continue
        libelle, reference = o["libelle"].strip(), (o.get("reference") or "").strip()
        base = f"{numero_compte}|{o['date']}|{libelle}|{o['montant']}|{reference}"
        # Deux operations identiques le meme jour restent deux operations distinctes.
        rang = vues.get(base, 0)
        vues[base] = rang + 1
        empreinte = hashlib.sha256(f"{base}|{rang}".encode()).hexdigest()
        cur.execute(
            """insert into transactions_bancaires (organisation_id, compte_id, date_operation, libelle, montant, reference, empreinte)
               values (%s, %s, %s, %s, %s, %s, %s) on conflict (organisation_id, empreinte) do nothing""",
            (org, compte, o["date"], libelle, o["montant"], reference or None, empreinte),
        )
        if cur.rowcount:
            importees += 1
        else:
            ignorees += 1
    return {"importees": importees, "deja_presentes": ignorees}


def importer_releve(conn, org: str, numero_compte: str, contenu_csv: str) -> dict:
    """Importe un releve au format date;libelle;montant;reference (montant negatif pour une sortie).

    Une ligne deja importee est ignoree : on peut reimporter un releve qui chevauche le precedent.
    Pour un fichier tel qu'il sort de la banque ou de l'operateur, voir imports.importer_releve_fichier.
    """
    lecteur = csv.DictReader(io.StringIO(contenu_csv.strip()), delimiter=";")
    attendues = {"date", "libelle", "montant"}
    if not attendues <= set(lecteur.fieldnames or []):
        raise ValueError("Colonnes attendues : date;libelle;montant;reference")
    operations = []
    for n, ligne in enumerate(lecteur, start=2):
        try:
            operations.append({"date": date.fromisoformat(ligne["date"].strip()), "libelle": ligne["libelle"],
                               "montant": int(ligne["montant"].replace(" ", "")), "reference": ligne.get("reference")})
        except (ValueError, AttributeError):
            raise ValueError(f"Ligne {n} illisible : {ligne}") from None
    with conn.transaction(), conn.cursor() as cur:
        return enregistrer_transactions(cur, org, numero_compte, operations)


@dataclass
class Rapprochement:
    id: str
    statut: str
    rapprochees: int
    ecart: int
    solde_comptable: int
    releve_sans_ecriture: list[dict] = field(default_factory=list)   # frais, virements recus non saisis
    ecritures_sans_releve: list[dict] = field(default_factory=list)  # cheques emis non encore debites


def rapprocher(conn, org: str, numero_compte: str, date_fin: date, solde_releve: int, tolerance_jours: int = 5) -> Rapprochement:
    """Associe chaque ligne du releve a une ligne du grand livre de meme montant et de date proche.

    Le rapprochement est valide quand, une fois ecartees les operations en suspens des deux cotes,
    le solde du releve et le solde comptable sont egaux.
    """
    with conn.transaction(), conn.cursor() as cur:
        compte = _compte_id(cur, org, numero_compte)
        cur.execute(
            "insert into rapprochements (organisation_id, compte_id, date_fin, solde_releve) values (%s, %s, %s, %s) returning id",
            (org, compte, date_fin, solde_releve),
        )
        rid = cur.fetchone()[0]

        cur.execute(
            """select id, date_operation, montant from transactions_bancaires
               where organisation_id = %s and compte_id = %s and rapprochement_id is null and date_operation <= %s
               order by date_operation, id""",
            (org, compte, date_fin),
        )
        rapprochees = 0
        for tid, jour, montant in cur.fetchall():
            cur.execute(
                """select l.id from lignes_ecriture l
                   join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
                   where l.organisation_id = %s and l.compte_id = %s and l.rapprochement_id is null
                     and l.debit = %s and l.credit = %s
                     and abs(e.date_ecriture - %s) <= %s
                   order by abs(e.date_ecriture - %s), e.date_ecriture limit 1""",
                (org, compte, max(montant, 0), max(-montant, 0), jour, tolerance_jours, jour),
            )
            trouve = cur.fetchone()
            if trouve:
                cur.execute("update lignes_ecriture set rapprochement_id = %s where id = %s", (rid, trouve[0]))
                cur.execute("update transactions_bancaires set rapprochement_id = %s, ligne_ecriture_id = %s where id = %s", (rid, trouve[0], tid))
                rapprochees += 1

        cur.execute(
            """select date_operation, libelle, montant from transactions_bancaires
               where organisation_id = %s and compte_id = %s and rapprochement_id is null and date_operation <= %s order by date_operation""",
            (org, compte, date_fin),
        )
        cote_releve = [dict(date=r[0], libelle=r[1], montant=r[2]) for r in cur.fetchall()]
        cur.execute(
            """select e.date_ecriture, e.libelle, l.debit - l.credit from lignes_ecriture l
               join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
               where l.organisation_id = %s and l.compte_id = %s and l.rapprochement_id is null and e.date_ecriture <= %s
               order by e.date_ecriture""",
            (org, compte, date_fin),
        )
        cote_livre = [dict(date=r[0], libelle=r[1], montant=r[2]) for r in cur.fetchall()]
        cur.execute(
            """select coalesce(sum(l.debit - l.credit), 0)::bigint from lignes_ecriture l
               join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
               where l.organisation_id = %s and l.compte_id = %s and e.date_ecriture <= %s""",
            (org, compte, date_fin),
        )
        solde_comptable = cur.fetchone()[0]

        ecart = (solde_releve - sum(x["montant"] for x in cote_releve)) - (solde_comptable - sum(x["montant"] for x in cote_livre))
        statut = "valide" if ecart == 0 else "ouvert"
        cur.execute("update rapprochements set ecart = %s, statut = %s where id = %s", (ecart, statut, rid))

    return Rapprochement(str(rid), statut, rapprochees, ecart, solde_comptable, cote_releve, cote_livre)


def annuler_rapprochement(conn, org: str, rapprochement_id: str) -> int:
    """Defait un rapprochement entier. Les ecritures et les lignes de releve restent, seules les associations sautent."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("select statut from rapprochements where id = %s and organisation_id = %s", (rapprochement_id, org))
        r = cur.fetchone()
        if not r:
            raise ValueError("Rapprochement introuvable")
        if r[0] == "annule":
            raise ValueError("Ce rapprochement est deja annule")
        cur.execute("update lignes_ecriture set rapprochement_id = null where rapprochement_id = %s", (rapprochement_id,))
        liberees = cur.rowcount
        cur.execute("update transactions_bancaires set rapprochement_id = null, ligne_ecriture_id = null where rapprochement_id = %s", (rapprochement_id,))
        cur.execute("update rapprochements set statut = 'annule' where id = %s", (rapprochement_id,))
    return liberees
