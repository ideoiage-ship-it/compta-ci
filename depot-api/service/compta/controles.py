"""Controles de coherence appliques a une facture lue, avant toute ecriture."""
from __future__ import annotations

import re

from .modeles import NATURES, Anomalie, FactureExtraite

# Ecart tolere entre montants, pour absorber les arrondis au franc.
TOLERANCE_FCFA = 5

# Format suppose du numero de compte contribuable : sept chiffres et une lettre. A confirmer aupres de la DGI.
FORMAT_NCC = re.compile(r"^\d{7}[A-Z]$")


def controler(f: FactureExtraite, taux_tva_valides: list[float], natures: tuple[str, ...] = NATURES) -> list[Anomalie]:
    """Retourne les anomalies de la facture. Une anomalie bloquante impose la revision humaine."""
    a: list[Anomalie] = []

    for champ, nom in ((f.fournisseur, "fournisseur"), (f.date_facture, "date"), (f.montant_ttc, "montant TTC")):
        if champ in (None, ""):
            a.append(Anomalie("champ_manquant", f"Champ illisible ou absent : {nom}", True))

    if f.nature not in natures:
        a.append(Anomalie("nature_inconnue", f"Nature de depense inconnue : {f.nature}", True))

    ht, tva, ttc = f.montant_ht, f.montant_tva, f.montant_ttc
    if None not in (ht, tva, ttc):
        if min(ht, tva, ttc) < 0:
            a.append(Anomalie("montant_negatif", "Un montant est negatif", True))
        if abs(ht + tva - ttc) > TOLERANCE_FCFA:
            a.append(Anomalie("total_incoherent", f"HT {ht} + TVA {tva} differe du TTC {ttc}", True))
        elif ht > 0 and tva > 0:
            taux = tva / ht
            if not any(abs(ht * t - tva) <= max(TOLERANCE_FCFA, ht * 0.001) for t in taux_tva_valides):
                a.append(Anomalie("taux_tva_inhabituel", f"Taux de TVA constate : {taux:.1%}", False))
    elif ttc is not None and (ht is None or tva is None):
        a.append(Anomalie("detail_tva_absent", "HT ou TVA non lisible, seul le TTC est connu", True))

    if f.ncc and not FORMAT_NCC.match(f.ncc.replace(" ", "").upper()):
        a.append(Anomalie("ncc_format", f"Format de NCC inattendu : {f.ncc}", False))
    if not f.ncc:
        a.append(Anomalie("ncc_absent", "NCC du fournisseur absent", False))

    if (tva or 0) > 0 and not f.numero_fne:
        a.append(Anomalie("fne_absente", "TVA facturee sans numero de facture normalisee electronique", False))

    return a


def a_bloquante(anomalies: list[Anomalie]) -> bool:
    return any(x.bloquante for x in anomalies)
