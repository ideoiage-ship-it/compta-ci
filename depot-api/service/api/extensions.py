"""Routes des modules complementaires : stocks avances, production, devises, groupes, RH, audit, creation d'entreprise.

Comme dans app.py, chaque route appelle le moteur et laisse la base appliquer les droits.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from compta import audit, consolidation, creation, devises, production, rh, rh_gestion, stocks

from .securite import connexion, org_accessible

router = APIRouter(prefix="/v1")
Code = Field(min_length=1, max_length=40)


def _tiers(conn, org: str, nom: str) -> str:
    r = conn.execute("select id from tiers where organisation_id = %s and nom = %s", (org, nom)).fetchone()
    if not r:
        raise HTTPException(404, "Tiers introuvable")
    return str(r[0])


# --- Stocks : articles et inventaire ---------------------------------------------------------------------------------

class NouvelArticle(BaseModel):
    code: str = Code
    libelle: str = Field(min_length=1, max_length=200)
    unite: str = Field(default="unite", max_length=20)
    compte_stock: str = Field(default="31", pattern=r"^3\d{1,9}$")
    compte_variation: str = Field(default="6031", pattern=r"^\d{3,10}$")
    seuil_alerte: float | None = Field(default=None, ge=0, le=10**9)


@router.post("/entreprises/{org}/stock/articles", status_code=201)
def creer_article(a: NouvelArticle, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return {"id": stocks.creer_article(conn, org, a.code, a.libelle, a.unite, a.compte_stock, a.compte_variation, a.seuil_alerte)}


@router.get("/entreprises/{org}/stock/articles/{code}/fiche")
def fiche_de_stock(code: str, org: str = Depends(org_accessible), conn=Depends(connexion)):
    r = conn.execute("select id from articles where organisation_id = %s and code = %s", (org, code)).fetchone()
    if not r:
        raise HTTPException(404, "Article introuvable")
    return stocks.fiche_de_stock(conn, str(r[0]))


class OuvertureInventaire(BaseModel):
    date: date


@router.post("/entreprises/{org}/stock/inventaires", status_code=201)
def ouvrir_inventaire(o: OuvertureInventaire, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return {"id": str(conn.execute("select ouvrir_inventaire(%s, %s)", (org, o.date)).fetchone()[0])}


class Comptage(BaseModel):
    code_article: str = Code
    quantite: float = Field(ge=0, le=10**9)


def _inventaire(conn, org: str, inventaire: uuid.UUID) -> str:
    if not conn.execute("select 1 from inventaires where id = %s and organisation_id = %s", (inventaire, org)).fetchone():
        raise HTTPException(404, "Inventaire introuvable")
    return str(inventaire)


@router.post("/entreprises/{org}/stock/inventaires/{inventaire}/comptages", status_code=201)
def compter(inventaire: uuid.UUID, c: Comptage, org: str = Depends(org_accessible), conn=Depends(connexion)):
    stocks.compter(conn, _inventaire(conn, org, inventaire), c.code_article, c.quantite)
    return {"statut": "compte"}


@router.get("/entreprises/{org}/stock/inventaires/{inventaire}/ecarts")
def ecarts(inventaire: uuid.UUID, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return stocks.ecarts_d_inventaire(conn, _inventaire(conn, org, inventaire))


@router.post("/entreprises/{org}/stock/inventaires/{inventaire}/validation")
def valider_inventaire(inventaire: uuid.UUID, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return {"mouvements_d_ajustement": conn.execute("select valider_inventaire(%s)", (_inventaire(conn, org, inventaire),)).fetchone()[0]}


class Arrete(BaseModel):
    date: date


@router.post("/entreprises/{org}/stock/variation", status_code=201)
def variation_de_stock(a: Arrete, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return stocks.comptabiliser_variation(conn, org, a.date)


# --- Production ------------------------------------------------------------------------------------------------------

class Recette(BaseModel):
    code_produit: str = Code
    quantite_de_base: float = Field(gt=0, le=10**9)
    composants: dict[str, float] = Field(min_length=1, max_length=100)
    libelle: str | None = Field(default=None, max_length=200)


@router.post("/entreprises/{org}/production/nomenclatures", status_code=201)
def definir_nomenclature(r: Recette, org: str = Depends(org_accessible), conn=Depends(connexion)):
    if any(q <= 0 for q in r.composants.values()):
        raise ValueError("Chaque composant demande une quantité positive")
    return {"id": production.definir_nomenclature(conn, org, r.code_produit, r.quantite_de_base, r.composants, r.libelle)}


@router.get("/entreprises/{org}/production/besoins")
def besoins(code_produit: str = Query(max_length=40), quantite: float = Query(gt=0, le=10**9),
            org: str = Depends(org_accessible), conn=Depends(connexion)):
    return production.besoins(conn, org, code_produit, quantite)


class LancementOrdre(BaseModel):
    code_produit: str = Code
    quantite: float = Field(gt=0, le=10**9)
    date: date


@router.post("/entreprises/{org}/production/ordres", status_code=201)
def lancer_ordre(o: LancementOrdre, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return {"id": production.lancer_ordre(conn, org, o.code_produit, o.quantite, o.date)}


class FinOrdre(BaseModel):
    date: date
    quantite_produite: float = Field(gt=0, le=10**9)
    autres_couts: int = Field(default=0, ge=0, le=10**13)


@router.post("/entreprises/{org}/production/ordres/{ordre}/fin")
def terminer_ordre(ordre: uuid.UUID, f: FinOrdre, org: str = Depends(org_accessible), conn=Depends(connexion)):
    if not conn.execute("select 1 from ordres_fabrication where id = %s and organisation_id = %s", (ordre, org)).fetchone():
        raise HTTPException(404, "Ordre introuvable")
    return production.terminer_ordre(conn, str(ordre), f.date, f.quantite_produite, f.autres_couts)


# --- Devises ---------------------------------------------------------------------------------------------------------

class Cours(BaseModel):
    devise: str = Field(pattern=r"^[A-Z]{3}$")
    date: date
    cours: Decimal = Field(gt=0, le=10**7)
    source: str | None = Field(default=None, max_length=80)


@router.post("/entreprises/{org}/devises/cours", status_code=201)
def enregistrer_cours(c: Cours, org: str = Depends(org_accessible), conn=Depends(connexion)):
    devises.enregistrer_cours(conn, org, c.devise, c.date, c.cours, c.source)
    return {"statut": "enregistre"}


class FactureEnDevise(BaseModel):
    tiers: str = Field(min_length=1, max_length=200)
    date: date
    devise: str = Field(pattern=r"^[A-Z]{3}$")
    montant_devise: Decimal = Field(gt=0, le=10**12)
    compte_contrepartie: str = Field(pattern=r"^\d{2,10}$")
    libelle: str = Field(min_length=1, max_length=200)
    sens: Literal["achat", "vente"] = "achat"


@router.post("/entreprises/{org}/devises/factures", status_code=201)
def facture_en_devise(f: FactureEnDevise, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return devises.comptabiliser_facture_en_devise(conn, org, _tiers(conn, org, f.tiers), f.date, f.devise, f.montant_devise,
                                                   f.compte_contrepartie, f.libelle, f.sens)


class ReglementEnDevise(BaseModel):
    tiers: str = Field(min_length=1, max_length=200)
    compte_tiers: Literal["401", "411"]
    date: date
    devise: str = Field(pattern=r"^[A-Z]{3}$")
    montant_devise: Decimal = Field(gt=0, le=10**12)
    compte_tresorerie: str = Field(default="521", pattern=r"^\d{2,10}$")


@router.post("/entreprises/{org}/devises/reglements", status_code=201)
def reglement_en_devise(r: ReglementEnDevise, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return devises.regler_en_devise(conn, org, _tiers(conn, org, r.tiers), r.compte_tiers, r.date, r.devise, r.montant_devise, r.compte_tresorerie)


@router.get("/entreprises/{org}/devises/positions")
def positions(au: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return devises.positions_en_devise(conn, org, au)


@router.post("/entreprises/{org}/devises/reevaluation", status_code=201)
def reevaluation(a: Arrete, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return devises.reevaluer_a_la_cloture(conn, org, a.date)


# --- Groupes et comptes combines -------------------------------------------------------------------------------------

class NouveauGroupe(BaseModel):
    nom: str = Field(min_length=2, max_length=200)
    organisation_tete: uuid.UUID
    membres: list[uuid.UUID] = Field(min_length=1, max_length=50)


@router.post("/groupes", status_code=201)
def creer_groupe(g: NouveauGroupe, conn=Depends(connexion)):
    return {"id": consolidation.creer_groupe(conn, g.nom, str(g.organisation_tete), [str(m) for m in g.membres])}


class LienTiers(BaseModel):
    tiers: str = Field(min_length=1, max_length=200)
    organisation_liee: uuid.UUID


@router.post("/entreprises/{org}/tiers/liens-de-groupe", status_code=201)
def lier_tiers(l: LienTiers, org: str = Depends(org_accessible), conn=Depends(connexion)):
    consolidation.lier_tiers(conn, org, l.tiers, str(l.organisation_liee))
    return {"statut": "lie"}


@router.get("/groupes/{groupe}/comptes-combines")
def comptes_combines(groupe: uuid.UUID, debut: date, fin: date, conn=Depends(connexion)):
    if not conn.execute("select 1 from groupes where id = %s", (groupe,)).fetchone():
        raise HTTPException(404, "Groupe introuvable")
    return consolidation.comptes_combines(conn, str(groupe), debut, fin)


# --- Ressources humaines ---------------------------------------------------------------------------------------------

class Contrat(BaseModel):
    matricule: str = Code
    type: str = Field(pattern=r"^[a-z_]{2,30}$")
    debut: date
    fin: date | None = None
    fin_essai: date | None = None


@router.post("/entreprises/{org}/rh/contrats", status_code=201)
def enregistrer_contrat(c: Contrat, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return {"id": rh.enregistrer_contrat(conn, org, c.matricule, c.type, c.debut, c.fin, c.fin_essai)}


@router.get("/entreprises/{org}/rh/salaries/{matricule}/conges/solde")
def solde_conges(matricule: str, au: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return rh.solde_conges(conn, org, matricule, au)


class DemandeConge(BaseModel):
    matricule: str = Code
    type: str = Field(default="annuel", pattern=r"^[a-z_]{2,30}$")
    debut: date
    fin: date
    motif: str | None = Field(default=None, max_length=300)


@router.post("/entreprises/{org}/rh/conges", status_code=201)
def demander_conge(d: DemandeConge, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return {"id": rh.demander_conge(conn, org, d.matricule, d.type, d.debut, d.fin, d.motif)}


class Decision(BaseModel):
    approuve: bool


@router.post("/entreprises/{org}/rh/conges/{conge}/decision")
def decider_conge(conge: uuid.UUID, d: Decision, org: str = Depends(org_accessible), conn=Depends(connexion)):
    if not conn.execute("select 1 from conges where id = %s and organisation_id = %s", (conge, org)).fetchone():
        raise HTTPException(404, "Demande introuvable")
    rh.decider_conge(conn, str(conge), d.approuve)
    return {"statut": "approuve" if d.approuve else "refuse"}


@router.get("/entreprises/{org}/rh/alertes")
def alertes_rh(au: date, horizon_jours: int = Query(default=30, ge=1, le=365), org: str = Depends(org_accessible), conn=Depends(connexion)):
    return rh.alertes_rh(conn, org, au, horizon_jours)


@router.get("/entreprises/{org}/rh/absences")
def absences(mois: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return rh.absences_du_mois(conn, org, mois)


class NouveauSalarie(BaseModel):
    matricule: str = Code
    nom: str = Field(min_length=1, max_length=200)
    date_embauche: date
    salaire_base: int = Field(gt=0, le=10**10)
    numero_cnps: str | None = Field(default=None, max_length=40)
    emploi: str | None = Field(default=None, max_length=120)
    indemnite_transport: int = Field(default=0, ge=0, le=10**8)
    parts: float = Field(default=1, ge=1, le=5, multiple_of=0.5)
    personnes_cmu: int = Field(default=1, ge=0, le=20)
    expatrie: bool = False
    annee_naissance: int | None = Field(default=None, ge=1900, le=2100)
    sexe: Literal["M", "F"] | None = None


class ModifSalarie(BaseModel):
    nom: str | None = Field(default=None, min_length=1, max_length=200)
    numero_cnps: str | None = Field(default=None, max_length=40)
    emploi: str | None = Field(default=None, max_length=120)
    salaire_base: int | None = Field(default=None, gt=0, le=10**10)
    indemnite_transport: int | None = Field(default=None, ge=0, le=10**8)
    parts: float | None = Field(default=None, ge=1, le=5, multiple_of=0.5)
    personnes_cmu: int | None = Field(default=None, ge=0, le=20)
    expatrie: bool | None = None
    date_sortie: date | None = None
    annee_naissance: int | None = Field(default=None, ge=1900, le=2100)
    sexe: Literal["M", "F"] | None = None


def _erreur(e: Exception) -> HTTPException:
    return HTTPException(422, str(e).splitlines()[0])


@router.post("/entreprises/{org}/rh/salaries", status_code=201)
def creer_salarie(s: NouveauSalarie, org: str = Depends(org_accessible), conn=Depends(connexion)):
    try:
        d = s.model_dump()
        return {"id": rh_gestion.creer_salarie(conn, org, d.pop("matricule"), d.pop("nom"), d.pop("date_embauche"), d.pop("salaire_base"), **d)}
    except ValueError as e:
        raise _erreur(e)


@router.get("/entreprises/{org}/rh/salaries")
def lister_salaries(au: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return rh_gestion.liste_salaries(conn, org, au)


@router.get("/entreprises/{org}/rh/salaries/{matricule}")
def fiche_salarie(matricule: str, au: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    try:
        return rh_gestion.fiche_salarie(conn, org, matricule, au)
    except ValueError as e:
        raise HTTPException(404, str(e))


@router.patch("/entreprises/{org}/rh/salaries/{matricule}")
def modifier_salarie(matricule: str, m: ModifSalarie, org: str = Depends(org_accessible), conn=Depends(connexion)):
    try:
        rh_gestion.modifier_salarie(conn, org, matricule, **m.model_dump(exclude_unset=True))
    except ValueError as e:
        raise _erreur(e)
    return {"ok": True}


@router.get("/entreprises/{org}/rh/conges")
def lister_conges(statut: Literal["demande", "approuve", "refuse"] | None = None, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return rh_gestion.liste_conges(conn, org, statut)


class Reglement(BaseModel):
    date: date
    elements: list[Literal["salaires", "cnps_cmu", "its", "taxes_employeur"]] = Field(min_length=1)
    mode: Literal["banque", "caisse", "mobile_money"] = "banque"


@router.get("/entreprises/{org}/rh/paie/{annee}/{mois}/reglements")
def reglements_de_paie(annee: int, mois: int, org: str = Depends(org_accessible), conn=Depends(connexion)):
    try:
        return rh_gestion.reglements_de_paie(conn, org, date(annee, mois, 1))
    except ValueError as e:
        raise HTTPException(404, str(e))


@router.post("/entreprises/{org}/rh/paie/{annee}/{mois}/reglements", status_code=201)
def regler_paie(annee: int, mois: int, r: Reglement, org: str = Depends(org_accessible), conn=Depends(connexion)):
    try:
        return rh_gestion.regler_paie(conn, org, date(annee, mois, 1), r.date, r.elements, r.mode)
    except ValueError as e:
        raise _erreur(e)


@router.get("/entreprises/{org}/rh/controle/{annee}")
def controle_paie(annee: int, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return rh_gestion.controle_paie_comptabilite(conn, org, annee)


@router.get("/entreprises/{org}/rh/synthese")
def synthese_rh(au: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return rh_gestion.synthese_rh(conn, org, au)


# --- Audit -----------------------------------------------------------------------------------------------------------

@router.get("/entreprises/{org}/audit/dossier")
def dossier_d_audit(debut: date, fin: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return audit.dossier_d_audit(conn, org, debut, fin)


@router.get("/entreprises/{org}/audit/echantillon")
def echantillon(debut: date, fin: date, taille: int = Query(ge=1, le=1000), graine: int = 2026,
                org: str = Depends(org_accessible), conn=Depends(connexion)):
    return audit.echantillon(conn, org, debut, fin, taille, graine)


@router.get("/entreprises/{org}/audit/pieces-a-fournir")
def pieces_a_fournir(debut: date, fin: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return audit.pieces_a_fournir(conn, org, debut, fin)


@router.post("/entreprises/{org}/audit/circularisation", status_code=201)
def preparer_circularisation(a: Arrete, seuil: int = Query(default=0, ge=0), nombre_max: int | None = Query(default=None, ge=1, le=1000),
                             org: str = Depends(org_accessible), conn=Depends(connexion)):
    return audit.preparer_circularisation(conn, org, a.date, seuil, nombre_max)


class ReponseTiers(BaseModel):
    tiers: str = Field(min_length=1, max_length=200)
    date: date
    solde_confirme: int | None = Field(default=None, ge=-10**13, le=10**13)
    commentaire: str | None = Field(default=None, max_length=500)


@router.post("/entreprises/{org}/audit/circularisation/reponses", status_code=201)
def reponse_tiers(r: ReponseTiers, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return {"statut": audit.enregistrer_reponse(conn, org, r.tiers, r.date, r.solde_confirme, r.commentaire)}


@router.get("/entreprises/{org}/audit/circularisation/synthese")
def synthese_circularisation(au: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return audit.synthese_circularisation(conn, org, au)


# --- Creation d'entreprise (dossier du dirigeant, sans entreprise comptable au depart) -------------------------------

class Associe(BaseModel):
    nom: str = Field(min_length=2, max_length=200)
    apport: int = Field(ge=0, le=10**13)


class NouveauDossier(BaseModel):
    denomination: str = Field(min_length=2, max_length=200)
    forme: Literal["SARL", "SAS", "SA", "EI"]
    capital: int = Field(ge=0, le=10**13)
    associes: list[Associe] = Field(min_length=1, max_length=100)
    secteur: str = Field(default="general", max_length=60)
    objet_social: str | None = Field(default=None, max_length=500)
    siege: str | None = Field(default=None, max_length=300)


@router.post("/creation/dossiers", status_code=201)
def ouvrir_dossier(d: NouveauDossier, conn=Depends(connexion)):
    return {"id": creation.ouvrir_dossier(conn, d.denomination, d.forme, d.capital, [a.model_dump() for a in d.associes],
                                          d.secteur, d.objet_social, d.siege)}


def _dossier(conn, dossier: uuid.UUID) -> str:
    if not conn.execute("select 1 from dossiers_creation where id = %s", (dossier,)).fetchone():
        raise HTTPException(404, "Dossier introuvable")
    return str(dossier)


@router.get("/creation/dossiers/{dossier}")
def avancement(dossier: uuid.UUID, conn=Depends(connexion)):
    return creation.avancement(conn, _dossier(conn, dossier))


class Etape(BaseModel):
    code: str = Field(min_length=1, max_length=60)
    date: date


@router.post("/creation/dossiers/{dossier}/etapes")
def valider_etape(dossier: uuid.UUID, e: Etape, conn=Depends(connexion)):
    return creation.valider_etape(conn, _dossier(conn, dossier), e.code, e.date)


class Immatriculation(BaseModel):
    rccm: str = Field(min_length=3, max_length=60)
    ncc: str = Field(min_length=3, max_length=30)
    date: date
    regime_fiscal: str = Field(default="reel_normal", max_length=40)


@router.post("/creation/dossiers/{dossier}/immatriculation", status_code=201)
def immatriculer(dossier: uuid.UUID, i: Immatriculation, conn=Depends(connexion)):
    return creation.immatriculer(conn, _dossier(conn, dossier), i.rccm, i.ncc, i.date, i.regime_fiscal)
