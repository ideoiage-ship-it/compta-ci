"""Gestion complementaire : devis et projets, associes et capital, immobilisations.

Chaque fonction laisse la base appliquer les droits et les gardes ; les controles de bon sens sont faits ici pour
rendre des messages clairs a l'utilisateur.
"""
from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from . import outils

NATURES_CAPITAL = ("souscription", "liberation", "dividende", "paiement_dividende", "apport_cca", "remboursement_cca")


def _arrondi(x: Decimal) -> int:
    return int(x.quantize(Decimal(1), rounding=ROUND_HALF_UP))


# --- Devis ----------------------------------------------------------------------------------------------------------

def totaux_lignes(lignes: list[dict]) -> dict:
    ht = tva = 0
    for l in lignes:
        montant = _arrondi(Decimal(str(l["quantite"])) * Decimal(l["prix_unitaire"]))
        ht += montant
        tva += _arrondi(Decimal(montant) * Decimal(str(l.get("tva_taux", 18))) / 100)
    return {"total_ht": ht, "tva": tva, "total_ttc": ht + tva}


def creer_devis(conn, org: str, client: str, jour: date, lignes: list[dict], validite_jours: int = 30, objet: str | None = None) -> dict:
    if not lignes:
        raise ValueError("Un devis comporte au moins une ligne")
    with conn.transaction():
        n = conn.execute("select prochain_numero(%s, 'devis')", (org,)).fetchone()[0]
        numero = f"DEV-{jour.year}-{n:04d}"
        did = conn.execute(
            "insert into devis (organisation_id, numero, client, date_devis, validite_jours, objet) values (%s, %s, %s, %s, %s, %s) returning id",
            (org, numero, client, jour, validite_jours, objet)).fetchone()[0]
        for rang, l in enumerate(lignes, start=1):
            conn.execute(
                "insert into lignes_devis (organisation_id, devis_id, rang, designation, quantite, prix_unitaire, tva_taux) values (%s, %s, %s, %s, %s, %s, %s)",
                (org, did, rang, l["designation"], l["quantite"], l["prix_unitaire"], l.get("tva_taux", 18)))
    return {"id": str(did), "numero": numero, **totaux_lignes(lignes)}


def lignes_du_devis(conn, devis_id: str) -> list[dict]:
    return [{"designation": r[0], "quantite": r[1], "prix_unitaire": r[2], "tva_taux": r[3]} for r in conn.execute(
        "select designation, quantite, prix_unitaire, tva_taux from lignes_devis where devis_id = %s order by rang", (devis_id,))]


def lister_devis(conn, org: str) -> list[dict]:
    sortie = []
    for did, numero, client, jour, validite, objet, statut, projet in conn.execute(
            """select d.id, d.numero, d.client, d.date_devis, d.validite_jours, d.objet, d.statut::text, p.id
               from devis d left join projets p on p.devis_id = d.id where d.organisation_id = %s order by d.date_devis desc, d.numero desc""", (org,)).fetchall():
        sortie.append({"id": str(did), "numero": numero, "client": client, "date": jour.isoformat(), "validite_jours": validite, "objet": objet,
                       "statut": statut, "projet": str(projet) if projet else None, **totaux_lignes(lignes_du_devis(conn, did))})
    return sortie


def changer_statut_devis(conn, org: str, devis_id: str, statut: str) -> None:
    if statut not in ("envoye", "refuse"):
        raise ValueError("Statut inconnu")
    n = conn.execute("update devis set statut = %s where id = %s and organisation_id = %s", (statut, devis_id, org)).rowcount
    if not n:
        raise LookupError("Devis introuvable")


def accepter_devis(conn, org: str, devis_id: str, jalons: list[dict] | None = None) -> dict:
    """Un devis accepte cree le projet. Les jalons se partagent le budget ; leurs parts font 100 %."""
    r = conn.execute("select statut::text, client, objet, numero from devis where id = %s and organisation_id = %s", (devis_id, org)).fetchone()
    if not r:
        raise LookupError("Devis introuvable")
    if r[0] not in ("brouillon", "envoye"):
        raise ValueError("Ce devis est déjà décidé")
    jalons = jalons or [{"libelle": "Livraison", "part_pourcent": 100, "echeance": None}]
    if sum(Decimal(str(j["part_pourcent"])) for j in jalons) != 100:
        raise ValueError("Les parts des jalons doivent faire 100 %")
    budget = totaux_lignes(lignes_du_devis(conn, devis_id))["total_ht"]
    with conn.transaction():
        conn.execute("update devis set statut = 'accepte' where id = %s", (devis_id,))
        n = conn.execute("select prochain_numero(%s, 'projet')", (org,)).fetchone()[0]
        code = f"PRJ-{n:04d}"
        pid = conn.execute(
            "insert into projets (organisation_id, devis_id, code, nom, client, budget_ht) values (%s, %s, %s, %s, %s, %s) returning id",
            (org, devis_id, code, r[2] or r[3], r[1], budget)).fetchone()[0]
        for j in jalons:
            conn.execute("insert into jalons (organisation_id, projet_id, libelle, echeance, part_pourcent) values (%s, %s, %s, %s, %s)",
                         (org, pid, j["libelle"], j.get("echeance"), j["part_pourcent"]))
    return {"projet": str(pid), "code": code, "budget_ht": budget}


def lister_projets(conn, org: str) -> list[dict]:
    sortie = []
    for pid, code, nom, client, budget, statut in conn.execute(
            "select id, code, nom, client, budget_ht, statut::text from projets where organisation_id = %s order by cree_le desc", (org,)).fetchall():
        jalons = [{"id": str(j[0]), "libelle": j[1], "echeance": j[2].isoformat() if j[2] else None, "part_pourcent": float(j[3]),
                   "montant": _arrondi(Decimal(budget) * j[3] / 100), "fait_le": j[4].isoformat() if j[4] else None}
                  for j in conn.execute("select id, libelle, echeance, part_pourcent, fait_le from jalons where projet_id = %s order by echeance nulls last, libelle", (pid,))]
        avance = sum(j["part_pourcent"] for j in jalons if j["fait_le"])
        sortie.append({"id": str(pid), "code": code, "nom": nom, "client": client, "budget_ht": budget, "statut": statut, "avancement": round(avance, 2),
                       "jalons": jalons})
    return sortie


def terminer_jalon(conn, org: str, jalon_id: str, jour: date) -> dict:
    r = conn.execute("update jalons set fait_le = %s where id = %s and organisation_id = %s and fait_le is null returning projet_id",
                     (jour, jalon_id, org)).fetchone()
    if not r:
        raise LookupError("Jalon introuvable ou déjà terminé")
    restant = conn.execute("select count(*) from jalons where projet_id = %s and fait_le is null", (r[0],)).fetchone()[0]
    if restant == 0:
        conn.execute("update projets set statut = 'termine' where id = %s", (r[0],))
    return {"projet_termine": restant == 0}


# --- Associes et capital ----------------------------------------------------------------------------------------------

def creer_associe(conn, org: str, nom: str, forme: str = "personne_physique", ncc: str | None = None) -> str:
    return str(conn.execute("insert into associes (organisation_id, nom, forme, ncc) values (%s, %s, %s, %s) returning id", (org, nom, forme, ncc)).fetchone()[0])


def _cumuls(conn, associe_id: str) -> dict:
    d = {n: 0 for n in NATURES_CAPITAL}
    parts = 0
    for nature, m, p in conn.execute("select nature::text, sum(montant), sum(parts) from operations_capital where associe_id = %s group by nature", (associe_id,)):
        d[nature] = int(m)
        if nature == "souscription":
            parts = int(p)
    d["parts"] = parts
    return d


def enregistrer_operation_capital(conn, org: str, associe_id: str, nature: str, jour: date, parts: int = 0, montant: int = 0,
                                  libelle: str | None = None, compte_banque: str = "521") -> dict:
    if nature not in NATURES_CAPITAL:
        raise ValueError("Nature d'opération inconnue")
    nom = conn.execute("select nom from associes where id = %s and organisation_id = %s", (associe_id, org)).fetchone()
    if not nom:
        raise LookupError("Associé introuvable")
    nom = nom[0]
    c = _cumuls(conn, associe_id)
    if nature == "souscription" and parts <= 0:
        raise ValueError("Indiquez le nombre de parts souscrites")
    if nature != "souscription" and montant <= 0:
        raise ValueError("Indiquez un montant")
    if nature == "liberation" and montant > c["souscription"] - c["liberation"]:
        raise ValueError("Ce versement dépasse le capital souscrit restant à libérer")
    if nature == "paiement_dividende" and montant > c["dividende"] - c["paiement_dividende"]:
        raise ValueError("Ce paiement dépasse les dividendes déclarés restant à payer")
    if nature == "remboursement_cca" and montant > c["apport_cca"] - c["remboursement_cca"]:
        raise ValueError("Ce remboursement dépasse le solde du compte courant de l'associé")
    schemas = {
        "liberation": (compte_banque, "101", f"Libération du capital : {nom}"),
        "dividende": ("131", "465", f"Dividendes à payer : {nom}"),
        "paiement_dividende": ("465", compte_banque, f"Paiement de dividendes : {nom}"),
        "apport_cca": (compte_banque, "462", f"Apport en compte courant : {nom}"),
        "remboursement_cca": ("462", compte_banque, f"Remboursement de compte courant : {nom}"),
    }
    with conn.transaction():
        piece = f"CAP-{conn.execute('select prochain_numero(%s, %s)', (org, 'capital')).fetchone()[0]:04d}"
        if nature in schemas:
            debit, credit, texte = schemas[nature]
            outils.enregistrer_ecritures(conn, org, [{"date": jour, "journal": "OD", "piece": piece, "libelle": libelle or texte,
                                                      "lignes": [(debit, montant, 0, None), (credit, 0, montant, None)]}])
        oid = conn.execute(
            """insert into operations_capital (organisation_id, associe_id, nature, date_operation, parts, montant, piece, libelle)
               values (%s, %s, %s, %s, %s, %s, %s, %s) returning id""", (org, associe_id, nature, jour, parts, montant, piece, libelle)).fetchone()[0]
    return {"id": str(oid), "piece": piece}


def registre_des_associes(conn, org: str) -> dict:
    associes = conn.execute("select id, nom, forme, ncc from associes where organisation_id = %s order by nom", (org,)).fetchall()
    lignes = []
    for aid, nom, forme, ncc in associes:
        c = _cumuls(conn, aid)
        lignes.append({"id": str(aid), "nom": nom, "forme": forme, "ncc": ncc, "parts": c["parts"], "capital_souscrit": c["souscription"],
                       "capital_libere": c["liberation"], "dividendes_declares": c["dividende"], "dividendes_payes": c["paiement_dividende"],
                       "solde_compte_courant": c["apport_cca"] - c["remboursement_cca"]})
    total = sum(l["parts"] for l in lignes)
    for l in lignes:
        l["pourcentage"] = round(100 * l["parts"] / total, 2) if total else 0
    return {"associes": lignes, "total_parts": total, "capital_souscrit": sum(l["capital_souscrit"] for l in lignes),
            "capital_libere": sum(l["capital_libere"] for l in lignes), "comptes_courants": sum(l["solde_compte_courant"] for l in lignes)}


def operations_capital(conn, org: str) -> list[dict]:
    return [{"date": r[0].isoformat(), "associe": r[1], "nature": r[2], "parts": int(r[3]), "montant": int(r[4]), "piece": r[5]} for r in conn.execute(
        """select o.date_operation, a.nom, o.nature::text, o.parts, o.montant, o.piece from operations_capital o join associes a on a.id = o.associe_id
           where o.organisation_id = %s order by o.date_operation desc, o.cree_le desc limit 200""", (org,))]


# --- Immobilisations --------------------------------------------------------------------------------------------------

def creer_immobilisation(conn, org: str, libelle: str, compte: str, valeur: int, mise_en_service: date, duree_mois: int, compte_dotation: str = "681") -> str:
    if not compte.startswith("2") or len(compte) < 2:
        raise ValueError("Une immobilisation se classe dans un compte de classe 2")
    amort = "28" + compte[1]
    existants = {r[0] for r in conn.execute("select numero from comptes where organisation_id = %s and numero = any(%s)", (org, [compte, amort, compte_dotation]))}
    for numero in (compte, amort, compte_dotation):
        if numero not in existants:
            raise ValueError(f"Compte {numero} absent du plan de comptes")
    return str(conn.execute(
        """insert into immobilisations (organisation_id, libelle, compte_immobilisation, compte_amortissement, compte_dotation, valeur_origine, date_mise_en_service, duree_mois)
           values (%s, %s, %s, %s, %s, %s, %s, %s) returning id""", (org, libelle, compte, amort, compte_dotation, valeur, mise_en_service, duree_mois)).fetchone()[0])


def lister_immobilisations(conn, org: str) -> list[dict]:
    return [{"id": str(r[0]), "libelle": r[1], "compte": r[2], "valeur_origine": int(r[3]), "mise_en_service": r[4].isoformat(), "duree_mois": r[5],
             "amortissements": int(r[6]), "valeur_nette": int(r[3]) - int(r[6]), "sortie_le": r[7].isoformat() if r[7] else None} for r in conn.execute(
        """select i.id, i.libelle, i.compte_immobilisation, i.valeur_origine, i.date_mise_en_service, i.duree_mois, coalesce(sum(d.montant), 0), i.sortie_le
           from immobilisations i left join dotations d on d.immobilisation_id = i.id where i.organisation_id = %s
           group by i.id order by i.date_mise_en_service desc, i.libelle""", (org,))]
