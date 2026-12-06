import re
"""Tests de l'application installable (PWA) contre le client servi sur le port 8080.
Lancer apres scripts/servir_web_test.sh. Ne necessite pas l'API."""
import json, os, re, struct, sys, pathlib
from playwright.sync_api import sync_playwright

BASE = os.environ.get("PWA_BASE", "http://localhost:8080")
RACINE = pathlib.Path(os.environ.get("PWA_DIR", "/tmp/pgl/webtest"))
verifs = []
def ok(cond, nom, detail=""):
    verifs.append((bool(cond), nom))
    print(("OK   " if cond else "ECHEC"), nom, "" if cond else detail)

def dims_png(octets):
    assert octets[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", octets[16:24])

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    b.close()
    # Contexte persistant : un contexte anonyme est refuse par Chrome pour l'installation.
    ctx = p.chromium.launch_persistent_context("/tmp/pgl/profil_pwa", executable_path="/usr/bin/google-chrome", args=["--no-sandbox"],
                                               viewport={"width": 1100, "height": 800}, locale="fr-CA", service_workers="allow")
    b = ctx.browser
    pg = ctx.pages[0] if ctx.pages else ctx.new_page()
    erreurs = []
    pg.on("pageerror", lambda e: erreurs.append(str(e)))

    # --- Manifeste et balises
    pg.goto(BASE + "/index.html")
    pg.wait_for_selector("#connexion")
    href = pg.get_attribute("link[rel=manifest]", "href")
    ok(href == "manifest.webmanifest", "index lie le manifeste", href)
    ok(pg.get_attribute("meta[name=theme-color]", "content") == "#17694a", "couleur de theme")
    ok(pg.get_attribute("link[rel=apple-touch-icon]", "href") == "icones/apple-touch-icon.png", "icone iOS declaree")
    ok(pg.get_attribute("link[rel=icon]", "href") == "icones/favicon-32.png", "favicon declare")
    ok(pg.get_attribute("html", "lang") == "fr", "langue de la page")
    m = pg.evaluate("fetch('manifest.webmanifest').then(r => r.json().then(j => [r.status, r.headers.get('content-type'), j]))")
    j = m[2]
    ok(m[0] == 200, "manifeste servi (200)")
    ok(j["name"] == "Compta-CI" and j["short_name"] == "Compta-CI", "noms de l'application")
    ok(j["display"] == "standalone", "affichage autonome")
    ok(j["start_url"] == "./" and j["scope"] == "./", "adresse de depart et portee relatives (compatible GitHub Pages)")
    ok(j["lang"] == "fr" and re.fullmatch(r"#[0-9a-f]{6}", j["theme_color"]) and re.fullmatch(r"#[0-9a-f]{6}", j["background_color"]), "langue et couleurs")
    tailles = {(i["sizes"], i["purpose"]) for i in j["icons"]}
    ok(("192x192", "any") in tailles and ("512x512", "any") in tailles and ("512x512", "maskable") in tailles, "icones 192, 512 et maskable declarees", tailles)
    for i in j["icons"]:
        r = pg.evaluate("u => fetch(u).then(async r => [r.status, r.headers.get('content-type'), Array.from(new Uint8Array(await r.arrayBuffer()))])", i["src"])
        w, h = dims_png(bytes(r[2]))
        ok(r[0] == 200 and f"{w}x{h}" == i["sizes"], f"icone {i['src']} : 200 et dimensions {i['sizes']}", f"{r[0]} {w}x{h}")
    for u in ["icones/apple-touch-icon.png", "icones/favicon-32.png"]:
        r = pg.evaluate("u => fetch(u).then(r => r.status)", u)
        ok(r == 200, f"{u} servi")

    # --- Installabilite vue par Chrome
    cdp = ctx.new_cdp_session(pg)
    pg.wait_for_function("navigator.serviceWorker.controller !== null || true")
    pg.evaluate("navigator.serviceWorker.ready.then(() => true)")
    pg.reload(); pg.wait_for_selector("#connexion")
    err = cdp.send("Page.getInstallabilityErrors")
    ok(err.get("installabilityErrors", ["?"]) == [], "Chrome ne signale aucune erreur d'installabilite", err)
    cdp.detach()  # une session CDP ouverte fausse navigator.onLine quand on simule la coupure

    # --- Service worker actif et controle la page
    etat = pg.evaluate("navigator.serviceWorker.ready.then(r => [r.active && r.active.state, r.scope])")
    ok(etat[0] == "activated", "service worker active", etat)
    ok(etat[1] == BASE + "/", "portee du service worker", etat[1])
    ok(pg.evaluate("!!navigator.serviceWorker.controller"), "la page est controlee apres rechargement")
    cles = pg.evaluate("caches.keys()")
    VERSION = re.search(r'VERSION = "([^"]+)"', (RACINE / "sw.js").read_text()).group(1)
    ok(cles == [VERSION], "un seul cache, versionne", cles)
    urls = pg.evaluate("caches.open('" + VERSION + "').then(c => c.keys()).then(k => k.map(r => new URL(r.url).pathname))")
    attendus = ["/", "/index.html", "/app.js", "/rh.js", "/gestion.js", "/config.js", "/manifest.webmanifest", "/icones/icone-192.png", "/icones/icone-512.png", "/icones/icone-maskable-512.png", "/icones/apple-touch-icon.png", "/icones/favicon-32.png"]
    pre = "" if BASE.count("/") <= 2 else "/" + BASE.split("/", 3)[3].strip("/")
    attendus = [pre + a if a != "/" else pre + "/" for a in attendus]
    ok(all(a in urls for a in attendus), "coquille entierement mise en cache", [a for a in attendus if a not in urls])
    ok(not any("8000" in u or "onrender" in u or "supabase" in u for u in urls), "aucun appel API dans le cache")

    # --- Hors connexion : la coquille s'ouvre, bandeau visible, retour en ligne le masque
    ok(pg.evaluate("document.getElementById('hors-ligne').hidden") is True, "bandeau cache quand on est en ligne")
    ctx.set_offline(True)
    pg.reload(); pg.wait_for_selector("#connexion", timeout=10000)
    ok(pg.title() == "Compta-CI" and pg.is_visible("#form-connexion"), "hors connexion : l'ecran de connexion s'ouvre depuis le cache")
    pg.wait_for_function("document.getElementById('hors-ligne').hidden === false", timeout=5000)
    ok(pg.is_visible("#hors-ligne") and "hors connexion" in pg.inner_text("#hors-ligne"), "hors connexion : bandeau affiche")
    pg.screenshot(path="/tmp/pwa_hors_ligne.png")
    # navigation vers une adresse inconnue : repli sur la page d'accueil
    r = pg.goto(BASE + "/n-importe-quoi")
    ok(r is not None and r.status == 200 and pg.is_visible("#form-connexion"), "hors connexion : adresse inconnue replie sur l'application", r.status if r else None)
    ctx.set_offline(False)
    pg.goto(BASE + "/index.html"); pg.wait_for_selector("#connexion")
    pg.wait_for_function("document.getElementById('hors-ligne').hidden === true")
    ok(True, "retour en ligne : bandeau masque")
    # evenements en direct
    ctx.set_offline(True); pg.wait_for_function("document.getElementById('hors-ligne').hidden === false", timeout=5000)
    ok(True, "perte du reseau en cours d'utilisation : bandeau apparait")
    ctx.set_offline(False); pg.wait_for_function("document.getElementById('hors-ligne').hidden === true", timeout=5000)
    ok(True, "retour du reseau en cours d'utilisation : bandeau disparait")

    # --- Mise a jour : le reseau l'emporte sur le cache (reseau d'abord)
    marque = "// version-de-test-pwa"
    (RACINE / "app.js").write_text((RACINE / "app.js").read_text() + "\n" + marque + "\n")
    texte = pg.evaluate("fetch('app.js').then(r => r.text())")
    ok(marque in texte, "en ligne : la version la plus recente est servie, pas celle du cache")
    pg.reload(); pg.wait_for_selector("#connexion")
    en_cache = pg.evaluate("caches.match('app.js').then(r => r.text())")
    ok(marque in en_cache, "le cache est rafraichi apres chargement")
    ctx.set_offline(True)
    hors = pg.evaluate("fetch('app.js').then(r => r.text())")
    ok(marque in hors, "hors connexion : on retrouve la derniere version vue")
    ctx.set_offline(False)

    # --- Bouton Installer (evenement simule) et iOS
    ctx.add_init_script("window.__reel = false; window.addEventListener('beforeinstallprompt', () => { window.__reel = true; });")
    pg.goto(BASE + "/index.html"); pg.wait_for_selector("#connexion"); pg.wait_for_timeout(2000)
    reel = pg.evaluate("window.__reel")
    print("INFO invitation reelle de Chrome recue :", reel)
    ok(pg.is_hidden("#aide-ios"), "ordinateur : pas d'aide iOS")
    ok(pg.is_visible("#installer-connexion") == reel, "le bouton Installer apparait exactement quand Chrome propose l'installation", reel)
    pg.evaluate("""() => {
      window.__invite = 0;
      const ev = new Event('beforeinstallprompt', { cancelable: true });
      ev.prompt = () => { window.__invite++; return Promise.resolve(); };
      ev.userChoice = Promise.resolve({ outcome: 'accepted' });
      window.dispatchEvent(ev);
    }""")
    ok(pg.is_visible("#installer-connexion"), "invitation du navigateur : bouton Installer visible sur la connexion")
    pg.screenshot(path="/tmp/pwa_installer.png")
    pg.click("#installer-connexion")
    pg.wait_for_function("window.__invite === 1")
    ok(pg.evaluate("window.__invite") == 1, "clic : l'invitation d'installation du navigateur est declenchee une fois")
    ok(pg.is_hidden("#installer-connexion"), "apres le choix : bouton masque")
    pg.evaluate("""() => { const ev = new Event('beforeinstallprompt', { cancelable: true }); ev.prompt = () => Promise.resolve(); ev.userChoice = Promise.resolve({}); window.dispatchEvent(ev); }""")
    ok(pg.is_visible("#installer-connexion"), "nouvelle invitation : bouton reapparait")
    pg.evaluate("window.dispatchEvent(new Event('appinstalled'))")
    ok(pg.is_hidden("#installer-connexion"), "apres installation : bouton masque")
    ok("installée" in pg.inner_text("#toasts"), "apres installation : confirmation affichee")

    # iPhone : pas d'evenement, une aide s'affiche
    ios = b.new_context(user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1", viewport={"width": 390, "height": 800})
    q = ios.new_page(); q.goto(BASE + "/index.html"); q.wait_for_selector("#connexion")
    ok(q.is_visible("#aide-ios") and "Sur l'écran d'accueil" in q.inner_text("#aide-ios"), "iPhone : aide d'installation affichee")
    ok(q.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "iPhone : pas de defilement horizontal")
    q.screenshot(path="/tmp/pwa_ios.png")
    ios.close()

    # --- Mode autonome : pas de bouton Installer
    st = b.new_context(viewport={"width": 1000, "height": 700})
    st.add_init_script("""const mm = window.matchMedia.bind(window); window.matchMedia = q => q.includes('standalone') ? { matches: true, media: q, addEventListener(){}, removeEventListener(){}, addListener(){}, removeListener(){} } : mm(q);""")
    s = st.new_page(); s.goto(BASE + "/index.html"); s.wait_for_selector("#connexion")
    s.evaluate("""() => { const ev = new Event('beforeinstallprompt', { cancelable: true }); ev.prompt = () => Promise.resolve(); ev.userChoice = Promise.resolve({}); window.dispatchEvent(ev); }""")
    ok(s.is_hidden("#installer-connexion"), "deja installee (mode autonome) : bouton Installer masque")
    st.close()

    # --- Proprete
    ok(not erreurs, "aucune erreur JavaScript", erreurs)
    for f in ["index.html", "app.js", "sw.js", "manifest.webmanifest", "config.js"]:
        t = (pathlib.Path("/home/claude/compta-ci/web") / f).read_text()
        ok("—" not in t, f"pas de tiret long dans {f}")
    b.close()

echecs = [n for c, n in verifs if not c]
print(f"\n{len(verifs) - len(echecs)}/{len(verifs)} verifications reussies")
sys.exit(1 if echecs else 0)
