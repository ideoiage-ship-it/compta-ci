"""Parcours complet de la version ordinateur : comptes locaux, entreprise, ecriture, reprise de session, aucun acces externe.
Usage : python3 scripts/test_mode_local.py [http://127.0.0.1:47831]"""
import sys, time, uuid
from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:47831"
verifs = []
def ok(cond, nom, detail=""):
    verifs.append(bool(cond)); print(("OK   " if cond else "ECHEC"), nom, "" if cond else detail)

courriel = f"essai-{uuid.uuid4().hex[:6]}@exemple.ci"
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 1200, "height": 850})
    externes, erreurs, http_ko = [], [], []
    def surveiller(req):
        if not req.url.startswith(("http://127.0.0.1", "http://localhost", "data:", "blob:")):
            externes.append(req.url)
    ctx.on("request", surveiller)
    pg = ctx.new_page()
    csp = []
    pg.on("pageerror", lambda e: erreurs.append(str(e)))
    pg.on("console", lambda m: csp.append(m.text) if m.type == "error" and ("Content Security" in m.text or "Refused" in m.text) else None)
    pg.on("response", lambda r: http_ko.append(f"{r.status} {r.url}") if r.status >= 500 else None)
    pg.goto(BASE + "/"); pg.wait_for_selector("#form-connexion")
    ok(pg.is_visible("#courriel"), "ecran de connexion affiche")
    # inscription
    pg.click("#bascule"); pg.fill("#courriel", courriel); pg.fill("#mdp", "court")
    pg.click("#valider"); time.sleep(0.5)
    ok(pg.is_visible("#form-connexion"), "mot de passe trop court : le formulaire refuse l'envoi")
    pg.fill("#mdp", "MotDePasse2026"); pg.click("#valider")
    pg.wait_for_selector("#code-recup:not([hidden])"); code = pg.inner_text("#code-valeur")
    ok(len(code) == 19 and code.count("-") == 3, "code de recuperation remis a l'inscription", code)
    pg.click("#code-ok")
    pg.wait_for_selector("#ent")
    ok(True, "compte cree, session ouverte")
    pg.fill("#rs", "Entreprise Locale SARL"); pg.fill("#ncc", "2607777Z"); pg.click("#ent button[type=submit]")
    pg.wait_for_selector(".grand.premier")
    ok("Entreprise Locale SARL" in pg.inner_text("#choix-entreprise"), "entreprise creee")
    pg.click("#menu a[data-vue=ecritures]"); pg.wait_for_selector("#saisie")
    pg.fill("#e-lib", "Apport en numeraire"); pg.fill("#e-piece", "AP-1")
    l = pg.locator("#le .le")
    l.nth(0).locator(".c").fill("521"); l.nth(0).locator(".db").fill("750000")
    l.nth(1).locator(".c").fill("101"); l.nth(1).locator(".cr").fill("750000")
    pg.click("#enregistrer"); pg.wait_for_selector("#vue .message:not([hidden])")
    ok("enregistrée" in pg.inner_text("#vue .message"), "ecriture enregistree", pg.inner_text("#vue .message"))
    # reprise de session apres rechargement
    pg.reload(); pg.wait_for_selector("#choix-entreprise", timeout=15000)
    ok(pg.is_visible("#choix-entreprise") and not pg.is_visible("#form-connexion"), "session conservee apres rechargement")
    # deconnexion puis mauvais mot de passe, puis bon
    pg.click("#sortir"); pg.wait_for_selector("#form-connexion")
    pg.fill("#courriel", courriel); pg.fill("#mdp", "Mauvais12345"); pg.click("#valider")
    pg.wait_for_selector("#msg-connexion:not([hidden])")
    ok("incorrect" in pg.inner_text("#msg-connexion"), "mauvais mot de passe refuse", pg.inner_text("#msg-connexion"))
    pg.fill("#mdp", "MotDePasse2026"); pg.click("#valider"); pg.wait_for_selector("#choix-entreprise", timeout=15000)
    ok("Entreprise Locale SARL" in pg.inner_text("#choix-entreprise"), "reconnexion : les donnees sont la")
    # jamais de blocage : plusieurs echecs de suite, puis le bon mot de passe fonctionne encore
    pg.click("#sortir"); pg.wait_for_selector("#form-connexion")
    ok(pg.input_value("#courriel") == "" and pg.input_value("#mdp") == "" and not pg.is_visible("#msg-connexion"), "apres deconnexion : formulaire remis a zero")
    for _ in range(6):
        pg.fill("#courriel", courriel); pg.fill("#mdp", "Mauvais12345"); pg.click("#valider"); pg.wait_for_selector("#msg-connexion:not([hidden])")
    ok("Trop d'essais" not in pg.inner_text("#msg-connexion"), "aucun blocage apres plusieurs echecs", pg.inner_text("#msg-connexion"))
    # mot de passe oublie : nouveau mot de passe grace au code de recuperation
    pg.click("#oubli"); pg.fill("#o-mel", courriel); pg.fill("#o-code", "AAAA-BBBB-CCCC-DDDD"); pg.fill("#o-mdp", "NouveauMotDePasse1"); pg.click("#o-ok")
    pg.wait_for_selector("#msg-connexion:not([hidden])")
    ok("incorrect" in pg.inner_text("#msg-connexion"), "mauvais code de recuperation refuse", pg.inner_text("#msg-connexion"))
    pg.fill("#o-code", code.lower()); pg.click("#o-ok")
    pg.wait_for_selector("#code-recup:not([hidden])"); nouveau = pg.inner_text("#code-valeur"); pg.click("#code-ok")
    pg.wait_for_selector("#choix-entreprise", timeout=15000)
    ok(nouveau != code and "Entreprise Locale SARL" in pg.inner_text("#choix-entreprise"), "reinitialisation : connecte avec un nouveau code remis")
    pg.click("#sortir"); pg.wait_for_selector("#form-connexion")
    pg.fill("#courriel", courriel); pg.fill("#mdp", "NouveauMotDePasse1"); pg.click("#valider"); pg.wait_for_selector("#choix-entreprise", timeout=15000)
    ok(True, "le nouveau mot de passe fonctionne")
    # etats financiers : le moteur calcule hors ligne
    pg.click("#menu a[data-vue=etats]"); pg.wait_for_selector("#vue table", timeout=15000)
    ok("750" in pg.inner_text("#vue"), "etats financiers calcules par le moteur local", pg.inner_text("#vue")[:200])
    # document imprimable dans le cadre d'apercu
    pg.click("#menu a[data-vue=documents]"); pg.wait_for_selector("#ok"); pg.click("#ok")
    pg.wait_for_selector("#cadre", state="attached", timeout=15000); time.sleep(1.5)
    corps = pg.frame_locator("#cadre").locator("body").inner_text()
    ok("Entreprise Locale SARL" in corps or "ÉTATS FINANCIERS" in corps.upper(), "document imprimable affiche dans le cadre", corps[:150])
    # isolement : un second compte ne voit rien du premier
    ctx2 = b.new_context(); pg2 = ctx2.new_page(); pg2.goto(BASE + "/"); pg2.wait_for_selector("#form-connexion")
    pg2.click("#bascule"); pg2.fill("#courriel", "autre-" + courriel); pg2.fill("#mdp", "AutreMotDePasse1"); pg2.click("#valider")
    pg2.wait_for_selector("#code-recup:not([hidden])"); pg2.click("#code-ok")
    pg2.wait_for_selector("#ent", timeout=15000)
    ok(pg2.is_visible("#ent") and "Entreprise Locale" not in pg2.inner_text("body"), "un autre compte ne voit pas les donnees du premier")
    ok(not externes, "aucune requete vers Internet", str(externes[:3]))
    ok(not erreurs, "aucune erreur JavaScript", str(erreurs[:2]))
    ok(not csp, "aucune ressource bloquee par la politique de securite", str(csp[:2]))
    ok(not http_ko, "aucune erreur serveur", str(http_ko[:2]))
    b.close()
print(f"\n{sum(verifs)}/{len(verifs)} verifications")
sys.exit(0 if all(verifs) else 1)
