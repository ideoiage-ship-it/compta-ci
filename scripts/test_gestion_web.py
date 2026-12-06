"""Parcours de gestion dans le navigateur (mode local) : demarrage, tiers, devis, projet, associes, courrier, immobilisation, pilotage, archive.
Usage : python3 scripts/test_gestion_web.py [http://127.0.0.1:47831]"""
import sys, time, uuid
from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:47831"
verifs = []
def ok(cond, nom, detail=""):
    verifs.append(bool(cond)); print(("OK   " if cond else "ECHEC"), nom, "" if cond else detail)

courriel = f"gest-{uuid.uuid4().hex[:6]}@exemple.ci"
def fermer(pg):
    pg.click("#ap-fermer"); pg.wait_for_selector("#apercu:not(.ouvert)", state="attached"); pg.evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"); time.sleep(0.3)
def vue(pg, nom, attendu):
    pg.click(f"#menu a[data-vue={nom}]"); pg.wait_for_selector(attendu); time.sleep(0.3)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1300, "height": 900}, accept_downloads=True)
    externes, erreurs = [], []
    ctx.on("request", lambda r: externes.append(r.url) if not r.url.startswith(("http://127.0.0.1", "data:", "blob:")) else None)
    pg = ctx.new_page(); pg.on("pageerror", lambda e: erreurs.append(str(e)))
    pg.on("dialog", lambda d: d.accept())
    pg.goto(BASE + "/"); pg.wait_for_selector("#form-connexion")
    pg.click("#bascule"); pg.fill("#courriel", courriel); pg.fill("#mdp", "MotDePasse2026"); pg.click("#valider")
    pg.wait_for_selector("#code-recup:not([hidden])"); pg.click("#code-ok")
    pg.wait_for_selector("#ent"); pg.fill("#rs", "Gestion Plus SARL"); pg.fill("#ncc", "2607777Z"); pg.click("#ent button[type=submit]")
    pg.wait_for_selector(".grand.premier")
    for v in ("demarrage", "aide", "declarations", "tiers", "devis", "projets", "immos", "associes", "pilotage", "courriers", "cloture", "archives"):
        ok(pg.locator(f"#menu a[data-vue={v}]").count() == 1, f"menu : {v}")

    vue(pg, "demarrage", ".progression")
    ok("sur 6" in pg.inner_text("#vue") and pg.get_attribute(".progression", "role") == "progressbar", "demarrage guide avec barre d'avancement")

    vue(pg, "tiers", "#t-form")
    pg.fill("#t-nom", "Maquis du Plateau"); pg.fill("#t-ncc", "1900001A"); pg.click("#t-ok"); pg.locator("#vue .message", has_text="enregistré").wait_for(); time.sleep(0.4)
    ok("Maquis du Plateau" in pg.inner_text("#vue"), "tiers enregistre")
    pg.fill("#t-rech", "zzz"); ok("Aucun résultat" in pg.inner_text("#t-liste"), "recherche de tiers")

    vue(pg, "devis", "#d-form")
    pg.fill("#d-client", "Hôtel Ivoire"); pg.fill(".l-des", "Conception"); pg.fill(".l-qte", "2"); pg.fill(".l-pu", "150000")
    ok("TTC" in pg.inner_text("#d-total") and "354" in pg.inner_text("#d-total"), "total du devis calcule en direct", pg.inner_text("#d-total"))
    pg.click("#d-ok"); pg.locator("#vue .message", has_text="Devis enregistré").wait_for(); time.sleep(0.4)
    ok("DEV-" in pg.inner_text("#vue"), "devis numerote")
    pg.click(".imp"); pg.wait_for_selector("#apercu.ouvert")
    ok("Hôtel Ivoire" in pg.frame_locator("#cadre").locator("body").inner_text(), "apercu du devis")
    fermer(pg)
    pg.click(".acc"); pg.wait_for_selector("#vue .progression"); time.sleep(0.4)
    ok("PRJ-" in pg.inner_text("#vue") and "300" in pg.inner_text("#vue"), "devis accepte : projet cree", pg.inner_text("#vue")[:200])
    pg.click(".fin"); pg.locator("#vue .message", has_text="livré").wait_for(); time.sleep(0.4)
    ok("100 %" in pg.inner_text("#vue"), "jalon livre : avancement 100 %")

    vue(pg, "associes", "#a-form")
    pg.fill("#a-nom", "Koffi Yao"); pg.click("#a-ok"); pg.wait_for_selector("#o-form"); time.sleep(0.4)
    pg.select_option("#o-nat", "souscription"); pg.fill("#o-parts", "600"); pg.fill("#o-mt", "6000000"); pg.click("#op-ok"); pg.locator("#vue .message", has_text="comptabilisée").wait_for(); time.sleep(0.4)
    ok("6 000 000" in pg.inner_text("#vue").replace(" ", " ").replace("\xa0", " "), "souscription enregistree", pg.inner_text("#vue")[:300])
    pg.select_option("#o-nat", "liberation"); pg.fill("#o-mt", "99000000"); pg.click("#op-ok"); time.sleep(0.8)
    ok("dépasse" in pg.inner_text("#vue .message"), "liberation superieure au capital refusee", pg.inner_text("#vue .message"))
    pg.click("#reg-imp"); pg.wait_for_selector("#apercu.ouvert"); ok("Koffi Yao" in pg.frame_locator("#cadre").locator("body").inner_text(), "registre imprimable"); fermer(pg)

    vue(pg, "courriers", "#c-form")
    pg.fill("#c-dest", "Direction des impôts"); pg.fill("#c-objet", "Demande de délai"); pg.fill("#c-corps", "Madame, Monsieur,\nNous sollicitons un délai."); pg.click("#cr-ok")
    pg.locator("#vue .message", has_text="Brouillon").wait_for(); time.sleep(0.4)
    pg.click(".val"); pg.locator("#vue .message", has_text="COUR-").wait_for()
    ok("Validé" in pg.inner_text("#vue"), "courrier valide et numerote", pg.inner_text("#vue .message"))

    vue(pg, "immos", "#i-form")
    pg.fill("#i-lib", "Camion"); pg.fill("#i-cpt", "245"); pg.fill("#i-val", "12000000"); pg.fill("#i-date", "2026-01-01"); pg.click("#i-ok"); pg.locator("#vue .message", has_text="enregistrée").wait_for(); time.sleep(0.4)
    ok("Camion" in pg.inner_text("#vue"), "immobilisation enregistree")
    pg.click("#dot-ok"); pg.locator("#vue .message").first.wait_for(); time.sleep(0.5)

    vue(pg, "pilotage", "#v-form")
    pg.fill("#v-flux", "5000000"); pg.click("#v-ok"); pg.wait_for_selector("#v-res table"); 
    ok("Prudent" in pg.inner_text("#v-res") and "Plan tenu" in pg.inner_text("#v-res"), "valorisation en deux scenarios")
    pg.click("#e-ok"); pg.wait_for_selector("#e-res strong")
    ok("emprunter" in pg.inner_text("#e-res"), "capacite d'emprunt")
    pg.fill("#v-gt", "30"); pg.click("#v-ok"); time.sleep(0.8)
    ok("inférieure" in pg.inner_text("#vue .message").lower() or "inferieure" in pg.inner_text("#vue .message").lower(), "hypothese incoherente refusee", pg.inner_text("#vue .message"))

    vue(pg, "cloture", "#cl-ok")
    ok("Contrôles" in pg.inner_text("#vue"), "controles de cloture affiches")

    vue(pg, "archives", "#ar-form")
    with pg.expect_download() as d: pg.click("#ar-ok")
    ok(d.value.suggested_filename.endswith(".zip"), "archive ZIP telechargee", d.value.suggested_filename)
    pg.set_input_files("#im-fic", {"name": "reprise.csv", "mimeType": "text/csv", "buffer": b"date;journal;piece;libelle;compte;debit;credit\n2026-01-15;OD;REP-001;Reprise;521;1000;0\n2026-01-15;OD;REP-001;Reprise;101;0;1000\n"})
    pg.click("#im-ok"); pg.locator("#vue .message", has_text="Import").wait_for()
    ok("réussi" in pg.inner_text("#vue .message"), "reprise de l'historique", pg.inner_text("#vue .message"))

    vue(pg, "declarations", "#dc-disa")
    ok("DISA" in pg.inner_text("#vue") and "Revue fiscale" in pg.inner_text("#vue"), "declarations sociales affichees")
    pg.click("#dc-dasc"); pg.wait_for_selector("#apercu.ouvert"); ok("DASC" in pg.frame_locator("#cadre").locator("body").inner_text(), "DASC imprimable"); fermer(pg)
    with pg.expect_download() as d2: pg.click("#dc-csv")
    ok(d2.value.suggested_filename.startswith("disa-"), "export e-DISA", d2.value.suggested_filename)

    vue(pg, "aide", "#g-rech"); pg.fill("#g-rech", "BFR")
    ok("Besoin en fonds" in pg.inner_text("#g-liste") and "SYSCOHADA" not in pg.inner_text("#g-liste"), "glossaire filtrable")
    ok(not externes, "aucun acces externe", str(externes[:3])); ok(not erreurs, "aucune erreur JavaScript", str(erreurs[:3]))
    b.close()
print(f"\n{sum(verifs)}/{len(verifs)} verifications"); sys.exit(0 if all(verifs) else 1)
