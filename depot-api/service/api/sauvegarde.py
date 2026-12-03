"""Sauvegarde et restauration de la base de la version ordinateur (la base doit etre arretee pendant l'operation).

Usage : python -m api.sauvegarde creer|restaurer DONNEES FICHIER.zip
        python -m api.sauvegarde verifier FICHIER.zip
        python -m api.sauvegarde auto DONNEES DOSSIER      (une copie par jour, les 7 dernieres sont gardees)
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path

IGNORES = {"postmaster.pid", "postmaster.opts"}
VERSION_FORMAT = 1


def creer(donnees: Path, fichier: Path) -> Path:
    if not (donnees / "PG_VERSION").exists():
        raise SystemExit("Dossier de données introuvable")
    fichier.parent.mkdir(parents=True, exist_ok=True)
    temporaire = fichier.with_suffix(".partiel")
    with zipfile.ZipFile(temporaire, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.writestr("compta-ci.json", json.dumps({"format": VERSION_FORMAT, "date": datetime.now().isoformat(timespec="seconds"),
                                                  "pg": (donnees / "PG_VERSION").read_text().strip()}))
        for p in sorted(donnees.rglob("*")):
            if p.is_symlink() or p.name in IGNORES:
                continue
            nom = "pgdata/" + p.relative_to(donnees).as_posix()
            if p.is_dir():
                z.writestr(nom + "/", "")  # les dossiers vides comptent : PostgreSQL refuse de demarrer s'il en manque
            elif p.is_file():
                z.write(p, nom)
    temporaire.replace(fichier)
    verifier(fichier)
    return fichier


def verifier(fichier: Path) -> dict:
    try:
        with zipfile.ZipFile(fichier) as z:
            if z.testzip() is not None:
                raise SystemExit("Fichier de sauvegarde abîmé")
            noms = set(z.namelist())
            if "compta-ci.json" not in noms or "pgdata/PG_VERSION" not in noms:
                raise SystemExit("Ce fichier n'est pas une sauvegarde Compta-CI")
            infos = json.loads(z.read("compta-ci.json"))
            if any(n.startswith("/") or ".." in Path(n).parts for n in noms):
                raise SystemExit("Fichier de sauvegarde non sûr")
            return infos
    except zipfile.BadZipFile:
        raise SystemExit("Fichier de sauvegarde illisible") from None


def restaurer(donnees: Path, fichier: Path) -> None:
    infos = verifier(fichier)
    actuelle = (donnees / "PG_VERSION").read_text().strip() if (donnees / "PG_VERSION").exists() else None
    if actuelle and infos.get("pg") != actuelle:
        raise SystemExit(f"Sauvegarde incompatible (version {infos.get('pg')}, attendue {actuelle})")
    ancien = donnees.with_name(donnees.name + ".avant-restauration-" + time.strftime("%Y%m%d-%H%M%S"))
    if donnees.exists():
        donnees.rename(ancien)
    try:
        donnees.mkdir(parents=True)
        with zipfile.ZipFile(fichier) as z:
            for n in z.namelist():
                if n.startswith("pgdata/") and n.endswith("/"):
                    (donnees / n[len("pgdata/"):]).mkdir(parents=True, exist_ok=True)
                elif n.startswith("pgdata/"):
                    cible = donnees / n[len("pgdata/"):]
                    cible.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(n) as src, open(cible, "wb") as dst:
                        shutil.copyfileobj(src, dst)
        if not (donnees / "PG_VERSION").exists():
            raise SystemExit("Restauration incomplète")
        os.chmod(donnees, 0o700)  # PostgreSQL exige un dossier reserve a son proprietaire (sans effet sous Windows)
    except BaseException:
        shutil.rmtree(donnees, ignore_errors=True)
        if ancien.exists():
            ancien.rename(donnees)
        raise
    # Ne garder que la derniere version remplacee, pour ne pas remplir le disque.
    for vieux in sorted(donnees.parent.glob(donnees.name + ".avant-restauration-*"))[:-1]:
        shutil.rmtree(vieux, ignore_errors=True)


def auto(donnees: Path, dossier: Path, garder: int = 7) -> None:
    dossier.mkdir(parents=True, exist_ok=True)
    existantes = sorted(dossier.glob("auto-*.zip"))
    if existantes and time.time() - existantes[-1].stat().st_mtime < 20 * 3600:
        return
    creer(donnees, dossier / time.strftime("auto-%Y%m%d-%H%M.zip"))
    for vieille in sorted(dossier.glob("auto-*.zip"))[:-garder]:
        vieille.unlink()


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 3 and a[0] == "creer":
        print(creer(Path(a[1]), Path(a[2])))
    elif len(a) == 3 and a[0] == "restaurer":
        restaurer(Path(a[1]), Path(a[2]))
    elif len(a) == 2 and a[0] == "verifier":
        verifier(Path(a[1]))
    elif len(a) == 3 and a[0] == "auto":
        auto(Path(a[1]), Path(a[2]))
    else:
        raise SystemExit(__doc__)
