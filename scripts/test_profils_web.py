"""Deux plateformes sur les memes donnees : le responsable RH et le comptable (mode local).
Usage : python3 scripts/test_profils_web.py [http://127.0.0.1:47831]"""
import sys, time, uuid
from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:47831"
verifs = []
def ok(cond, nom, detail=""):
    verifs.append(bool(cond)); print(("OK   " if cond else "ECHEC"), nom, "" if cond else detail)

suf = uuid.uuid4().hex[:6]
mel_rh, mel_cpt = f"rh-{suf}@exemple.ci", f"cpt-{suf}@exemple.ci"
MDP = "MotDePasse2026"

def inscrire(ctx, courriel, profil):
    pg = ctx.new_page(); pg.goto(BASE + "/"); pg.wait_for_selector("#form-connexion")
    pg.click("#bascule"); pg.wait_for_selector("#choix-profil:not([hidden])")
    pg.check(f"input[name=profil][value={profil}]", force=True)
    pg.fill("#courriel", courriel); pg.fill("#mdp", MDP); pg.click("#valider")
    pg.wait_for_selector("#code-recup:not([hidden])"); pg.click("#code-ok")
    return pg

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    erreurs = []
    # --- Le responsable RH s'inscrit : sa plateforme des l'enregistrement
    ctx = b.new_context(viewport={"width": 1300, "height": 900})
    rh = inscrire(ctx, mel_rh, "rh"); rh.on("pageerror", lambda e: erreurs.append(str(e)))
    rh.wait_for_selector("#ent"); rh.fill("#rs", "Societe Profils SARL"); rh.fill("#ncc", "2609999Z"); rh.click("#ent button[type=submit]")
    rh.wait_for_selector(".grand.premier")
    ok(rh.evaluate("document.body.dataset.profil") == "rh", "plateforme RH des l'inscription")
    menu = rh.eval_on_selector_all("#menu a", "els => els.map(e => e.dataset.vue)")
    ok(menu == ["accueil", "personnel", "paie", "conges", "docsrh", "equipe", "nouvelle"], "menu RH reduit au personnel", str(menu))
    ok("Ajouter un salarié" in rh.inner_text("#vue"), "accueil RH avec actions du personnel", rh.inner_text("#vue")[:120])
    rh.click("#menu a[data-vue=personnel]"); rh.wait_for_selector("#sal")
    rh.fill("#s-mat", "R001"); rh.fill("#s-nom", "Yao Marie"); rh.fill("#s-emp", "Assistante"); rh.fill("#s-emb", "2025-02-01"); rh.fill("#s-sb", "400000"); rh.click("#s-ok")
    rh.locator("#vue .message", has_text="R001").wait_for()
    rh.click("#menu a[data-vue=paie]"); rh.wait_for_selector("#p-lancer"); rh.click("#p-lancer")
    rh.wait_for_selector(".bul")
    txt = rh.inner_text("#vue")
    ok("Règlements" not in txt and "Contrôle paie" not in txt, "pas de reglements ni de controle comptable pour la RH")
    rh.click("#menu a[data-vue=docsrh]"); rh.wait_for_selector("#dr-ok")
    codes = rh.eval_on_selector_all("#dr-doc option", "els => els.map(e => e.value)")
    ok(len(codes) >= 18, "documents RH proposes", str(len(codes)))
    echecs = []
    for code in codes:
        rh.select_option("#dr-doc", code)
        for ident, valeur in (("#dr-texte", "retards repetes"), ("#dr-date", "2026-06-30"), ("#dr-debut", "2026-07-01"), ("#dr-fin", "2026-07-15")):
            if rh.is_visible(ident): rh.fill(ident, valeur)
        rh.click("#dr-ok")
        try:
            rh.wait_for_selector("#apercu.ouvert", timeout=8000)
            titre = rh.frame_locator("#cadre").locator("h1").inner_text(timeout=4000)
            if not titre.strip(): echecs.append(code + " : titre vide")
        except Exception as e:
            echecs.append(f"{code} : {str(e)[:60]}")
        rh.click("#ap-fermer"); rh.wait_for_selector("#apercu:not(.ouvert)", state="attached"); time.sleep(0.25)
    ok(not echecs, "chaque document RH s'ouvre avec son titre", str(echecs))
    rh.select_option("#dr-doc", "attestation_de_travail"); rh.click("#dr-ok"); rh.wait_for_selector("#apercu.ouvert", timeout=15000)
    rh.evaluate("window.__imprime = 0; document.querySelector('#cadre').contentWindow.print = () => { window.__imprime += 1; }; 0")
    rh.click("#ap-imprimer")
    ok(rh.evaluate("window.__imprime") == 1, "le bouton Imprimer lance l'impression du document")
    with rh.expect_download() as d: rh.click("#ap-word")
    ok(d.value.suggested_filename.endswith(".doc") and "Attestation" in d.value.suggested_filename, "telechargement Word", d.value.suggested_filename)
    contenu = open(d.value.path(), encoding="utf-8-sig").read()
    ok("Societe Profils SARL" in contenu and "urn:schemas-microsoft-com:office:word" in contenu and "window.print" not in contenu, "fichier Word complet, sans bouton d'impression")
    with rh.expect_download() as d2: rh.click("#ap-html")
    ok(d2.value.suggested_filename.endswith(".html"), "telechargement de la page", d2.value.suggested_filename)
    rh.click("#ap-fermer"); rh.wait_for_selector("#apercu:not(.ouvert)", state="attached"); time.sleep(0.4)
    # --- Invitation du comptable
    rh.click("#menu a[data-vue=equipe]")
    try: rh.wait_for_selector("#inv", timeout=8000)
    except Exception: print(rh.inner_text("#vue")[:300], rh.evaluate("document.querySelector('#apercu').className")); raise
    rh.fill("#inv-mel", mel_cpt); rh.click("#inv-ok"); rh.locator("#vue td", has_text=mel_cpt).wait_for()
    ok("En attente" in rh.inner_text("#vue"), "invitation du comptable en attente")
    ok(not erreurs, "RH : aucune erreur JavaScript", str(erreurs))

    # --- Le comptable s'inscrit avec le meme courriel invite : retrouve l'entreprise, plateforme complete
    ctx2 = b.new_context(viewport={"width": 1300, "height": 900})
    cp = inscrire(ctx2, mel_cpt, "comptable"); cp.on("pageerror", lambda e: erreurs.append(str(e)))
    cp.wait_for_selector("#choix-entreprise"); cp.wait_for_selector(".grand.premier", timeout=15000)
    ok(cp.evaluate("document.body.dataset.profil") == "comptable", "plateforme comptable")
    ok("Societe Profils SARL" in cp.inner_text("#choix-entreprise"), "le comptable retrouve l'entreprise invitee")
    vues = cp.eval_on_selector_all("#menu a", "els => els.map(e => e.dataset.vue)")
    ok("ecritures" in vues and "etats" in vues and "equipe" in vues, "menu comptable complet", str(vues))
    cp.click("#menu a[data-vue=paie]"); cp.wait_for_selector("#vue table")
    ok("Règlements" in cp.inner_text("#vue"), "le comptable voit les reglements de paie")
    ok("#espace" not in cp.content() and cp.locator("#espace").count() == 0, "plus de bascule vue simple")
    ok(not erreurs, "aucune erreur JavaScript", str(erreurs))
    b.close()
print(f"{sum(verifs)}/{len(verifs)} verifications")
sys.exit(0 if all(verifs) else 1)
