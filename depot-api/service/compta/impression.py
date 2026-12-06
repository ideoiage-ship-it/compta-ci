"""Apercu et impression : chaque document sort en une page HTML autonome, mise en page pour le format A4.

La meme page sert d'apercu a l'ecran et d'original a l'impression ; le navigateur l'enregistre aussi en PDF.
Chaque document porte l'en-tete de l'entreprise, sa periode, la date d'edition et, tant que l'exercice
n'est pas cloture, la mention "Provisoire". Les chiffres viennent des memes fonctions que les ecrans :
un document imprime ne peut pas differer de ce que l'application affiche.
"""
from __future__ import annotations

from datetime import date, timedelta
from html import escape

from . import audit, declarations, fiscalite, gestion, liasse, paie, pilotage, stocks
from .etats import balance

STYLE = """
@page { size: A4; margin: 14mm 12mm 18mm;
  @bottom-right { content: "Page " counter(page) " sur " counter(pages); font: 8pt "Segoe UI", Arial, sans-serif; color: #4a5362; } }
* { box-sizing: border-box; }
body { margin: 0; font: 10.5pt/1.4 "Segoe UI", "Helvetica Neue", Arial, sans-serif; color: #14181f; background: #eef0f4; }
.feuille { width: 210mm; min-height: 297mm; margin: 12px auto; padding: 14mm 12mm; background: #fff; box-shadow: 0 2px 14px rgba(20, 24, 31, .16); position: relative; }
.barre { position: sticky; top: 0; z-index: 2; display: flex; gap: 10px; justify-content: center; align-items: center; padding: 10px; background: #14181f; color: #fff; font-size: 10pt; }
.barre button { font: inherit; padding: 7px 16px; border: 0; border-radius: 6px; background: #2f55d4; color: #fff; cursor: pointer; }
header.entete { display: flex; justify-content: space-between; gap: 16px; border-bottom: 2px solid #14181f; padding-bottom: 8px; margin-bottom: 12px; }
header.entete .societe { font-weight: 700; font-size: 13pt; }
header.entete .meta { color: #4a5362; font-size: 9pt; }
header.entete .droite { text-align: right; }
header.entete .identite { display: flex; gap: 12px; align-items: center; }
header.entete img { max-height: 16mm; max-width: 40mm; object-fit: contain; }
.ecran { background: #fff7e6; border: 1px solid #f0c36d; color: #7a4b00; border-radius: 4px; padding: 6px 10px; font-size: 9pt; margin-bottom: 10px; }
.lettres { font-style: italic; margin: 6px 0 10px; }
.article { margin: 0 0 9px; font-size: 10.5pt; line-height: 1.5; } .article strong { display: block; }
h1 { font-size: 15pt; margin: 0 0 2px; letter-spacing: .01em; }
h2 { font-size: 11.5pt; margin: 16px 0 6px; break-after: avoid; }
.periode { color: #4a5362; margin: 0 0 12px; }
.provisoire { display: inline-block; border: 1.5px solid #b45309; color: #b45309; font-weight: 700; font-size: 8.5pt; letter-spacing: .08em; padding: 1px 7px; border-radius: 3px; text-transform: uppercase; }
table { width: 100%; border-collapse: collapse; margin: 6px 0 10px; font-size: 9.5pt; }
th { text-align: left; font-weight: 600; border-bottom: 1.5px solid #14181f; padding: 4px 6px; background: #f3f5f8; }
td { padding: 3px 6px; border-bottom: 1px solid #dfe3ea; vertical-align: top; }
.n { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.ref { width: 34px; color: #4a5362; font-size: 8.5pt; }
tr.total td { font-weight: 700; background: #f3f5f8; border-top: 1px solid #14181f; border-bottom: 1px solid #14181f; }
tr.rubrique td { font-weight: 700; background: #e9edf3; text-transform: uppercase; font-size: 8.5pt; letter-spacing: .04em; }
tr { break-inside: avoid; } thead { display: table-header-group; }
.saut { break-before: page; }
.livre table { table-layout: fixed; } .livre th:nth-child(1) { width: 19mm; } .livre th:nth-child(2) { width: 10mm; } .livre th:nth-child(3) { width: 30mm; }
.livre th:nth-child(n+5) { width: 25mm; } .livre td:nth-child(3) { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.serre td { padding: 2px 6px; font-size: 9pt; } .serre th { padding: 3px 6px; }
.cadre { border: 1px solid #c9cfd9; border-radius: 4px; padding: 8px 10px; }
.deux { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.grand { font-size: 14pt; font-weight: 700; }
.note { color: #4a5362; font-size: 8.5pt; margin-top: 8px; }
.signatures { display: grid; grid-template-columns: 1fr 1fr; gap: 30px; margin-top: 34px; font-size: 9.5pt; }
.signatures div { border-top: 1px solid #14181f; padding-top: 4px; min-height: 56px; }
.lettre p { margin: 0 0 10px; font-size: 11pt; line-height: 1.55; }
footer.pied { margin-top: 18px; padding-top: 6px; border-top: 1px solid #c9cfd9; color: #4a5362; font-size: 8pt; display: flex; justify-content: space-between; }
@media print {
  body { background: #fff; }
  .barre, .ecran, footer.pied { display: none; }
  .feuille { width: auto; min-height: 0; margin: 0; padding: 0; box-shadow: none; }
}
"""


def _fcfa(n) -> str:
    if n is None:
        return ""
    return f"{int(n):,}".replace(",", " ")


def _nombre(q) -> str:
    return f"{float(q):,.3f}".rstrip("0").rstrip(".").replace(",", " ").replace(".", ",")


def _jour(d: date | str | None) -> str:
    if d is None:
        return ""
    if isinstance(d, str):
        d = date.fromisoformat(d)
    return d.strftime("%d/%m/%Y")


def _societe(conn, org: str) -> dict:
    cles = ("raison_sociale", "ncc", "forme_juridique", "regime_fiscal", "adresse", "telephone", "email", "rccm",
            "signataire_nom", "signataire_qualite", "logo")
    r = conn.execute(f"select {', '.join(cles)} from organisations where id = %s", (org,)).fetchone()
    if not r:
        raise ValueError("Organisation introuvable")
    return dict(zip(cles, r))


UNITES = ["zéro", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix", "onze", "douze", "treize", "quatorze",
          "quinze", "seize", "dix-sept", "dix-huit", "dix-neuf"]
DIZAINES = {20: "vingt", 30: "trente", 40: "quarante", 50: "cinquante", 60: "soixante"}


def _moins_de_cent(n: int, pluriel: bool) -> str:
    if n < 20:
        return UNITES[n]
    if n < 70:
        dizaine, unite = n - n % 10, n % 10
        return DIZAINES[dizaine] + ("" if not unite else " et un" if unite == 1 else "-" + UNITES[unite])
    if n < 80:
        return "soixante et onze" if n == 71 else "soixante-" + UNITES[n - 60]
    if n == 80:
        return "quatre-vingts" if pluriel else "quatre-vingt"
    return "quatre-vingt-" + UNITES[n - 80]


def _moins_de_mille(n: int, pluriel: bool) -> str:
    """pluriel : vrai quand rien ne suit, ou quand suit un nom (million, milliard) ; faux devant mille."""
    centaines, reste = divmod(n, 100)
    if not centaines:
        return _moins_de_cent(reste, pluriel)
    cent = "cent" if centaines == 1 else UNITES[centaines] + (" cents" if not reste and pluriel else " cent")
    return cent + (" " + _moins_de_cent(reste, pluriel) if reste else "")


def en_lettres(n: int) -> str:
    """Un montant entier en toutes lettres, selon l'orthographe francaise traditionnelle."""
    if n < 0:
        return "moins " + en_lettres(-n)
    if n == 0:
        return UNITES[0]
    milliards, n = divmod(n, 1_000_000_000)
    millions, n = divmod(n, 1_000_000)
    milliers, unites = divmod(n, 1000)
    mots = []
    if milliards:
        mots.append(_moins_de_mille(milliards, True) + (" milliard" if milliards == 1 else " milliards"))
    if millions:
        mots.append(_moins_de_mille(millions, True) + (" million" if millions == 1 else " millions"))
    if milliers:
        mots.append("mille" if milliers == 1 else _moins_de_mille(milliers, False) + " mille")
    if unites:
        mots.append(_moins_de_mille(unites, True))
    return " ".join(mots)


def _somme_en_lettres(n: int) -> str:
    texte = en_lettres(n)
    # Devant un nom, million et milliard demandent "de" : deux millions de francs.
    lien = " de" if n % 1_000_000 == 0 and n else ""
    return f"{texte}{lien} francs CFA"


def _provisoire(conn, org: str, jour: date) -> bool:
    r = conn.execute("select statut::text from exercices where organisation_id = %s and %s between date_debut and date_fin", (org, jour)).fetchone()
    return not r or r[0] != "cloturee"


def _page(conn, org: str, titre: str, periode: str, corps: str, edite_le: date, provisoire: bool = False, reference: str = "") -> str:
    s = _societe(conn, org)
    identite = " · ".join(x for x in (s["forme_juridique"], f"NCC {s['ncc']}" if s["ncc"] else None, f"RCCM {s['rccm']}" if s["rccm"] else None) if x)
    coordonnees = " · ".join(x for x in (s["adresse"], s["telephone"], s["email"]) if x)
    logo = f'<img src="{s["logo"]}" alt="">' if s["logo"] else ""          # le format du logo est verifie par la base
    # Texte du pied de page imprime : place dans une regle CSS, donc debarrasse de tout caractere qui pourrait en sortir.
    pied = "".join(c for c in s["raison_sociale"] + " · " + titre if c not in '\\"<>{};\n\r')
    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(titre)} · {escape(s['raison_sociale'])}</title><style>{STYLE}
@page {{ @bottom-left {{ content: "{pied}"; font: 8pt "Segoe UI", Arial, sans-serif; color: #4a5362; }} }}</style></head>
<body><div class="barre"><span>Aperçu avant impression</span><button onclick="window.print()">Imprimer ou enregistrer en PDF</button></div>
<div class="feuille">
<header class="entete"><div class="identite">{logo}<div><div class="societe">{escape(s['raison_sociale'])}</div><div class="meta">{escape(identite)}</div>
{f'<div class="meta">{escape(coordonnees)}</div>' if coordonnees else ''}</div></div>
<div class="droite meta">{escape(reference)}{'<br>' if reference else ''}Édité le {_jour(edite_le)}</div></header>
<h1>{escape(titre)} {'<span class="provisoire">Provisoire</span>' if provisoire else ''}</h1>
<p class="periode">{escape(periode)}</p>
{corps}
<footer class="pied"><span>{escape(s['raison_sociale'])} · {escape(titre)}</span><span>Montants en francs CFA</span></footer>
</div></body></html>"""


def _signataire(s: dict) -> tuple[str, str]:
    return s["signataire_nom"] or "Le représentant légal", s["signataire_qualite"] or "représentant légal"


def _tableau(entetes: list[tuple[str, str]], lignes: list[tuple[str, list]]) -> str:
    """entetes : (libelle, classe css). lignes : (classe de la ligne, cellules deja mises en forme)."""
    tete = "".join(f'<th class="{c}">{escape(t)}</th>' for t, c in entetes)
    tete = f"<thead><tr>{tete}</tr></thead>" if any(t for t, _ in entetes) else ""
    corps = "".join(
        f'<tr class="{cl}">' + "".join(f'<td class="{entetes[i][1]}">{v}</td>' for i, v in enumerate(cellules)) + "</tr>"
        for cl, cellules in lignes)
    return f"<table>{tete}<tbody>{corps}</tbody></table>"


# --- Etats financiers ------------------------------------------------------------------------------------------------

def _corps_bilan(b: dict) -> str:
    n1 = any(l["net_n1"] is not None for l in b["actif"])
    entetes = [("Réf.", "ref"), ("Actif", ""), ("Brut", "n"), ("Amort. et dépréc.", "n"), ("Net", "n")] + ([("Net N-1", "n")] if n1 else [])
    actif = _tableau(entetes, [("total" if l["total"] else "", [l["ref"], escape(l["libelle"]), _fcfa(l["brut"] or None), _fcfa(l["amort"] or None),
                                                               _fcfa(l["net"] or None)] + ([_fcfa(l["net_n1"] or None)] if n1 else [])) for l in b["actif"]])
    entetes = [("Réf.", "ref"), ("Passif", ""), ("Montant", "n")] + ([("Montant N-1", "n")] if n1 else [])
    passif = _tableau(entetes, [("total" if l["total"] else "", [l["ref"], escape(l["libelle"]), _fcfa(l["montant"] or None)]
                                 + ([_fcfa(l["montant_n1"] or None)] if n1 else [])) for l in b["passif"]])
    return f'<div class="serre">{actif}</div><div class="saut serre">{passif}</div>'


def _corps_lignes(lignes: list[dict], intitule: str) -> str:
    n1 = any(l.get("montant_n1") is not None for l in lignes)
    entetes = [("Réf.", "ref"), (intitule, ""), ("Exercice", "n")] + ([("Exercice N-1", "n")] if n1 else [])
    return '<div class="serre">' + _tableau(entetes, [("total" if l["total"] else "", [l["ref"], escape(l["libelle"]), _fcfa(l["montant"] or None)]
                                                      + ([_fcfa(l.get("montant_n1") or None)] if n1 else [])) for l in lignes]) + "</div>"


def imprimer_bilan(conn, org: str, jour: date, edite_le: date | None = None) -> str:
    b = liasse.bilan_officiel(conn, org, jour)
    return _page(conn, org, "Bilan", f"Arrêté au {_jour(jour)} · Système comptable OHADA révisé, système normal", _corps_bilan(b),
                 edite_le or date.today(), _provisoire(conn, org, jour))


def imprimer_compte_de_resultat(conn, org: str, debut: date, fin: date, edite_le: date | None = None) -> str:
    cr = liasse.compte_de_resultat_officiel(conn, org, debut, fin)
    return _page(conn, org, "Compte de résultat", f"Du {_jour(debut)} au {_jour(fin)}", _corps_lignes(cr["lignes"], "Libellés"),
                 edite_le or date.today(), _provisoire(conn, org, fin))


def imprimer_tableau_des_flux(conn, org: str, jour: date, edite_le: date | None = None) -> str:
    t = liasse.tableau_des_flux(conn, org, jour)
    return _page(conn, org, "Tableau des flux de trésorerie", f"Du {_jour(t['debut'])} au {_jour(t['fin'])}", _corps_lignes(t["lignes"], "Libellés"),
                 edite_le or date.today(), _provisoire(conn, org, jour))


def imprimer_etats_financiers(conn, org: str, jour: date, edite_le: date | None = None) -> str:
    """Les trois etats annuels dans un seul document, un etat par page."""
    e = liasse.liasse(conn, org, jour)
    debut = e["compte_de_resultat"]["debut"]
    corps = ("<h2>Bilan</h2>" + _corps_bilan(e["bilan"])
             + '<h2 class="saut">Compte de résultat</h2>' + _corps_lignes(e["compte_de_resultat"]["lignes"], "Libellés")
             + '<h2 class="saut">Tableau des flux de trésorerie</h2>' + _corps_lignes(e["tableau_des_flux"]["lignes"], "Libellés")
             + '<div class="signatures"><div>Le dirigeant</div><div>L\'expert-comptable</div></div>')
    return _page(conn, org, "États financiers annuels", f"Exercice du {_jour(debut)} au {_jour(jour)} · Système comptable OHADA révisé",
                 corps, edite_le or date.today(), _provisoire(conn, org, jour))


# --- Comptabilite ----------------------------------------------------------------------------------------------------

def imprimer_balance(conn, org: str, debut: date, fin: date, edite_le: date | None = None) -> str:
    bal = balance(conn, org, debut, fin)
    lignes = [("", [l.compte, escape(l.libelle), _fcfa(l.debit), _fcfa(l.credit), _fcfa(max(l.solde, 0) or None), _fcfa(max(-l.solde, 0) or None)]) for l in bal]
    lignes.append(("total", ["", "Totaux", _fcfa(sum(l.debit for l in bal)), _fcfa(sum(l.credit for l in bal)),
                             _fcfa(sum(max(l.solde, 0) for l in bal)), _fcfa(sum(max(-l.solde, 0) for l in bal))]))
    corps = _tableau([("Compte", "ref"), ("Intitulé", ""), ("Mouvements débit", "n"), ("Mouvements crédit", "n"), ("Solde débiteur", "n"), ("Solde créditeur", "n")], lignes)
    return _page(conn, org, "Balance générale", f"Du {_jour(debut)} au {_jour(fin)} · Écritures validées", corps, edite_le or date.today(), _provisoire(conn, org, fin))


def imprimer_grand_livre(conn, org: str, debut: date, fin: date, compte: str | None = None, edite_le: date | None = None) -> str:
    """Grand livre de la periode, compte par compte, avec le solde progressif. compte : limiter a un compte ou a un prefixe."""
    lignes = conn.execute(
        """select c.numero, c.libelle, e.date_ecriture, j.code, coalesce(e.numero_piece, ''), coalesce(l.libelle, e.libelle), l.debit, l.credit
           from lignes_ecriture l join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
           join comptes c on c.id = l.compte_id join journaux j on j.id = e.journal_id
           where l.organisation_id = %s and e.date_ecriture between %s and %s and c.numero like %s
           order by c.numero, e.date_ecriture, e.rang, l.id""", (org, debut, fin, (compte or "") + "%")).fetchall()
    if not lignes:
        raise ValueError("Aucun mouvement sur cette période")
    corps, courant, solde, cellules = "", None, 0, []
    entetes = [("Date", "ref"), ("Jal", "ref"), ("Pièce", ""), ("Libellé", ""), ("Débit", "n"), ("Crédit", "n"), ("Solde", "n")]

    def fermer() -> str:
        td, tc = sum(x[0] for x in totaux), sum(x[1] for x in totaux)
        return _tableau(entetes, cellules + [("total", ["", "", "", "Total du compte", _fcfa(td), _fcfa(tc), _fcfa(td - tc)])])

    totaux: list[tuple[int, int]] = []
    for numero, libelle, jour, journal, piece, texte, debit, credit in lignes:
        if numero != courant:
            if courant is not None:
                corps += fermer()
            corps += f"<h2>{escape(numero)} · {escape(libelle)}</h2>"
            courant, solde, cellules, totaux = numero, 0, [], []
        solde += debit - credit
        totaux.append((debit, credit))
        cellules.append(("", [_jour(jour), escape(journal), escape(piece), escape(texte), _fcfa(debit or None), _fcfa(credit or None), _fcfa(solde)]))
    corps = f'<div class="livre">{corps}{fermer()}</div>'
    return _page(conn, org, "Grand livre", f"Du {_jour(debut)} au {_jour(fin)}" + (f" · Comptes {compte}" if compte else ""), corps,
                 edite_le or date.today(), _provisoire(conn, org, fin))


def imprimer_journal(conn, org: str, debut: date, fin: date, journal: str | None = None, edite_le: date | None = None) -> str:
    """Journal de la periode : chaque ecriture validee avec ses lignes, son rang et le debut de son sceau."""
    lignes = conn.execute(
        """select e.id, e.rang, e.date_ecriture, j.code, coalesce(e.numero_piece, ''), e.libelle, left(e.sceau, 10), c.numero, c.libelle, l.debit, l.credit
           from ecritures e join journaux j on j.id = e.journal_id join lignes_ecriture l on l.ecriture_id = e.id join comptes c on c.id = l.compte_id
           where e.organisation_id = %s and e.statut = 'validee' and e.date_ecriture between %s and %s and (%s::text is null or j.code = %s)
           order by e.date_ecriture, e.rang, l.credit, c.numero""", (org, debut, fin, journal, journal)).fetchall()
    if not lignes:
        raise ValueError("Aucune écriture sur cette période")
    cellules, courante, td, tc = [], None, 0, 0
    for eid, rang, jour, code, piece, libelle, sceau, compte, intitule, debit, credit in lignes:
        if eid != courante:
            cellules.append(("rubrique", [f"N° {rang}", _jour(jour), escape(code), escape(f"{piece} {libelle}".strip()), "", f"Sceau {escape(sceau or '')}"]))
            courante = eid
        cellules.append(("", ["", "", escape(compte), escape(intitule), _fcfa(debit or None), _fcfa(credit or None)]))
        td, tc = td + debit, tc + credit
    cellules.append(("total", ["", "", "", "Totaux du journal", _fcfa(td), _fcfa(tc)]))
    corps = _tableau([("Rang", "ref"), ("Date", "ref"), ("Compte", "ref"), ("Libellé", ""), ("Débit", "n"), ("Crédit", "n")], cellules)
    return _page(conn, org, "Journal" + (f" {journal}" if journal else " général"), f"Du {_jour(debut)} au {_jour(fin)}", corps,
                 edite_le or date.today(), _provisoire(conn, org, fin))


# --- Declarations ----------------------------------------------------------------------------------------------------

def imprimer_declaration_tva(conn, org: str, debut: date, fin: date, edite_le: date | None = None) -> str:
    f = fiscalite.formulaire_officiel(conn, org, "TVA", debut, fin)
    cellules, rubrique = [], None
    for l in f["lignes"]:
        if l["rubrique"] != rubrique:
            rubrique = l["rubrique"]
            cellules.append(("rubrique", ["", escape(rubrique), ""]))
        a_saisir = ' <span class="note">(à compléter si concerné)</span>' if l["mode"] == "saisie" else ""
        cellules.append(("total" if l["code"] in ("6.1", "6.2") else "", [l["code"], escape(l["libelle"]) + a_saisir, _fcfa(l["montant"])]))
    corps = (_tableau([("Ligne", "ref"), ("Désignation", ""), ("Montant", "n")], cellules)
             + f'<p class="note">Modèle : {escape(f["libelle"])}, {escape(f["administration"])}, version {escape(f["version"])}. '
               "État préparatoire : la déclaration se dépose sur le portail de l'administration, après vérification de la version du formulaire en vigueur.</p>"
             + '<div class="signatures"><div>Préparé par</div><div>Vérifié par</div></div>')
    return _page(conn, org, "Déclaration de TVA", f"Période du {_jour(debut)} au {_jour(fin)}", corps, edite_le or date.today())


def imprimer_etat_cnps(conn, org: str, mois: date, edite_le: date | None = None) -> str:
    e = paie.etat_cnps(conn, org, mois)
    salaries = _tableau([("Matricule", "ref"), ("Nom", ""), ("N° CNPS", ""), ("Salaire brut", "n"), ("Base retraite", "n")],
                        [("", [escape(s["matricule"]), escape(s["nom"]), escape(s["numero_cnps"] or "Absent"), _fcfa(s["brut"]), _fcfa(s["base_retraite"])]) for s in e["salaries"]])
    noms = {"retraite": "Régime de retraite (parts salariale et patronale)", "prestations_familiales": "Prestations familiales",
            "maternite": "Assurance maternité", "accidents_du_travail": "Accidents du travail et maladies professionnelles"}
    cotisations = _tableau([("Branche", ""), ("Cotisation", "n")],
                           [("", [noms[b], _fcfa(v)]) for b, v in e["cotisations"].items()]
                           + [("total", ["Total CNPS", _fcfa(e["total_cnps"])]), ("", ["Couverture maladie universelle", _fcfa(e["cmu"])]),
                              ("total", ["Total à verser", _fcfa(e["total_cnps"] + e["cmu"])])])
    alerte = f'<p class="note">Salariés sans numéro CNPS : {escape(", ".join(e["sans_numero_cnps"]))}.</p>' if e["sans_numero_cnps"] else ""
    corps = f"<h2>Cotisations du mois</h2>{cotisations}<h2>Salariés déclarés ({e['effectif']})</h2>{salaries}{alerte}" \
            '<p class="note">État préparatoire de la déclaration mensuelle. Il ne remplace pas le formulaire de la CNPS.</p>'
    return _page(conn, org, "Cotisations sociales CNPS", f"Mois de {mois.strftime('%m/%Y')}", corps, edite_le or date.today())


def imprimer_etat_its(conn, org: str, mois: date, edite_le: date | None = None) -> str:
    e = paie.etat_its(conn, org, mois)
    corps = _tableau([("Désignation", ""), ("Montant", "n")], [
        ("", ["Nombre de salariés", str(e["effectif"])]), ("", ["Base imposable", _fcfa(e["base_imposable"])]),
        ("", ["Impôt sur les traitements et salaires retenu", _fcfa(e["its_retenu"])]),
        ("", ["Contribution à la charge de l'employeur", _fcfa(e["contribution_employeur"])]),
        ("", ["Taxe d'apprentissage", _fcfa(e["taxe_apprentissage"])]),
        ("", ["Taxe de formation professionnelle continue", _fcfa(e["formation_continue"])]),
        ("total", ["Total à verser", _fcfa(e["total_a_verser"])])]) \
        + '<p class="note">État préparatoire de la déclaration des impôts sur salaires, à reporter sur le portail e-impôts.</p>'
    return _page(conn, org, "Impôts sur les salaires", f"Mois de {mois.strftime('%m/%Y')}", corps, edite_le or date.today())


# --- Paie ------------------------------------------------------------------------------------------------------------

def imprimer_bulletin(conn, org: str, matricule: str, mois: date, edite_le: date | None = None) -> str:
    mois = mois.replace(day=1)
    r = conn.execute(
        """select s.nom, s.matricule, s.numero_cnps, s.emploi, s.date_embauche, s.parts, b.brut_imposable, b.indemnites_non_imposables, b.its,
                  b.cnps_salarie, b.cmu_salarie, b.net_a_payer, b.cnps_employeur, b.cmu_employeur, b.taxes_employeur, b.detail
           from bulletins b join salaries s on s.id = b.salarie_id
           where b.organisation_id = %s and s.matricule = %s and b.mois = %s""", (org, matricule, mois)).fetchone()
    if not r:
        raise ValueError(f"Aucun bulletin pour {matricule} en {mois.strftime('%m/%Y')}")
    nom, mat, cnps, emploi, embauche, parts, brut, indemnites, its, cnps_s, cmu_s, net, cnps_e, cmu_e, taxes, detail = r
    fin = date(mois.year + (mois.month == 12), mois.month % 12 + 1, 1) - timedelta(days=1)
    identite = f"""<div class="deux"><div class="cadre"><strong>{escape(nom)}</strong><br>Matricule {escape(mat)}<br>{escape(emploi or '')}</div>
        <div class="cadre">N° CNPS : {escape(cnps or 'non renseigné')}<br>Entré(e) le {_jour(embauche)}<br>Parts fiscales : {float(parts):g}</div></div>"""
    lignes = [("", ["Salaire brut imposable", _fcfa(brut), "", ""]),
              ("", ["Indemnités non imposables", _fcfa(indemnites or None), "", ""]),
              ("total", ["Total brut", _fcfa(brut + indemnites), "", ""]),
              ("", ["Impôt sur les traitements et salaires", "", _fcfa(its), ""]),
              ("", ["dont réduction pour charges de famille", "", f"- {_fcfa(detail['reduction_famille'])}" if detail["reduction_famille"] else "", ""]),
              ("", ["CNPS, régime de retraite", "", _fcfa(cnps_s), _fcfa(detail["cnps_employeur"]["retraite"])]),
              ("", ["CNPS, prestations familiales et maternité", "", "", _fcfa(detail["cnps_employeur"]["prestations_familiales"] + detail["cnps_employeur"]["maternite"])]),
              ("", ["CNPS, accidents du travail", "", "", _fcfa(detail["cnps_employeur"]["accidents_du_travail"])]),
              ("", ["Couverture maladie universelle", "", _fcfa(cmu_s), _fcfa(cmu_e)]),
              ("", ["Taxes sur salaires", "", "", _fcfa(taxes)]),
              ("total", ["Total des retenues et des charges", "", _fcfa(its + cnps_s + cmu_s), _fcfa(cnps_e + cmu_e + taxes)])]
    corps = identite + _tableau([("Rubrique", ""), ("Gains", "n"), ("Retenues du salarié", "n"), ("Charges de l'employeur", "n")], lignes) \
        + f'<div class="deux"><div class="cadre">Net à payer<div class="grand">{_fcfa(net)} F CFA</div></div>' \
          f'<div class="cadre">Coût total pour l\'employeur<div class="grand">{_fcfa(detail["cout_total"])} F CFA</div></div></div>' \
        + '<p class="note">Bulletin à conserver sans limitation de durée.</p><div class="signatures"><div>L\'employeur</div><div>Le salarié</div></div>'
    return _page(conn, org, "Bulletin de paie", f"Période du {_jour(mois)} au {_jour(fin)}", corps, edite_le or date.today(), reference=f"Matricule {mat}")


def imprimer_livre_de_paie(conn, org: str, mois: date, edite_le: date | None = None) -> str:
    livre = paie.livre_de_paie(conn, org, mois)
    if not livre:
        raise ValueError("Aucun bulletin ce mois")
    colonnes = ("brut_imposable", "indemnites", "its", "cnps_salarie", "cmu_salarie", "net_a_payer", "cnps_employeur", "cmu_employeur", "taxes_employeur")
    lignes = [("", [escape(l["matricule"]), escape(l["nom"])] + [_fcfa(l[c]) for c in colonnes]) for l in livre]
    lignes.append(("total", ["", "Totaux"] + [_fcfa(sum(l[c] for l in livre)) for c in colonnes]))
    entetes = [("Mat.", "ref"), ("Nom", ""), ("Brut", "n"), ("Indemn.", "n"), ("ITS", "n"), ("CNPS sal.", "n"), ("CMU sal.", "n"), ("Net", "n"),
               ("CNPS empl.", "n"), ("CMU empl.", "n"), ("Taxes", "n")]
    return _page(conn, org, "Livre de paie", f"Mois de {mois.strftime('%m/%Y')}", _tableau(entetes, lignes), edite_le or date.today())


# --- Ventes, stocks, audit -------------------------------------------------------------------------------------------

def imprimer_facture(conn, org: str, facture_id: str, edite_le: date | None = None) -> str:
    f = conn.execute(
        """select f.numero, f.est_avoir, f.date_facture, f.echeance, f.statut::text, f.total_ht, f.total_tva, f.total_ttc, f.montant_regle, f.numero_fne,
                  t.nom, t.ncc, o.numero
           from factures f join tiers t on t.id = f.tiers_id left join factures o on o.id = f.facture_origine_id
           where f.id = %s and f.organisation_id = %s""", (facture_id, org)).fetchone()
    if not f:
        raise ValueError("Facture introuvable")
    numero, avoir, jour, echeance, statut, ht, tva, ttc, regle, fne, client, ncc, origine = f
    lignes = conn.execute("select designation, quantite, prix_unitaire, taux_tva, montant_ht from lignes_facture where facture_id = %s order by id", (facture_id,)).fetchall()
    titre = ("Avoir" if avoir else "Facture") + (f" {numero}" if numero else " (brouillon)")
    tete = f"""<div class="deux"><div class="cadre"><span class="note">Client</span><br><strong>{escape(client)}</strong>{'<br>NCC ' + escape(ncc) if ncc else ''}</div>
        <div class="cadre">Date : {_jour(jour)}<br>{'Sur la facture ' + escape(origine or '') if avoir else 'Échéance : ' + _jour(echeance)}<br>
        {'Numéro de certification : ' + escape(fne) if fne else 'Non certifiée'}</div></div>"""
    detail = _tableau([("Désignation", ""), ("Quantité", "n"), ("Prix unitaire", "n"), ("TVA", "n"), ("Montant HT", "n")],
                      [("", [escape(d), _nombre(q), _fcfa(pu), f"{float(t) * 100:g} %", _fcfa(m)]) for d, q, pu, t, m in lignes])
    totaux = _tableau([("", ""), ("", "n")], [("", ["Total hors taxes", _fcfa(ht)]), ("", ["TVA", _fcfa(tva)]), ("total", ["Total toutes taxes comprises", _fcfa(ttc)])]
                      + ([("", ["Déjà réglé ou imputé", _fcfa(regle)]), ("total", ["Reste à payer", _fcfa(ttc - regle)])] if regle and not avoir else []))
    mention = '<p class="note">Document non valable comme facture tant qu\'il n\'est pas émis et certifié.</p>' if statut == "brouillon" else ""
    mention += f'<p class="lettres">{"Arrêté le présent avoir" if avoir else "Arrêtée la présente facture"} à la somme de {escape(_somme_en_lettres(ttc))}.</p>'
    return _page(conn, org, titre, "Montants en francs CFA", tete + detail + totaux + mention, edite_le or date.today(),
                 provisoire=statut == "brouillon", reference=numero or "")


def imprimer_etat_du_stock(conn, org: str, edite_le: date | None = None) -> str:
    etat = stocks.etat_du_stock(conn, org)
    if not etat:
        raise ValueError("Aucun article en stock")
    lignes = [("", [escape(a["code"]), escape(a["libelle"]), escape(a["unite"]), _nombre(a["quantite"]), _fcfa(a["cout_moyen"]), _fcfa(a["valeur"]),
                    "À commander" if a["a_reapprovisionner"] else ""]) for a in etat]
    lignes.append(("total", ["", "Valeur totale du stock", "", "", "", _fcfa(sum(a["valeur"] for a in etat)), ""]))
    corps = _tableau([("Code", "ref"), ("Article", ""), ("Unité", ""), ("Quantité", "n"), ("Coût moyen", "n"), ("Valeur", "n"), ("Alerte", "")], lignes) \
        + '<p class="note">Valorisation au coût moyen pondéré.</p>'
    jour = edite_le or date.today()
    return _page(conn, org, "État du stock", f"Situation au {_jour(jour)}", corps, jour)


def imprimer_feuille_d_inventaire(conn, org: str, inventaire: str, edite_le: date | None = None) -> str:
    """Feuille de comptage a imprimer : les quantites theoriques n'y figurent pas, pour un comptage a l'aveugle."""
    r = conn.execute("select libelle, date_inventaire from inventaires where id = %s and organisation_id = %s", (inventaire, org)).fetchone()
    if not r:
        raise ValueError("Inventaire introuvable")
    lignes = conn.execute(
        """select a.code, a.libelle, a.unite from lignes_inventaire li join articles a on a.id = li.article_id
           where li.inventaire_id = %s order by a.code""", (inventaire,)).fetchall()
    corps = _tableau([("Code", "ref"), ("Article", ""), ("Unité", ""), ("Quantité comptée", "n"), ("Observation", "")],
                     [("", [escape(c), escape(l), escape(u), "&nbsp;", "&nbsp;"]) for c, l, u in lignes]) \
        + '<div class="signatures"><div>Compté par</div><div>Contrôlé par</div></div>'
    return _page(conn, org, "Feuille d'inventaire", f"{r[0]} · {_jour(r[1])}", corps, edite_le or date.today())


def imprimer_lettre_de_confirmation(conn, org: str, tiers: str, arrete: date, edite_le: date | None = None) -> str:
    texte = audit.lettre_de_confirmation(conn, org, tiers, arrete)
    paragraphes = [p for p in texte.split("\n\n")[1:] if p.strip()]          # la premiere ligne reprend la raison sociale, deja en en-tete
    corps = '<div class="lettre">' + "".join(f"<p>{escape(p)}</p>" for p in paragraphes) + "</div>" \
        + '<div class="signatures"><div>Pour la société</div><div>Réponse du destinataire : solde confirmé ou solde constaté</div></div>'
    return _page(conn, org, "Demande de confirmation de solde", f"Situation au {_jour(arrete)}", corps, edite_le or date.today())


def imprimer_balance_agee(conn, org: str, jour: date, edite_le: date | None = None) -> str:
    from .ventes import balance_agee
    lignes = balance_agee(conn, org, jour)
    if not lignes:
        raise ValueError("Aucune créance client à cette date")
    colonnes = [c for c in lignes[0] if c != "client"]
    noms = {"non_echu": "Non échu", "retard_1_30": "1 à 30 jours", "retard_31_60": "31 à 60 jours", "retard_61_90": "61 à 90 jours", "retard_plus_90": "Plus de 90 jours", "total": "Total"}
    cellules = [("", [escape(l["client"])] + [_fcfa(l[c] or None) for c in colonnes]) for l in lignes]
    cellules.append(("total", ["Totaux"] + [_fcfa(sum(l[c] or 0 for l in lignes)) for c in colonnes]))
    corps = _tableau([("Client", "")] + [(noms.get(c, c.replace("_", " ")), "n") for c in colonnes], cellules)
    return _page(conn, org, "Balance âgée des clients", f"Situation au {_jour(jour)}", corps, edite_le or date.today())


def imprimer_recu(conn, org: str, numero: str, edite_le: date | None = None) -> str:
    """Recu remis au client pour un reglement encaisse."""
    r = conn.execute(
        """select r.numero, r.date_reglement, r.montant, r.mode, f.numero, f.total_ttc, t.nom,
                  f.total_ttc - (select coalesce(sum(x.montant), 0) from reglements x where x.facture_id = f.id and x.cree_le <= r.cree_le)
                              - (select coalesce(sum(a.total_ttc), 0) from factures a where a.facture_origine_id = f.id and a.statut <> 'brouillon' and a.date_facture <= r.date_reglement)
           from reglements r join factures f on f.id = r.facture_id join tiers t on t.id = f.tiers_id
           where r.organisation_id = %s and r.numero = %s""", (org, numero)).fetchone()
    if not r:
        raise ValueError(f"Reçu {numero} introuvable")
    num, jour, montant, mode, facture, ttc, client, reste = r
    modes = {"banque": "virement ou chèque", "caisse": "espèces", "mobile_money": "monnaie électronique"}
    corps = f"""<div class="deux"><div class="cadre"><span class="note">Reçu de</span><br><strong>{escape(client)}</strong></div>
        <div class="cadre">Date : {_jour(jour)}<br>Mode de règlement : {escape(modes.get(mode, mode))}</div></div>
        <div class="cadre" style="margin-top:12px">La somme de<div class="grand">{_fcfa(montant)} F CFA</div><div class="lettres">{escape(_somme_en_lettres(montant)[:1].upper() + _somme_en_lettres(montant)[1:])}.</div></div>""" \
        + _tableau([("", ""), ("", "n")], [("", [f"En règlement de la facture {escape(facture)}", _fcfa(ttc)]), ("", ["Montant de ce règlement", _fcfa(montant)]),
                                         ("total", ["Reste dû sur cette facture après ce règlement", _fcfa(max(reste, 0))])]) \
        + '<div class="signatures"><div>Le client</div><div>Pour la société, le caissier</div></div>'
    return _page(conn, org, f"Reçu de règlement {num}", "Montants en francs CFA", corps, edite_le or date.today(), reference=num)


def imprimer_fiche_de_stock(conn, org: str, code_article: str, edite_le: date | None = None) -> str:
    a = conn.execute("select id, libelle, unite, quantite, valeur from articles where organisation_id = %s and code = %s", (org, code_article)).fetchone()
    if not a:
        raise ValueError(f"Article {code_article} introuvable")
    noms = {"entree": "Entrée", "sortie": "Sortie", "ajustement": "Ajustement d'inventaire"}
    lignes = [("", [_jour(m["date"]), noms[m["type"]], escape(m["reference"] or ""), _nombre(m["quantite"]) if m["quantite"] > 0 else "",
                    _nombre(-m["quantite"]) if m["quantite"] < 0 else "", _fcfa(m["valeur"]), _nombre(m["stock"]), _fcfa(m["valeur_stock"])])
              for m in stocks.fiche_de_stock(conn, a[0])]
    if not lignes:
        raise ValueError("Aucun mouvement sur cet article")
    lignes.append(("total", ["", "Stock actuel", "", "", "", "", _nombre(a[3]), _fcfa(a[4])]))
    corps = _tableau([("Date", "ref"), ("Mouvement", ""), ("Référence", ""), ("Entrée", "n"), ("Sortie", "n"), ("Valeur", "n"), ("Stock", "n"), ("Valeur du stock", "n")], lignes) \
        + f'<p class="note">Unité : {escape(a[2])}. Coût moyen pondéré actuel : {_fcfa(round(a[4] / a[3]) if a[3] else 0)} F CFA.</p>'
    return _page(conn, org, "Fiche de stock", f"{code_article} · {a[1]}", corps, edite_le or date.today(), reference=code_article)


def _salarie(conn, org: str, matricule: str) -> dict:
    cles = ("id", "nom", "matricule", "emploi", "numero_cnps", "date_embauche", "date_sortie", "salaire_base", "indemnite_transport")
    r = conn.execute(f"select {', '.join(cles)} from salaries where organisation_id = %s and matricule = %s", (org, matricule)).fetchone()
    if not r:
        raise ValueError(f"Salarié {matricule} introuvable")
    return dict(zip(cles, r))


def imprimer_attestation_de_travail(conn, org: str, matricule: str, edite_le: date | None = None) -> str:
    """Attestation de travail pour un salarie present, certificat de travail pour un salarie sorti."""
    soc, sal, jour = _societe(conn, org), _salarie(conn, org, matricule), edite_le or date.today()
    nom, qualite = _signataire(soc)
    parti = sal["date_sortie"] is not None and sal["date_sortie"] < jour
    emploi = f" en qualité de {sal['emploi']}" if sal["emploi"] else ""
    if parti:
        fait = f"a été employé(e) dans notre société du {_jour(sal['date_embauche'])} au {_jour(sal['date_sortie'])}{emploi}, et qu'il ou elle nous quitte libre de tout engagement"
    else:
        fait = f"est employé(e) dans notre société depuis le {_jour(sal['date_embauche'])}{emploi}"
    corps = f"""<div class="lettre"><p>Je soussigné(e), {escape(nom)}, {escape(qualite)} de la société {escape(soc['raison_sociale'])}, atteste que
        <strong>{escape(sal['nom'])}</strong>, matricule {escape(sal['matricule'])}{', immatriculé(e) à la CNPS sous le numéro ' + escape(sal['numero_cnps']) if sal['numero_cnps'] else ''}, {escape(fait)}.</p>
        <p>La présente attestation est délivrée à l'intéressé(e) pour servir et valoir ce que de droit.</p></div>
        <div class="signatures"><div></div><div>Fait le {_jour(jour)}<br>{escape(nom)}</div></div>"""
    return _page(conn, org, "Certificat de travail" if parti else "Attestation de travail", f"Matricule {sal['matricule']}", corps, jour)


def imprimer_attestation_de_salaire(conn, org: str, matricule: str, nombre_de_mois: int = 3, edite_le: date | None = None) -> str:
    """Attestation de salaire appuyee sur les derniers bulletins comptabilises, pour une banque ou un bailleur."""
    soc, sal, jour = _societe(conn, org), _salarie(conn, org, matricule), edite_le or date.today()
    nom, qualite = _signataire(soc)
    bulletins = conn.execute(
        """select mois, brut_imposable + indemnites_non_imposables, its + cnps_salarie + cmu_salarie, net_a_payer from bulletins
           where salarie_id = %s and statut = 'comptabilise' and mois <= %s order by mois desc limit %s""", (sal["id"], jour, nombre_de_mois)).fetchall()
    if not bulletins:
        raise ValueError(f"Aucun bulletin comptabilisé pour {matricule}")
    bulletins.reverse()
    moyenne = round(sum(b[3] for b in bulletins) / len(bulletins))
    lignes = [("", [b[0].strftime("%m/%Y"), _fcfa(b[1]), _fcfa(b[2]), _fcfa(b[3])]) for b in bulletins]
    lignes.append(("total", ["Net mensuel moyen", "", "", _fcfa(moyenne)]))
    corps = f"""<div class="lettre"><p>Je soussigné(e), {escape(nom)}, {escape(qualite)} de la société {escape(soc['raison_sociale'])}, atteste que
        <strong>{escape(sal['nom'])}</strong>, matricule {escape(sal['matricule'])}, employé(e) depuis le {_jour(sal['date_embauche'])}{' en qualité de ' + escape(sal['emploi']) if sal['emploi'] else ''},
        a perçu les rémunérations suivantes :</p></div>""" \
        + _tableau([("Mois", ""), ("Salaire brut", "n"), ("Retenues", "n"), ("Net payé", "n")], lignes) \
        + f"""<div class="lettre"><p>Soit un salaire net mensuel moyen de {escape(_somme_en_lettres(moyenne))}.</p>
        <p>La présente attestation est délivrée à l'intéressé(e) pour servir et valoir ce que de droit.</p></div>
        <div class="signatures"><div></div><div>Fait le {_jour(jour)}<br>{escape(nom)}</div></div>"""
    return _page(conn, org, "Attestation de salaire", f"Matricule {sal['matricule']}", corps, jour)


def imprimer_contrat_de_travail(conn, org: str, matricule: str, edite_le: date | None = None) -> str:
    """Trame de contrat de travail remplie avec les donnees du salarie et de son dernier contrat enregistre.

    C'est un modele de depart : les clauses doivent etre adaptees au poste et relues avant signature.
    """
    soc, sal, jour = _societe(conn, org), _salarie(conn, org, matricule), edite_le or date.today()
    c = conn.execute("select type::text, date_debut, date_fin, fin_periode_essai from contrats where salarie_id = %s order by date_debut desc limit 1", (sal["id"],)).fetchone()
    if not c:
        raise ValueError(f"Aucun contrat enregistré pour {matricule}")
    type_, debut, fin, essai = c
    nom, qualite = _signataire(soc)
    titres = {"cdi": "Contrat de travail à durée indéterminée", "cdd": "Contrat de travail à durée déterminée", "stage": "Convention de stage", "journalier": "Contrat de travail journalier"}
    duree = "Le présent contrat est conclu pour une durée indéterminée." if type_ == "cdi" else \
        f"Le présent contrat est conclu pour une durée déterminée. Il prend fin le {_jour(fin)}, sans qu'il soit besoin de préavis."
    articles = [
        ("Engagement", f"{soc['raison_sociale']} engage {sal['nom']} à compter du {_jour(debut)}{' en qualité de ' + sal['emploi'] if sal['emploi'] else ''}."),
        ("Durée", duree),
        ("Période d'essai", f"Le contrat comporte une période d'essai qui prend fin le {_jour(essai)}. Pendant cette période, chaque partie peut y mettre fin dans les conditions prévues par la réglementation."
         if essai else "Le contrat ne comporte pas de période d'essai."),
        ("Rémunération", f"Le salaire mensuel brut est fixé à {_fcfa(sal['salaire_base'])} F CFA ({_somme_en_lettres(sal['salaire_base'])})"
         + (f", auquel s'ajoute une indemnité de transport de {_fcfa(sal['indemnite_transport'])} F CFA" if sal["indemnite_transport"] else "")
         + ". Il est payé à la fin de chaque mois, après les retenues légales."),
        ("Lieu et horaires de travail", f"Le travail s'exerce {'à ' + soc['adresse'] if soc['adresse'] else 'au siège de la société'}, selon les horaires en vigueur dans l'entreprise."),
        ("Congés et protection sociale", "Le salarié bénéficie des congés payés prévus par la réglementation. Il est déclaré à la Caisse nationale de prévoyance sociale et à la couverture maladie universelle."),
        ("Dispositions générales", "Pour tout ce qui n'est pas prévu au présent contrat, les parties s'en remettent au Code du travail et à la convention collective applicable."),
    ]
    corps = '<p class="ecran">Modèle de départ : adaptez les clauses au poste et faites relire le contrat avant signature. Ce bandeau ne s\'imprime pas.</p>' \
        + f'<div class="lettre"><p>Entre <strong>{escape(soc["raison_sociale"])}</strong>, représentée par {escape(nom)}, {escape(qualite)}, ci-après « l\'employeur »,</p>' \
          f'<p>et <strong>{escape(sal["nom"])}</strong>, ci-après « le salarié »,</p><p>il a été convenu ce qui suit.</p></div>' \
        + "".join(f'<p class="article"><strong>Article {n}. {escape(t)}</strong>{escape(texte)}</p>' for n, (t, texte) in enumerate(articles, 1)) \
        + f'<p class="article">Fait en deux exemplaires, le {_jour(jour)}.</p>' \
        + '<div class="signatures"><div>L\'employeur</div><div>Le salarié, précédé de la mention « lu et approuvé »</div></div>'
    return _page(conn, org, titres[type_], f"Matricule {sal['matricule']}", corps, jour)


def _duree_jours(debut: date, fin: date) -> int:
    return (fin - debut).days + 1


def _lettre(conn, org: str, titre: str, sal: dict, jour: date, paragraphes: list[str], signature: str = "employeur", destinataire: bool = True) -> str:
    """Lettre ou attestation a en-tete de la societe : paragraphes deja echappes, signature de l'employeur et, au besoin, du salarie."""
    soc = _societe(conn, org)
    nom, qualite = _signataire(soc)
    a = f'<p><strong>À l\'attention de {escape(sal["nom"])}</strong><br>Matricule {escape(sal["matricule"])}{" · " + escape(sal["emploi"]) if sal["emploi"] else ""}</p>' if destinataire else ""
    blocs = '<div class="signatures"><div>Fait le ' + _jour(jour) + "<br>" + escape(nom) + ", " + escape(qualite) + "</div>" \
        + ('<div>Le salarié, précédé de la mention « reçu le » et de la date</div>' if signature == "double" else "<div></div>") + "</div>"
    corps = '<div class="lettre">' + a + "".join(f"<p>{x}</p>" for x in paragraphes) + "</div>" + blocs
    return _page(conn, org, titre, f"Matricule {sal['matricule']}", corps, jour)


def imprimer_certificat_de_travail(conn, org: str, matricule: str, sortie: date | None = None, edite_le: date | None = None) -> str:
    """Certificat de travail remis a la fin du contrat : dates, emploi et liberte de tout engagement."""
    soc, sal, jour = _societe(conn, org), _salarie(conn, org, matricule), edite_le or date.today()
    fin = sortie or sal["date_sortie"]
    if fin is None:
        raise ValueError("Indiquez la date de sortie du salarié")
    nom, qualite = _signataire(soc)
    emploi = f" en qualité de {escape(sal['emploi'])}" if sal["emploi"] else ""
    return _lettre(conn, org, "Certificat de travail", sal, jour, [
        f"Je soussigné(e), {escape(nom)}, {escape(qualite)} de la société {escape(soc['raison_sociale'])}, certifie que <strong>{escape(sal['nom'])}</strong>, "
        f"matricule {escape(sal['matricule'])}, a été employé(e) dans notre société du {_jour(sal['date_embauche'])} au {_jour(fin)}{emploi}.",
        "L'intéressé(e) nous quitte libre de tout engagement.",
        "Le présent certificat est délivré pour servir et valoir ce que de droit."], destinataire=False)


def imprimer_attestation_d_emploi(conn, org: str, matricule: str, edite_le: date | None = None) -> str:
    """Attestation d'emploi et de rémunération (banque, ambassade, bailleur), sans exiger de bulletin comptabilise."""
    soc, sal, jour = _societe(conn, org), _salarie(conn, org, matricule), edite_le or date.today()
    nom, qualite = _signataire(soc)
    contrat = conn.execute("select type::text from contrats where salarie_id = %s order by date_debut desc limit 1", (sal["id"],)).fetchone()
    types = {"cdi": "contrat à durée indéterminée", "cdd": "contrat à durée déterminée", "stage": "convention de stage", "journalier": "contrat journalier"}
    lien = f" dans le cadre d'un {types[contrat[0]]}" if contrat else ""
    transport = f", auquel s'ajoute une indemnité de transport de {_fcfa(sal['indemnite_transport'])} F CFA" if sal["indemnite_transport"] else ""
    return _lettre(conn, org, "Attestation d'emploi", sal, jour, [
        f"Je soussigné(e), {escape(nom)}, {escape(qualite)} de la société {escape(soc['raison_sociale'])}, atteste que <strong>{escape(sal['nom'])}</strong>, "
        f"matricule {escape(sal['matricule'])}, est employé(e) dans notre société depuis le {_jour(sal['date_embauche'])}"
        f"{' en qualité de ' + escape(sal['emploi']) if sal['emploi'] else ''}{lien}.",
        f"Son salaire mensuel brut de base est de {_fcfa(sal['salaire_base'])} F CFA ({escape(_somme_en_lettres(sal['salaire_base']))}){transport}.",
        "La présente attestation est délivrée à l'intéressé(e) à sa demande, pour servir et valoir ce que de droit."], destinataire=False)


def imprimer_lettre_d_embauche(conn, org: str, matricule: str, edite_le: date | None = None) -> str:
    """Lettre d'engagement : poste, date de prise de fonction, rémunération et période d'essai."""
    soc, sal, jour = _societe(conn, org), _salarie(conn, org, matricule), edite_le or date.today()
    c = conn.execute("select type::text, date_debut, date_fin, fin_periode_essai from contrats where salarie_id = %s order by date_debut desc limit 1", (sal["id"],)).fetchone()
    debut = c[1] if c else sal["date_embauche"]
    types = {"cdi": "à durée indéterminée", "cdd": "à durée déterminée", "stage": "de stage", "journalier": "journalier"}
    p = [f"Nous avons le plaisir de vous confirmer votre engagement au sein de {escape(soc['raison_sociale'])}, à compter du {_jour(debut)}"
         f"{' en qualité de ' + escape(sal['emploi']) if sal['emploi'] else ''}"
         f"{', dans le cadre d' + chr(39) + 'un contrat ' + types[c[0]] if c else ''}."]
    if c and c[2]:
        p.append(f"Le contrat prend fin le {_jour(c[2])}.")
    if c and c[3]:
        p.append(f"Une période d'essai court jusqu'au {_jour(c[3])}.")
    p.append(f"Votre salaire mensuel brut de base est fixé à {_fcfa(sal['salaire_base'])} F CFA ({escape(_somme_en_lettres(sal['salaire_base']))})"
             f"{', auquel s' + chr(39) + 'ajoute une indemnité de transport de ' + _fcfa(sal['indemnite_transport']) + ' F CFA' if sal['indemnite_transport'] else ''}.")
    p += ["Votre contrat de travail vous sera remis pour signature. Merci de vous présenter le jour de la prise de fonction muni(e) de votre pièce d'identité, de votre numéro CNPS s'il existe et d'un extrait d'acte de naissance.",
          "Nous vous souhaitons la bienvenue dans l'entreprise."]
    return _lettre(conn, org, "Lettre d'embauche", sal, jour, p, signature="double")


def imprimer_avenant_au_contrat(conn, org: str, matricule: str, objet: str, effet: date, edite_le: date | None = None) -> str:
    """Avenant constatant une modification (poste, salaire, horaires) : le texte de l'objet est saisi par l'utilisateur."""
    soc, sal, jour = _societe(conn, org), _salarie(conn, org, matricule), edite_le or date.today()
    nom, qualite = _signataire(soc)
    return _lettre(conn, org, "Avenant au contrat de travail", sal, jour, [
        f"Entre {escape(soc['raison_sociale'])}, représentée par {escape(nom)}, {escape(qualite)}, et <strong>{escape(sal['nom'])}</strong>, matricule {escape(sal['matricule'])}, "
        f"engagé(e) depuis le {_jour(sal['date_embauche'])}{' en qualité de ' + escape(sal['emploi']) if sal['emploi'] else ''}, il est convenu ce qui suit.",
        f"<strong>Objet de l'avenant.</strong> {escape(objet)}",
        f"Cette modification prend effet le {_jour(effet)}. Toutes les autres clauses du contrat de travail demeurent inchangées.",
        "Fait en deux exemplaires, dont un remis au salarié."], signature="double", destinataire=False)


def imprimer_decision_de_conge(conn, org: str, matricule: str, debut: date, fin: date, edite_le: date | None = None) -> str:
    """Titre de congé : période accordée, durée en jours calendaires et date de reprise."""
    soc, sal, jour = _societe(conn, org), _salarie(conn, org, matricule), edite_le or date.today()
    if fin < debut:
        raise ValueError("La fin du congé précède son début")
    jours = _duree_jours(debut, fin)
    reprise = fin + timedelta(days=1)
    return _lettre(conn, org, "Décision de congé", sal, jour, [
        f"Nous vous informons que votre demande de congé est acceptée pour la période du <strong>{_jour(debut)}</strong> au <strong>{_jour(fin)}</strong> inclus, "
        f"soit {jours} jour{'s' if jours > 1 else ''} calendaire{'s' if jours > 1 else ''}.",
        f"Vous reprendrez votre poste le {_jour(reprise)}.",
        "Nous vous souhaitons un bon repos."], signature="double")


def imprimer_demande_de_conge(conn, org: str, matricule: str, edite_le: date | None = None) -> str:
    """Formulaire de demande de congé à remplir à la main, déjà identifié au nom du salarié."""
    soc, sal, jour = _societe(conn, org), _salarie(conn, org, matricule), edite_le or date.today()
    trait = '<span style="display:inline-block;border-bottom:1px dotted #14181f;min-width:150px">&nbsp;</span>'
    corps = (f'<div class="lettre"><p><strong>Demandeur :</strong> {escape(sal["nom"])} · matricule {escape(sal["matricule"])}'
             f'{" · " + escape(sal["emploi"]) if sal["emploi"] else ""}</p>'
             f"<p>Type de congé : &#9744; Congé payé &nbsp; &#9744; Congé sans solde &nbsp; &#9744; Maladie &nbsp; &#9744; Maternité &nbsp; &#9744; Autre {trait}</p>"
             f"<p>Du {trait} au {trait} inclus, soit {trait} jours.</p>"
             f"<p>Date de reprise prévue : {trait}</p><p>Motif ou observations : {trait}{trait}{trait}</p>"
             f"<p>Fait à {trait}, le {trait}</p></div>"
             '<div class="signatures"><div>Signature du salarié</div><div>Avis et signature du responsable<br>&#9744; Accordé &nbsp; &#9744; Refusé</div></div>')
    return _page(conn, org, "Demande de congé", f"Matricule {sal['matricule']}", corps, jour)


def imprimer_lettre_d_avertissement(conn, org: str, matricule: str, motif: str, faits: date, edite_le: date | None = None) -> str:
    soc, sal, jour = _societe(conn, org), _salarie(conn, org, matricule), edite_le or date.today()
    return _lettre(conn, org, "Lettre d'avertissement", sal, jour, [
        f"Nous avons constaté, le {_jour(faits)}, les faits suivants : {escape(motif)}.",
        "Ces faits constituent un manquement à vos obligations professionnelles. Nous vous adressons un avertissement et vous demandons de veiller à ce qu'ils ne se reproduisent pas.",
        "En cas de nouveau manquement, nous serons amenés à envisager une sanction plus sévère.",
        "Vous pouvez nous présenter vos observations par écrit."], signature="double")


def imprimer_convocation_a_entretien(conn, org: str, matricule: str, motif: str, rendez_vous: date, edite_le: date | None = None) -> str:
    soc, sal, jour = _societe(conn, org), _salarie(conn, org, matricule), edite_le or date.today()
    return _lettre(conn, org, "Convocation à un entretien", sal, jour, [
        f"Nous vous prions de bien vouloir vous présenter à un entretien le <strong>{_jour(rendez_vous)}</strong>, au siège de la société"
        f"{' (' + escape(soc['adresse']) + ')' if soc['adresse'] else ''}.",
        f"Objet de l'entretien : {escape(motif)}.",
        "Vous pouvez vous faire assister par une personne de votre choix appartenant à l'entreprise.",
        "Merci de confirmer votre présence."], signature="double")


def imprimer_accuse_de_demission(conn, org: str, matricule: str, depart: date, edite_le: date | None = None) -> str:
    soc, sal, jour = _societe(conn, org), _salarie(conn, org, matricule), edite_le or date.today()
    return _lettre(conn, org, "Accusé de réception de démission", sal, jour, [
        f"Nous accusons réception de votre lettre de démission du poste{' de ' + escape(sal['emploi']) if sal['emploi'] else ''} que vous occupez depuis le {_jour(sal['date_embauche'])}.",
        f"Votre départ de l'entreprise est fixé au {_jour(depart)}, sous réserve du préavis applicable.",
        "Votre certificat de travail et votre solde de tout compte vous seront remis à cette date."], signature="double")


def imprimer_solde_de_tout_compte(conn, org: str, matricule: str, sortie: date, edite_le: date | None = None) -> str:
    """Reçu pour solde de tout compte : salaire de base de référence et lignes à compléter selon la situation du salarié."""
    soc, sal, jour = _societe(conn, org), _salarie(conn, org, matricule), edite_le or date.today()
    vide = '<span style="display:inline-block;border-bottom:1px dotted #14181f;min-width:120px">&nbsp;</span>'
    lignes = [("", [x, vide]) for x in ("Salaire du dernier mois travaillé", "Indemnité compensatrice de congés payés", "Indemnité de préavis", "Indemnité de licenciement ou de départ", "Autres sommes")]
    lignes.append(("total", ["Total net remis", vide]))
    corps = f'<div class="lettre"><p>Salarié : <strong>{escape(sal["nom"])}</strong>, matricule {escape(sal["matricule"])}, employé(e) du {_jour(sal["date_embauche"])} au {_jour(sortie)}. ' \
            f'Salaire mensuel brut de base de référence : {_fcfa(sal["salaire_base"])} F CFA.</p></div>' \
        + _tableau([("Éléments", ""), ("Montant (F CFA)", "n")], lignes) \
        + f'<div class="lettre"><p>Je soussigné(e) {escape(sal["nom"])}, reconnais avoir reçu de la société {escape(soc["raison_sociale"])} la somme indiquée ci-dessus, pour solde de tout compte.</p></div>' \
        + '<div class="signatures"><div>L\'employeur</div><div>Le salarié, précédé de la mention « pour solde de tout compte »</div></div>'
    return _page(conn, org, "Reçu pour solde de tout compte", f"Matricule {sal['matricule']}", corps, jour)


def imprimer_registre_du_personnel(conn, org: str, au: date, edite_le: date | None = None) -> str:
    """Registre du personnel : tous les salariés à la date donnée, entrés, sortis et en poste."""
    jour = edite_le or date.today()
    lignes = conn.execute("select matricule, nom, emploi, numero_cnps, date_embauche, date_sortie from salaries where organisation_id = %s and date_embauche <= %s order by matricule",
                          (org, au)).fetchall()
    cellules = [("", [escape(m), escape(n), escape(e or ""), escape(c or ""), _jour(d), _jour(s) if s and s <= au else "En poste"]) for m, n, e, c, d, s in lignes]
    corps = _tableau([("Matricule", ""), ("Nom", ""), ("Emploi", ""), ("N° CNPS", ""), ("Embauche", ""), ("Sortie", "")], cellules) if cellules \
        else '<p class="note">Aucun salarié enregistré à cette date.</p>'
    return _page(conn, org, "Registre du personnel", f"Situation au {_jour(au)}", corps, jour)


# --- Devis, courriers officiels, associes et dossier de pilotage -------------------------------------------------------

def imprimer_devis(conn, org: str, devis_id: str, edite_le: date | None = None) -> str:
    r = conn.execute("select numero, client, date_devis, validite_jours, objet, statut::text from devis where id = %s and organisation_id = %s", (devis_id, org)).fetchone()
    if not r:
        raise ValueError("Devis introuvable")
    numero, client, jour, validite, objet, statut = r
    lignes = gestion.lignes_du_devis(conn, devis_id)
    rows = []
    for l in lignes:
        ht = int(round(float(l["quantite"]) * l["prix_unitaire"]))
        rows.append(("", [escape(l["designation"]), f"{float(l['quantite']):g}", _fcfa(l["prix_unitaire"]), f"{float(l['tva_taux']):g} %", _fcfa(ht)]))
    t = gestion.totaux_lignes(lignes)
    rows += [("total", ["Total hors taxes", "", "", "", _fcfa(t["total_ht"])]), ("", ["TVA", "", "", "", _fcfa(t["tva"])]),
             ("total", ["Total toutes taxes comprises", "", "", "", _fcfa(t["total_ttc"])])]
    tableau = _tableau([("Désignation", ""), ("Quantité", "n"), ("Prix unitaire", "n"), ("TVA", "n"), ("Montant HT", "n")], rows)
    soc = _societe(conn, org)
    nom, qualite = _signataire(soc)
    fin = jour + timedelta(days=validite)
    corps = (f'<p><strong>Client : {escape(client)}</strong></p>' + (f"<p>Objet : {escape(objet)}</p>" if objet else "") + tableau +
             f"<p>Devis valable {validite} jours, soit jusqu'au {_jour(fin)}.</p>"
             f'<div class="signatures"><div>Pour la société<br>{escape(nom)}, {escape(qualite)}</div><div>Bon pour accord du client, précédé de la date et de la mention « lu et approuvé »</div></div>')
    return _page(conn, org, "Devis " + numero, f"Établi le {_jour(jour)}", corps, edite_le or jour, provisoire=statut == "brouillon", reference=numero)


def imprimer_courrier(conn, org: str, courrier_id: str, edite_le: date | None = None) -> str:
    r = conn.execute("select numero, objet, destinataire, corps, date_courrier, statut from courriers where id = %s and organisation_id = %s", (courrier_id, org)).fetchone()
    if not r:
        raise ValueError("Courrier introuvable")
    numero, objet, destinataire, texte, jour, statut = r
    soc = _societe(conn, org)
    nom, qualite = _signataire(soc)
    paragraphes = "".join(f"<p>{escape(p)}</p>" for p in texte.split("\n\n") if p.strip())
    corps = (f'<div class="lettre"><p><strong>À l\'attention de {escape(destinataire)}</strong></p><p><strong>Objet : {escape(objet)}</strong></p>{paragraphes}</div>'
             f'<div class="signatures"><div>Fait le {_jour(jour)}<br>{escape(nom)}, {escape(qualite)}</div><div></div></div>')
    return _page(conn, org, "Courrier officiel", f"{objet}", corps, edite_le or jour, provisoire=statut == "brouillon", reference=numero or "Brouillon, non numéroté")


def imprimer_registre_des_associes(conn, org: str, edite_le: date | None = None) -> str:
    reg = gestion.registre_des_associes(conn, org)
    if not reg["associes"]:
        raise ValueError("Aucun associé enregistré")
    rows = [("", [escape(a["nom"]), f"{a['parts']:,}".replace(",", " "), f"{a['pourcentage']:g} %", _fcfa(a["capital_souscrit"]), _fcfa(a["capital_libere"]),
                  _fcfa(a["dividendes_declares"] - a["dividendes_payes"] or None), _fcfa(a["solde_compte_courant"] or None)]) for a in reg["associes"]]
    rows.append(("total", ["Total", f"{reg['total_parts']:,}".replace(",", " "), "100 %", _fcfa(reg["capital_souscrit"]), _fcfa(reg["capital_libere"]), "", _fcfa(reg["comptes_courants"] or None)]))
    corps = _tableau([("Associé", ""), ("Parts", "n"), ("Détention", "n"), ("Capital souscrit", "n"), ("Capital libéré", "n"), ("Dividendes à payer", "n"), ("Compte courant", "n")], rows)
    return _page(conn, org, "Registre des associés", "Capital et comptes courants", corps, edite_le or date.today())


def imprimer_dossier_de_pilotage(conn, org: str, jour: date, p: dict, edite_le: date | None = None) -> str:
    """Equilibre financier, valorisation prospective et capacite d'emprunt dans un seul document, hypotheses en evidence."""
    ind = pilotage.indicateurs(conn, org, jour)
    flux = int(p.get("flux", ind["caf"]))
    val = pilotage.valorisation(flux, float(p.get("croissance", 5)), float(p.get("taux", 12)), float(p.get("terminale", 2)), int(p.get("horizon", 5)),
                                ind["dette_nette"], float(p["multiple"]) if p.get("multiple") else None)
    cap = pilotage.capacite_d_emprunt(ind["caf"], int(p.get("annuites", 0)), float(p.get("tauxpret", 10)), int(p.get("duree", 5)), float(p.get("part", 60)))
    eq = _tableau([("Indicateur", ""), ("Valeur", "n")], [
        ("", [x, v]) for x, v in (("Chiffre d'affaires", _fcfa(ind["chiffre_d_affaires"])), ("Résultat net", _fcfa(ind["resultat_net"])),
                                  ("Capacité d'autofinancement", _fcfa(ind["caf"])), ("Fonds de roulement", _fcfa(ind["fonds_de_roulement"])),
                                  ("Besoin en fonds de roulement", _fcfa(ind["besoin_en_fonds_de_roulement"])), ("Trésorerie nette", _fcfa(ind["tresorerie_nette"])),
                                  ("Dettes financières", _fcfa(ind["dettes_financieres"])))])
    def ligne(nom, s):
        return ("", [nom, _fcfa(s["valeur_entreprise"]), _fcfa(s["capitaux_propres"])])
    v = [ligne("Scénario prudent", val["prudent"]), ligne("Plan exécuté", val["plan_execute"])]
    if "multiple" in val:
        v.append(ligne(f"Multiple de {val['multiple']['coefficient']:g}", val["multiple"]))
    valo = _tableau([("Méthode", ""), ("Valeur d'entreprise", "n"), ("Valeur des capitaux propres", "n")], v)
    h = val["hypotheses"]
    hyp = (f"<p class='meta'>Hypothèses : flux de départ {_fcfa(h['flux_initial'])} F CFA, croissance {h['croissance']:g} % par an, taux d'actualisation {h['taux']:g} %, "
           f"croissance terminale {h['croissance_terminale']:g} %, horizon {h['horizon']} ans, dette nette {_fcfa(h['dette_nette'])} F CFA.</p>")
    emp = (f"<p>Avec {cap['hypotheses']['part_maximale']:g} % de la capacité d'autofinancement affectés au service de la dette, un prêt de "
           f"{cap['hypotheses']['duree_annees']} ans à {cap['hypotheses']['taux']:g} % permet d'emprunter environ <strong>{_fcfa(cap['capacite'])} F CFA</strong> "
           f"(annuité disponible {_fcfa(cap['annuite_disponible'])} F CFA, soit {_fcfa(cap['mensualite_disponible'])} F CFA par mois).</p>")
    corps = ("<h2>Équilibre financier</h2>" + eq + "<h2>Valorisation prospective</h2>" + valo + hyp + "<h2>Capacité d'emprunt</h2>" + emp +
             "<p class='meta'>Estimations indicatives fondées sur vos hypothèses. À faire valider avant tout dépôt auprès d'un tiers.</p>")
    return _page(conn, org, "Dossier de pilotage", f"Situation au {_jour(jour)}", corps, edite_le or jour, provisoire=True)


def imprimer_disa(conn, org: str, annee: int, edite_le: date | None = None) -> str:
    d = declarations.disa(conn, org, annee)
    t = d["totaux"]
    lignes = [("", [str(l["ordre"]), escape(l["nom"]), escape(l["prenoms"]), escape(l["numero_cnps"] or "Absent"), str(l["annee_naissance"] or ""), _jour(date.fromisoformat(l["date_embauche"])),
                    _jour(date.fromisoformat(l["date_depart"])) if l["date_depart"] else "", l["type_salarie"], _fcfa(l["brut"]), str(l["duree"]), _fcfa(l["base_pf_at"]), _fcfa(l["base_retraite"]), l["regime"]])
              for l in d["salaries"]]
    lignes.append(("total", ["TOTAL", "", "", "", "", "", "", "", _fcfa(t["brut"]), "", _fcfa(t["base_pf_at"]), _fcfa(t["base_retraite"]), ""]))
    entetes = [("N°", ""), ("Nom", ""), ("Prénoms", ""), ("N° CNPS", ""), ("Naiss.", ""), ("Embauche", ""), ("Départ", ""), ("Type", ""), ("Salaire brut", "n"), ("Durée", "n"),
               ("Base PF/AT", "n"), ("Base retraite", "n"), ("Régime", "")]
    alerte = f'<p class="note">À compléter avant dépôt : {escape("; ".join(d["anomalies"]))}.</p>' if d["anomalies"] else ""
    corps = _tableau(entetes, lignes) + alerte + f'<p class="note">Durée en mois. Bases plafonnées chaque mois : prestations familiales et accidents du travail à {_fcfa(d["regles"]["plafond_pf_at"])} F, retraite à {_fcfa(d["regles"]["plafond_retraite"])} F. ' \
            "Préparation de la DISA : le dépôt se fait sur e-DISA ou à la CNPS.</p>"
    return _page(conn, org, "Déclaration individuelle des salaires annuels (DISA)", f"Exercice {annee}", corps, edite_le or date.today())


def imprimer_dasc(conn, org: str, annee: int, edite_le: date | None = None) -> str:
    d = declarations.dasc(conn, org, annee)
    mois = _tableau([("Mois", ""), ("Cotisations déclarées", "n")], [("", [f"{m['mois']:02d}/{annee}", _fcfa(m["declare"])]) for m in d["mensuel"]] + [("total", ["Total I", _fcfa(d["total_declare"])])])
    regimes = _tableau([("Régime", ""), ("Taux", "n"), ("Salaires annuels soumis", "n"), ("Cotisations annuelles", "n")],
                       [("", [r["regime"], f"{r['taux'] * 100:.2f} %".replace(".", ","), _fcfa(r["base"]), _fcfa(r["cotisation"])]) for r in d["regimes"]] + [("total", ["Total III", "", "", _fcfa(d["total_du"])])])
    sens = "à payer" if d["regularisation"] > 0 else "en votre faveur (soumis à l'accord préalable de la CNPS)"
    corps = f"<h2>Rappel des cotisations déclarées</h2>{mois}<h2>Cotisations annuelles à déclarer</h2>{regimes}" \
            f'<h2>Régularisation annuelle</h2><p><strong>{_fcfa(abs(d["regularisation"]))} F CFA</strong> {sens} (total III moins total I).</p>' \
            '<p class="note">Document de calcul. Complétez les paiements effectués auprès de la CNPS avant dépôt avec la DISA.</p>'
    return _page(conn, org, "Déclaration annuelle des salaires et des cotisations (DASC)", f"Exercice {annee}", corps, edite_le or date.today())


def imprimer_revue_fiscale(conn, org: str, annee: int, edite_le: date | None = None) -> str:
    c = declarations.revue_fiscale(conn, org, annee)
    corps = _tableau([("Contrôle", ""), ("Attendu", "n"), ("Constaté", "n"), ("Écart", "n"), ("Résultat", "")],
                     [("", [escape(x["controle"]) + f'<br><small>{escape(x["source"])}</small>', _fcfa(x["attendu"]), _fcfa(x["constate"]), _fcfa(x["ecart"]), "Conforme" if x["ok"] else "À vérifier"]) for x in c]) \
            + '<p class="note">Rapprochements automatiques : un écart signale un point à expliquer, pas une faute. La TVA suppose toutes les ventes à 18 %.</p>'
    return _page(conn, org, "Revue fiscale et comptable", f"Exercice {annee}", corps, edite_le or date.today())


DOCUMENTS = {
    "etats_financiers": imprimer_etats_financiers, "bilan": imprimer_bilan, "compte_de_resultat": imprimer_compte_de_resultat,
    "tableau_des_flux": imprimer_tableau_des_flux, "balance": imprimer_balance, "grand_livre": imprimer_grand_livre, "journal": imprimer_journal,
    "declaration_tva": imprimer_declaration_tva, "etat_cnps": imprimer_etat_cnps, "etat_its": imprimer_etat_its,
    "bulletin": imprimer_bulletin, "livre_de_paie": imprimer_livre_de_paie, "facture": imprimer_facture, "etat_du_stock": imprimer_etat_du_stock,
    "feuille_d_inventaire": imprimer_feuille_d_inventaire, "lettre_de_confirmation": imprimer_lettre_de_confirmation, "balance_agee": imprimer_balance_agee,
    "recu": imprimer_recu, "fiche_de_stock": imprimer_fiche_de_stock, "attestation_de_travail": imprimer_attestation_de_travail,
    "attestation_de_salaire": imprimer_attestation_de_salaire, "contrat_de_travail": imprimer_contrat_de_travail,
    "certificat_de_travail": imprimer_certificat_de_travail, "attestation_d_emploi": imprimer_attestation_d_emploi, "lettre_d_embauche": imprimer_lettre_d_embauche,
    "avenant_au_contrat": imprimer_avenant_au_contrat, "decision_de_conge": imprimer_decision_de_conge, "demande_de_conge": imprimer_demande_de_conge,
    "lettre_d_avertissement": imprimer_lettre_d_avertissement, "convocation_a_entretien": imprimer_convocation_a_entretien,
    "accuse_de_demission": imprimer_accuse_de_demission, "solde_de_tout_compte": imprimer_solde_de_tout_compte, "registre_du_personnel": imprimer_registre_du_personnel,
    "devis": imprimer_devis, "courrier": imprimer_courrier, "registre_des_associes": imprimer_registre_des_associes,
    "dossier_de_pilotage": imprimer_dossier_de_pilotage, "disa": imprimer_disa, "dasc": imprimer_dasc, "revue_fiscale": imprimer_revue_fiscale,
}
