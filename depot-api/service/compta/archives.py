"""Archive d'entreprise : un fichier ZIP avec les ecritures, la balance, les etats et un manifeste des empreintes SHA-256."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from datetime import date

from . import etats, gestion, impression, outils, stocks


def construire(conn, org: str, debut: date, fin: date) -> tuple[bytes, str]:
    """Rend (zip, empreinte du manifeste). Les ecritures non validees n'en font pas partie."""
    if fin < debut:
        raise ValueError("La fin doit suivre le début")
    fichiers: dict[str, bytes] = {}
    fichiers["ecritures.csv"] = outils.exporter_ecritures_csv(conn, org, debut, fin).encode("utf-8-sig")
    sortie = io.StringIO()
    w = csv.writer(sortie, delimiter=";", lineterminator="\n")
    w.writerow(["compte", "libelle", "debit", "credit", "solde"])
    for l in etats.balance(conn, org, debut, fin):
        w.writerow([l.compte, l.libelle, l.debit, l.credit, l.solde])
    fichiers["balance.csv"] = sortie.getvalue().encode("utf-8-sig")
    try:
        fichiers["etats_financiers.html"] = impression.imprimer_etats_financiers(conn, org, fin).encode("utf-8")
    except Exception:           # pas encore d'etats sur la periode : l'archive reste utile
        pass
    donnees = {"periode": [debut.isoformat(), fin.isoformat()], "stock": stocks.etat_du_stock(conn, org),
               "immobilisations": gestion.lister_immobilisations(conn, org), "associes": gestion.registre_des_associes(conn, org)}
    fichiers["donnees.json"] = json.dumps(donnees, ensure_ascii=False, indent=1, default=str).encode("utf-8")
    manifeste = "".join(f"{hashlib.sha256(c).hexdigest()}  {n}\n" for n, c in sorted(fichiers.items()))
    fichiers["MANIFESTE.sha256"] = manifeste.encode("utf-8")
    fichiers["LISEZMOI.txt"] = (f"Archive Compta-CI du {debut.isoformat()} au {fin.isoformat()}.\n"
                                "Le fichier MANIFESTE.sha256 donne l'empreinte de chaque fichier : toute modification la change.\n"
                                "Verification : sha256sum -c MANIFESTE.sha256\n").encode("utf-8")
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        for nom, contenu in fichiers.items():
            z.writestr(nom, contenu)
    return tampon.getvalue(), hashlib.sha256(manifeste.encode("utf-8")).hexdigest()
