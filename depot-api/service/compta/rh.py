"""Ressources humaines : contrats, conges, absences et alertes. Les salaries sont ceux de la paie."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal


def jours_ouvrables(debut: date, fin: date) -> int:
    """Jours du lundi au samedi entre deux dates incluses. Les jours feries ne sont pas retires."""
    return sum(1 for n in range((fin - debut).days + 1) if (debut + timedelta(days=n)).weekday() != 6)


def _salarie(conn, org: str, matricule: str) -> tuple:
    r = conn.execute("select id, date_embauche, date_sortie from salaries where organisation_id = %s and matricule = %s", (org, matricule)).fetchone()
    if not r:
        raise ValueError(f"Salarie {matricule} introuvable")
    return r


def enregistrer_contrat(conn, org: str, matricule: str, type_: str, debut: date, fin: date | None = None, fin_essai: date | None = None) -> str:
    sid = _salarie(conn, org, matricule)[0]
    return str(conn.execute(
        "insert into contrats (organisation_id, salarie_id, type, date_debut, date_fin, fin_periode_essai) values (%s, %s, %s, %s, %s, %s) returning id",
        (org, sid, type_, debut, fin, fin_essai)).fetchone()[0])


def solde_conges(conn, org: str, matricule: str, jour: date) -> dict:
    """Conges annuels acquis depuis l'embauche, pris et restants a une date."""
    sid, embauche, sortie = _salarie(conn, org, matricule)
    par_mois = Decimal(str(conn.execute(
        """select r.parametres->>'jours_par_mois' from regles_fiscales r join organisations o on o.pays = r.pays
           where o.id = %s and r.impot = 'RH' and r.code = 'conges_payes' and r.date_debut <= %s order by r.date_debut desc limit 1""",
        (org, jour)).fetchone()[0]))
    terme = min(jour, sortie) if sortie else jour
    mois = max((terme.year - embauche.year) * 12 + terme.month - embauche.month - (terme.day < embauche.day), 0)
    acquis = par_mois * mois
    pris, en_attente = conn.execute(
        """select coalesce(sum(jours) filter (where statut = 'approuve'), 0), coalesce(sum(jours) filter (where statut = 'demande'), 0)
           from conges where salarie_id = %s and type = 'annuel' and date_debut <= %s""", (sid, jour)).fetchone()
    return {"mois_de_service": mois, "acquis": float(acquis), "pris": float(pris), "en_attente": float(en_attente), "restant": float(acquis - pris)}


def demander_conge(conn, org: str, matricule: str, type_: str, debut: date, fin: date, motif: str | None = None) -> str:
    """Enregistre une demande. Un conge annuel ne depasse pas le solde restant, demandes en attente comprises."""
    sid = _salarie(conn, org, matricule)[0]
    jours = jours_ouvrables(debut, fin)
    if jours == 0:
        raise ValueError("La periode ne contient aucun jour ouvrable")
    if type_ == "annuel":
        s = solde_conges(conn, org, matricule, debut)
        if jours > s["restant"] - s["en_attente"]:
            raise ValueError(f"Solde insuffisant : {s['restant'] - s['en_attente']:g} jour(s) disponibles, {jours} demandes")
    return str(conn.execute(
        "insert into conges (organisation_id, salarie_id, type, date_debut, date_fin, jours, motif) values (%s, %s, %s, %s, %s, %s, %s) returning id",
        (org, sid, type_, debut, fin, jours, motif)).fetchone()[0])


def decider_conge(conn, conge_id: str, approuve: bool) -> None:
    if not conn.execute("update conges set statut = %s where id = %s", ("approuve" if approuve else "refuse", conge_id)).rowcount:
        raise ValueError("Demande de conge introuvable")


def alertes_rh(conn, org: str, jour: date, horizon_jours: int = 30) -> list[dict]:
    """Echeances a ne pas manquer : fins de contrat et de periode d'essai, salaries sans numero CNPS ou sans contrat."""
    limite = jour + timedelta(days=horizon_jours)
    alertes = []
    for matricule, nom, type_, fin in conn.execute(
            """select s.matricule, s.nom, c.type::text, c.date_fin from contrats c join salaries s on s.id = c.salarie_id
               where c.organisation_id = %s and c.date_fin between %s and %s order by c.date_fin, s.matricule""", (org, jour, limite)):
        alertes.append({"code": "fin_de_contrat", "matricule": matricule, "echeance": fin, "message": f"Le contrat ({type_}) de {nom} se termine le {fin.strftime('%d/%m/%Y')}"})
    for matricule, nom, fin in conn.execute(
            """select s.matricule, s.nom, c.fin_periode_essai from contrats c join salaries s on s.id = c.salarie_id
               where c.organisation_id = %s and c.fin_periode_essai between %s and %s order by 3, 1""", (org, jour, limite)):
        alertes.append({"code": "fin_d_essai", "matricule": matricule, "echeance": fin, "message": f"La periode d'essai de {nom} se termine le {fin.strftime('%d/%m/%Y')}"})
    for matricule, nom, cnps, contrat in conn.execute(
            """select s.matricule, s.nom, s.numero_cnps, exists (select 1 from contrats c where c.salarie_id = s.id)
               from salaries s where s.organisation_id = %s and s.date_embauche <= %s and (s.date_sortie is null or s.date_sortie >= %s)
               order by s.matricule""", (org, jour, jour)):
        if not cnps:
            alertes.append({"code": "sans_numero_cnps", "matricule": matricule, "echeance": None, "message": f"{nom} n'a pas de numero CNPS"})
        if not contrat:
            alertes.append({"code": "sans_contrat", "matricule": matricule, "echeance": None, "message": f"Aucun contrat enregistre pour {nom}"})
    return alertes


def absences_du_mois(conn, org: str, mois: date) -> list[dict]:
    """Absences approuvees qui touchent le mois, avec les jours ouvrables tombant dans ce mois. Utile a la paie."""
    debut = mois.replace(day=1)
    fin = date(debut.year + (debut.month == 12), debut.month % 12 + 1, 1) - timedelta(days=1)
    lignes = conn.execute(
        """select s.matricule, s.nom, c.type::text, c.date_debut, c.date_fin from conges c join salaries s on s.id = c.salarie_id
           where c.organisation_id = %s and c.statut = 'approuve' and c.date_debut <= %s and c.date_fin >= %s
           order by s.matricule, c.date_debut""", (org, fin, debut)).fetchall()
    return [{"matricule": m, "nom": n, "type": t, "jours_dans_le_mois": jours_ouvrables(max(d, debut), min(f, fin))} for m, n, t, d, f in lignes]
