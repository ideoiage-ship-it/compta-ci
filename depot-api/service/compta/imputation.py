"""Proposition d'ecriture comptable SYSCOHADA a partir d'une facture fournisseur lue."""
from __future__ import annotations

import re
import unicodedata

from .controles import a_bloquante
from .modeles import Anomalie, FactureExtraite, LigneProposee, Proposition

# Nature de depense -> (compte de charge ou d'actif, compte de TVA recuperable, compte fournisseur).
# Table du profil general. En base, chaque organisation a sa propre table (correspondances_nature),
# completee par son profil sectoriel : c'est celle-la que le pipeline utilise.
COMPTES_PAR_NATURE: dict[str, tuple[str, str, str]] = {
    "marchandises": ("601", "4452", "401"),
    "matieres_premieres": ("602", "4452", "401"),
    "fournitures_bureau": ("6055", "4452", "401"),
    "electricite": ("6052", "4452", "401"),
    "eau": ("6051", "4452", "401"),
    "carburant": ("6053", "4452", "401"),
    "telecommunications": ("628", "4454", "401"),
    "loyer": ("622", "4454", "401"),
    "entretien": ("624", "4454", "401"),
    "assurance": ("625", "4454", "401"),
    "publicite": ("627", "4454", "401"),
    "honoraires": ("632", "4454", "401"),
    "transport": ("61", "4453", "401"),
    "frais_bancaires": ("631", "4454", "401"),
    "materiel_immobilise": ("244", "4451", "481"),
    "autre": ("638", "4454", "401"),
}

CONFIANCE_REGLE_APPRISE = 0.98
CONFIANCE_NATURE_CONNUE = 0.92
CONFIANCE_NATURE_AUTRE = 0.50
PLAFOND_SI_BLOQUANTE = 0.30
PENALITE_PAR_ANOMALIE = 0.97


def cle_fournisseur(f: FactureExtraite) -> str | None:
    """Identifiant stable d'un fournisseur : son NCC, sinon son nom normalise."""
    if f.ncc:
        return "ncc:" + f.ncc.replace(" ", "").upper()
    if f.fournisseur:
        nom = unicodedata.normalize("NFKD", f.fournisseur).encode("ascii", "ignore").decode()
        return "nom:" + re.sub(r"[^a-z0-9]+", " ", nom.lower()).strip()
    return None


def imputer(f: FactureExtraite, anomalies: list[Anomalie], compte_appris: str | None = None,
            correspondances: dict[str, tuple[str, str, str]] | None = None) -> Proposition:
    """Construit les lignes de l'ecriture d'achat et son score de confiance."""
    table = correspondances or COMPTES_PAR_NATURE
    charge, tva, fournisseur = table.get(f.nature, table["autre"])
    if charge.startswith("2"):
        tva, fournisseur = "4451", "481"
    if compte_appris:
        charge = compte_appris
        # Un compte d'immobilisation appris entraine la TVA et le fournisseur d'investissement.
        if compte_appris.startswith("2"):
            tva, fournisseur = "4451", "481"

    ttc = f.montant_ttc or 0
    montant_tva = f.montant_tva or 0
    ht = f.montant_ht if f.montant_ht is not None else ttc - montant_tva

    lignes = [LigneProposee(charge, debit=ht)]
    if montant_tva > 0:
        lignes.append(LigneProposee(tva, debit=montant_tva))
    lignes.append(LigneProposee(fournisseur, credit=ht + montant_tva, avec_tiers=True))
    lignes = [l for l in lignes if l.debit > 0 or l.credit > 0]

    if compte_appris:
        confiance = CONFIANCE_REGLE_APPRISE
    elif f.nature == "autre" or f.nature not in table:
        confiance = CONFIANCE_NATURE_AUTRE
    else:
        confiance = CONFIANCE_NATURE_CONNUE
    confiance = min(confiance, f.confiance_lecture)
    for x in anomalies:
        if not x.bloquante:
            confiance *= PENALITE_PAR_ANOMALIE
    if a_bloquante(anomalies):
        confiance = min(confiance, PLAFOND_SI_BLOQUANTE)

    return Proposition(lignes=lignes, confiance=round(confiance, 2), regle_apprise=bool(compte_appris))
