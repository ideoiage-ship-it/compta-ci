"""Factures clients, avoirs, encaissements et balance agee.

L'emission d'une facture fait trois choses dans une seule transaction : elle attribue un numero sans trou,
elle fait certifier la facture, elle passe l'ecriture de vente. Si la certification echoue, rien n'est enregistre
et le numero n'est pas consomme.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Protocol

COMPTES_TRESORERIE = {"banque": "521", "caisse": "571", "mobile_money": "552"}


class Certificateur(Protocol):
    def certifier(self, facture: dict) -> dict: ...


class CertificateurSimule:
    """Remplace la plateforme FNE de la DGI pendant le developpement. Ne certifie rien de reel."""

    def certifier(self, facture: dict) -> dict:
        return {"numero_fne": f"SIMULATION-{facture['numero']}", "simulation": True}


class CertificateurFNE:
    """Connexion reelle a la plateforme FNE. A ecrire quand la DGI aura fourni l'acces et la documentation de son API."""

    def certifier(self, facture: dict) -> dict:
        raise NotImplementedError("Acces a l'API FNE non encore obtenu aupres de la DGI")


@dataclass
class LigneVente:
    designation: str
    quantite: float
    prix_unitaire: int
    compte_produit: str = "701"
    taux_tva: float | None = None  # None : taux normal en vigueur a la date de la facture


def _taux_normal(cur, org: str, jour: date) -> float:
    cur.execute(
        """select (r.parametres->>'taux')::float from regles_fiscales r join organisations o on o.pays = r.pays
           where o.id = %s and r.impot = 'TVA' and r.code = 'normal' and r.date_debut <= %s and (r.date_fin is null or r.date_fin >= %s)""",
        (org, jour, jour),
    )
    r = cur.fetchone()
    if not r:
        raise ValueError(f"Aucun taux de TVA en vigueur au {jour}")
    return r[0]


def _compte(cur, org: str, numero: str) -> str:
    cur.execute("select id from comptes where organisation_id = %s and numero = %s and actif", (org, numero))
    r = cur.fetchone()
    if not r:
        raise ValueError(f"Compte {numero} absent du plan de comptes")
    return r[0]


def _client(cur, org: str, nom: str, ncc: str | None) -> str:
    cur.execute("select id from tiers where organisation_id = %s and type = 'client' and lower(nom) = lower(%s)", (org, nom))
    r = cur.fetchone()
    if r:
        return r[0]
    cur.execute(
        "insert into tiers (organisation_id, type, nom, ncc, compte_id) values (%s, 'client', %s, %s, %s) returning id",
        (org, nom, ncc, _compte(cur, org, "411")),
    )
    return cur.fetchone()[0]


def creer_facture(conn, org: str, client: str, jour: date, lignes: list[LigneVente], delai_jours: int = 30, ncc: str | None = None) -> str:
    """Cree une facture en brouillon et calcule ses totaux. Rien n'est encore comptabilise."""
    if not lignes:
        raise ValueError("Une facture comporte au moins une ligne")
    with conn.transaction(), conn.cursor() as cur:
        normal = _taux_normal(cur, org, jour)
        cur.execute(
            "insert into factures (organisation_id, tiers_id, date_facture, echeance) values (%s, %s, %s, %s) returning id",
            (org, _client(cur, org, client, ncc), jour, jour + timedelta(days=delai_jours)),
        )
        fid = cur.fetchone()[0]
        ht = tva = 0
        for l in lignes:
            _compte(cur, org, l.compte_produit)
            taux = normal if l.taux_tva is None else l.taux_tva
            montant = round(l.quantite * l.prix_unitaire)
            taxe = round(montant * taux)
            ht, tva = ht + montant, tva + taxe
            cur.execute(
                """insert into lignes_facture (organisation_id, facture_id, designation, quantite, prix_unitaire, taux_tva, compte_produit, montant_ht, montant_tva)
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (org, fid, l.designation, l.quantite, l.prix_unitaire, taux, l.compte_produit, montant, taxe),
            )
        cur.execute("update factures set total_ht = %s, total_tva = %s, total_ttc = %s where id = %s", (ht, tva, ht + tva, fid))
    return str(fid)


def _passer_ecriture_vente(cur, org: str, fid: str, numero: str, jour: date, tiers: str, libelle: str, signe: int) -> str:
    """Ecriture de vente (signe 1) ou d'avoir (signe -1) : client au debit, produits et TVA au credit."""
    cur.execute("select compte_produit, sum(montant_ht)::bigint, sum(montant_tva)::bigint from lignes_facture where facture_id = %s group by 1 order by 1", (fid,))
    produits = cur.fetchall()
    ht, tva = sum(p[1] for p in produits), sum(p[2] for p in produits)
    cur.execute("select id from journaux where organisation_id = %s and code = 'VTE'", (org,))
    journal = cur.fetchone()[0]
    cur.execute("select id from periodes where organisation_id = %s limit 1", (org,))
    cur.execute(
        """insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, numero_piece, libelle, origine)
           values (%s, %s, %s, %s, %s, %s, 'module') returning id""",
        (org, journal, cur.fetchone()[0], jour, numero, libelle),
    )
    eid = cur.fetchone()[0]

    def ligne(compte: str, debit: int, credit: int, avec_tiers: bool = False) -> None:
        if signe < 0:
            debit, credit = credit, debit
        cur.execute(
            "insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, tiers_id, debit, credit) values (%s, %s, %s, %s, %s, %s)",
            (org, eid, _compte(cur, org, compte), tiers if avec_tiers else None, debit, credit),
        )

    ligne("411", ht + tva, 0, avec_tiers=True)
    for compte, montant, _ in produits:
        ligne(compte, 0, montant)
    if tva:
        ligne("4431", 0, tva)
    cur.execute("update ecritures set statut = 'validee' where id = %s", (eid,))
    return eid


def emettre_facture(conn, org: str, facture_id: str, certificateur: Certificateur) -> dict:
    """Numerote, fait certifier et comptabilise la facture. Tout ou rien."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """select f.statut, f.date_facture, f.tiers_id, f.total_ht, f.total_tva, f.total_ttc, f.est_avoir, t.nom, t.ncc
               from factures f join tiers t on t.id = f.tiers_id where f.id = %s and f.organisation_id = %s for update of f""",
            (facture_id, org),
        )
        f = cur.fetchone()
        if not f:
            raise ValueError("Facture introuvable")
        statut, jour, tiers, ht, tva, ttc, est_avoir, client, ncc = f
        if statut != "brouillon":
            raise ValueError("Cette facture est deja emise")
        if ttc <= 0:
            raise ValueError("Une facture a zero ne s'emet pas")

        prefixe = "AV" if est_avoir else "FAC"
        cur.execute("select prochain_numero(%s, %s)", (org, f"{prefixe}-{jour.year}"))
        numero = f"{prefixe}-{jour.year}-{cur.fetchone()[0]:04d}"

        reponse = certificateur.certifier({"numero": numero, "date": jour.isoformat(), "client": client, "ncc_client": ncc,
                                           "total_ht": ht, "total_tva": tva, "total_ttc": ttc, "avoir": est_avoir})
        eid = _passer_ecriture_vente(cur, org, facture_id, numero, jour, tiers,
                                     f"{'Avoir' if est_avoir else 'Facture'} {numero}, {client}", -1 if est_avoir else 1)
        cur.execute(
            "update factures set numero = %s, statut = 'emise', numero_fne = %s, reponse_fne = %s, ecriture_id = %s where id = %s",
            (numero, reponse.get("numero_fne"), json.dumps(reponse), eid, facture_id),
        )
    return {"numero": numero, "numero_fne": reponse.get("numero_fne"), "ecriture_id": str(eid)}


def creer_avoir(conn, org: str, facture_id: str, jour: date, certificateur: Certificateur) -> dict:
    """Avoir total sur une facture emise : c'est la seule facon de l'annuler."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("select statut, tiers_id, total_ht, total_tva, total_ttc, montant_regle, est_avoir from factures where id = %s and organisation_id = %s", (facture_id, org))
        f = cur.fetchone()
        if not f or f[0] == "brouillon" or f[6]:
            raise ValueError("Un avoir porte sur une facture emise")
        if f[5]:
            raise ValueError("Facture deja encaissee en partie : rembourser le client avant d'etablir l'avoir")
        cur.execute("select 1 from factures where facture_origine_id = %s", (facture_id,))
        if cur.fetchone():
            raise ValueError("Un avoir existe deja pour cette facture")
        cur.execute(
            """insert into factures (organisation_id, tiers_id, est_avoir, facture_origine_id, date_facture, echeance, total_ht, total_tva, total_ttc)
               values (%s, %s, true, %s, %s, %s, %s, %s, %s) returning id""",
            (org, f[1], facture_id, jour, jour, f[2], f[3], f[4]),
        )
        avoir = cur.fetchone()[0]
        cur.execute(
            """insert into lignes_facture (organisation_id, facture_id, designation, quantite, prix_unitaire, taux_tva, compte_produit, montant_ht, montant_tva)
               select organisation_id, %s, designation, quantite, prix_unitaire, taux_tva, compte_produit, montant_ht, montant_tva
               from lignes_facture where facture_id = %s""",
            (avoir, facture_id),
        )
    resultat = emettre_facture(conn, org, str(avoir), certificateur)
    with conn.transaction():
        # La facture d'origine et son avoir se compensent : toutes deux sont soldees.
        conn.execute("update factures set statut = 'payee', montant_regle = total_ttc where id = any(%s)", ([facture_id, str(avoir)],))
    return resultat


def encaisser(conn, org: str, facture_id: str, jour: date, montant: int, mode: str = "banque") -> dict:
    """Enregistre un reglement client, partiel ou total, et solde la facture quand elle est payee."""
    if mode not in COMPTES_TRESORERIE:
        raise ValueError(f"Mode de reglement inconnu : {mode}")
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "select statut, tiers_id, total_ttc, montant_regle, numero, est_avoir from factures where id = %s and organisation_id = %s for update",
            (facture_id, org),
        )
        f = cur.fetchone()
        if not f or f[0] != "emise" or f[5]:
            raise ValueError("Seule une facture emise et non soldee peut etre encaissee")
        reste = f[2] - f[3]
        if montant <= 0 or montant > reste:
            raise ValueError(f"Montant invalide : il reste {reste} F CFA a encaisser")

        journal_code = {"banque": "BQ1", "caisse": "CAI", "mobile_money": "MOB"}[mode]
        cur.execute("select id from journaux where organisation_id = %s and code = %s", (org, journal_code))
        journal = cur.fetchone()[0]
        cur.execute("select id from periodes where organisation_id = %s limit 1", (org,))
        cur.execute(
            """insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, numero_piece, libelle, origine)
               values (%s, %s, %s, %s, %s, %s, 'module') returning id""",
            (org, journal, cur.fetchone()[0], jour, f[4], f"Règlement de la facture {f[4]}"),
        )
        eid = cur.fetchone()[0]
        cur.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values (%s, %s, %s, %s, 0)",
                    (org, eid, _compte(cur, org, COMPTES_TRESORERIE[mode]), montant))
        cur.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, tiers_id, debit, credit) values (%s, %s, %s, %s, 0, %s)",
                    (org, eid, _compte(cur, org, "411"), f[1], montant))
        cur.execute("update ecritures set statut = 'validee' where id = %s", (eid,))
        cur.execute("select prochain_numero(%s, %s)", (org, f"REC-{jour.year}"))
        recu = f"REC-{jour.year}-{cur.fetchone()[0]:04d}"
        cur.execute("insert into reglements (organisation_id, facture_id, date_reglement, montant, mode, ecriture_id, numero) values (%s, %s, %s, %s, %s, %s, %s)",
                    (org, facture_id, jour, montant, mode, eid, recu))
        solde = montant == reste
        cur.execute("update factures set montant_regle = montant_regle + %s, statut = %s where id = %s",
                    (montant, "payee" if solde else "emise", facture_id))
        if solde:
            # Lettrage : la creance et ses reglements portent le meme code.
            cur.execute(
                """update lignes_ecriture l set lettrage = %s from ecritures e
                   where e.id = l.ecriture_id and e.organisation_id = %s and l.compte_id = %s and l.tiers_id = %s
                     and (e.numero_piece = %s or e.id in (select ecriture_id from factures where facture_origine_id = %s))""",
                (f[4], org, _compte(cur, org, "411"), f[1], f[4], facture_id),
            )
    return {"reste_a_encaisser": reste - montant, "soldee": solde}


def balance_agee(conn, org: str, jour: date) -> list[dict]:
    """Ce que chaque client doit encore, classe par anciennete du retard."""
    lignes = conn.execute(
        """select t.nom,
                  sum(case when f.echeance >= %(j)s then r end)::bigint,
                  sum(case when %(j)s - f.echeance between 1 and 30 then r end)::bigint,
                  sum(case when %(j)s - f.echeance between 31 and 60 then r end)::bigint,
                  sum(case when %(j)s - f.echeance between 61 and 90 then r end)::bigint,
                  sum(case when %(j)s - f.echeance > 90 then r end)::bigint,
                  sum(r)::bigint
           from (select *, total_ttc - montant_regle as r from factures) f join tiers t on t.id = f.tiers_id
           where f.organisation_id = %(o)s and f.statut = 'emise' and not f.est_avoir and f.date_facture <= %(j)s
           group by t.nom order by 7 desc""",
        {"o": org, "j": jour},
    ).fetchall()
    cles = ("client", "non_echu", "retard_1_30", "retard_31_60", "retard_61_90", "retard_plus_90", "total")
    return [dict(zip(cles, (r[0], *[x or 0 for x in r[1:]]))) for r in lignes]


def creer_avoir_partiel(conn, org: str, facture_id: str, jour: date, lignes: list[LigneVente], certificateur: Certificateur) -> dict:
    """Avoir partiel : retour d'une partie des marchandises, remise accordee apres coup, erreur de prix.

    L'avoir vient en deduction de ce que le client doit encore. Il ne peut pas depasser ce reste :
    au-dela, il faut d'abord rembourser le client. Plusieurs avoirs partiels peuvent se succeder.
    """
    if not lignes:
        raise ValueError("Un avoir comporte au moins une ligne")
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "select statut, tiers_id, total_ttc, montant_regle, est_avoir, numero from factures where id = %s and organisation_id = %s for update",
            (facture_id, org))
        f = cur.fetchone()
        if not f or f[0] != "emise" or f[4]:
            raise ValueError("Un avoir partiel porte sur une facture emise et non soldee")
        reste = f[2] - f[3]
        normal = _taux_normal(cur, org, jour)
        calculees = []
        for l in lignes:
            _compte(cur, org, l.compte_produit)
            taux = normal if l.taux_tva is None else l.taux_tva
            montant = round(l.quantite * l.prix_unitaire)
            calculees.append((l, taux, montant, round(montant * taux)))
        ht, tva = sum(c[2] for c in calculees), sum(c[3] for c in calculees)
        if ht + tva <= 0:
            raise ValueError("Un avoir a zero ne s'emet pas")
        if ht + tva > reste:
            raise ValueError(f"L'avoir depasse ce que le client doit encore ({reste} F CFA) : rembourser d'abord le trop-percu")
        cur.execute(
            """insert into factures (organisation_id, tiers_id, est_avoir, facture_origine_id, date_facture, echeance, total_ht, total_tva, total_ttc)
               values (%s, %s, true, %s, %s, %s, %s, %s, %s) returning id""",
            (org, f[1], facture_id, jour, jour, ht, tva, ht + tva))
        avoir = cur.fetchone()[0]
        for l, taux, montant, taxe in calculees:
            cur.execute(
                """insert into lignes_facture (organisation_id, facture_id, designation, quantite, prix_unitaire, taux_tva, compte_produit, montant_ht, montant_tva)
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (org, avoir, l.designation, l.quantite, l.prix_unitaire, taux, l.compte_produit, montant, taxe))
    resultat = emettre_facture(conn, org, str(avoir), certificateur)
    with conn.transaction(), conn.cursor() as cur:
        solde = ht + tva == reste
        cur.execute("update factures set statut = 'payee', montant_regle = total_ttc where id = %s", (avoir,))
        cur.execute("update factures set montant_regle = montant_regle + %s, statut = %s where id = %s",
                    (ht + tva, "payee" if solde else "emise", facture_id))
        if solde:
            # La facture, ses avoirs et ses reglements portent le meme code de lettrage.
            cur.execute(
                """update lignes_ecriture l set lettrage = %s from ecritures e
                   where e.id = l.ecriture_id and e.organisation_id = %s and l.compte_id = %s and l.tiers_id = %s
                     and (e.numero_piece = %s or e.id in (select ecriture_id from factures where facture_origine_id = %s))""",
                (f[5], org, _compte(cur, org, "411"), f[1], f[5], facture_id))
    return {**resultat, "montant": ht + tva, "reste_a_encaisser": reste - ht - tva, "soldee": solde}
