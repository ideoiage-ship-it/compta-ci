// Compta-CI pour ordinateur : application autonome. Le moteur comptable et la base de donnees tournent sur cet ordinateur,
// sans Internet. Les donnees restent dans le dossier de l'utilisateur et peuvent etre sauvegardees a tout moment.
const { app, BrowserWindow, Menu, shell, session, dialog, safeStorage } = require("electron");
const path = require("path");
const fs = require("fs");
const { demarrer } = require("./moteur.js");

const URL_ENLIGNE = "https://ideoiage-ship-it.github.io/compta-ci/";
// Pour les tests automatiques uniquement : emplacements des composants du moteur sur la machine de test.
const SURCHARGE = (() => { try { return process.env.COMPTA_CI_TEST_MOTEUR ? JSON.parse(process.env.COMPTA_CI_TEST_MOTEUR) : null; } catch (e) { return null; } })();

let fenetre = null, attente = null, moteur = null, origine = "", fermeture = false;
const verrou = app.requestSingleInstanceLock();
if (!verrou) { app.quit(); }

// Sous Windows, les donnees vont dans le dossier local de l'utilisateur (non synchronise avec un profil itinerant).
const dossierDonnees = () => (process.platform === "win32" && process.env.LOCALAPPDATA && !SURCHARGE)
  ? path.join(process.env.LOCALAPPDATA, "Compta-CI", "donnees") : path.join(app.getPath("userData"), "donnees");
const fichierEtat = () => path.join(app.getPath("userData"), "fenetre.json");
function lireEtat() {
  try { const e = JSON.parse(fs.readFileSync(fichierEtat(), "utf8")); if (e && e.width > 400 && e.height > 300) return e; } catch (e) { /* premier lancement */ }
  return { width: 1280, height: 820 };
}
function ecrireEtat() {
  if (!fenetre || fenetre.isDestroyed() || fenetre.isMinimized() || fenetre.isFullScreen()) return;
  try { fs.writeFileSync(fichierEtat(), JSON.stringify({ ...fenetre.getNormalBounds(), maximisee: fenetre.isMaximized() })); } catch (e) { /* non bloquant */ }
}

// Secrets du moteur (mot de passe de la base, cle des sessions) : chiffres par Windows pour l'utilisateur connecte.
const secrets = {
  fichier: () => path.join(app.getPath("userData"), "secrets.json"),
  tout() { try { return JSON.parse(fs.readFileSync(this.fichier(), "utf8")); } catch (e) { return {}; } },
  lire(nom) {
    const v = this.tout()[nom]; if (!v) return null;
    try { return v.chiffre ? safeStorage.decryptString(Buffer.from(v.valeur, "base64")) : v.valeur; } catch (e) { return null; }
  },
  ecrire(nom, valeur) {
    const t = this.tout(), chiffre = safeStorage.isEncryptionAvailable();
    t[nom] = { chiffre, valeur: chiffre ? safeStorage.encryptString(valeur).toString("base64") : valeur };
    fs.mkdirSync(path.dirname(this.fichier()), { recursive: true });
    fs.writeFileSync(this.fichier(), JSON.stringify(t), { mode: 0o600 });
  }
};

function fenetreAttente(texte) {
  const w = new BrowserWindow({ width: 440, height: 220, frame: false, resizable: false, movable: true, show: false, alwaysOnTop: !!fenetre === false,
    parent: fenetre || undefined, modal: !!fenetre, backgroundColor: "#f2f6f3", skipTaskbar: !fenetre,
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true } });
  w.loadFile(path.join(__dirname, "demarrage.html"), { query: { texte } });
  w.once("ready-to-show", () => w.show());
  return w;
}

function urlInterne(u) { try { const x = new URL(u); return x.protocol === "http:" && x.hostname === "127.0.0.1"; } catch (e) { return false; } }
function ouvrirDehors(u) { if (/^https?:\/\//i.test(u)) shell.openExternal(u); }

function creerFenetre(url) {
  const etat = lireEtat();
  fenetre = new BrowserWindow({
    width: etat.width, height: etat.height, x: etat.x, y: etat.y, minWidth: 900, minHeight: 600,
    title: "Compta-CI", backgroundColor: "#f2f6f3", autoHideMenuBar: true, show: false,
    icon: path.join(__dirname, "assets", "icone.png"),
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true, spellcheck: false, preload: path.join(__dirname, "preload.js") }
  });
  if (etat.maximisee) fenetre.maximize();
  fenetre.once("ready-to-show", () => { fenetre.show(); if (attente && !attente.isDestroyed()) attente.close(); attente = null; });
  fenetre.on("close", ecrireEtat);
  fenetre.on("closed", () => { fenetre = null; });
  fenetre.webContents.setWindowOpenHandler(({ url: u }) => { if (!urlInterne(u)) ouvrirDehors(u); return { action: "deny" }; });
  fenetre.webContents.on("will-navigate", (ev, u) => { if (!urlInterne(u)) { ev.preventDefault(); ouvrirDehors(u); } });
  fenetre.on("page-title-updated", ev => ev.preventDefault());
  fenetre.webContents.on("did-fail-load", (_e, code, _d, _u, principal) => {
    if (!principal || code === -3) return;
    dialog.showErrorBox("Compta-CI", "Le moteur comptable ne répond plus. Fermez puis rouvrez Compta-CI.");
  });
  fenetre.loadURL(url);
}

const horodatage = () => new Date().toISOString().slice(0, 10);
async function sauvegarderManuel() {
  const { canceled, filePath } = await dialog.showSaveDialog(fenetre, { title: "Sauvegarder mes données", defaultPath: path.join(app.getPath("documents"), `Compta-CI-sauvegarde-${horodatage()}.zip`), filters: [{ name: "Sauvegarde Compta-CI", extensions: ["zip"] }] });
  if (canceled || !filePath) return;
  const w = fenetreAttente("Sauvegarde en cours…");
  try { await moteur.sauvegarder(filePath); w.close(); if (fenetre) fenetre.loadURL(moteur.url); await dialog.showMessageBox(fenetre, { type: "info", title: "Compta-CI", message: "Sauvegarde terminée", detail: filePath, buttons: ["Fermer"] }); }
  catch (e) { w.close(); dialog.showErrorBox("Sauvegarde impossible", String((e && (e.sortie || e.message)) || e)); }
}
async function restaurerManuel() {
  const choix = await dialog.showMessageBox(fenetre, { type: "warning", title: "Restaurer une sauvegarde", message: "Remplacer toutes les données actuelles ?", detail: "Les données d'aujourd'hui seront remplacées par celles de la sauvegarde choisie. Une copie de sécurité des données actuelles est conservée.", buttons: ["Choisir une sauvegarde…", "Annuler"], defaultId: 1, cancelId: 1 });
  if (choix.response !== 0) return;
  const { canceled, filePaths } = await dialog.showOpenDialog(fenetre, { title: "Choisir une sauvegarde", properties: ["openFile"], filters: [{ name: "Sauvegarde Compta-CI", extensions: ["zip"] }] });
  if (canceled || !filePaths[0]) return;
  const w = fenetreAttente("Restauration en cours…");
  try { await moteur.restaurer(filePaths[0]); w.close(); if (fenetre) fenetre.loadURL(moteur.url); await dialog.showMessageBox(fenetre, { type: "info", title: "Compta-CI", message: "Restauration terminée", buttons: ["Fermer"] }); }
  catch (e) { w.close(); dialog.showErrorBox("Restauration impossible", String((e && (e.sortie || e.message)) || e).replace(/^Command failed:.*\n?/, "")); }
}

function menu() {
  const modele = [
    { label: "Fichier", submenu: [
      { label: "Sauvegarder mes données…", accelerator: "CmdOrCtrl+S", click: () => sauvegarderManuel() },
      { label: "Restaurer une sauvegarde…", click: () => restaurerManuel() },
      { label: "Ouvrir le dossier des sauvegardes automatiques", click: () => moteur && shell.openPath(moteur.dossierSauvegardes) },
      { type: "separator" },
      { label: "Actualiser", accelerator: "CmdOrCtrl+R", click: () => fenetre && fenetre.webContents.reload() },
      { label: "Imprimer", accelerator: "CmdOrCtrl+P", click: () => fenetre && fenetre.webContents.print() },
      { type: "separator" },
      { label: "Quitter", accelerator: "Alt+F4", role: "quit" }
    ] },
    { label: "Affichage", submenu: [
      { label: "Zoom avant", accelerator: "CmdOrCtrl+Plus", role: "zoomIn" },
      { label: "Zoom arrière", accelerator: "CmdOrCtrl+-", role: "zoomOut" },
      { label: "Taille normale", accelerator: "CmdOrCtrl+0", role: "resetZoom" },
      { type: "separator" },
      { label: "Plein écran", accelerator: "F11", role: "togglefullscreen" }
    ] },
    { label: "Aide", submenu: [
      { label: "Ouvrir le dossier des journaux", click: () => moteur && shell.openPath(moteur.journaux) },
      { label: "Version en ligne de Compta-CI", click: () => ouvrirDehors(URL_ENLIGNE) },
      { label: "À propos", click: () => dialog.showMessageBox(fenetre, { type: "info", title: "Compta-CI", message: "Compta-CI " + app.getVersion(), detail: "Comptabilité et fiscalité pour les entreprises ivoiriennes.\nFonctionne sans Internet. Vos données sont enregistrées sur cet ordinateur :\n" + dossierDonnees(), buttons: ["Fermer"] }) }
    ] }
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(modele));
}

async function lancerMoteur() {
  const racine = path.join(process.resourcesPath, "moteur");
  return demarrer({ racine, donnees: dossierDonnees(), secrets, ...(SURCHARGE || {}), surErreur: m => { if (!fermeture) dialog.showErrorBox("Compta-CI", m); } });
}

if (verrou) {
  app.on("second-instance", () => { if (fenetre) { if (fenetre.isMinimized()) fenetre.restore(); fenetre.focus(); } });
  app.whenReady().then(async () => {
    // Aucune permission (camera, micro, localisation, notifications) n'est accordee a la page.
    session.defaultSession.setPermissionRequestHandler((_wc, _perm, cb) => cb(false));
    // Aucun acces a Internet depuis la fenetre : seul le moteur local est joignable.
    session.defaultSession.webRequest.onBeforeRequest((d, cb) => cb({ cancel: /^https?:/i.test(d.url) && !/^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?\//i.test(d.url) }));
    menu();
    attente = fenetreAttente("Démarrage de votre moteur comptable…");
    try { moteur = await lancerMoteur(); }
    catch (e) {
      if (attente && !attente.isDestroyed()) attente.close();
      dialog.showErrorBox("Compta-CI ne peut pas démarrer", String(e.message || e) + "\n\nDossier des journaux : " + path.join(dossierDonnees(), "journaux"));
      app.exit(1); return;
    }
    origine = new URL(moteur.url).origin;
    creerFenetre(moteur.url);
    app.on("activate", () => { if (BrowserWindow.getAllWindows().length === 0) creerFenetre(moteur.url); });
  });
  // Fermeture : le moteur s'arrete proprement (la base termine ses ecritures) avant que l'application ne quitte.
  app.on("before-quit", ev => {
    if (fermeture || !moteur) return;
    ev.preventDefault(); fermeture = true; ecrireEtat();
    const w = fenetreAttente("Enregistrement et fermeture…");
    moteur.arreter().catch(() => {}).finally(() => { try { w.close(); } catch (e) { /* deja fermee */ } app.exit(0); });
  });
  app.on("window-all-closed", () => app.quit());
}
