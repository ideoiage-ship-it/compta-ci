"""Structures de donnees partagees par la lecture, les controles et l'imputation."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date

# Natures de depense que le lecteur de pieces doit choisir. Liste fermee : un libelle libre
# ne permettrait pas une imputation fiable.
NATURES = (
    "marchandises",
    "matieres_premieres",
    "fournitures_bureau",
    "electricite",
    "eau",
    "carburant",
    "telecommunications",
    "loyer",
    "entretien",
    "assurance",
    "publicite",
    "honoraires",
    "transport",
    "frais_bancaires",
    "materiel_immobilise",
    "autre",
)


@dataclass
class FactureExtraite:
    """Donnees lues sur une facture fournisseur. Montants en francs CFA entiers."""

    fournisseur: str | None = None
    ncc: str | None = None
    numero: str | None = None
    date_facture: date | None = None
    montant_ht: int | None = None
    montant_tva: int | None = None
    montant_ttc: int | None = None
    numero_fne: str | None = None
    nature: str = "autre"
    libelle: str | None = None
    confiance_lecture: float = 0.8

    def en_json(self) -> dict:
        d = asdict(self)
        d["date_facture"] = self.date_facture.isoformat() if self.date_facture else None
        return d


@dataclass
class Anomalie:
    code: str
    message: str
    bloquante: bool


@dataclass
class LigneProposee:
    compte: str
    debit: int = 0
    credit: int = 0
    avec_tiers: bool = False


@dataclass
class Proposition:
    lignes: list[LigneProposee]
    confiance: float
    regle_apprise: bool = False


@dataclass
class Resultat:
    statut: str  # "comptabilise", "a_reviser" ou "doublon"
    document_id: str | None = None
    ecriture_id: str | None = None
    confiance: float = 0.0
    anomalies: list[Anomalie] = field(default_factory=list)
