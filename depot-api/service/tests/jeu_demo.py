"""Petite entreprise de demonstration, complete : achats, ventes, paie, stock, immobilisation, emprunt.

Sert aux tests d'impression et a la fabrication des exemples de documents.
"""
from datetime import date

from compta.audit import preparer_circularisation
from compta.rh import enregistrer_contrat
from compta.paie import generer_paie
from compta.stocks import comptabiliser_variation, creer_article, entrer, sortir
from compta.ventes import CertificateurSimule, LigneVente, creer_avoir_partiel, creer_facture, emettre_facture, encaisser

LOGO = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAKAAAACgCAIAAAAErfB6AAADkUlEQVR42u3dPW7bQBCG4VWg27iI+gC5RXSHVDlLqtzBxwjgXkV0HqaQISWSKZHLIbm7er7WAH/m5VDkcl548/nbnyTt5pMSACwAC8ACsAAsAAvAAAvAArAALAALwAIwwAKwACwAC8ACsAzLVglmzeHH974/7X7+WuAANsZml0e7JGaAV0O7DGaAV0Y7N2YPWaXQDdkCwOXSnYkxwMVRid0awKnA+2rgNqe+Bx9eXzIfKPZHF0dx78HZOFtFPkf7XvLl9/QSbdeF2rej8mG/H+3bGjsdU6KPO3gxqHV19nVZ3r7OvsubJh5bom2xXG+Pai3SZZZlYIneO7j8c1i+oR/UZIH2HdPEfVXadF1X6fPhTKSHXutlA27hc+GJRCDmim5jT7TQEULl8PrSJN2YDs7oodhqTmnlVrleHrJG/QbP+oAzvdZjD2/SHpf6Df73G2LGAT8GvMrLyZTSDznggMZdA3DGKfQCLmR5IY/E/YMPWT+fd5Fy5BTAnTO6BlzsGuFYKn0nkkH3w00VBfjO2V0AV7HWPwrP1RlFXSJLMs4e4jmf7Kbruuo+4wxHdT61KVdGjYDPZ13x0N1AZrv9MeOCKOFzYcgMXsUrWScYD+ENvw4SdaXVFensjcw3zxy15RZmsqYw3u2PbQ8PNTJ0lwcppvtnaOLAbbYzVTmWVmDjxjKO3VpTY7O3zPruwOG35Sgq4feDBt2kvo9LC4z+FOgmtekH93Xt3B8HT4TYhYnxwA9m+AMs3KRK58UCi8NNqmkcM6NEjwGvMpZWjZtU/MION6mFEcw7JfoPcOEzpNykjBJxk9ocmeYmPcsofMWAwzE3aTlUDziEccMCSwDg1d2kKZjLfLMPPCpuUuPPfdykWt/OuUlPtH7OTYp3k2qpEjepze9d3KSn+JTJTWr/K3X1Ex3VveokZkNFbpIOfqLhGB3cppsEcPtuEsDtu0l+g5/CTdLBK7tJKfmfDaKDBWBJ3CRuEjeJm8RN4iZxk7hJ3CRuEjcpcZO4SYm6wk0CmJvETeImcZO4SdwkbhI3iZvETeImcZO4SdwkbhI3iZvEXkncJG6S4RgdzE0CmJsEMDfJbzA3SQdzk7hJiboiAAvAArAALAALwAIwwAKwACwAC8ACsAAMsAAsAAvAArAALAADrAQAC8ACsAAsAAvAAjDAArAALAALwAKwAAywACwAC8ACsAAsAAvAAAvAArCslr8FiX1TdbKobAAAAABJRU5ErkJggg=="

OPERATIONS = [
    ("BQ1", "2026-01-05", "Apport en capital", "", [("521", 5000000, 0), ("101", 0, 5000000)]),
    ("BQ1", "2026-01-08", "Emprunt bancaire", "PRET-01", [("521", 2000000, 0), ("162", 0, 2000000)]),
    ("ACH", "2026-01-12", "SIVOP, marchandises", "FA0045", [("601", 1800000, 0), ("4452", 324000, 0), ("401", 0, 2124000)]),
    ("ACH", "2026-01-20", "Matériel de bureau", "FA0102", [("244", 900000, 0), ("4451", 162000, 0), ("481", 0, 1062000)]),
    ("BQ1", "2026-02-02", "Règlement SIVOP", "CHQ001", [("401", 2124000, 0), ("521", 0, 2124000)]),
    ("BQ1", "2026-02-10", "Règlement du matériel", "CHQ002", [("481", 1062000, 0), ("521", 0, 1062000)]),
    ("BQ1", "2026-02-15", "Loyer du trimestre", "QUIT-1", [("622", 450000, 0), ("521", 0, 450000)]),
    ("BQ1", "2026-03-05", "Électricité", "CIE-03", [("6052", 85000, 0), ("4454", 15300, 0), ("521", 0, 100300)]),
    ("BQ1", "2026-03-28", "Échéance d'emprunt", "PRET-01", [("162", 150000, 0), ("671", 25000, 0), ("521", 0, 175000)]),
    ("OD", "2026-03-31", "Dotation aux amortissements", "", [("681", 45000, 0), ("284", 0, 45000)]),
]


def ecrire(conn, org, journal, jour, libelle, piece, lignes, tiers=None):
    periode = conn.execute("select id from periodes where organisation_id = %s limit 1", (org,)).fetchone()[0]
    jid = conn.execute("select id from journaux where organisation_id = %s and code = %s", (org, journal)).fetchone()[0]
    eid = conn.execute(
        "insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, numero_piece, libelle) values (%s, %s, %s, %s, %s, %s) returning id",
        (org, jid, periode, jour, piece or None, libelle)).fetchone()[0]
    for compte, debit, credit in lignes:
        cid = conn.execute("select id from comptes where organisation_id = %s and numero = %s", (org, compte)).fetchone()[0]
        conn.execute("insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, tiers_id, debit, credit) values (%s, %s, %s, %s, %s, %s)",
                     (org, eid, cid, tiers if compte in ("401", "411") else None, debit, credit))
    conn.execute("update ecritures set statut = 'validee' where id = %s", (eid,))


def construire(conn, raison_sociale="Négoce Lagune SARL", ncc="2601234B") -> dict:
    """Cree l'entreprise et son premier trimestre 2026. Retourne les identifiants utiles."""
    org = str(conn.execute("select creer_organisation(%s, %s, 'SARL', 'reel_normal', 'entreprise', date '2026-01-01', 'commerce_detail')",
                           (raison_sociale, ncc)).fetchone()[0])
    conn.execute(
        """update organisations set adresse = 'Zone 4, rue du Canal, Abidjan', telephone = '+225 27 21 00 00 00', email = 'contact@negoce-lagune.example',
                  rccm = 'CI-ABJ-2025-B-01234', signataire_nom = 'Atse Kouadio', signataire_qualite = 'gérant', logo = %s where id = %s""", (LOGO, org))
    c401 = conn.execute("select id from comptes where organisation_id = %s and numero = '401'", (org,)).fetchone()[0]
    sivop = conn.execute("insert into tiers (organisation_id, type, nom, compte_id) values (%s, 'fournisseur', 'SIVOP', %s) returning id", (org, c401)).fetchone()[0]
    for journal, jour, libelle, piece, lignes in OPERATIONS:
        ecrire(conn, org, journal, jour, libelle, piece, lignes, sivop)
    ecrire(conn, org, "ACH", "2026-03-25", "SIVOP, réassort", "FA0098", [("601", 600000, 0), ("4452", 108000, 0), ("401", 0, 708000)], sivop)

    simu = CertificateurSimule()
    f1 = creer_facture(conn, org, "Ivoire Négoce", date(2026, 2, 3), [LigneVente("Riz parfumé, sac de 25 kg", 120, 16500), LigneVente("Huile, bidon de 5 L", 60, 6500)], ncc="1904567C")
    emettre_facture(conn, org, f1, simu)
    creer_avoir_partiel(conn, org, f1, date(2026, 2, 10), [LigneVente("Retour de 5 sacs abîmés", 5, 16500)], simu)
    encaisser(conn, org, f1, date(2026, 2, 25), 1500000)
    f2 = creer_facture(conn, org, "Supermarché Bonprix", date(2026, 3, 12), [LigneVente("Riz parfumé, sac de 25 kg", 80, 16500)])
    emettre_facture(conn, org, f2, simu)
    f3 = creer_facture(conn, org, "Maquis Chez Tantie", date(2026, 3, 30), [LigneVente("Sucre, sac de 50 kg", 4, 32000)])

    riz = creer_article(conn, org, "RIZ25", "Riz parfumé, sac de 25 kg", "sac", seuil_alerte=50)
    huile = creer_article(conn, org, "HUILE5", "Huile, bidon de 5 L", "bidon", seuil_alerte=20)
    entrer(conn, riz, date(2026, 1, 12), 300, 12000, "FA0045")
    entrer(conn, huile, date(2026, 1, 12), 100, 5000, "FA0045")
    sortir(conn, riz, date(2026, 2, 3), 115, "FAC-2026-0001")
    sortir(conn, huile, date(2026, 2, 3), 60, "FAC-2026-0001")
    sortir(conn, riz, date(2026, 3, 12), 80, "FAC-2026-0002")
    inventaire = conn.execute("select ouvrir_inventaire(%s, date '2026-03-31')", (org,)).fetchone()[0]

    for matricule, nom, emploi, cnps, base, transport, parts, cmu in (
            ("M001", "Kouassi Aya", "Responsable de magasin", "190001", 350000, 30000, 3, 4),
            ("M002", "Koné Ibrahim", "Vendeur", "190002", 120000, 25000, 1, 1),
            ("M003", "Yao Serge", "Magasinier", None, 90000, 25000, 2, 2)):
        conn.execute(
            """insert into salaries (organisation_id, matricule, nom, emploi, numero_cnps, salaire_base, indemnite_transport, parts, personnes_cmu, date_embauche)
               values (%s, %s, %s, %s, %s, %s, %s, %s, %s, '2026-01-02')""", (org, matricule, nom, emploi, cnps, base, transport, parts, cmu))
    for mois in (1, 2, 3):
        generer_paie(conn, org, date(2026, mois, 1))
    enregistrer_contrat(conn, org, "M001", "cdi", date(2026, 1, 2), fin_essai=date(2026, 4, 1))
    enregistrer_contrat(conn, org, "M002", "cdd", date(2026, 1, 2), fin=date(2026, 12, 31))
    preparer_circularisation(conn, org, date(2026, 3, 31))
    return {"org": org, "facture": f1, "facture_2": f2, "brouillon": f3, "inventaire": str(inventaire)}


def solder_le_stock(conn, org, inventaire):
    """Termine l'inventaire sans ecart et passe la variation de stock, pour pouvoir sortir des etats complets."""
    conn.execute("update lignes_inventaire set quantite_comptee = quantite_theorique where inventaire_id = %s", (inventaire,))
    conn.execute("select valider_inventaire(%s)", (inventaire,))
    comptabiliser_variation(conn, org, date(2026, 3, 31))
