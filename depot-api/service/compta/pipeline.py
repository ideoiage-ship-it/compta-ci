"""Du fichier televerse a l'ecriture comptable.

Chaque piece est traitee dans une seule transaction : soit tout est enregistre, soit rien.
La connexion agit avec les droits de l'utilisateur, donc la securite au niveau des lignes s'applique.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict

from .controles import a_bloquante, controler
from .imputation import cle_fournisseur, imputer
from .lecture import Lecteur
from .modeles import Anomalie, Resultat


def _taux_tva(cur, pays: str, jour) -> list[float]:
    cur.execute(
        """select (parametres->>'taux')::float from regles_fiscales
           where pays = %s and impot = 'TVA' and date_debut <= %s and (date_fin is null or date_fin >= %s)""",
        (pays, jour, jour),
    )
    return [r[0] for r in cur.fetchall()]


def _compte(cur, org: str, numero: str) -> str:
    cur.execute("select id from comptes where organisation_id = %s and numero = %s and actif", (org, numero))
    ligne = cur.fetchone()
    if not ligne:
        raise ValueError(f"Compte {numero} absent du plan de comptes")
    return ligne[0]


def _tiers_fournisseur(cur, org: str, nom: str | None, ncc: str | None, compte_id: str) -> str:
    if ncc:
        cur.execute("select id from tiers where organisation_id = %s and type = 'fournisseur' and ncc = %s", (org, ncc))
    else:
        cur.execute(
            "select id from tiers where organisation_id = %s and type = 'fournisseur' and lower(nom) = lower(%s)",
            (org, nom),
        )
    ligne = cur.fetchone()
    if ligne:
        return ligne[0]
    cur.execute(
        "insert into tiers (organisation_id, type, nom, ncc, compte_id) values (%s, 'fournisseur', %s, %s, %s) returning id",
        (org, nom or "Fournisseur a identifier", ncc, compte_id),
    )
    return cur.fetchone()[0]


def traiter_document(conn, org: str, contenu: bytes, nom_fichier: str, lecteur: Lecteur) -> Resultat:
    """Lit une facture fournisseur, la controle, propose l'ecriture et la valide si la confiance suffit."""
    empreinte = hashlib.sha256(contenu).hexdigest()
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("select id from documents where organisation_id = %s and empreinte = %s", (org, empreinte))
        deja = cur.fetchone()
        if deja:
            return Resultat(statut="doublon", document_id=str(deja[0]))

        cur.execute(
            """insert into documents (organisation_id, chemin, type, empreinte, statut, televerse_par)
               values (%s, %s, 'facture_fournisseur', %s, 'en_lecture', auth.uid()) returning id""",
            (org, f"{org}/{empreinte[:16]}/{nom_fichier}", empreinte),
        )
        document_id = cur.fetchone()[0]

        cur.execute(
            "select nature, compte_charge, compte_tva, compte_fournisseur from correspondances_nature where organisation_id = %s",
            (org,),
        )
        correspondances = {r[0]: (r[1], r[2], r[3]) for r in cur.fetchall()}
        natures = tuple(correspondances)

        facture = lecteur.lire(contenu, nom_fichier, natures)

        cur.execute("select pays, seuil_validation_auto, current_date, separation_des_taches from organisations where id = %s", (org,))
        pays, seuil, aujourdhui, separation = cur.fetchone()
        jour = facture.date_facture or aujourdhui
        anomalies = controler(facture, _taux_tva(cur, pays, jour), natures)

        cle = cle_fournisseur(facture)

        # Meme fournisseur, meme numero de facture : doublon de saisie, meme si le fichier differe.
        if facture.numero and cle:
            cur.execute(
                """select 1 from extractions x
                   where x.organisation_id = %s and x.donnees->>'numero' = %s and x.donnees->>'cle_fournisseur' = %s""",
                (org, facture.numero, cle),
            )
            if cur.fetchone():
                anomalies.append(Anomalie("facture_deja_saisie", f"Facture {facture.numero} deja enregistree pour ce fournisseur", True))

        compte_appris = None
        if cle:
            cur.execute(
                """select c.numero from regles_imputation r join comptes c on c.id = r.compte_id
                   where r.organisation_id = %s and r.cle = %s""",
                (org, cle),
            )
            ligne = cur.fetchone()
            compte_appris = ligne[0] if ligne else None

        proposition = imputer(facture, anomalies, compte_appris, correspondances)

        donnees = facture.en_json() | {"cle_fournisseur": cle}
        ecriture_id = None
        statut = "a_reviser"
        ecriture_possible = facture.date_facture is not None and (facture.montant_ttc or 0) > 0 and len(proposition.lignes) >= 2

        if ecriture_possible:
            cur.execute("select id from journaux where organisation_id = %s and code = 'ACH'", (org,))
            journal_id = cur.fetchone()[0]
            cur.execute("select id from periodes where organisation_id = %s limit 1", (org,))
            periode_provisoire = cur.fetchone()[0]  # le declencheur rattache la bonne periode
            cur.execute(
                """insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, numero_piece, libelle, document_id, origine)
                   values (%s, %s, %s, %s, %s, %s, %s, 'ia') returning id""",
                (org, journal_id, periode_provisoire, facture.date_facture, facture.numero,
                 f"{facture.fournisseur or 'Fournisseur'} : {facture.libelle or facture.nature}", document_id),
            )
            ecriture_id = cur.fetchone()[0]
            compte_tiers = next(l.compte for l in proposition.lignes if l.avec_tiers)
            tiers_id = _tiers_fournisseur(cur, org, facture.fournisseur, facture.ncc, _compte(cur, org, compte_tiers))
            for l in proposition.lignes:
                cur.execute(
                    """insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, tiers_id, debit, credit)
                       values (%s, %s, %s, %s, %s, %s)""",
                    (org, ecriture_id, _compte(cur, org, l.compte), tiers_id if l.avec_tiers else None, l.debit, l.credit),
                )
            # Avec la separation des taches, rien ne se valide tout seul : une seconde personne revoit chaque piece.
            if proposition.confiance >= float(seuil) and not a_bloquante(anomalies) and not separation:
                cur.execute("update ecritures set statut = 'validee' where id = %s", (ecriture_id,))
                statut = "comptabilise"
                if compte_appris:
                    cur.execute(
                        "update regles_imputation set nb_utilisations = nb_utilisations + 1 where organisation_id = %s and cle = %s",
                        (org, cle),
                    )

        cur.execute(
            """insert into extractions (organisation_id, document_id, donnees, confiance, anomalies, modele, ecriture_id)
               values (%s, %s, %s, %s, %s, %s, %s)""",
            (org, document_id, json.dumps(donnees), proposition.confiance,
             json.dumps([asdict(x) for x in anomalies]), lecteur.nom_modele, ecriture_id),
        )
        cur.execute("update documents set statut = %s where id = %s", (statut, document_id))

    return Resultat(statut=statut, document_id=str(document_id), ecriture_id=str(ecriture_id) if ecriture_id else None,
                    confiance=proposition.confiance, anomalies=anomalies)


def corriger_et_valider(conn, org: str, ecriture_id: str, numero_compte: str | None = None) -> None:
    """Revision humaine : corrige au besoin le compte de charge, valide, et retient le choix pour ce fournisseur."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """select x.donnees->>'cle_fournisseur', l.id, c.numero
               from extractions x
               join lignes_ecriture l on l.ecriture_id = x.ecriture_id
               join comptes c on c.id = l.compte_id
               where x.ecriture_id = %s and x.organisation_id = %s and l.debit > 0 and c.numero not like '445%%'""",
            (ecriture_id, org),
        )
        ligne = cur.fetchone()
        if not ligne:
            raise ValueError("Ecriture introuvable ou sans ligne de charge")
        cle, ligne_id, compte_actuel = ligne
        retenu = numero_compte or compte_actuel
        compte_id = _compte(cur, org, retenu)
        if retenu != compte_actuel:
            cur.execute("update lignes_ecriture set compte_id = %s where id = %s", (compte_id, ligne_id))
        cur.execute("update ecritures set statut = 'validee' where id = %s", (ecriture_id,))
        cur.execute("update documents set statut = 'comptabilise' where id = (select document_id from ecritures where id = %s)", (ecriture_id,))
        if cle:
            cur.execute(
                """insert into regles_imputation (organisation_id, cle, compte_id, nb_utilisations)
                   values (%s, %s, %s, 1)
                   on conflict (organisation_id, cle)
                   do update set compte_id = excluded.compte_id, nb_utilisations = regles_imputation.nb_utilisations + 1, maj_le = now()""",
                (org, cle, compte_id),
            )
