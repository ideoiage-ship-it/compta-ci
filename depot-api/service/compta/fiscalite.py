"""Declaration de TVA calculee a partir des ecritures validees.

Ce module fait le calcul arithmetique : TVA facturee moins TVA recuperable moins credit anterieur.
Il n'applique pas encore les regles qui demandent un jugement fiscal et qui doivent etre validees par un
expert-comptable avant tout depot :
- exclusions du droit a deduction (certains vehicules, carburants, depenses somptuaires) ;
- prorata de deduction des assujettis partiels ;
- delais de deduction et conditions de forme des factures ;
- retenues de TVA a la source et regimes particuliers.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, timedelta

from .etats import balance

COMPTES_TVA_RECUPERABLE = {
    "4451": "immobilisations",
    "4452": "achats",
    "4453": "transport",
    "4454": "services_et_autres_charges",
}
COMPTE_TVA_FACTUREE = "4431"
COMPTE_TVA_DUE = "4441"
COMPTE_CREDIT_TVA = "4449"


@dataclass
class DeclarationTVA:
    debut: date
    fin: date
    chiffre_affaires_ht: int
    tva_facturee: int
    tva_recuperable: dict[str, int]
    credit_anterieur: int

    @property
    def total_recuperable(self) -> int:
        return sum(self.tva_recuperable.values())

    @property
    def solde(self) -> int:
        """Positif : TVA a payer. Negatif : credit a reporter."""
        return self.tva_facturee - self.total_recuperable - self.credit_anterieur

    @property
    def tva_a_payer(self) -> int:
        return max(self.solde, 0)

    @property
    def credit_a_reporter(self) -> int:
        return max(-self.solde, 0)

    def en_json(self) -> dict:
        d = asdict(self)
        d["debut"], d["fin"] = self.debut.isoformat(), self.fin.isoformat()
        return d | {"total_recuperable": self.total_recuperable, "tva_a_payer": self.tva_a_payer,
                    "credit_a_reporter": self.credit_a_reporter}


def _debut_exercice(conn, org: str, jour: date) -> date:
    r = conn.execute(
        "select date_debut from exercices where organisation_id = %s and %s between date_debut and date_fin", (org, jour)
    ).fetchone()
    if not r:
        raise ValueError(f"Aucun exercice ne contient le {jour}")
    return r[0]


def declaration_tva(conn, org: str, debut: date, fin: date) -> DeclarationTVA:
    """Calcule la declaration de la periode, credit de la periode precedente compris."""
    soldes = {l.compte: l for l in balance(conn, org, debut, fin)}

    def credit_net(compte: str) -> int:
        l = soldes.get(compte)
        return -l.solde if l else 0

    def debit_net(compte: str) -> int:
        l = soldes.get(compte)
        return l.solde if l else 0

    chiffre_affaires = sum(-l.solde for c, l in soldes.items() if c.startswith("70"))
    recuperable = {nom: debit_net(c) for c, nom in COMPTES_TVA_RECUPERABLE.items()}

    credit_anterieur = 0
    ouverture = _debut_exercice(conn, org, debut)
    if debut > ouverture:
        avant = {l.compte: l.solde for l in balance(conn, org, ouverture, debut - timedelta(days=1))}
        credit_anterieur = max(avant.get(COMPTE_CREDIT_TVA, 0), 0)

    return DeclarationTVA(debut, fin, chiffre_affaires, credit_net(COMPTE_TVA_FACTUREE), recuperable, credit_anterieur)


def justification(conn, org: str, debut: date, fin: date) -> list[dict]:
    """Chaque ligne d'ecriture qui compose la declaration, avec sa piece : la reponse a un controle fiscal."""
    comptes = [COMPTE_TVA_FACTUREE, *COMPTES_TVA_RECUPERABLE]
    lignes = conn.execute(
        """select e.date_ecriture, j.code, e.numero_piece, e.libelle, c.numero, l.debit, l.credit, e.document_id
           from lignes_ecriture l
           join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
           join comptes c on c.id = l.compte_id
           join journaux j on j.id = e.journal_id
           where l.organisation_id = %s and e.date_ecriture between %s and %s and c.numero = any(%s)
           order by e.date_ecriture, c.numero""",
        (org, debut, fin, comptes),
    ).fetchall()
    cles = ("date", "journal", "piece", "libelle", "compte", "debit", "credit", "document_id")
    return [dict(zip(cles, r)) for r in lignes]


def liquider_tva(conn, org: str, debut: date, fin: date) -> tuple[DeclarationTVA, str]:
    """Enregistre la declaration et passe l'ecriture de liquidation au dernier jour de la periode.

    Les comptes de TVA facturee et recuperable sont soldes. Le solde part en TVA due, ou en credit a reporter.
    """
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "select 1 from declarations where organisation_id = %s and type = 'TVA' and date_debut = %s and statut <> 'preparee'",
            (org, debut),
        )
        if cur.fetchone():
            raise ValueError("La TVA de cette periode est deja liquidee")

        d = declaration_tva(conn, org, debut, fin)

        lignes: list[tuple[str, int, int]] = []
        if d.tva_facturee:
            lignes.append((COMPTE_TVA_FACTUREE, max(d.tva_facturee, 0), max(-d.tva_facturee, 0)))
        numero_par_nom = {nom: c for c, nom in COMPTES_TVA_RECUPERABLE.items()}
        for nom, montant in d.tva_recuperable.items():
            if montant:
                lignes.append((numero_par_nom[nom], max(-montant, 0), max(montant, 0)))
        if d.credit_anterieur:
            lignes.append((COMPTE_CREDIT_TVA, 0, d.credit_anterieur))
        if d.tva_a_payer:
            lignes.append((COMPTE_TVA_DUE, 0, d.tva_a_payer))
        if d.credit_a_reporter:
            lignes.append((COMPTE_CREDIT_TVA, d.credit_a_reporter, 0))
        if len(lignes) < 2:
            raise ValueError("Aucune TVA a liquider sur cette periode")

        cur.execute("select id from journaux where organisation_id = %s and code = 'OD'", (org,))
        journal = cur.fetchone()[0]
        cur.execute("select id from periodes where organisation_id = %s limit 1", (org,))
        periode = cur.fetchone()[0]
        cur.execute(
            """insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle, origine)
               values (%s, %s, %s, %s, %s, 'module') returning id""",
            (org, journal, periode, fin, f"Liquidation de la TVA du {debut} au {fin}"),
        )
        ecriture = cur.fetchone()[0]
        for compte, debit, credit in lignes:
            cur.execute("select id from comptes where organisation_id = %s and numero = %s", (org, compte))
            cur.execute(
                "insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values (%s, %s, %s, %s, %s)",
                (org, ecriture, cur.fetchone()[0], debit, credit),
            )
        cur.execute("update ecritures set statut = 'validee' where id = %s", (ecriture,))
        cur.execute(
            """insert into declarations (organisation_id, type, date_debut, date_fin, montants, statut, ecriture_id)
               values (%s, 'TVA', %s, %s, %s, 'liquidee', %s)
               on conflict (organisation_id, type, date_debut)
               do update set montants = excluded.montants, statut = 'liquidee', ecriture_id = excluded.ecriture_id""",
            (org, debut, fin, json.dumps(d.en_json()), ecriture),
        )
    return d, str(ecriture)


def formulaire_officiel(conn, org: str, type_declaration: str, debut: date, fin: date) -> dict:
    """Presente la declaration selon le modele officiel du pays de l'organisation, ligne par ligne.

    Les lignes en mode 'saisie' ne se deduisent pas des ecritures actuelles : elles sortent a zero
    et doivent etre completees par le comptable (exportations, exonerations, autres taux).
    """
    modele = conn.execute(
        """select m.administration, m.libelle, m.version, m.source, m.lignes
           from modeles_declarations m join organisations o on o.pays = m.pays
           where o.id = %s and m.type = %s and m.date_debut <= %s and (m.date_fin is null or m.date_fin >= %s)
           order by m.date_debut desc limit 1""",
        (org, type_declaration, fin, fin),
    ).fetchone()
    if not modele:
        raise ValueError(f"Aucun modele officiel de declaration {type_declaration} pour ce pays a cette date")
    administration, libelle, version, source, lignes = modele
    if type_declaration != "TVA":
        raise ValueError(f"Le calcul de la declaration {type_declaration} n'est pas encore disponible")

    d = declaration_tva(conn, org, debut, fin)
    taux = conn.execute(
        """select (r.parametres->>'taux')::float from regles_fiscales r join organisations o on o.pays = r.pays
           where o.id = %s and r.impot = 'TVA' and r.code = 'normal' and r.date_debut <= %s and (r.date_fin is null or r.date_fin >= %s)""",
        (org, fin, fin),
    ).fetchone()[0]
    # La base taxable est reconstituee a partir de la taxe facturee. Le reste du chiffre d'affaires est presente
    # en "autres operations non taxables", a reventiler par le comptable entre exportations et exonerations.
    base = round(d.tva_facturee / taux) if taux else 0
    non_taxable = max(d.chiffre_affaires_ht - base, 0)
    v = {
        "ca_total": d.chiffre_affaires_ht, "ca_non_taxable": non_taxable, "ca_difference": d.chiffre_affaires_ht - non_taxable,
        "ca_taxable": d.chiffre_affaires_ht - non_taxable, "base_18": base, "taxe_18": d.tva_facturee, "tva_brute": d.tva_facturee,
        "deductible": d.total_recuperable, "credit_anterieur": d.credit_anterieur,
        "total_deduction": d.total_recuperable + d.credit_anterieur, "a_payer": d.tva_a_payer, "credit_a_reporter": d.credit_a_reporter,
    }
    return {
        "administration": administration, "libelle": libelle, "version": version, "source": source,
        "periode": [debut.isoformat(), fin.isoformat()],
        "lignes": [{"code": l["code"], "rubrique": l["rubrique"], "libelle": l["libelle"], "mode": l["mode"],
                    "montant": v.get(l.get("cle"), 0)} for l in lignes],
        "a_completer": [l["code"] for l in lignes if l["mode"] == "saisie"],
    }
