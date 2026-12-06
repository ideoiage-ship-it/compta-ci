"""Routes de gestion complementaire : tiers, devis et projets, associes et capital, courriers, immobilisations, pilotage, archive."""
from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from compta import archives, cloture, declarations, gestion, outils, pilotage

from .securite import connexion, org_accessible

router = APIRouter(prefix="/v1/entreprises/{org}")


# --- Clients et fournisseurs ------------------------------------------------------------------------------------------

class NouveauTiers(BaseModel):
    type: Literal["client", "fournisseur", "autre"]
    nom: str = Field(min_length=1, max_length=200)
    ncc: str | None = Field(default=None, max_length=30)
    telephone: str | None = Field(default=None, max_length=30)


@router.get("/tiers")
def liste_des_tiers(type: Literal["client", "fournisseur", "autre"] | None = None, org: str = Depends(org_accessible), conn=Depends(connexion)):
    lignes = conn.execute("select id, type::text, nom, ncc, telephone from tiers where organisation_id = %s and (%s::text is null or type::text = %s) order by nom limit 500",
                          (org, type, type)).fetchall()
    return [dict(zip(("id", "type", "nom", "ncc", "telephone"), (str(l[0]), *l[1:]))) for l in lignes]


@router.post("/tiers", status_code=201)
def creer_un_tiers(t: NouveauTiers, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return {"id": str(conn.execute("insert into tiers (organisation_id, type, nom, ncc, telephone) values (%s, %s, %s, %s, %s) returning id",
                                   (org, t.type, t.nom.strip(), t.ncc, t.telephone)).fetchone()[0])}


# --- Devis et projets -------------------------------------------------------------------------------------------------

class LigneDeDevis(BaseModel):
    designation: str = Field(min_length=1, max_length=300)
    quantite: float = Field(gt=0, le=10**9)
    prix_unitaire: int = Field(ge=0, le=10**12)
    tva_taux: float = Field(default=18, ge=0, le=100)


class NouveauDevis(BaseModel):
    client: str = Field(min_length=1, max_length=200)
    date: date
    validite_jours: int = Field(default=30, ge=1, le=365)
    objet: str | None = Field(default=None, max_length=300)
    lignes: list[LigneDeDevis] = Field(min_length=1, max_length=100)


class Jalon(BaseModel):
    libelle: str = Field(min_length=1, max_length=200)
    part_pourcent: float = Field(gt=0, le=100)
    echeance: date | None = None


class Acceptation(BaseModel):
    jalons: list[Jalon] | None = Field(default=None, max_length=30)


class StatutDevis(BaseModel):
    statut: Literal["envoye", "refuse"]


@router.post("/devis", status_code=201)
def faire_un_devis(d: NouveauDevis, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return gestion.creer_devis(conn, org, d.client.strip(), d.date, [l.model_dump() for l in d.lignes], d.validite_jours, d.objet)


@router.get("/devis")
def liste_des_devis(org: str = Depends(org_accessible), conn=Depends(connexion)):
    return gestion.lister_devis(conn, org)


@router.post("/devis/{devis}/statut")
def statut_du_devis(devis: str, s: StatutDevis, org: str = Depends(org_accessible), conn=Depends(connexion)):
    gestion.changer_statut_devis(conn, org, devis, s.statut)
    return {"statut": s.statut}


@router.post("/devis/{devis}/acceptation", status_code=201)
def accepter_un_devis(devis: str, a: Acceptation, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return gestion.accepter_devis(conn, org, devis, [j.model_dump() for j in a.jalons] if a.jalons else None)


@router.get("/projets")
def liste_des_projets(org: str = Depends(org_accessible), conn=Depends(connexion)):
    return gestion.lister_projets(conn, org)


class FinDeJalon(BaseModel):
    date: date


@router.post("/jalons/{jalon}/fin")
def terminer_un_jalon(jalon: str, f: FinDeJalon, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return gestion.terminer_jalon(conn, org, jalon, f.date)


# --- Associes et capital ----------------------------------------------------------------------------------------------

class NouvelAssocie(BaseModel):
    nom: str = Field(min_length=1, max_length=200)
    forme: Literal["personne_physique", "personne_morale"] = "personne_physique"
    ncc: str | None = Field(default=None, max_length=30)


class OperationCapital(BaseModel):
    associe: str
    nature: Literal["souscription", "liberation", "dividende", "paiement_dividende", "apport_cca", "remboursement_cca"]
    date: date
    parts: int = Field(default=0, ge=0, le=10**12)
    montant: int = Field(default=0, ge=0, le=10**13)
    libelle: str | None = Field(default=None, max_length=300)
    compte_banque: str = Field(default="521", pattern=r"^5\d{1,9}$")


@router.post("/associes", status_code=201)
def ajouter_un_associe(a: NouvelAssocie, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return {"id": gestion.creer_associe(conn, org, a.nom.strip(), a.forme, a.ncc)}


@router.get("/associes")
def registre(org: str = Depends(org_accessible), conn=Depends(connexion)):
    return gestion.registre_des_associes(conn, org)


@router.post("/capital/operations", status_code=201)
def operation_sur_le_capital(o: OperationCapital, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return gestion.enregistrer_operation_capital(conn, org, o.associe, o.nature, o.date, o.parts, o.montant, o.libelle, o.compte_banque)


@router.get("/capital/operations")
def liste_des_operations(org: str = Depends(org_accessible), conn=Depends(connexion)):
    return gestion.operations_capital(conn, org)


# --- Courriers officiels ----------------------------------------------------------------------------------------------

class NouveauCourrier(BaseModel):
    objet: str = Field(min_length=1, max_length=300)
    destinataire: str = Field(min_length=1, max_length=300)
    corps: str = Field(min_length=1, max_length=20000)
    date: date


@router.post("/courriers", status_code=201)
def rediger_un_courrier(c: NouveauCourrier, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return {"id": str(conn.execute("insert into courriers (organisation_id, objet, destinataire, corps, date_courrier) values (%s, %s, %s, %s, %s) returning id",
                                   (org, c.objet.strip(), c.destinataire.strip(), c.corps, c.date)).fetchone()[0])}


@router.get("/courriers")
def liste_des_courriers(org: str = Depends(org_accessible), conn=Depends(connexion)):
    return [dict(zip(("id", "numero", "objet", "destinataire", "date", "statut"), (str(l[0]), l[1], l[2], l[3], l[4].isoformat(), l[5]))) for l in conn.execute(
        "select id, numero, objet, destinataire, date_courrier, statut from courriers where organisation_id = %s order by date_courrier desc, cree_le desc limit 200", (org,))]


@router.post("/courriers/{courrier}/validation")
def valider_un_courrier(courrier: str, org: str = Depends(org_accessible), conn=Depends(connexion)):
    r = conn.execute("update courriers set statut = 'valide' where id = %s and organisation_id = %s returning numero", (courrier, org)).fetchone()
    if not r:
        raise LookupError("Courrier introuvable")
    return {"numero": r[0]}


# --- Immobilisations et cloture ---------------------------------------------------------------------------------------

class NouvelleImmobilisation(BaseModel):
    libelle: str = Field(min_length=1, max_length=200)
    compte: str = Field(pattern=r"^2\d{1,9}$")
    valeur: int = Field(gt=0, le=10**13)
    mise_en_service: date
    duree_mois: int = Field(ge=1, le=600)


class Jusqu(BaseModel):
    jusqu_au: date


@router.get("/immobilisations")
def liste_des_immobilisations(org: str = Depends(org_accessible), conn=Depends(connexion)):
    return gestion.lister_immobilisations(conn, org)


@router.post("/immobilisations", status_code=201)
def acquerir_une_immobilisation(i: NouvelleImmobilisation, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return {"id": gestion.creer_immobilisation(conn, org, i.libelle.strip(), i.compte, i.valeur, i.mise_en_service, i.duree_mois)}


@router.post("/immobilisations/dotations", status_code=201)
def passer_les_dotations(j: Jusqu, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return {"dotations": cloture.generer_dotations(conn, org, j.jusqu_au)}


@router.get("/cloture/controles")
def controles(debut: date, fin: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return outils.controles_avant_cloture(conn, org, debut, fin)


class JourDansExercice(BaseModel):
    jour: date


@router.post("/cloture", status_code=201)
def cloturer(j: JourDansExercice, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return cloture.cloturer_exercice(conn, org, j.jour)


# --- Pilotage ---------------------------------------------------------------------------------------------------------

@router.get("/pilotage/indicateurs")
def indicateurs(au: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return pilotage.indicateurs(conn, org, au)


@router.get("/pilotage/valorisation")
def valorisation(au: date, croissance: float = Query(5, ge=-50, le=200), taux: float = Query(12, gt=0, lt=100), terminale: float = Query(2, ge=-10, lt=50),
                 horizon: int = Query(5, ge=1, le=15), multiple: float | None = Query(None, gt=0, le=100), flux: int | None = None,
                 org: str = Depends(org_accessible), conn=Depends(connexion)):
    ind = pilotage.indicateurs(conn, org, au)
    return pilotage.valorisation(ind["caf"] if flux is None else flux, croissance, taux, terminale, horizon, ind["dette_nette"], multiple) | {"indicateurs": ind}


@router.get("/pilotage/capacite-d-emprunt")
def capacite(au: date, taux: float = Query(10, ge=0, lt=100), duree: int = Query(5, ge=1, le=30), annuites: int = Query(0, ge=0), part: float = Query(60, gt=0, le=100),
             org: str = Depends(org_accessible), conn=Depends(connexion)):
    return pilotage.capacite_d_emprunt(pilotage.indicateurs(conn, org, au)["caf"], annuites, taux, duree, part)


# --- Archive, export et reprise de l'historique -----------------------------------------------------------------------

@router.get("/archive")
def archive(debut: date, fin: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    contenu, empreinte = archives.construire(conn, org, debut, fin)
    return Response(contenu, media_type="application/zip", headers={"X-Empreinte-Manifeste": empreinte, "Cache-Control": "no-store",
                                                                     "Content-Disposition": f'attachment; filename="archive-{debut}-{fin}.zip"'})


@router.get("/ecritures/export")
def exporter(debut: date, fin: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return Response(outils.exporter_ecritures_csv(conn, org, debut, fin), media_type="text/csv; charset=utf-8", headers={"Cache-Control": "no-store"})


class Import(BaseModel):
    contenu: str = Field(min_length=1, max_length=5_000_000)


@router.post("/ecritures/import", status_code=201)
def importer(i: Import, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return outils.importer_ecritures_csv(conn, org, i.contenu)


# --- Declarations sociales et revue fiscale -----------------------------------------------------------------------------

@router.get("/declarations/{annee}")
def declarations_annuelles(annee: int = Path(ge=2000, le=2100), org: str = Depends(org_accessible), conn=Depends(connexion)):
    return {"disa": declarations.disa(conn, org, annee), "dasc": declarations.dasc(conn, org, annee), "revue": declarations.revue_fiscale(conn, org, annee)}


@router.get("/declarations/{annee}/disa.csv")
def disa_csv(annee: int = Path(ge=2000, le=2100), org: str = Depends(org_accessible), conn=Depends(connexion)):
    return Response(declarations.disa_csv(conn, org, annee), media_type="text/csv; charset=utf-8", headers={"Cache-Control": "no-store"})
