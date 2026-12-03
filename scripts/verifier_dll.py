"""Verifie, sans Windows, que chaque programme et module natif du moteur trouve toutes ses bibliotheques (.dll).
Une bibliotheque est trouvee si elle est dans le meme dossier, dans un dossier du chemin de recherche prevu, ou fournie par Windows.
Usage : python3 scripts/verifier_dll.py MOTEUR"""
import re, sys
from pathlib import Path
import pefile

MOTEUR = Path(sys.argv[1])
SYSTEME = re.compile(r"^(api-ms-win-|ext-ms-win-)|^(kernel32|user32|advapi32|ws2_32|ntdll|shell32|ole32|oleaut32|bcrypt|crypt32|secur32|shlwapi|version|winmm|iphlpapi|userenv|msvcrt|rpcrt4|gdi32|comdlg32|comctl32|imm32|setupapi|wsock32|mswsock|dbghelp|netapi32|psapi|normaliz|wldap32|ucrtbase|cfgmgr32|powrprof|dnsapi|uxtheme|dwmapi|shcore|mpr|ncrypt|winhttp|wintrust|nsi|rstrtmgr|sspicli|cryptsp|bcryptprimitives|propsys|d3d11|dxgi|d3dcompiler_47|dwrite|d2d1|msi|wtsapi32|netutils|samcli|wkscli|cabinet|ncrypt)\.dll$", re.I)
CRT_FOURNI = re.compile(r"^(vcruntime140(_1)?|msvcp140(_1|_2|_atomic_wait|_codecvt_ids)?|concrt140|vcomp140)\.dll$", re.I)  # runtime Visual C++ emporte dans le moteur

dossiers_python = [MOTEUR / "python", MOTEUR / "python" / "DLLs"]
def cherchables(fichier: Path) -> list[Path]:
    # Windows cherche : dossier du module, dossier du programme, puis les dossiers ajoutes par le programme (DLLs).
    base = [fichier.parent]
    if str(fichier).startswith(str(MOTEUR / "python")):
        base += dossiers_python
        # Les bibliotheques empaquetees avec une roue (psycopg_binary.libs, cryptography...) sont declarees par la roue.
        base += [p for p in fichier.parents if p.name.endswith(".libs")]
        base += list((MOTEUR / "python" / "Lib" / "site-packages").glob("*.libs"))
    if str(fichier).startswith(str(MOTEUR / "pg")):
        base += [MOTEUR / "pg" / "bin"]
    return base

manquants, verifies = {}, 0
cibles = [p for p in MOTEUR.rglob("*") if p.suffix.lower() in (".exe", ".dll", ".pyd") and p.is_file()]
for f in cibles:
    try:
        pe = pefile.PE(str(f), fast_load=True); pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
    except Exception:
        continue
    if pe.FILE_HEADER.Machine != 0x8664:
        manquants.setdefault(f"{f.relative_to(MOTEUR)} n'est pas 64 bits", set())
    verifies += 1
    for imp in getattr(pe, "DIRECTORY_ENTRY_IMPORT", []):
        nom = imp.dll.decode()
        if SYSTEME.match(nom) or CRT_FOURNI.match(nom) and any((d / nom).exists() for d in cherchables(f)):
            continue
        if any((d / nom).exists() or (d / nom.lower()).exists() for d in cherchables(f)):
            continue
        if re.match(r"^python3\d*\.dll$", nom, re.I) and (MOTEUR / "python" / nom).exists():
            continue
        manquants.setdefault(f"{f.relative_to(MOTEUR)}", set()).add(nom)
print(f"{verifies} fichiers natifs examines")
if manquants:
    for k, v in sorted(manquants.items()):
        print("MANQUE", k, sorted(v))
    sys.exit(1)
print("Toutes les bibliotheques sont presentes.")
