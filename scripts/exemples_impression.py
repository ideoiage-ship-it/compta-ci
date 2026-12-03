"""Fabrique un jeu d'exemples de documents imprimables a partir de l'entreprise de demonstration.

Usage, apres scripts/test_local.sh : python3 scripts/exemples_impression.py <dossier de sortie>
Chaque document sort en HTML. Avec Google Chrome installe, il sort aussi en PDF.
"""
import os
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import psycopg

RACINE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RACINE / "service"), str(RACINE / "service" / "tests")]

from compta import impression  # noqa: E402
from jeu_demo import construire, solder_le_stock  # noqa: E402

UTILISATEUR = "00000000-0000-0000-0000-0000000000d0"
T1 = (date(2026, 1, 1), date(2026, 3, 31))
EDITE = date(2026, 4, 2)


def main(sortie: Path) -> None:
    sortie.mkdir(parents=True, exist_ok=True)
    with psycopg.connect(os.environ.get("COMPTA_TEST_DSN", "dbname=compta_test"), autocommit=True) as conn:
        conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (UTILISATEUR,))
        conn.execute("set role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub', %s, false)", (UTILISATEUR,))
        d = construire(conn)
        org = d["org"]
        documents = {"13-feuille-d-inventaire": impression.imprimer_feuille_d_inventaire(conn, org, d["inventaire"], EDITE)}
        solder_le_stock(conn, org, d["inventaire"])
        documents.update({
            "01-etats-financiers": impression.imprimer_etats_financiers(conn, org, T1[1], EDITE),
            "02-balance": impression.imprimer_balance(conn, org, *T1, EDITE),
            "03-grand-livre": impression.imprimer_grand_livre(conn, org, *T1, edite_le=EDITE),
            "04-journal": impression.imprimer_journal(conn, org, *T1, edite_le=EDITE),
            "05-declaration-tva": impression.imprimer_declaration_tva(conn, org, date(2026, 2, 1), date(2026, 2, 28), EDITE),
            "06-cotisations-cnps": impression.imprimer_etat_cnps(conn, org, date(2026, 3, 1), EDITE),
            "07-impots-sur-salaires": impression.imprimer_etat_its(conn, org, date(2026, 3, 1), EDITE),
            "08-bulletin-de-paie": impression.imprimer_bulletin(conn, org, "M001", date(2026, 3, 1), EDITE),
            "09-livre-de-paie": impression.imprimer_livre_de_paie(conn, org, date(2026, 3, 1), EDITE),
            "10-facture": impression.imprimer_facture(conn, org, d["facture"], EDITE),
            "11-balance-agee": impression.imprimer_balance_agee(conn, org, T1[1], EDITE),
            "12-etat-du-stock": impression.imprimer_etat_du_stock(conn, org, EDITE),
            "14-lettre-de-confirmation": impression.imprimer_lettre_de_confirmation(conn, org, "SIVOP", T1[1], EDITE),
            "15-recu-de-reglement": impression.imprimer_recu(conn, org, "REC-2026-0001", EDITE),
            "16-fiche-de-stock": impression.imprimer_fiche_de_stock(conn, org, "RIZ25", EDITE),
            "17-attestation-de-travail": impression.imprimer_attestation_de_travail(conn, org, "M001", EDITE),
            "18-attestation-de-salaire": impression.imprimer_attestation_de_salaire(conn, org, "M001", edite_le=EDITE),
            "19-contrat-de-travail": impression.imprimer_contrat_de_travail(conn, org, "M002", EDITE),
        })
    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    for nom, html in sorted(documents.items()):
        fichier = sortie / f"{nom}.html"
        fichier.write_text(html, encoding="utf-8")
        if chrome:
            subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
                            f"--print-to-pdf={sortie / (nom + '.pdf')}", fichier.as_uri()], check=True, capture_output=True, timeout=120)
    print(f"{len(documents)} documents dans {sortie}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "exemples"))
