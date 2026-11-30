"""Creation d'entreprise : un dossier suit les demarches etape par etape, puis ouvre la comptabilite de la societe."""
from __future__ import annotations

import json
from datetime import date


def _modele(conn, pays: str, forme: str) -> tuple:
    r = conn.execute("select libelle, capital_minimum, associes_minimum, etapes, source from modeles_demarches where pays = %s and forme_juridique = %s",
                     (pays, forme)).fetchone()
    if not r:
        raise ValueError(f"Forme juridique {forme} non prise en charge pour ce pays")
    return r


def ouvrir_dossier(conn, denomination: str, forme: str, capital: int, associes: list[dict], secteur: str = "general",
                   objet_social: str | None = None, siege: str | None = None, pays: str = "CI") -> str:
    """Ouvre un dossier. associes : [{nom, apport}] ; la somme des apports doit egaler le capital."""
    _, minimum, nb_min, _, _ = _modele(conn, pays, forme)
    if capital < minimum:
        raise ValueError(f"Capital insuffisant pour une {forme} : {minimum} F CFA au minimum")
    if len(associes) < nb_min or any(a.get("apport", -1) < 0 or not a.get("nom") for a in associes) \
            or (capital and any(a["apport"] == 0 for a in associes)):
        raise ValueError("Chaque associe a un nom et un apport positif")
    if sum(a["apport"] for a in associes) != capital:
        raise ValueError("La somme des apports doit egaler le capital")
    if not conn.execute("select 1 from profils_sectoriels where code = %s", (secteur,)).fetchone():
        raise ValueError(f"Secteur inconnu : {secteur}")
    return str(conn.execute(
        """insert into dossiers_creation (pays, forme_juridique, denomination, objet_social, siege, secteur, capital, associes)
           values (%s, %s, %s, %s, %s, %s, %s, %s::jsonb) returning id""",
        (pays, forme, denomination, objet_social, siege, secteur, capital, json.dumps(associes))).fetchone()[0])


def avancement(conn, dossier: str) -> dict:
    """Etapes du dossier, avec les pieces a reunir pour la prochaine."""
    r = conn.execute("select pays, forme_juridique, denomination, etapes_faites, statut::text from dossiers_creation where id = %s", (dossier,)).fetchone()
    if not r:
        raise ValueError("Dossier introuvable")
    pays, forme, denomination, faites, statut = r
    etapes = _modele(conn, pays, forme)[3]
    liste = [{"code": e["code"], "libelle": e["libelle"], "organisme": e["organisme"], "pieces": e["pieces"], "faite_le": faites.get(e["code"])} for e in etapes]
    return {"denomination": denomination, "statut": statut, "etapes": liste,
            "prochaine": next((e for e in liste if not e["faite_le"]), None),
            "progression": round(sum(1 for e in liste if e["faite_le"]) / len(liste), 2)}


def valider_etape(conn, dossier: str, code: str, jour: date) -> dict:
    """Note une etape comme faite. Les etapes se suivent dans l'ordre : on ne depose pas un dossier sans statuts.
    Les dernieres demarches (annonce legale, banque, impots, CNPS) se poursuivent apres l'immatriculation."""
    etat = avancement(conn, dossier)
    if not etat["prochaine"] or etat["prochaine"]["code"] != code:
        attendu = etat["prochaine"]["libelle"] if etat["prochaine"] else "aucune"
        raise ValueError(f"Etape hors sequence. Prochaine etape attendue : {attendu}")
    conn.execute("update dossiers_creation set etapes_faites = etapes_faites || %s::jsonb where id = %s", (json.dumps({code: jour.isoformat()}), dossier))
    return avancement(conn, dossier)


def immatriculer(conn, dossier: str, rccm: str, ncc: str, jour: date, regime_fiscal: str = "reel_normal") -> dict:
    """Une fois la societe immatriculee : cree son espace comptable et passe l'ecriture de constitution du capital.

    Le capital est porte en banque et au compte de capital, apport par apport. Exige que le depot au guichet soit fait.
    """
    r = conn.execute(
        "select denomination, forme_juridique, capital, associes, etapes_faites, statut::text, secteur from dossiers_creation where id = %s for update",
        (dossier,)).fetchone()
    if not r:
        raise ValueError("Dossier introuvable")
    denomination, forme, capital, associes, faites, statut, secteur = r
    if statut != "en_cours":
        raise ValueError("Cette societe est deja immatriculee")
    if "guichet" not in faites:
        raise ValueError("Le depot du dossier au guichet unique n'est pas encore note comme fait")
    if not rccm.strip() or not ncc.strip():
        raise ValueError("Le numero de registre du commerce et le numero de compte contribuable sont obligatoires")
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("select creer_organisation(%s, %s, %s, %s, 'entreprise', %s, %s)",
                    (denomination, ncc.strip(), forme, regime_fiscal, date(jour.year, 1, 1), secteur))
        org = cur.fetchone()[0]
        eid = None
        if capital:
            cur.execute("select id from journaux where organisation_id = %s and code = 'BQ1'", (org,))
            journal = cur.fetchone()[0]
            cur.execute("select id from periodes where organisation_id = %s limit 1", (org,))
            cur.execute(
                """insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, numero_piece, libelle, origine)
                   values (%s, %s, %s, %s, %s, %s, 'module') returning id""",
                (org, journal, cur.fetchone()[0], jour, rccm.strip(), f"Constitution du capital de {denomination}"))
            eid = cur.fetchone()[0]
            compte = lambda n: cur.execute("select id from comptes where organisation_id = %s and numero = %s", (org, n)).fetchone()[0]
            cur.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, libelle, debit, credit) values (%s, %s, %s, %s, %s, 0)",
                        (org, eid, compte("521"), "Capital libere", capital))
            capital_compte = compte("104" if forme == "EI" else "101")
            for a in (a for a in associes if a["apport"]):
                cur.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, libelle, debit, credit) values (%s, %s, %s, %s, 0, %s)",
                            (org, eid, capital_compte, f"Apport de {a['nom']}", a["apport"]))
            cur.execute("update ecritures set statut = 'validee' where id = %s", (eid,))
        cur.execute("update dossiers_creation set statut = 'immatriculee', rccm = %s, ncc = %s, organisation_id = %s where id = %s",
                    (rccm.strip(), ncc.strip(), org, dossier))
    return {"organisation_id": str(org), "ecriture_id": str(eid) if eid else None}
