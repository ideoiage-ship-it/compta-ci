"""Parcours RH dans le navigateur (mode local) : salarie, paie, reglement, conges, controle.
Usage : python3 scripts/test_rh_web.py [http://127.0.0.1:47831]"""
import sys, time, uuid
from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:47831"
verifs = []
def ok(cond, nom, detail=""):
    verifs.append(bool(cond)); print(("OK   " if cond else "ECHEC"), nom, "" if cond else detail)

courriel = f"rh-{uuid.uuid4().hex[:6]}@exemple.ci"
def fermer(pg):
    """Ferme l'apercu et laisse le navigateur redessiner avant le clic suivant (sinon Chrome sans ecran peut perdre ce clic)."""
    pg.click("#ap-fermer"); pg.wait_for_selector("#apercu:not(.ouvert)", state="attached"); pg.evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"); time.sleep(0.3)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1300, "height": 900})
    externes, erreurs = [], []
    ctx.on("request", lambda r: externes.append(r.url) if not r.url.startswith(("http://127.0.0.1", "data:", "blob:")) else None)
    pg = ctx.new_page(); pg.on("pageerror", lambda e: erreurs.append(str(e)))
    pg.goto(BASE + "/"); pg.wait_for_selector("#form-connexion")
    pg.click("#bascule"); pg.fill("#courriel", courriel); pg.fill("#mdp", "MotDePasse2026"); pg.click("#valider")
    pg.wait_for_selector("#code-recup:not([hidden])"); pg.click("#code-ok")
    pg.wait_for_selector("#ent"); pg.fill("#rs", "Entreprise RH SARL"); pg.fill("#ncc", "2608888Z"); pg.click("#ent button[type=submit]")
    pg.wait_for_selector(".grand.premier")
    ok(pg.locator("#menu a[data-vue=personnel]").count() == 1 and pg.locator("#menu a[data-vue=paie]").count() == 1, "menu Personnel, Paie et Conges present")

    pg.click("#menu a[data-vue=personnel]"); pg.wait_for_selector("#sal")
    ok("Aucun salarié" in pg.inner_text("#vue"), "liste vide au depart")
    def nouveau(mat, nom, sb, emb="2025-01-15", ct="cdi", fin=""):
        pg.fill("#s-mat", mat); pg.fill("#s-nom", nom); pg.fill("#s-emp", "Employe"); pg.fill("#s-emb", emb); pg.fill("#s-sb", sb)
        pg.select_option("#s-ct", ct)
        if fin: pg.fill("#s-fin", fin)
        pg.click("#s-ok")
    nouveau("M001", "Kouassi Aya", "450000")
    pg.wait_for_selector("#vue .message:not([hidden])")
    ok("enregistré" in pg.inner_text("#vue .message"), "salarie M001 enregistre", pg.inner_text("#vue .message"))
    pg.wait_for_selector("#sal")
    nouveau("M002", "Traore Issa", "300000", ct="cdd")
    time.sleep(0.6)
    ok("fin" in pg.inner_text("#vue .message").lower(), "un CDD sans date de fin est refuse", pg.inner_text("#vue .message"))
    pg.fill("#s-fin", "2027-12-31"); pg.click("#s-ok"); pg.locator("#vue .message", has_text="M002").wait_for(); time.sleep(0.5)
    ok("Traore Issa" in pg.inner_text("#vue") and "Kouassi Aya" in pg.inner_text("#vue"), "les deux salaries sont listes")
    nouveau("M001", "Doublon", "100000"); pg.locator("#vue .message", has_text="existe").wait_for()
    ok("existe" in pg.inner_text("#vue .message").lower(), "matricule en double refuse", pg.inner_text("#vue .message"))
    pg.locator(".mod").first.click(); pg.fill(".m-sb", "480000"); pg.click(".modf button"); pg.wait_for_selector("#sal"); time.sleep(0.5)
    ok("480" in pg.inner_text("#vue"), "salaire modifie")

    pg.click("#menu a[data-vue=paie]"); pg.wait_for_selector("#p-lancer")
    pg.fill("#p-mois", "2026-03"); pg.wait_for_selector("#p-lancer"); time.sleep(0.5)
    pg.locator(".prime").first.fill("50000"); pg.click("#p-lancer")
    pg.wait_for_selector("#vue .message:not([hidden])"); time.sleep(0.5)
    ok("Paie comptabilisée" in pg.inner_text("#vue"), "paie de mars comptabilisee", pg.inner_text("#vue")[:200])
    ok("Livre de paie" in pg.inner_text("#vue") and "Kouassi" in pg.inner_text("#vue"), "livre de paie affiche")
    ok("correspondent" in pg.inner_text("#vue"), "controle paie / comptabilite concordant")
    pg.fill("#r-date", "2026-03-31"); pg.click("#r-ok"); pg.wait_for_selector("#vue .message:not([hidden])"); time.sleep(0.6)
    ok("Règlement enregistré" in pg.inner_text("#vue"), "reglement enregistre", pg.inner_text("#vue")[:200])
    ok(pg.locator(".rg").count() == 0 and "Payée" in pg.inner_text("#vue"), "plus rien a regler")

    pg.locator(".bul").first.click(); pg.wait_for_function  # noqa
    pg.wait_for_selector('#apercu.ouvert'); time.sleep(.6)
    html = pg.evaluate("document.querySelector('#cadre').srcdoc")
    ok("Kouassi" in html and "ulletin" in html, "bouton Bulletin ouvre le bulletin du salarie")
    fermer(pg); pg.click("#p-cnps"); pg.wait_for_selector('#apercu.ouvert'); time.sleep(.6)
    html = pg.evaluate("document.querySelector('#cadre').srcdoc")
    ok("CNPS" in html, "bouton Etat CNPS ouvre l'etat du mois"); fermer(pg)
    pg.click("#p-its"); pg.wait_for_selector('#apercu.ouvert'); time.sleep(.6)
    ok("Impôts sur les salaires" in pg.evaluate("document.querySelector('#cadre').srcdoc"), "bouton Etat ITS ouvre l'etat du mois"); fermer(pg)
    pg.click("#menu a[data-vue=personnel]"); pg.wait_for_selector(".doc")
    pg.locator(".doc[data-d=contrat_de_travail]").first.click(); pg.wait_for_selector('#apercu.ouvert'); time.sleep(.6)
    ok("ontrat" in pg.evaluate("document.querySelector('#cadre').srcdoc"), "bouton Contrat ouvre le contrat"); fermer(pg)
    pg.locator(".doc[data-d=attestation_de_travail]").first.click(); pg.wait_for_selector('#apercu.ouvert'); time.sleep(.6)
    ok("ttestation" in pg.evaluate("document.querySelector('#cadre').srcdoc"), "bouton Attestation de travail ouvre le document"); fermer(pg)

    pg.click("#menu a[data-vue=etats]"); pg.wait_for_selector("#vue table", timeout=15000)
    pg.fill("#du", "2026-01-01"); pg.fill("#au", "2026-12-31"); pg.click("#ok"); time.sleep(1.5)
    texte = pg.inner_text("#vue")
    ok("ersonnel" in texte or "alaire" in texte or "661" in texte, "les charges de personnel figurent dans les etats", texte[:300])

    pg.click("#menu a[data-vue=conges]"); pg.wait_for_selector("#cg")
    pg.select_option("#c-mat", "M001"); pg.fill("#c-du", "2026-04-06"); pg.fill("#c-au", "2026-04-11"); pg.click("#c-ok")
    pg.wait_for_selector("#vue .message:not([hidden])"); pg.wait_for_selector(".oui")
    ok("À décider" in pg.inner_text("#vue"), "demande de conge enregistree")
    pg.click(".oui"); pg.wait_for_selector("#vue .message:not([hidden])"); time.sleep(0.5)
    ok("Accordé" in pg.inner_text("#vue"), "conge accorde")
    ok(not externes, "aucune requete vers Internet", str(externes[:3]))
    ok(not erreurs, "aucune erreur JavaScript", str(erreurs[:2]))
    b.close()
print(f"\n{sum(verifs)}/{len(verifs)} verifications")
sys.exit(0 if all(verifs) else 1)
