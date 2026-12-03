"""Parcours du client web contre l'API locale. Captures dans /tmp/web_*.png"""
import json, time, uuid
import jwt, psycopg
from playwright.sync_api import sync_playwright

SECRET = "secret-de-test-uniquement-0123456789abcdef"
uid = str(uuid.uuid4())
with psycopg.connect("dbname=compta_test", autocommit=True) as c:
    c.execute("insert into auth.users (id) values (%s)", (uid,))
token = jwt.encode({"sub": uid, "aud": "authenticated", "exp": int(time.time()) + 900}, SECRET, algorithm="HS256")
verifs = []
def ok(cond, nom, detail=""):
    verifs.append((bool(cond), nom))
    print(("OK   " if cond else "ECHEC"), nom, "" if cond else detail)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    pg = b.new_page(viewport={"width": 1200, "height": 850})
    erreurs, echecs = [], []
    pg.on("pageerror", lambda e: erreurs.append(str(e)))
    pg.on("response", lambda r: echecs.append(f"{r.status} {r.url}") if r.status >= 400 and "localhost:8000" in r.url else None)
    pg.add_init_script(f"window.COMPTA_TEST_TOKEN = {json.dumps(token)};")
    pg.goto("http://localhost:8080/index.html")
    pg.wait_for_selector("#ent")
    ok(pg.is_visible("#ent"), "sans entreprise : ecran de creation")
    ok(pg.locator("#sc option").count() > 3, "liste des secteurs chargee")
    pg.fill("#rs", "Web Test SARL"); pg.fill("#ncc", "2605555Z"); pg.click("#ent button[type=submit]")
    pg.wait_for_selector(".grand.premier")
    ok("Web Test SARL" in pg.inner_text("#choix-entreprise"), "entreprise creee et selectionnee")
    ok(pg.locator("#menu a").count() == 7, "menu simple : 6 entrees + nouvelle entreprise")
    pg.screenshot(path="/tmp/web_accueil.png")

    # --- Saisie d'ecriture
    pg.click("#menu a[data-vue=ecritures]"); pg.wait_for_selector("#saisie")
    ok(pg.is_disabled("#enregistrer"), "enregistrement bloque tant que rien n'est saisi")
    pg.fill("#e-lib", "Apport en numeraire"); pg.fill("#e-piece", "AP-1")
    l = pg.locator("#le .le")
    l.nth(0).locator(".c").fill("521"); l.nth(0).locator(".db").fill("500 000")
    l.nth(1).locator(".c").fill("101"); l.nth(1).locator(".cr").fill("400000")
    ok(pg.is_disabled("#enregistrer") and "Écart" in pg.inner_text("#ecart"), "desequilibre : bouton bloque et ecart affiche", pg.inner_text("#eq"))
    l.nth(1).locator(".cr").fill("500000")
    ok(pg.is_enabled("#enregistrer") and "Équilibrée" in pg.inner_text("#ecart"), "equilibre : bouton actif", pg.inner_text("#eq"))
    pg.click("#plus-le"); ok(pg.locator("#le .le").count() == 3, "ajout d'une ligne")
    pg.click("#enregistrer"); pg.wait_for_selector("#vue .message:not([hidden])")
    ok("enregistrée" in pg.inner_text("#vue .message"), "ecriture enregistree", pg.inner_text("#vue .message"))
    pg.wait_for_selector("#res table tbody tr td")
    ok("Apport en numeraire" in pg.inner_text("#res") and "500 000" in pg.inner_text("#res"), "ecriture visible dans la recherche", pg.inner_text("#res"))
    pg.fill("#q", "zzzintrouvable"); pg.click("#chercher"); time.sleep(0.6)
    ok("Aucune écriture" in pg.inner_text("#res"), "recherche sans resultat")
    # Ligne a debit et credit a la fois : refusee cote ecran
    pg.fill("#e-lib", "Test double sens")
    l = pg.locator("#le .le")
    l.nth(0).locator(".c").fill("521"); l.nth(0).locator(".db").fill("100"); l.nth(0).locator(".cr").fill("100")
    l.nth(1).locator(".c").fill("101"); l.nth(1).locator(".cr").fill("100")
    ok(pg.is_disabled("#enregistrer"), "ligne avec debit et credit : bloquee")
    pg.screenshot(path="/tmp/web_saisie.png")

    # --- Factures clients
    pg.click("#menu a[data-vue=ventes]"); pg.wait_for_selector("#fact")
    pg.fill("#cl", "Maquis du Plateau"); pg.locator("#lf .lf").first.locator(".d").fill("Riz, sac de 25 kg")
    pg.locator("#lf .lf").first.locator(".q").fill("10"); pg.locator("#lf .lf").first.locator(".p").fill("16500")
    pg.click("#creer-facture"); pg.wait_for_selector("#vue .message:not([hidden])")
    ok("FAC-" in pg.inner_text("#vue .message"), "facture creee et emise", pg.inner_text("#vue .message"))
    ok("Maquis du Plateau" in pg.inner_text("#vue") and "À encaisser" in pg.inner_text("#vue"), "facture listee a encaisser")
    pg.click(".enc"); pg.wait_for_selector(".encf"); pg.click(".encf button")
    pg.wait_for_function("(document.querySelector('#vue .message')?.textContent||'').includes('soldée') || (document.querySelector('#vue .message')?.textContent||'').includes('Reste')")
    ok("soldée" in pg.inner_text("#vue .message"), "encaissement : facture soldee", pg.inner_text("#vue .message"))
    ok("Payée" in pg.inner_text("#vue"), "statut paye")

    # --- Accueil : chiffres
    pg.click("#menu a[data-vue=accueil]"); pg.wait_for_selector(".gros [data-n]"); time.sleep(1.2)
    txt = pg.inner_text("#vue")
    ok("165 000" in txt or "165000" in txt, "chiffre d'affaires de l'accueil", txt[:300])
    pg.screenshot(path="/tmp/web_accueil2.png")

    # --- A verifier
    pg.click("#menu a[data-vue=verifier]"); pg.wait_for_selector("#vue .carte")
    ok(True, "vue a verifier chargee")

    # --- Etats et documents
    pg.click("#espace"); pg.wait_for_selector("body[data-espace=pro]")
    ok(pg.locator("#menu a").count() == 12, "espace pro : menu lateral", str(pg.locator("#menu a").count()))
    pg.click("#menu a[data-vue=etats]"); pg.wait_for_selector("#res table")
    ok("701" in pg.inner_text("#res") and "521" in pg.inner_text("#res"), "balance avec comptes 701 et 521")
    pg.screenshot(path="/tmp/web_pro.png")
    pg.click("#menu a[data-vue=documents]"); pg.select_option("#doc", "etats_financiers"); pg.click("#ok")
    pg.wait_for_selector("#apercu.ouvert"); time.sleep(1.2)
    ok("TOTAL" in pg.frame_locator("#cadre").locator("body").inner_text(), "apercu des etats financiers")
    pg.screenshot(path="/tmp/web_document.png")
    pg.click("#ap-fermer"); ok(not pg.is_visible("#apercu"), "fermeture de l'apercu")

    # --- Banque
    pg.click("#menu a[data-vue=banque]"); pg.wait_for_selector("#fic")
    pg.set_input_files("#fic", files=[{"name": "releve.csv", "mimeType": "text/csv", "buffer": "Date;Libellé;Débit;Crédit\n20/02/2026;VERSEMENT;;100 000\n".encode()}])
    pg.click("#imp"); pg.wait_for_function("(document.querySelector('#vue .message')?.textContent||'').includes('importée')")
    ok("1 opération" in pg.inner_text("#vue .message"), "releve importe", pg.inner_text("#vue .message"))
    pg.fill("#sol", "100000"); pg.click("#rap"); pg.wait_for_selector("#res-rap")
    ok("Solde comptable" in pg.inner_text("#res-rap"), "rapprochement affiche")

    # --- Depot de piece : lecture automatique non activee en local
    pg.click("#menu a[data-vue=recues]"); pg.wait_for_selector("#fic-piece")
    pg.set_input_files("#fic-piece", files=[{"name": "f.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4 test"}])
    pg.click("#envoyer-piece"); pg.wait_for_function("(document.querySelector('#vue .message')?.textContent||'').includes('activée')")
    ok("pas encore activée" in pg.inner_text("#vue .message"), "lecture non activee : message clair", pg.inner_text("#vue .message"))

    # --- Course entre ecrans : reponse lente d'un ecran quitte entre-temps
    pg.evaluate("""() => { const f0 = window.fetch; window.__lent = true;
      window.fetch = (u, o) => (window.__lent && /\\/(balance|synthese)\\?/.test(String(u))) ? new Promise(r => setTimeout(r, 2500)).then(() => f0(u, o)) : f0(u, o); }""")
    pg.click("#menu a[data-vue=etats]"); time.sleep(0.3); pg.click("#menu a[data-vue=documents]")
    time.sleep(3.5)
    ok(pg.locator("#doc").count() == 1 and pg.locator("#vue .message.erreur").count() == 0, "etats puis documents : l'ecran courant reste intact", pg.inner_text("#vue")[:200])
    pg.click("#menu a[data-vue=accueil]"); time.sleep(0.3); pg.click("#menu a[data-vue=ecritures]")
    time.sleep(3.5)
    ok(pg.locator("#saisie").count() == 1 and pg.locator("#vue .message.erreur").count() == 0, "accueil puis ecritures : ecran courant intact", pg.inner_text("#vue")[:200])
    pg.evaluate("() => { window.__lent = false; }")

    # --- Mobile
    pg.click("#espace"); pg.set_viewport_size({"width": 390, "height": 800}); pg.click("#menu a[data-vue=accueil]"); pg.wait_for_selector(".grand.premier")
    ok(pg.evaluate("document.documentElement.scrollWidth <= 392"), "mobile : pas de debordement horizontal", str(pg.evaluate("document.documentElement.scrollWidth")))
    pg.screenshot(path="/tmp/web_mobile.png")
    ok(not erreurs, "aucune erreur JavaScript", str(erreurs))
    inattendus = [e for e in echecs if not (e.startswith("503") and e.endswith("/pieces"))]
    ok(not inattendus, "aucune requete API en echec inattendu", str(inattendus))
    ok("\u2014" not in pg.content(), "aucun tiret cadratin affiche")
    b.close()
n = sum(1 for v, _ in verifs if v)
print(f"\n{n}/{len(verifs)} verifications reussies")
raise SystemExit(0 if n == len(verifs) else 1)
