"""Etats financiers calcules a la demande a partir des ecritures validees.

Balance, compte de resultat avec soldes intermediaires de gestion, et bilan.
Les regroupements suivent la logique du SYSCOHADA revise par prefixe de compte. La presentation
officielle ligne par ligne (references des postes, notes annexes) reste a caler sur les modeles
de la liasse avant tout depot.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class LigneBalance:
    compte: str
    libelle: str
    debit: int
    credit: int

    @property
    def solde(self) -> int:
        """Solde debiteur positif, crediteur negatif."""
        return self.debit - self.credit


def balance(conn, org: str, debut: date, fin: date) -> list[LigneBalance]:
    """Mouvements et soldes par compte entre deux dates, ecritures validees uniquement."""
    lignes = conn.execute(
        """select c.numero, c.libelle, sum(l.debit)::bigint, sum(l.credit)::bigint
           from lignes_ecriture l
           join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
           join comptes c on c.id = l.compte_id
           where l.organisation_id = %s and e.date_ecriture between %s and %s
           group by c.numero, c.libelle order by c.numero""",
        (org, debut, fin),
    ).fetchall()
    return [LigneBalance(*r) for r in lignes]


def _exercice(conn, org: str, jour: date) -> tuple[date, date]:
    r = conn.execute(
        "select date_debut, date_fin from exercices where organisation_id = %s and %s between date_debut and date_fin",
        (org, jour),
    ).fetchone()
    if not r:
        raise ValueError(f"Aucun exercice ne contient le {jour}")
    return r


def _somme(bal: list[LigneBalance], *prefixes: str) -> int:
    """Somme des soldes debiteurs nets des comptes commencant par l'un des prefixes."""
    return sum(l.solde for l in bal if l.compte.startswith(prefixes))


@dataclass
class CompteDeResultat:
    debut: date
    fin: date
    chiffre_affaires: int
    marge_commerciale: int
    valeur_ajoutee: int
    excedent_brut_exploitation: int
    resultat_exploitation: int
    resultat_financier: int
    resultat_activites_ordinaires: int
    resultat_hao: int
    impots_sur_resultat: int
    resultat_net: int
    detail: dict[str, int] = field(default_factory=dict)


def compte_de_resultat(conn, org: str, debut: date, fin: date) -> CompteDeResultat:
    bal = balance(conn, org, debut, fin)

    def produits(*p: str) -> int:
        return -_somme(bal, *p)

    def charges(*p: str) -> int:
        return _somme(bal, *p)

    ventes_marchandises = produits("701")
    achats_marchandises = charges("601", "6031")
    marge_commerciale = ventes_marchandises - achats_marchandises
    chiffre_affaires = produits("70")

    autres_ventes = chiffre_affaires - ventes_marchandises
    production_et_autres_produits = produits("71", "72", "73", "75", "781")
    consommations = charges("602", "604", "605", "608", "6032", "6033", "61", "62", "63", "64", "65")
    valeur_ajoutee = marge_commerciale + autres_ventes + production_et_autres_produits - consommations

    personnel = charges("66")
    ebe = valeur_ajoutee - personnel

    dotations_exploitation = charges("681", "691")
    reprises_exploitation = produits("791", "798", "799")
    resultat_exploitation = ebe + reprises_exploitation - dotations_exploitation

    resultat_financier = produits("77", "787", "797") - charges("67", "687", "697")
    rao = resultat_exploitation + resultat_financier

    resultat_hao = produits("82", "84", "86", "88") - charges("81", "83", "85")
    impots = charges("87", "89")
    resultat_net = rao + resultat_hao - impots

    # Controle : le resultat par soldes intermediaires doit egaler produits moins charges, toutes classes.
    total_direct = -_somme(bal, "6", "7", "8")
    if total_direct != resultat_net:
        raise ValueError(
            f"Compte de resultat incomplet : {total_direct - resultat_net} F CFA sur des comptes de gestion non classes"
        )

    return CompteDeResultat(
        debut, fin, chiffre_affaires, marge_commerciale, valeur_ajoutee, ebe, resultat_exploitation,
        resultat_financier, rao, resultat_hao, impots, resultat_net,
        detail={
            "ventes_marchandises": ventes_marchandises,
            "achats_marchandises_et_variation": achats_marchandises,
            "autres_ventes": autres_ventes,
            "production_et_autres_produits": production_et_autres_produits,
            "consommations": consommations,
            "charges_personnel": personnel,
            "dotations_exploitation": dotations_exploitation,
            "reprises_exploitation": reprises_exploitation,
        },
    )


@dataclass
class Bilan:
    date_arrete: date
    immobilisations_brutes: int
    amortissements_et_depreciations: int
    stocks: int
    creances: int
    tresorerie_actif: int
    capitaux_propres_hors_resultat: int
    resultat_net: int
    dettes_financieres: int
    passif_circulant: int
    tresorerie_passif: int

    @property
    def immobilisations_nettes(self) -> int:
        return self.immobilisations_brutes - self.amortissements_et_depreciations

    @property
    def total_actif(self) -> int:
        return self.immobilisations_nettes + self.stocks + self.creances + self.tresorerie_actif

    @property
    def total_passif(self) -> int:
        return (self.capitaux_propres_hors_resultat + self.resultat_net + self.dettes_financieres
                + self.passif_circulant + self.tresorerie_passif)


def bilan(conn, org: str, jour: date) -> Bilan:
    """Bilan a une date, depuis l'ouverture de l'exercice (a-nouveaux compris).

    Les comptes de tiers et de tresorerie sont classes a l'actif ou au passif selon le sens de leur solde,
    compte par compte.
    """
    debut, _ = _exercice(conn, org, jour)
    bal = balance(conn, org, debut, jour)

    immobilisations_brutes = _somme(bal, "20", "21", "22", "23", "24", "25", "26", "27")
    amortissements = -_somme(bal, "28", "29")
    stocks = _somme(bal, "3")

    tiers = [l for l in bal if l.compte.startswith("4")]
    creances = sum(l.solde for l in tiers if l.solde > 0)
    passif_circulant = -sum(l.solde for l in tiers if l.solde < 0)

    tresorerie = [l for l in bal if l.compte.startswith("5")]
    tresorerie_actif = sum(l.solde for l in tresorerie if l.solde > 0)
    tresorerie_passif = -sum(l.solde for l in tresorerie if l.solde < 0)

    capitaux = -_somme(bal, "10", "11", "12", "13", "14", "15")
    dettes_financieres = -_somme(bal, "16", "17", "18", "19")
    resultat = -_somme(bal, "6", "7", "8")

    b = Bilan(jour, immobilisations_brutes, amortissements, stocks, creances, tresorerie_actif,
              capitaux, resultat, dettes_financieres, passif_circulant, tresorerie_passif)
    if b.total_actif != b.total_passif:
        raise ValueError(f"Bilan desequilibre : actif {b.total_actif}, passif {b.total_passif}")
    return b


def _fcfa(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def imprimer(cr: CompteDeResultat, b: Bilan) -> str:
    """Rendu texte simple, pour verifier les chiffres avant de construire les ecrans."""
    l = [
        f"COMPTE DE RESULTAT du {cr.debut} au {cr.fin} (F CFA)",
        f"  Chiffre d'affaires                 {_fcfa(cr.chiffre_affaires):>14}",
        f"  Marge commerciale                  {_fcfa(cr.marge_commerciale):>14}",
        f"  Valeur ajoutee                     {_fcfa(cr.valeur_ajoutee):>14}",
        f"  Excedent brut d'exploitation       {_fcfa(cr.excedent_brut_exploitation):>14}",
        f"  Resultat d'exploitation            {_fcfa(cr.resultat_exploitation):>14}",
        f"  Resultat financier                 {_fcfa(cr.resultat_financier):>14}",
        f"  Resultat des activites ordinaires  {_fcfa(cr.resultat_activites_ordinaires):>14}",
        f"  Resultat hors activites ordinaires {_fcfa(cr.resultat_hao):>14}",
        f"  Impots sur le resultat             {_fcfa(cr.impots_sur_resultat):>14}",
        f"  RESULTAT NET                       {_fcfa(cr.resultat_net):>14}",
        "",
        f"BILAN au {b.date_arrete} (F CFA)",
        f"  Immobilisations nettes             {_fcfa(b.immobilisations_nettes):>14}",
        f"  Stocks                             {_fcfa(b.stocks):>14}",
        f"  Creances                           {_fcfa(b.creances):>14}",
        f"  Tresorerie actif                   {_fcfa(b.tresorerie_actif):>14}",
        f"  TOTAL ACTIF                        {_fcfa(b.total_actif):>14}",
        f"  Capitaux propres hors resultat     {_fcfa(b.capitaux_propres_hors_resultat):>14}",
        f"  Resultat net                       {_fcfa(b.resultat_net):>14}",
        f"  Dettes financieres                 {_fcfa(b.dettes_financieres):>14}",
        f"  Passif circulant                   {_fcfa(b.passif_circulant):>14}",
        f"  Tresorerie passif                  {_fcfa(b.tresorerie_passif):>14}",
        f"  TOTAL PASSIF                       {_fcfa(b.total_passif):>14}",
    ]
    return "\n".join(l)
