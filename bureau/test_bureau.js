// Test de l'application de bureau autonome (Electron + moteur local) sous Xvfb, en utilisateur non administrateur :
//   su postgres -c "HOME=/tmp/homepg xvfb-run -a node test_bureau.js"
const { _electron: electron } = require("playwright-core");
const path = require("path"), fs = require("fs"), os = require("os");
const { execSync } = require("child_process");
const verifs = [];
const ok = (c, n, d = "") => { verifs.push([!!c, n]); console.log((c ? "OK   " : "ECHEC") + " " + n + (c ? "" : " " + d)); };
const DEPOT = process.env.DEPOT || "/home/claude/compta-ci";
const MOTEUR_TEST = JSON.stringify({ pg: process.env.PGDIR || "/tmp/pg17/package/native", python: "python3", sql: process.env.SQLPACK || "/tmp/sqlpack", service: path.join(DEPOT, "service"), web: path.join(DEPOT, "web") });
const lancer = donnees => electron.launch({ args: [path.join(__dirname, "main.js"), "--no-sandbox", "--user-data-dir=" + donnees], env: { ...process.env, COMPTA_CI_TEST_MOTEUR: MOTEUR_TEST } });
const attendre = async (f, ms = 15000) => { const t = Date.now(); while (Date.now() - t < ms) { try { if (await f()) return true; } catch (e) { /* encore */ } await new Promise(r => setTimeout(r, 200)); } return false; };
const pids = motif => { try { return execSync(`pgrep -f "[${motif[0]}]${motif.slice(1)}"`).toString().trim().split("\n").filter(Boolean); } catch (e) { return []; } };
// La fenetre de l'application (la premiere fenetre ouverte est l'ecran de demarrage).
async function pageApp(app) {
  const t = Date.now();
  while (Date.now() - t < 60000) {
    for (const p of app.windows()) { if (p.url().startsWith("http://127.0.0.1")) return p; }
    await new Promise(r => setTimeout(r, 250));
  }
  throw new Error("fenetre de l'application introuvable");
}
const courriel = `bureau-${Date.now().toString(36)}@exemple.ci`;

(async () => {
  const donnees = fs.mkdtempSync(path.join(os.tmpdir(), "cci-"));
  const t0 = Date.now();
  let app = await lancer(donnees);
  const page = await pageApp(app);
  await page.waitForSelector("#form-connexion", { timeout: 30000 });
  ok(true, `demarrage a froid : application prete en ${((Date.now() - t0) / 1000).toFixed(1)} s`);
  const erreurs = []; page.on("pageerror", e => erreurs.push(String(e)));
  ok(await page.title() === "Compta-CI", "titre de la fenetre : Compta-CI");
  ok(await page.evaluate(() => typeof require === "undefined" && typeof process === "undefined"), "la page n'a aucun acces Node (isolation)");
  const prefs = await app.evaluate(({ BrowserWindow }) => { const w = BrowserWindow.getAllWindows().find(x => x.webContents.getURL().startsWith("http://127.0.0.1")); const p = w.webContents.getLastWebPreferences(); return { ctx: p.contextIsolation, node: p.nodeIntegration, sb: p.sandbox, min: w.getMinimumSize() }; });
  ok(prefs.ctx === true && prefs.node === false && prefs.sb === true, "contextIsolation, sandbox actifs, nodeIntegration coupe", JSON.stringify(prefs));
  ok(await attendre(async () => (await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length)) === 1), "ecran de demarrage refermé : une seule fenetre");
  ok(pids("postgres -D " + donnees).length === 1 && pids("api.demarrer").length === 1, "moteur local lance (base et service)");

  // Aucun acces a Internet depuis la fenetre
  const dehors = await page.evaluate(async () => { try { await fetch("https://example.com/", { mode: "no-cors" }); return "joint"; } catch (e) { return "bloque"; } });
  ok(dehors === "bloque", "aucun acces a Internet depuis la fenetre", dehors);

  // Liens externes : jamais dans la fenetre
  await page.evaluate(() => { const a = document.createElement("a"); a.id = "ext"; a.href = "https://example.com/"; a.target = "_blank"; a.textContent = "x"; document.body.appendChild(a); });
  await app.evaluate(({ shell }) => { global.__ouverts = []; shell.openExternal = u => { global.__ouverts.push(u); return Promise.resolve(); }; });
  await page.click("#ext", { noWaitAfter: true });
  ok(await attendre(async () => (await app.evaluate(() => global.__ouverts)).includes("https://example.com/")), "lien externe : ouvert dans le navigateur par defaut");
  ok((await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length)) === 1, "lien externe : aucune nouvelle fenetre");
  const perm = await page.evaluate(async () => { try { return (await Notification.requestPermission()); } catch (e) { return "erreur"; } });
  ok(perm !== "granted", "notifications : refusees", perm);

  // Travail reel : compte, entreprise, ecriture
  await page.click("#bascule"); await page.fill("#courriel", courriel); await page.fill("#mdp", "MotDePasse2026"); await page.click("#valider");
  await page.waitForSelector("#ent", { timeout: 20000 });
  await page.fill("#rs", "Atelier Bureau SARL"); await page.fill("#ncc", "2609999Z"); await page.click("#ent button[type=submit]");
  await page.waitForSelector(".grand.premier", { timeout: 20000 });
  await page.click("#menu a[data-vue=ecritures]"); await page.waitForSelector("#saisie");
  await page.fill("#e-lib", "Apport"); await page.fill("#e-piece", "AP-1");
  const l = page.locator("#le .le");
  await l.nth(0).locator(".c").fill("521"); await l.nth(0).locator(".db").fill("900000");
  await l.nth(1).locator(".c").fill("101"); await l.nth(1).locator(".cr").fill("900000");
  await page.click("#enregistrer"); await page.waitForSelector("#vue .message:not([hidden])");
  ok((await page.innerText("#vue .message")).includes("enregistrée"), "ecriture enregistree depuis la fenetre de bureau");

  // Sauvegarde manuelle par le menu
  const zip = path.join(donnees, "ma-sauvegarde.zip");
  await app.evaluate(({ dialog }, f) => { dialog.showSaveDialog = async () => ({ canceled: false, filePath: f }); dialog.showMessageBox = async () => ({ response: 0 }); }, zip);
  await app.evaluate(({ Menu }) => { const m = Menu.getApplicationMenu().items[0].submenu.items.find(i => i.label.startsWith("Sauvegarder")); m.click(); });
  ok(await attendre(() => fs.existsSync(zip) && fs.statSync(zip).size > 1e6, 40000), "menu Sauvegarder : fichier cree (" + (fs.existsSync(zip) ? Math.round(fs.statSync(zip).size / 1024) + " Ko" : "absent") + ")");
  ok(await attendre(async () => (await fetch("http://127.0.0.1:47831/v1/sante")).ok, 40000), "apres sauvegarde : le moteur est de nouveau disponible");
  await new Promise(r => setTimeout(r, 2500));
  const pApres = await pageApp(app); await pApres.waitForSelector("#choix-entreprise", { timeout: 40000 });
  ok(true, "apres sauvegarde : la session reste ouverte");

  // Instance unique
  const second = await electron.launch({ args: [path.join(__dirname, "main.js"), "--no-sandbox", "--user-data-dir=" + donnees], env: { ...process.env, COMPTA_CI_TEST_MOTEUR: MOTEUR_TEST } }).catch(() => null);
  let ferme = false;
  if (second) { ferme = await attendre(async () => { try { await second.evaluate(() => 1); return false; } catch (e) { return true; } }, 10000); } else ferme = true;
  ok(ferme, "seconde instance : se ferme (instance unique)");

  // Taille de fenetre memorisee
  await app.evaluate(({ BrowserWindow }) => { const w = BrowserWindow.getAllWindows().find(x => x.webContents.getURL().startsWith("http://127.0.0.1")); w.setBounds({ x: 40, y: 30, width: 1111, height: 777 }); });
  await app.close();
  ok(await attendre(() => pids("postgres -D " + donnees).length === 0 && pids("api.demarrer").length === 0, 30000), "fermeture : base et service arretes proprement");
  const etat = JSON.parse(fs.readFileSync(path.join(donnees, "fenetre.json"), "utf8"));
  ok(etat.width === 1111 && etat.height === 777, "taille de la fenetre enregistree", JSON.stringify(etat));
  ok(fs.readdirSync(path.join(donnees, "donnees", "sauvegardes")).some(f => f.startsWith("auto-")), "sauvegarde automatique faite a la fermeture");

  // Reouverture : donnees et connexion conservees, sans Internet
  app = await lancer(donnees);
  const p2 = await pageApp(app);
  await p2.waitForSelector("#choix-entreprise", { timeout: 40000 });
  ok((await p2.innerText("#choix-entreprise")).includes("Atelier Bureau SARL"), "reouverture : session conservee et entreprise presente");
  const b = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().find(x => x.webContents.getURL().startsWith("http://127.0.0.1")).getBounds());
  ok(b.width === 1111 && b.height === 777, "reouverture : meme taille de fenetre", JSON.stringify(b));
  const menus = await app.evaluate(({ Menu }) => Menu.getApplicationMenu().items.map(i => i.label));
  ok(JSON.stringify(menus) === JSON.stringify(["Fichier", "Affichage", "Aide"]), "menu en francais", JSON.stringify(menus));
  const sousMenu = await app.evaluate(({ Menu }) => Menu.getApplicationMenu().items[0].submenu.items.map(i => i.label).filter(Boolean));
  ok(sousMenu.some(x => x.startsWith("Sauvegarder")) && sousMenu.some(x => x.startsWith("Restaurer")), "menu Fichier : sauvegarde et restauration presentes");

  // Restauration par le menu : on ajoute une ecriture puis on revient a la sauvegarde
  const nb = async p => p.evaluate(async () => { const s = JSON.parse(localStorage.getItem("compta_session_locale")); const e = await (await fetch("/v1/entreprises", { headers: { Authorization: "Bearer " + s.access_token } })).json(); const r = await (await fetch(`/v1/entreprises/${e[0].id}/ecritures`, { headers: { Authorization: "Bearer " + s.access_token } })).json(); return r.length; });
  const n0 = await nb(p2);
  await p2.evaluate(async () => { const s = JSON.parse(localStorage.getItem("compta_session_locale")); const h = { Authorization: "Bearer " + s.access_token, "Content-Type": "application/json" }; const e = await (await fetch("/v1/entreprises", { headers: h })).json(); await fetch(`/v1/entreprises/${e[0].id}/ecritures`, { method: "POST", headers: h, body: JSON.stringify({ date: "2026-04-01", journal: "OD", libelle: "Apres sauvegarde", lignes: [{ compte: "521", debit: 10, credit: 0 }, { compte: "101", debit: 0, credit: 10 }] }) }); });
  ok(await nb(p2) === n0 + 1, "une ecriture ajoutee apres la sauvegarde");
  await app.evaluate(({ dialog }, f) => { dialog.showMessageBox = async () => ({ response: 0 }); dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [f] }); }, zip);
  await app.evaluate(({ Menu }) => { Menu.getApplicationMenu().items[0].submenu.items.find(i => i.label.startsWith("Restaurer")).click(); });
  await attendre(async () => { const p = await pageApp(app); return (await nb(p)) === n0; }, 60000).catch(() => false);
  const p3 = await pageApp(app);
  ok(await nb(p3) === n0, `restauration par le menu : retour a la sauvegarde (${n0} ecriture)`);
  ok(erreurs.length === 0, "aucune erreur JavaScript dans la page", erreurs.join("|"));
  await app.close();
  fs.rmSync(donnees, { recursive: true, force: true });

  for (const f of ["main.js", "moteur.js", "preload.js", "demarrage.html", "package.json", "build/apres-emballage.js", "installateur.nsi"]) ok(!fs.readFileSync(path.join(__dirname, f), "utf8").includes("—"), "pas de tiret long dans " + f);
  const echecs = verifs.filter(v => !v[0]);
  console.log(`\n${verifs.length - echecs.length}/${verifs.length} verifications reussies`);
  process.exit(echecs.length ? 1 : 0);
})().catch(e => { console.error("ERREUR", e); process.exit(2); });
