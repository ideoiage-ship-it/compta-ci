"""Routes de l'API. Chaque route appelle une fonction du moteur ; aucune regle comptable ne vit ici."""
from __future__ import annotations

import os
import uuid
from dataclasses import asdict
from datetime import date
from typing import Literal

import psycopg
from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from compta import annexes, etats, fiscalite, impression, imports, liasse, outils, paie, pipeline, stocks, tresorerie, ventes
from compta.lecture import Lecteur

from .securite import connexion, org_accessible, utilisateur

TAILLE_MAX = 10 * 1024 * 1024       # 10 Mo par fichier televerse
Montant = Field(ge=0, le=10**13)

app = FastAPI(title="Compta-CI", version="1.0", docs_url="/v1/documentation", openapi_url="/v1/openapi.json")
app.add_middleware(CORSMiddleware, allow_origins=[o for o in os.environ.get("COMPTA_ORIGINES", "").split(",") if o],
                   allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])


# --- Erreurs : le moteur parle, l'API traduit ------------------------------------------------------------------------

@app.exception_handler(ValueError)
async def _refus_du_moteur(_: Request, e: ValueError):
    return JSONResponse({"erreur": str(e)}, status_code=422)


@app.exception_handler(LookupError)
async def _introuvable(_: Request, e: LookupError):
    if type(e) is not LookupError:          # une KeyError ou une IndexError est un defaut du programme, pas un element absent
        raise e
    return JSONResponse({"erreur": str(e) or "Introuvable"}, status_code=404)


@app.exception_handler(psycopg.errors.RaiseException)
async def _refus_de_la_base(_: Request, e: psycopg.errors.RaiseException):
    # Regle garantie par la base : ecriture desequilibree, periode cloturee, separation des taches...
    return JSONResponse({"erreur": (e.diag.message_primary or "Opération refusée")}, status_code=409)


@app.exception_handler(psycopg.errors.InsufficientPrivilege)
async def _droits_insuffisants(_: Request, e: psycopg.errors.InsufficientPrivilege):
    return JSONResponse({"erreur": "Vous n'avez pas les droits pour cette opération"}, status_code=403)


@app.exception_handler(psycopg.errors.IntegrityError)
async def _donnee_incoherente(_: Request, e: psycopg.errors.IntegrityError):
    return JSONResponse({"erreur": "Donnée refusée : valeur en double ou incohérente"}, status_code=409)


def lecteur_de_pieces() -> Lecteur:
    """Lecture automatique des factures. Absente tant que la cle du service de lecture n'est pas posee sur le serveur."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "La lecture automatique des factures n'est pas encore activée sur ce serveur")
    from compta.lecture import LecteurClaude
    return LecteurClaude()


def certificateur() -> ventes.Certificateur:
    """Certification des factures. Simulee tant que l'acces a la plateforme de la DGI n'est pas ouvert."""
    return ventes.CertificateurSimule()


async def _lire(fichier: UploadFile) -> bytes:
    contenu = await fichier.read(TAILLE_MAX + 1)
    if len(contenu) > TAILLE_MAX:
        raise HTTPException(413, "Fichier trop volumineux : 10 Mo au maximum")
    if not contenu:
        raise HTTPException(422, "Fichier vide")
    return contenu


# --- Entreprises -----------------------------------------------------------------------------------------------------

class NouvelleEntreprise(BaseModel):
    raison_sociale: str = Field(min_length=2, max_length=200)
    ncc: str | None = Field(default=None, max_length=30)
    forme_juridique: str = Field(max_length=30)
    regime_fiscal: str = Field(default="reel_normal", max_length=40)
    debut_exercice: date
    secteur: str = Field(default="general", max_length=60)


@app.get("/v1/sante")
def sante():
    return {"etat": "en service"}


@app.get("/v1/entreprises")
def mes_entreprises(conn=Depends(connexion), uid: str = Depends(utilisateur)):
    conn.execute("select accepter_invitations()")  # rattache la personne aux entreprises qui l'ont invitee
    lignes = conn.execute(
        """select o.id, o.raison_sociale, o.secteur, m.role::text from organisations o
           join membres m on m.organisation_id = o.id and m.utilisateur_id = %s order by o.raison_sociale""", (uid,)).fetchall()
    return [{"id": str(i), "raison_sociale": r, "secteur": s, "role": role} for i, r, s, role in lignes]


@app.get("/v1/secteurs")
def secteurs(conn=Depends(connexion)):
    lignes = conn.execute("select code, libelle, description from profils_sectoriels order by (code = 'general') desc, libelle").fetchall()
    return [{"code": c, "libelle": l, "description": d} for c, l, d in lignes]


@app.post("/v1/entreprises", status_code=201)
def creer_entreprise(e: NouvelleEntreprise, conn=Depends(connexion)):
    org = conn.execute("select creer_organisation(%s, %s, %s, %s, 'entreprise', %s, %s)",
                       (e.raison_sociale, e.ncc, e.forme_juridique, e.regime_fiscal, e.debut_exercice, e.secteur)).fetchone()[0]
    conn.execute("select role_createur_rh(%s)", (org,))
    return {"id": str(org)}


@app.get("/v1/entreprises/{org}/synthese")
def synthese(au: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    """Les chiffres de l'accueil : resultat, tresorerie, creances, dettes et ce qui attend une decision."""
    debut, _ = liasse._exercice(conn, org, au)
    cr, b = etats.compte_de_resultat(conn, org, debut, au), etats.bilan(conn, org, au)
    a_reviser = conn.execute("select count(*) from ecritures where organisation_id = %s and statut = 'brouillon'", (org,)).fetchone()[0]
    return {"du": debut, "au": au, "chiffre_d_affaires": cr.chiffre_affaires, "resultat_net": cr.resultat_net,
            "tresorerie": b.tresorerie_actif, "creances": b.creances, "total_bilan": b.total_actif, "ecritures_a_valider": a_reviser}


# --- Comptabilite ----------------------------------------------------------------------------------------------------

@app.get("/v1/entreprises/{org}/balance")
def balance(debut: date, fin: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return [{**asdict(l), "solde": l.solde} for l in etats.balance(conn, org, debut, fin)]


@app.get("/v1/entreprises/{org}/etats-financiers")
def etats_financiers(au: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return liasse.liasse(conn, org, au)


@app.get("/v1/entreprises/{org}/ecritures")
def chercher_ecritures(texte: str | None = Query(default=None, max_length=100), montant: int | None = None, debut: date | None = None,
                       fin: date | None = None, org: str = Depends(org_accessible), conn=Depends(connexion)):
    lignes = conn.execute("select * from rechercher_ecritures(%s, %s, %s, %s, %s) limit 200", (org, texte, montant, debut, fin)).fetchall()
    cles = ("id", "date", "journal", "piece", "libelle", "statut", "montant")
    return [dict(zip(cles, (str(l[0]), *l[1:]))) for l in lignes]


class Selection(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


@app.post("/v1/entreprises/{org}/ecritures/validation")
def valider_ecritures(s: Selection, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return outils.valider_en_lot(conn, org, [str(i) for i in s.ids])


@app.get("/v1/entreprises/{org}/audit/chaine")
def chaine_de_scellement(org: str = Depends(org_accessible), conn=Depends(connexion)):
    n, intacte, rang, ecriture, motif = conn.execute("select * from verifier_chaine(%s)", (org,)).fetchone()
    return {"ecritures_scellees": n, "intacte": intacte, "rang_rupture": rang, "ecriture_rupture": str(ecriture) if ecriture else None, "motif": motif}


# --- Pieces recues ---------------------------------------------------------------------------------------------------

@app.post("/v1/entreprises/{org}/pieces", status_code=201)
async def deposer_une_piece(fichier: UploadFile = File(...), org: str = Depends(org_accessible), conn=Depends(connexion),
                            lecteur: Lecteur = Depends(lecteur_de_pieces)):
    """Televerse une facture recue : elle est lue, controlee et proposee en ecriture, validee seule si tout est clair."""
    r = pipeline.traiter_document(conn, org, await _lire(fichier), fichier.filename or "piece", lecteur)
    return asdict(r)


class Correction(BaseModel):
    compte: str | None = Field(default=None, pattern=r"^\d{2,10}$")


@app.post("/v1/entreprises/{org}/pieces/{ecriture}/validation")
def valider_une_piece(ecriture: uuid.UUID, c: Correction, org: str = Depends(org_accessible), conn=Depends(connexion)):
    pipeline.corriger_et_valider(conn, org, str(ecriture), c.compte)
    return {"statut": "validee"}


# --- Ventes ----------------------------------------------------------------------------------------------------------

class Ligne(BaseModel):
    designation: str = Field(min_length=1, max_length=300)
    quantite: float = Field(gt=0, le=10**9)
    prix_unitaire: int = Montant
    compte_produit: str = Field(default="701", pattern=r"^7\d{1,9}$")
    taux_tva: float | None = Field(default=None, ge=0, le=1)


class NouvelleFacture(BaseModel):
    client: str = Field(min_length=1, max_length=200)
    date: date
    lignes: list[Ligne] = Field(min_length=1, max_length=200)
    ncc_client: str | None = Field(default=None, max_length=30)
    delai_jours: int = Field(default=30, ge=0, le=365)


class Encaissement(BaseModel):
    date: date
    montant: int = Field(gt=0, le=10**13)
    mode: Literal["banque", "caisse", "mobile_money"] = "banque"


@app.post("/v1/entreprises/{org}/factures", status_code=201)
def creer_facture(f: NouvelleFacture, org: str = Depends(org_accessible), conn=Depends(connexion)):
    lignes = [ventes.LigneVente(l.designation, l.quantite, l.prix_unitaire, l.compte_produit, l.taux_tva) for l in f.lignes]
    return {"id": ventes.creer_facture(conn, org, f.client, f.date, lignes, f.delai_jours, f.ncc_client)}


@app.post("/v1/entreprises/{org}/factures/{facture}/emission")
def emettre_facture(facture: uuid.UUID, org: str = Depends(org_accessible), conn=Depends(connexion), c=Depends(certificateur)):
    r = ventes.emettre_facture(conn, org, str(facture), c)
    return {**r, "certification": "simulee" if isinstance(c, ventes.CertificateurSimule) else "reelle"}


@app.post("/v1/entreprises/{org}/factures/{facture}/encaissements", status_code=201)
def encaisser(facture: uuid.UUID, e: Encaissement, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return ventes.encaisser(conn, org, str(facture), e.date, e.montant, e.mode)


@app.get("/v1/entreprises/{org}/creances")
def creances(au: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return ventes.balance_agee(conn, org, au)


# --- Banque ----------------------------------------------------------------------------------------------------------

Compte = Query(pattern=r"^5\d{1,9}$")


@app.post("/v1/entreprises/{org}/banque/releves", status_code=201)
async def importer_un_releve(fichier: UploadFile = File(...), compte: str = Compte, profil: str | None = Query(default=None, max_length=80),
                             org: str = Depends(org_accessible), conn=Depends(connexion)):
    """Importe un releve de banque ou de monnaie electronique, en CSV ou en Excel, tel qu'il sort de l'etablissement."""
    return imports.importer_releve_fichier(conn, org, compte, await _lire(fichier), fichier.filename or "releve.csv", profil=profil)


class DemandeDeRapprochement(BaseModel):
    compte: str = Field(pattern=r"^5\d{1,9}$")
    date_fin: date
    solde_releve: int = Field(ge=-10**13, le=10**13)


@app.post("/v1/entreprises/{org}/banque/rapprochements", status_code=201)
def rapprocher(d: DemandeDeRapprochement, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return asdict(tresorerie.rapprocher(conn, org, d.compte, d.date_fin, d.solde_releve))


# --- Paie, stocks, declarations --------------------------------------------------------------------------------------

class Primes(BaseModel):
    primes: dict[str, int] = Field(default_factory=dict)


@app.post("/v1/entreprises/{org}/paie/{annee}/{mois}", status_code=201)
def lancer_la_paie(annee: int, mois: int, p: Primes, org: str = Depends(org_accessible), conn=Depends(connexion)):
    role = conn.execute("select role::text from membres where organisation_id = %s and utilisateur_id = auth.uid()", (org,)).fetchone()
    if role and role[0] == "rh":
        # Le RH calcule la paie ; l'ecriture comptable qui en decoule se passe avec les droits de l'application, pour ce seul calcul.
        conn.execute("reset role")
        try:
            return paie.generer_paie(conn, org, date(annee, mois, 1), p.primes)
        finally:
            conn.execute("set role authenticated")
    return paie.generer_paie(conn, org, date(annee, mois, 1), p.primes)


@app.get("/v1/entreprises/{org}/paie/{annee}/{mois}")
def livre_de_paie(annee: int, mois: int, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return paie.livre_de_paie(conn, org, date(annee, mois, 1))


class Mouvement(BaseModel):
    code_article: str = Field(min_length=1, max_length=40)
    type: Literal["entree", "sortie"]
    date: date
    quantite: float = Field(gt=0, le=10**9)
    cout_unitaire: int | None = Field(default=None, ge=0, le=10**12)
    reference: str | None = Field(default=None, max_length=80)


@app.get("/v1/entreprises/{org}/stock")
def etat_du_stock(org: str = Depends(org_accessible), conn=Depends(connexion)):
    return stocks.etat_du_stock(conn, org)


@app.post("/v1/entreprises/{org}/stock/mouvements", status_code=201)
def mouvementer(m: Mouvement, org: str = Depends(org_accessible), conn=Depends(connexion)):
    article = conn.execute("select id from articles where organisation_id = %s and code = %s", (org, m.code_article)).fetchone()
    if not article:
        raise HTTPException(404, "Article introuvable")
    if m.type == "entree":
        if m.cout_unitaire is None:
            raise ValueError("Une entrée demande un coût unitaire")
        return {"id": stocks.entrer(conn, article[0], m.date, m.quantite, m.cout_unitaire, m.reference)}
    return {"id": stocks.sortir(conn, article[0], m.date, m.quantite, m.reference)}


@app.get("/v1/entreprises/{org}/declarations/tva")
def declaration_tva(debut: date, fin: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    return fiscalite.formulaire_officiel(conn, org, "TVA", debut, fin)


@app.get("/v1/entreprises/{org}/annexes")
def notes_annexes(au: date, org: str = Depends(org_accessible), conn=Depends(connexion)):
    """Tableaux de l'annexe calcules ; les notes de texte non redigees sont signalees."""
    return annexes.notes_annexes(conn, org, au)


# --- Documents imprimables -------------------------------------------------------------------------------------------

def _hypotheses(texte: str | None) -> dict:
    """Hypotheses du dossier de pilotage : cle=valeur separees par des points-virgules. Une valeur illisible est refusee."""
    sortie: dict[str, str] = {}
    for morceau in (texte or "").split(";"):
        if not morceau.strip():
            continue
        cle, _, valeur = morceau.partition("=")
        if cle.strip() not in {"flux", "croissance", "taux", "terminale", "horizon", "multiple", "annuites", "tauxpret", "duree", "part"}:
            raise ValueError(f"Hypothèse inconnue : {cle.strip()[:30]}")
        try:
            float(valeur)
        except ValueError:
            raise ValueError(f"Valeur illisible pour {cle.strip()}") from None
        sortie[cle.strip()] = valeur.strip()
    return sortie


@app.get("/v1/entreprises/{org}/documents/{document}", response_class=HTMLResponse)
def document_imprimable(document: str, org: str = Depends(org_accessible), conn=Depends(connexion),
                        debut: date | None = None, fin: date | None = None, au: date | None = None, mois: date | None = None,
                        matricule: str | None = Query(default=None, max_length=40), reference: str | None = Query(default=None, max_length=400)):
    """Apercu avant impression d'un document. Les parametres utiles dependent du document demande."""
    def requis(**valeurs):
        manquants = [n for n, v in valeurs.items() if v is None]
        if manquants:
            raise ValueError("Paramètres manquants : " + ", ".join(manquants))
        return valeurs.values()

    i = impression
    fabriques = {
        "etats_financiers": lambda: i.imprimer_etats_financiers(conn, org, *requis(au=au)),
        "bilan": lambda: i.imprimer_bilan(conn, org, *requis(au=au)),
        "compte_de_resultat": lambda: i.imprimer_compte_de_resultat(conn, org, *requis(debut=debut, fin=fin)),
        "tableau_des_flux": lambda: i.imprimer_tableau_des_flux(conn, org, *requis(au=au)),
        "balance": lambda: i.imprimer_balance(conn, org, *requis(debut=debut, fin=fin)),
        "grand_livre": lambda: i.imprimer_grand_livre(conn, org, *requis(debut=debut, fin=fin), compte=reference),
        "journal": lambda: i.imprimer_journal(conn, org, *requis(debut=debut, fin=fin), journal=reference),
        "declaration_tva": lambda: i.imprimer_declaration_tva(conn, org, *requis(debut=debut, fin=fin)),
        "etat_cnps": lambda: i.imprimer_etat_cnps(conn, org, *requis(mois=mois)),
        "etat_its": lambda: i.imprimer_etat_its(conn, org, *requis(mois=mois)),
        "bulletin": lambda: i.imprimer_bulletin(conn, org, *requis(matricule=matricule, mois=mois)),
        "livre_de_paie": lambda: i.imprimer_livre_de_paie(conn, org, *requis(mois=mois)),
        "facture": lambda: i.imprimer_facture(conn, org, *requis(reference=reference)),
        "recu": lambda: i.imprimer_recu(conn, org, *requis(reference=reference)),
        "etat_du_stock": lambda: i.imprimer_etat_du_stock(conn, org),
        "fiche_de_stock": lambda: i.imprimer_fiche_de_stock(conn, org, *requis(reference=reference)),
        "feuille_d_inventaire": lambda: i.imprimer_feuille_d_inventaire(conn, org, *requis(reference=reference)),
        "balance_agee": lambda: i.imprimer_balance_agee(conn, org, *requis(au=au)),
        "lettre_de_confirmation": lambda: i.imprimer_lettre_de_confirmation(conn, org, *requis(reference=reference, au=au)),
        "attestation_de_travail": lambda: i.imprimer_attestation_de_travail(conn, org, *requis(matricule=matricule)),
        "attestation_de_salaire": lambda: i.imprimer_attestation_de_salaire(conn, org, *requis(matricule=matricule)),
        "contrat_de_travail": lambda: i.imprimer_contrat_de_travail(conn, org, *requis(matricule=matricule)),
        "certificat_de_travail": lambda: i.imprimer_certificat_de_travail(conn, org, *requis(matricule=matricule), sortie=au),
        "attestation_d_emploi": lambda: i.imprimer_attestation_d_emploi(conn, org, *requis(matricule=matricule)),
        "lettre_d_embauche": lambda: i.imprimer_lettre_d_embauche(conn, org, *requis(matricule=matricule)),
        "avenant_au_contrat": lambda: i.imprimer_avenant_au_contrat(conn, org, *requis(matricule=matricule, reference=reference, au=au)),
        "decision_de_conge": lambda: i.imprimer_decision_de_conge(conn, org, *requis(matricule=matricule, debut=debut, fin=fin)),
        "demande_de_conge": lambda: i.imprimer_demande_de_conge(conn, org, *requis(matricule=matricule)),
        "lettre_d_avertissement": lambda: i.imprimer_lettre_d_avertissement(conn, org, *requis(matricule=matricule, reference=reference, au=au)),
        "convocation_a_entretien": lambda: i.imprimer_convocation_a_entretien(conn, org, *requis(matricule=matricule, reference=reference, au=au)),
        "accuse_de_demission": lambda: i.imprimer_accuse_de_demission(conn, org, *requis(matricule=matricule, au=au)),
        "solde_de_tout_compte": lambda: i.imprimer_solde_de_tout_compte(conn, org, *requis(matricule=matricule, au=au)),
        "registre_du_personnel": lambda: i.imprimer_registre_du_personnel(conn, org, *requis(au=au)),
        "devis": lambda: i.imprimer_devis(conn, org, *requis(reference=reference)),
        "courrier": lambda: i.imprimer_courrier(conn, org, *requis(reference=reference)),
        "registre_des_associes": lambda: i.imprimer_registre_des_associes(conn, org),
        "disa": lambda: i.imprimer_disa(conn, org, [*requis(au=au)][0].year),
        "dasc": lambda: i.imprimer_dasc(conn, org, [*requis(au=au)][0].year),
        "revue_fiscale": lambda: i.imprimer_revue_fiscale(conn, org, [*requis(au=au)][0].year),
        "dossier_de_pilotage": lambda: i.imprimer_dossier_de_pilotage(conn, org, *requis(au=au), _hypotheses(reference)),
    }
    if document not in fabriques:
        raise HTTPException(404, "Document inconnu")
    # Le document ne charge rien d'exterieur et n'execute que son propre bouton d'impression.
    return HTMLResponse(fabriques[document](), headers={
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; script-src 'unsafe-inline'",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


# --- Saisie manuelle et listes de choix ----------------------------------------------------------------------------------

@app.get("/v1/entreprises/{org}/comptes")
def plan_de_comptes(org: str = Depends(org_accessible), conn=Depends(connexion)):
    lignes = conn.execute("select numero, libelle from comptes where organisation_id = %s and actif order by numero", (org,)).fetchall()
    return [{"numero": n, "libelle": l} for n, l in lignes]


@app.get("/v1/entreprises/{org}/journaux")
def liste_des_journaux(org: str = Depends(org_accessible), conn=Depends(connexion)):
    lignes = conn.execute("select code, libelle from journaux where organisation_id = %s order by code", (org,)).fetchall()
    return [{"code": c, "libelle": l} for c, l in lignes]


class LigneEcriture(BaseModel):
    compte: str = Field(pattern=r"^\d{2,10}$")
    debit: int = Field(default=0, ge=0, le=10**13)
    credit: int = Field(default=0, ge=0, le=10**13)
    libelle: str | None = Field(default=None, max_length=300)


class NouvelleEcriture(BaseModel):
    date: date
    journal: str = Field(min_length=1, max_length=10)
    piece: str | None = Field(default=None, max_length=60)
    libelle: str = Field(min_length=1, max_length=300)
    lignes: list[LigneEcriture] = Field(min_length=2, max_length=200)


@app.post("/v1/entreprises/{org}/ecritures", status_code=201)
def saisir_une_ecriture(e: NouvelleEcriture, org: str = Depends(org_accessible), conn=Depends(connexion)):
    """Saisie manuelle d'une ecriture : controlee en entier avant d'etre enregistree, equilibree, sur une periode ouverte."""
    return outils.enregistrer_ecritures(conn, org, [{"date": e.date, "journal": e.journal, "piece": e.piece, "libelle": e.libelle,
                                                      "lignes": [(l.compte, l.debit, l.credit, l.libelle) for l in e.lignes]}])


@app.get("/v1/entreprises/{org}/factures")
def liste_des_factures(org: str = Depends(org_accessible), conn=Depends(connexion)):
    lignes = conn.execute(
        """select f.id, f.numero, t.nom, f.date_facture, f.echeance, f.total_ttc, f.montant_regle, f.statut::text, f.est_avoir
           from factures f join tiers t on t.id = f.tiers_id where f.organisation_id = %s order by f.date_facture desc, f.numero desc nulls first limit 200""",
        (org,)).fetchall()
    cles = ("id", "numero", "client", "date", "echeance", "ttc", "regle", "statut", "avoir")
    return [dict(zip(cles, (str(l[0]), *l[1:]))) for l in lignes]


from .equipe import router as routeur_equipe  # noqa: E402
app.include_router(routeur_equipe)
from .extensions import router  # noqa: E402

app.include_router(router)
from .gestion import router as routeur_gestion  # noqa: E402
app.include_router(routeur_gestion)

if os.environ.get("COMPTA_MODE") == "local":
    from . import local as _local
    _local.activer(app)
