"""Assemble le dossier « moteur » de l'installateur Windows, sans Windows :
Python 3.13 (paquets conda-forge), PostgreSQL 17 (paquet npm embedded-postgres), dependances du service (roues win_amd64),
service, application web et scripts SQL.
Usage : python3 scripts/assembler_moteur_windows.py SORTIE [CACHE]"""
from packaging.specifiers import SpecifierSet
from packaging.version import Version
import io, json, re, shutil, subprocess, sys, tarfile, urllib.request, zipfile
from pathlib import Path

import zstandard

DEPOT = Path(__file__).resolve().parents[1]
SORTIE = Path(sys.argv[1]); CACHE = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/cache_moteur"); CACHE.mkdir(parents=True, exist_ok=True)
CF = "https://conda.anaconda.org/conda-forge/win-64/"
PG_NPM = "@embedded-postgres/windows-x64@17.12.0-beta.19"
# Paquets conda necessaires a un Python autonome (sans tcl/tk ni outils de developpement).
VOULUS = ["python", "bzip2", "libexpat", "libffi", "liblzma", "libmpdec", "libsqlite", "libzlib", "openssl", "vc14_runtime", "ucrt", "vc"]


def telecharger(url: str, dest: Path) -> Path:
    if not dest.exists():
        print("  telechargement", url.split("/")[-1])
        with urllib.request.urlopen(url, timeout=300) as r, open(dest.with_suffix(".tmp"), "wb") as f:
            shutil.copyfileobj(r, f)
        dest.with_suffix(".tmp").replace(dest)
    return dest


def cle(v: str):
    return [int(x) if x.isdigit() else 0 for x in re.split(r"[._]", v)]


def extraire_conda(fichier: Path, dest: Path):
    """Un paquet .conda est un zip contenant pkg-*.tar.zst ; un .tar.bz2 est une archive classique."""
    if fichier.name.endswith(".conda"):
        with zipfile.ZipFile(fichier) as z:
            nom = next(n for n in z.namelist() if n.startswith("pkg-") and n.endswith(".tar.zst"))
            brut = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(z.read(nom)))
            with tarfile.open(fileobj=brut, mode="r|") as t:
                t.extractall(dest, filter="data")
    else:
        with tarfile.open(fichier) as t:
            t.extractall(dest, filter="data")


def python_windows(dest: Path):
    d = json.load(urllib.request.urlopen(CF + "current_repodata.json", timeout=120))
    tous = {**d["packages"], **d.get("packages.conda", {})}
    par_nom: dict[str, list] = {}
    for fn, v in tous.items():
        par_nom.setdefault(v["name"], []).append((fn, v))
    py = sorted((x for x in par_nom["python"] if x[1]["version"].startswith("3.13.") and "cp313" in x[1]["build"] and "freethreading" not in x[1]["build"]),
                key=lambda x: (cle(x[1]["version"]), x[1].get("build_number", 0)))[-1]
    choisis = {"python": py}
    for dep in py[1]["depends"]:
        morceaux = dep.split()
        nom = morceaux[0]
        if nom not in VOULUS or nom in choisis:
            continue
        if len(morceaux) == 3 and not any(c in morceaux[1] for c in "<>=*"):  # version et construction exactes
            choisis[nom] = next(x for x in par_nom[nom] if x[1]["version"] == morceaux[1] and x[1]["build"] == morceaux[2])
        else:
            # La plus recente des versions qui respecte la contrainte du paquet python (ex. openssl >=3.5.9,<4.0a0).
            contrainte = SpecifierSet(morceaux[1], prereleases=True) if len(morceaux) > 1 else SpecifierSet()
            def admis(x):
                try:
                    return Version(x[1]["version"]) in contrainte
                except Exception:
                    return False  # anciennes numerotations (1.0.2u) : jamais retenues
            ok = [x for x in par_nom[nom] if admis(x)]
            choisis[nom] = sorted(ok, key=lambda x: (cle(x[1]["version"]), x[1].get("build_number", 0)))[-1]
    brut = CACHE / "python_brut"; shutil.rmtree(brut, ignore_errors=True); brut.mkdir()
    for nom, (fn, v) in choisis.items():
        extraire_conda(telecharger(CF + fn, CACHE / fn), brut)
    print("  python", py[1]["version"], "+", ", ".join(sorted(set(choisis) - {"python"})))
    # Mise en page autonome : tout a cote de python.exe, comme la distribution « embeddable » officielle.
    dest.mkdir(parents=True)
    for nom in ("python.exe", "pythonw.exe"):
        shutil.copy2(brut / nom, dest / nom)
    for dll in list(brut.glob("*.dll")) + list((brut / "Library" / "bin").glob("*.dll")):
        shutil.copy2(dll, dest / dll.name)
    shutil.copytree(brut / "DLLs", dest / "DLLs", ignore=shutil.ignore_patterns("_tkinter.pyd", "vcamp140.dll", "tcl*", "tk*"))
    (dest / "vcamp140.dll").unlink(missing_ok=True)
    for dll in (brut / "Library" / "bin").glob("*.dll"):
        shutil.copy2(dll, dest / "DLLs" / dll.name)
    shutil.copytree(brut / "Lib", dest / "Lib", ignore=shutil.ignore_patterns("test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip", "__pycache__", "site-packages"))
    (dest / "Lib" / "site-packages").mkdir(exist_ok=True)
    (dest / "python313._pth").write_text("python313.zip\nDLLs\nLib\nLib\\site-packages\n..\\service\nimport site\n")
    return py[1]["version"]


def dependances(dest: Path):
    exigences = [l.strip() for l in (DEPOT / "service" / "requirements.txt").read_text().splitlines() if l.strip() and not l.startswith("#")]
    cible = dest / "Lib" / "site-packages"
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--no-compile", "--target", str(cible), "--platform", "win_amd64",
                    "--python-version", "3.13", "--implementation", "cp", "--only-binary=:all:", *exigences], check=True)


def postgres(dest: Path):
    tar = CACHE / "pg_win.tgz"
    if not tar.exists():
        out = subprocess.run([shutil.which("npm") or "npm", "pack", PG_NPM, "--silent"], cwd=CACHE, capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1]
        (CACHE / out).replace(tar)
    with tarfile.open(tar) as t:
        t.extractall(CACHE / "pg_win", filter="data")
    natif = CACHE / "pg_win" / "package" / "native"
    shutil.copytree(natif, dest, ignore=shutil.ignore_patterns("include", "pkgconfig", "*.a", "testplug.dll", "wx*.dll", "pgAdmin*", "doc"))
    # PostgreSQL a besoin du meme runtime Visual C++ que Python : il est emporte, rien a installer sur l'ordinateur.
    for nom in ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll"):
        src = CACHE / "python_brut" / "Library" / "bin" / nom
        src = src if src.exists() else CACHE / "python_brut" / nom
        if src.exists():
            shutil.copy2(src, dest / "bin" / nom)
    # Extensions facultatives qui exigent Perl, Python 3.12 ou Tcl : non utilisees, donc retirees.
    for motif in ("*plperl*", "*plpython3*", "pltcl*", "system_stats*"):
        for p in list((dest / "lib").glob(motif)) + list((dest / "share" / "extension").glob(motif)):
            p.unlink()
    # Outils graphiques inutiles : on garde le serveur, initdb et pg_ctl.
    for p in (dest / "bin").glob("*.exe"):
        if p.name not in ("postgres.exe", "initdb.exe", "pg_ctl.exe"):
            p.unlink()


def main():
    shutil.rmtree(SORTIE, ignore_errors=True); SORTIE.mkdir(parents=True)
    print("== Python"); version = python_windows(SORTIE / "python")
    print("== Dependances"); dependances(SORTIE / "python")
    print("== PostgreSQL"); postgres(SORTIE / "pg")
    print("== Service, application, scripts SQL")
    shutil.copytree(DEPOT / "service" / "api", SORTIE / "service" / "api", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(DEPOT / "service" / "compta", SORTIE / "service" / "compta", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(DEPOT / "web", SORTIE / "web")
    (SORTIE / "sql").mkdir()
    shutil.copytree(DEPOT / "supabase" / "local", SORTIE / "sql" / "local"); shutil.copytree(DEPOT / "supabase" / "migrations", SORTIE / "sql" / "migrations")
    taille = sum(p.stat().st_size for p in SORTIE.rglob("*") if p.is_file())
    print(f"Termine : Python {version}, {taille/1e6:.0f} Mo dans {SORTIE}")


main()
