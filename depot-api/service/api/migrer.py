"""Applique les scripts SQL du dossier fourni, dans l'ordre, une seule fois chacun (version ordinateur).

Usage : python -m api.migrer DOSSIER_SQL   (la base est celle de COMPTA_DATABASE_URL)
Le dossier contient local/*.sql (authentification locale) puis migrations/*.sql (le moteur comptable).
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import psycopg

# Une valeur d'enumeration ajoutee ne peut pas servir dans la meme transaction : on l'execute a part.
_AJOUT_ENUM = re.compile(r"^\s*alter\s+type\s+.+\s+add\s+value\s+.+;\s*$", re.IGNORECASE | re.MULTILINE)


def _morceaux(sql: str) -> list[str]:
    morceaux, debut = [], 0
    for m in _AJOUT_ENUM.finditer(sql):
        morceaux += [sql[debut:m.start()], m.group(0)]
        debut = m.end()
    morceaux.append(sql[debut:])
    return [m for m in morceaux if m.strip()]


def appliquer(dossier: Path, dsn: str) -> list[str]:
    fichiers = sorted((dossier / "local").glob("*.sql")) + sorted((dossier / "migrations").glob("*.sql"))
    faits: list[str] = []
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("create table if not exists public.scripts_appliques (nom text primary key, applique_le timestamptz not null default now())")
        deja = {r[0] for r in conn.execute("select nom from public.scripts_appliques")}
        for f in fichiers:
            nom = f"{f.parent.name}/{f.name}"
            if nom in deja:
                continue
            try:
                for morceau in _morceaux(f.read_text(encoding="utf-8")):
                    conn.execute(morceau)
            except Exception as e:
                raise SystemExit(f"Echec du script {nom} : {e}") from e
            conn.execute("insert into public.scripts_appliques (nom) values (%s)", (nom,))
            faits.append(nom)
    return faits


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    appliques = appliquer(Path(sys.argv[1]), os.environ["COMPTA_DATABASE_URL"])
    print(f"{len(appliques)} script(s) applique(s)")
