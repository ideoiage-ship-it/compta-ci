"""Reprise de donnees : releves de banque et de monnaie electronique, ecritures venues d'un autre logiciel.

Aucun format n'est code en dur. Le module lit un fichier CSV ou Excel, trouve la ligne d'en-tete,
reconnait les colonnes par leur nom (francais ou anglais) et accepte une correspondance explicite
quand les noms sont inhabituels. Il sait lire le fichier des ecritures comptables (FEC) que produisent
Sage et la plupart des logiciels francophones, ainsi que l'export du journal de QuickBooks.
"""
from __future__ import annotations

import csv
import json
import io
import re
import unicodedata
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .outils import enregistrer_ecritures
from .tresorerie import enregistrer_transactions

MOIS = {"janv": 1, "janvier": 1, "fev": 2, "fevr": 2, "fevrier": 2, "mars": 3, "avr": 4, "avril": 4, "mai": 5, "juin": 6,
        "juil": 7, "juillet": 7, "aout": 8, "sept": 9, "septembre": 9, "oct": 10, "octobre": 10, "nov": 11, "novembre": 11,
        "dec": 12, "decembre": 12}

COLONNES_RELEVE = {
    "date": ["date operation", "date de l operation", "date de transaction", "date transaction", "date comptable", "date", "date heure", "horodatage", "date valeur", "date de valeur"],
    "libelle": ["libelle", "libelle operation", "description", "motif", "details", "detail", "nature", "nature de l operation", "operation", "narration", "designation"],
    "montant": ["montant", "amount", "montant fcfa", "montant xof", "montant f cfa", "montant de la transaction"],
    "debit": ["debit", "montant debit", "debits", "sortie", "sorties", "retrait", "retraits", "montant debite"],
    "credit": ["credit", "montant credit", "credits", "entree", "entrees", "depot", "depots", "versement", "montant credite"],
    "reference": ["reference", "ref", "n transaction", "id transaction", "identifiant de transaction", "numero de transaction", "transaction id", "n piece", "numero de piece", "n operation"],
    "solde": ["solde", "balance", "solde apres", "solde apres operation", "nouveau solde", "solde final"],
    "frais": ["frais", "commission", "fees", "frais de transaction"],
    "sens": ["sens", "debit credit", "d c"],
}

COLONNES_ECRITURES = {
    "ecriture": ["ecriturenum", "n ecriture", "numero ecriture", "numero d ecriture"],
    "date": ["ecrituredate", "date ecriture", "date piece", "date de piece", "date"],
    "journal": ["journalcode", "code journal", "journal", "transaction type", "type de transaction", "type"],
    "piece": ["pieceref", "n piece", "numero de piece", "n de piece", "piece", "no", "num", "numero", "reference"],
    "libelle": ["ecriturelib", "libelle ecriture", "libelle", "memo description", "memo", "description"],
    "compte": ["comptenum", "n compte", "n compte general", "compte general", "numero de compte", "compte", "account"],
    "libelle_compte": ["comptelib", "intitule du compte", "intitule compte", "libelle compte"],
    "debit": ["debit", "montant debit"],
    "credit": ["credit", "montant credit"],
    "montant": ["montant", "amount"],
    "sens": ["sens", "debit credit", "d c"],
}

# Codes de journaux courants dans les exports, ramenes aux journaux de l'application.
JOURNAUX_COURANTS = {
    "ACH": ["ac", "ach", "ha", "achat", "achats", "bill", "expense", "depense", "facture fournisseur"],
    "VTE": ["vt", "ve", "vte", "vente", "ventes", "invoice", "sales receipt", "facture", "recu de vente", "credit memo", "avoir"],
    "BQ1": ["bq", "bq1", "bn", "ban", "banque", "payment", "paiement", "deposit", "depot", "check", "cheque", "transfer", "virement", "bill payment", "paiement de facture"],
    "CAI": ["ca", "cai", "cs", "caisse"],
    "PAI": ["pa", "pai", "sal", "paie", "paycheck", "salaires"],
    "AN": ["an", "ran", "a nouveaux", "a nouveau"],
    "OD": ["od", "ope", "operations diverses", "journal entry", "ecriture de journal", "general journal"],
}


def _norme(texte) -> str:
    sans_accent = unicodedata.normalize("NFKD", str(texte or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", sans_accent.lower()).strip()


def analyser_montant(valeur) -> int | None:
    """Lit un montant quel que soit son habillage : espaces, points ou virgules de milliers, parentheses, devise. None si vide."""
    if valeur is None or isinstance(valeur, bool):
        return None
    if isinstance(valeur, (int, float, Decimal)):
        return int(Decimal(str(valeur)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    s = str(valeur).strip()
    if not s or s in "-":
        return None
    negatif = s.startswith("-") or s.endswith("-") or (s.startswith("(") and s.endswith(")"))
    s = re.sub(r"(?i)f\s*cfa|fcfa|cfa|xof", "", s)
    s = re.sub(r"[\s  '()+\-]", "", s)
    if not s:
        return None
    if "," in s and "." in s:
        decimal = "," if s.rfind(",") > s.rfind(".") else "."
        s = s.replace("." if decimal == "," else ",", "").replace(decimal, ".")
    else:
        for sep in ",.":
            if sep in s:
                apres = len(s) - s.rfind(sep) - 1
                # Le franc CFA n'a pas de centimes : un seul separateur suivi de trois chiffres marque des milliers.
                s = s.replace(sep, "") if s.count(sep) > 1 or apres == 3 else s.replace(sep, ".")
    try:
        n = int(Decimal(s).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except InvalidOperation:
        raise ValueError(f"Montant illisible : {valeur!r}") from None
    return -n if negatif else n


def analyser_date(valeur, mois_d_abord: bool = False) -> date | None:
    """Lit une date. Par defaut le jour vient avant le mois, comme en Cote d'Ivoire ; mois_d_abord pour un export americain."""
    if valeur is None or valeur == "":
        return None
    if isinstance(valeur, datetime):
        return valeur.date()
    if isinstance(valeur, date):
        return valeur
    s = str(valeur).strip()
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", s)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = re.match(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})(?!\d)", s)
    if m:
        a, b, annee = int(m[1]), int(m[2]), int(m[3])
        jour, mois = (b, a) if mois_d_abord else (a, b)
        return date(annee + 2000 if annee < 100 else annee, mois, jour)
    m = re.match(r"(\d{1,2})\s+([a-z]+)\.?\s+(\d{4})", _norme(s))
    if m and m[2] in MOIS:
        return date(int(m[3]), MOIS[m[2]], int(m[1]))
    raise ValueError(f"Date illisible : {valeur!r}")


def lire_tableau(contenu: bytes | str, nom_fichier: str = "") -> list[list]:
    """Toutes les lignes d'un fichier CSV, texte ou Excel, sous forme de listes de cellules."""
    if nom_fichier.lower().endswith((".xlsx", ".xlsm")):
        import openpyxl
        feuille = openpyxl.load_workbook(io.BytesIO(contenu), read_only=True, data_only=True).worksheets[0]
        return [list(l) for l in feuille.iter_rows(values_only=True)]
    if nom_fichier.lower().endswith(".xls"):
        raise ValueError("Ancien format Excel (.xls) : enregistrer le fichier en .xlsx ou en CSV")
    if isinstance(contenu, bytes):
        for encodage in ("utf-8-sig", "cp1252"):
            try:
                contenu = contenu.decode(encodage)
                break
            except UnicodeDecodeError:
                continue
    lignes = contenu.lstrip("﻿").splitlines()
    # Le separateur est celui qui decoupe le plus regulierement les premieres lignes.
    separateur = max(";\t|,", key=lambda s: sum(l.count(s) for l in lignes[:30]))
    return [l for l in csv.reader(lignes, delimiter=separateur)]


def _reperer_colonnes(lignes: list[list], synonymes: dict[str, list[str]], correspondance: dict | None, requis: tuple) -> tuple[int, dict[str, int]]:
    """Trouve la ligne d'en-tete et la position de chaque colonne utile."""
    correspondance = correspondance or {}
    for n, ligne in enumerate(lignes[:40]):
        entetes = [_norme(c) for c in ligne]
        colonnes: dict[str, int] = {}
        for role, noms in synonymes.items():
            voulu = correspondance.get(role)
            if isinstance(voulu, str):
                if _norme(voulu) in entetes:
                    colonnes[role] = entetes.index(_norme(voulu))
                continue
            for nom in noms:                      # l'ordre des synonymes donne la priorite
                if nom in entetes and entetes.index(nom) not in colonnes.values():
                    colonnes[role] = entetes.index(nom)
                    break
        if all(any(r in colonnes for r in groupe) if isinstance(groupe, tuple) else groupe in colonnes for groupe in requis):
            return n, colonnes
    raise ValueError("En-tete introuvable : indiquer la correspondance des colonnes (date, libelle, montant ou debit et credit)")


def convertir_releve(contenu: bytes | str, nom_fichier: str = "", correspondance: dict | None = None) -> dict:
    """Transforme un releve de banque ou de monnaie electronique en operations signees.

    correspondance : nom exact des colonnes quand elles ne sont pas reconnues, par exemple
    {"date": "Jour", "montant": "Valeur", "sens": "Type", "sorties": ["Retrait", "Paiement"], "mois_d_abord": true}.
    Les frais, quand ils ont leur propre colonne, deviennent une operation distincte.
    """
    correspondance = correspondance or {}
    lignes = lire_tableau(contenu, nom_fichier)
    entete, col = _reperer_colonnes(lignes, COLONNES_RELEVE, correspondance, ("date", "libelle", ("montant", "debit", "credit")))
    sorties = {_norme(v) for v in correspondance.get("sorties", [])}
    mois_d_abord = bool(correspondance.get("mois_d_abord"))

    def cellule(ligne: list, role: str):
        i = col.get(role)
        return ligne[i] if i is not None and i < len(ligne) else None

    operations, ignorees, soldes = [], [], []
    for n, ligne in enumerate(lignes[entete + 1:], start=entete + 2):
        if not any(str(c or "").strip() for c in ligne):
            continue
        try:
            jour = analyser_date(cellule(ligne, "date"), mois_d_abord)
            debit, credit = analyser_montant(cellule(ligne, "debit")), analyser_montant(cellule(ligne, "credit"))
            montant = analyser_montant(cellule(ligne, "montant"))
            frais, solde = analyser_montant(cellule(ligne, "frais")), analyser_montant(cellule(ligne, "solde"))
        except ValueError as e:
            ignorees.append({"ligne": n, "motif": str(e)})
            continue
        if debit or credit:
            montant = abs(credit or 0) - abs(debit or 0)
        elif montant and "sens" in col:
            sens = _norme(cellule(ligne, "sens"))
            if sens in sorties or (not sorties and sens[:1] == "d"):
                montant = -abs(montant)
            elif sorties or sens[:1] == "c":
                montant = abs(montant)
            else:
                ignorees.append({"ligne": n, "motif": f"Sens inconnu : {cellule(ligne, 'sens')!r}"})
                continue
        libelle = str(cellule(ligne, "libelle") or "").strip()
        if jour is None or not montant:
            if montant or (jour and not libelle):
                ignorees.append({"ligne": n, "motif": "Ligne sans date ou sans montant (total, solde ou pied de page)"})
            continue
        reference = str(cellule(ligne, "reference") or "").strip() or None
        operations.append({"date": jour, "libelle": libelle or "Opération sans libellé", "montant": montant, "reference": reference})
        if frais:
            operations.append({"date": jour, "libelle": f"Frais : {libelle}"[:200], "montant": -abs(frais), "reference": reference})
        if solde is not None:
            soldes.append((n, solde, montant - abs(frais or 0)))

    # Si le releve porte un solde courant, il sert a verifier qu'aucune ligne ne manque, quel que soit l'ordre du fichier.
    ruptures = []
    if len(soldes) > 1:
        croissant = sum(1 for (_, s0, _), (_, s1, m1) in zip(soldes, soldes[1:]) if s1 == s0 + m1)
        decroissant = sum(1 for (_, s0, m0), (_, s1, _) in zip(soldes, soldes[1:]) if s0 == s1 + m0)
        if croissant >= decroissant:
            ruptures = [n1 for (_, s0, _), (n1, s1, m1) in zip(soldes, soldes[1:]) if s1 != s0 + m1]
        else:
            ruptures = [n1 for (_, s0, m0), (n1, s1, _) in zip(soldes, soldes[1:]) if s0 != s1 + m0]
        if max(croissant, decroissant) == 0:
            ruptures = []          # la colonne n'est pas un solde courant exploitable
    return {"operations": operations, "ignorees": ignorees, "ruptures_de_solde": ruptures,
            "colonnes": {r: str(lignes[entete][i]).strip() for r, i in col.items()},
            "total_entrees": sum(o["montant"] for o in operations if o["montant"] > 0),
            "total_sorties": -sum(o["montant"] for o in operations if o["montant"] < 0)}


def importer_releve_fichier(conn, org: str, numero_compte: str, contenu: bytes | str, nom_fichier: str = "",
                            correspondance: dict | None = None, profil: str | None = None) -> dict:
    """Convertit puis importe un releve. profil : nom d'une correspondance memorisee, creee ou mise a jour au passage."""
    if profil and correspondance is None:
        r = conn.execute("select correspondance from profils_import where organisation_id = %s and type = 'releve' and nom = %s", (org, profil)).fetchone()
        if not r:
            raise ValueError(f"Profil d'import inconnu : {profil}")
        correspondance = r[0]
    releve = convertir_releve(contenu, nom_fichier, correspondance)
    if not releve["operations"]:
        raise ValueError("Aucune operation lisible dans ce fichier")
    with conn.transaction(), conn.cursor() as cur:
        bilan = enregistrer_transactions(cur, org, numero_compte, releve["operations"])
        if profil and correspondance is not None:
            cur.execute(
                """insert into profils_import (organisation_id, nom, type, correspondance) values (%s, %s, 'releve', %s::jsonb)
                   on conflict (organisation_id, type, nom) do update set correspondance = excluded.correspondance, maj_le = now()""",
                (org, profil, json.dumps(correspondance)))
    return {**bilan, "ignorees": releve["ignorees"], "ruptures_de_solde": releve["ruptures_de_solde"], "colonnes": releve["colonnes"]}


def _journal(code, journaux: set[str], correspondance: dict) -> str | None:
    brut = str(code or "").strip()
    if brut in correspondance:
        return correspondance[brut]
    if brut.upper() in journaux:
        return brut.upper()
    n = _norme(brut)
    return next((j for j, noms in JOURNAUX_COURANTS.items() if n in noms and j in journaux), None)


def _compte(numero, plan: set[str], correspondance: dict) -> str | None:
    """Ramene un numero de compte externe au plan de l'organisation : correspondance explicite, compte identique,
    sinon le compte du plan dont le numero est le plus long debut du numero externe (60110000 devient 601)."""
    brut = str(numero or "").strip()
    if brut in correspondance:
        return correspondance[brut]
    m = re.match(r"\d+", brut)            # QuickBooks avec numeros de compte : "601 Achats de marchandises"
    if not m:
        return None
    chiffres = m[0]
    return next((chiffres[:n] for n in range(len(chiffres), 1, -1) if chiffres[:n] in plan), None)


def convertir_ecritures(contenu: bytes | str, nom_fichier: str, plan: set[str], journaux: set[str],
                        comptes: dict | None = None, codes_journaux: dict | None = None, mois_d_abord: bool = False) -> dict:
    """Lit un export d'ecritures (FEC, Sage, QuickBooks, tableur) et le ramene au plan et aux journaux de l'organisation.

    Retourne les ecritures pretes a importer et la liste de ce qui bloque : comptes et journaux sans correspondance.
    """
    comptes, codes_journaux = comptes or {}, codes_journaux or {}
    lignes = lire_tableau(contenu, nom_fichier)
    entete, col = _reperer_colonnes(lignes, COLONNES_ECRITURES, None, ("date", "compte", ("debit", "credit", "montant")))

    def cellule(ligne: list, role: str):
        i = col.get(role)
        return ligne[i] if i is not None and i < len(ligne) else None

    ecritures: list[dict] = []
    erreurs: list[str] = []
    comptes_inconnus: dict[str, str] = {}
    journaux_inconnus: set[str] = set()
    rattaches: dict[str, str] = {}
    courante, cle_courante, dernier = None, None, {}
    for n, ligne in enumerate(lignes[entete + 1:], start=entete + 2):
        if not any(str(c or "").strip() for c in ligne):
            continue
        brut_compte = str(cellule(ligne, "compte") or "").strip()
        if not brut_compte:
            continue                          # ligne de total ou de titre
        try:
            debit, credit = analyser_montant(cellule(ligne, "debit")) or 0, analyser_montant(cellule(ligne, "credit")) or 0
            if "montant" in col and not debit and not credit:
                montant = analyser_montant(cellule(ligne, "montant")) or 0
                sens = _norme(cellule(ligne, "sens"))[:1]
                debit, credit = (abs(montant), 0) if (sens == "d" or (not sens and montant > 0)) else (0, abs(montant))
            if debit < 0 or credit < 0:      # un montant negatif change de colonne
                debit, credit = max(debit, 0) + max(-credit, 0), max(credit, 0) + max(-debit, 0)
            if debit and credit:             # certains exports portent les deux : seul le net compte
                debit, credit = max(debit - credit, 0), max(credit - debit, 0)
            jour = analyser_date(cellule(ligne, "date"), mois_d_abord)
        except ValueError as e:
            erreurs.append(f"ligne {n} : {e}")
            continue
        if not (debit or credit):
            continue                          # ligne a zero
        # QuickBooks ne repete pas la date, le type et le numero sur les lignes suivantes d'une meme transaction.
        valeurs = {r: (cellule(ligne, r) if str(cellule(ligne, r) or "").strip() else dernier.get(r)) for r in ("journal", "piece", "ecriture")}
        jour = jour or dernier.get("date")
        if jour is None:
            erreurs.append(f"ligne {n} : date absente")
            continue
        dernier = {**valeurs, "date": jour}

        journal = _journal(valeurs["journal"], journaux, codes_journaux) if "journal" in col else "OD"
        if journal is None:
            journaux_inconnus.add(str(valeurs["journal"] or "").strip())
        compte = _compte(brut_compte, plan, comptes)
        if compte is None:
            comptes_inconnus[brut_compte] = str(cellule(ligne, "libelle_compte") or "").strip()
        elif compte != brut_compte:
            rattaches[brut_compte] = compte

        piece = str(valeurs["piece"] or "").strip()
        cle = (str(valeurs["ecriture"]).strip(),) if "ecriture" in col and valeurs["ecriture"] else \
              (journal, jour, piece) if piece else None
        equilibree = courante is not None and sum(l[1] - l[2] for l in courante["lignes"]) == 0
        if courante is None or (cle != cle_courante if cle else equilibree):
            courante = {"date": jour, "journal": journal, "piece": piece, "libelle": str(cellule(ligne, "libelle") or "").strip() or piece or "Écriture importée",
                        "lignes": [], "source": n}
            ecritures.append(courante)
            cle_courante = cle
        courante["lignes"].append((compte, debit, credit, str(cellule(ligne, "libelle") or "").strip() or None))

    for e in ecritures:
        if sum(l[1] for l in e["lignes"]) != sum(l[2] for l in e["lignes"]):
            erreurs.append(f"ligne {e['source']} : ecriture desequilibree ({e['journal']} {e['piece'] or e['libelle']} du {e['date']})")
    return {"ecritures": ecritures, "erreurs": erreurs, "comptes_inconnus": comptes_inconnus,
            "journaux_inconnus": sorted(journaux_inconnus), "comptes_rattaches": rattaches,
            "colonnes": {r: str(lignes[entete][i]).strip() for r, i in col.items()}}


def importer_depuis_logiciel(conn, org: str, contenu: bytes | str, nom_fichier: str, comptes: dict | None = None,
                             codes_journaux: dict | None = None, mois_d_abord: bool = False, simulation: bool = False) -> dict:
    """Reprend les ecritures d'un autre logiciel. Rien n'est enregistre tant qu'un compte, un journal ou une ecriture pose probleme.

    simulation : analyse le fichier et rend le rapport sans rien ecrire, pour preparer les correspondances.
    """
    plan = {r[0] for r in conn.execute("select numero from comptes where organisation_id = %s and actif", (org,))}
    journaux = {r[0] for r in conn.execute("select code from journaux where organisation_id = %s", (org,))}
    c = convertir_ecritures(contenu, nom_fichier, plan, journaux, comptes, codes_journaux, mois_d_abord)
    rapport = {k: c[k] for k in ("erreurs", "comptes_inconnus", "journaux_inconnus", "comptes_rattaches", "colonnes")}
    rapport["ecritures_lues"] = len(c["ecritures"])
    bloquant = c["erreurs"] or c["comptes_inconnus"] or c["journaux_inconnus"]
    if simulation or bloquant:
        if bloquant and not simulation:
            raise ValueError(
                "Import refuse, rien n'a ete enregistre.\n"
                + "\n".join(c["erreurs"][:20])
                + ("\nComptes sans correspondance : " + ", ".join(sorted(c["comptes_inconnus"])) if c["comptes_inconnus"] else "")
                + ("\nJournaux sans correspondance : " + ", ".join(c["journaux_inconnus"]) if c["journaux_inconnus"] else ""))
        return {**rapport, "importable": not bloquant}
    return {**rapport, **enregistrer_ecritures(conn, org, c["ecritures"])}
