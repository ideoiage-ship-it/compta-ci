// Moteur local de Compta-CI : PostgreSQL embarque + service Python, entierement sur l'ordinateur, sans Internet.
// Ce module n'importe pas Electron : il se teste seul (voir test_moteur.js).
"use strict";
const { spawn, execFile } = require("child_process");
const net = require("net");
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const http = require("http");

const EST_WINDOWS = process.platform === "win32";
const exe = nom => (EST_WINDOWS ? nom + ".exe" : nom);
const PORT_API_PREFERE = 47831;
const PORT_BASE_PREFERE = 54329;
const attendre = ms => new Promise(r => setTimeout(r, ms));

function portLibre(prefere) {
  return new Promise(resolve => {
    const essai = p => {
      const s = net.createServer();
      s.once("error", () => essai(p + 1));
      s.once("listening", () => s.close(() => resolve(p)));
      s.listen(p, "127.0.0.1");
    };
    essai(prefere);
  });
}

function reponse200(port, chemin) {
  return new Promise(resolve => {
    const r = http.get({ host: "127.0.0.1", port, path: chemin, timeout: 1500 }, res => { res.resume(); resolve(res.statusCode === 200); });
    r.on("error", () => resolve(false));
    r.on("timeout", () => { r.destroy(); resolve(false); });
  });
}

function lancer(commande, args, options) {
  return new Promise((resolve, reject) => {
    execFile(commande, args, { windowsHide: true, maxBuffer: 20 * 1024 * 1024, ...options }, (err, sortie, erreur) => {
      if (err) { err.sortie = (sortie || "") + (erreur || ""); reject(err); } else resolve(sortie);
    });
  });
}

function tronquer(fichier, max = 5 * 1024 * 1024) {
  try { if (fs.statSync(fichier).size > max) fs.writeFileSync(fichier, ""); } catch (e) { /* absent */ }
}

// PostgreSQL sous Windows supporte mal les chemins avec accents (ex. un dossier utilisateur « Gérard »).
// Dans ce cas, le moteur passe par un lien (jonction) au nom purement ASCII, qui ne demande aucun droit administrateur.
function cheminAscii(chemin, dossierLiens, trace) {
  if (/^[\x20-\x7e]*$/.test(chemin)) return chemin;
  try {
    const crypto2 = require("crypto");
    const lien = path.join(dossierLiens, crypto2.createHash("sha1").update(chemin).digest("hex").slice(0, 10));
    fs.mkdirSync(dossierLiens, { recursive: true });
    let ok = false;
    try { ok = fs.readlinkSync(lien) === chemin; } catch (e) { /* pas encore de lien */ }
    if (!ok) { try { fs.unlinkSync(lien); } catch (e) { /* absent */ } fs.symlinkSync(chemin, lien, "junction"); }
    trace("chemin avec accents : lien " + lien);
    return lien;
  } catch (e) { trace("lien impossible : " + e.message); return chemin; }
}

/**
 * options :
 *  racine  : dossier du moteur (contient python/, service/, web/, sql/, pg/)
 *  donnees : dossier des donnees de l'utilisateur
 *  secrets : { lire(nom) -> string|null, ecrire(nom, valeur) }  (chiffres par le systeme dans l'application)
 *  python, pg : chemins explicites (tests) ; sinon deduits de racine
 *  surErreur(message) : appele si un composant s'arrete et ne peut pas etre relance
 */
async function demarrer(options) {
  const liens = options.liensAscii !== undefined ? options.liensAscii : EST_WINDOWS;
  const dossierLiens = options.dossierLiens || path.join(process.env.ProgramData || "C:\\ProgramData", "Compta-CI-liens");
  fs.mkdirSync(options.donnees, { recursive: true });
  const traceTemp = () => {};
  const racine = liens && options.racine ? cheminAscii(options.racine, dossierLiens, traceTemp) : options.racine;
  const donnees = liens ? cheminAscii(options.donnees, dossierLiens, traceTemp) : options.donnees;
  const pgDir = options.pg || path.join(racine, "pg");
  const python = options.python || (EST_WINDOWS ? path.join(racine, "python", "python.exe") : "python3");
  const dossierSql = options.sql || path.join(racine, "sql");
  const service = options.service || path.join(racine, "service");
  const web = options.web || path.join(racine, "web");
  const secrets = options.secrets;
  const journaux = path.join(donnees, "journaux");
  const pgdata = path.join(donnees, "pgdata");
  fs.mkdirSync(journaux, { recursive: true });
  const jPg = path.join(journaux, "postgres.log"), jApi = path.join(journaux, "service.log"), jMoteur = path.join(journaux, "moteur.log");
  [jPg, jApi, jMoteur].forEach(f => tronquer(f));
  const trace = m => { try { fs.appendFileSync(jMoteur, new Date().toISOString() + " " + m + "\n"); } catch (e) { /* non bloquant */ } };

  // Secrets generes une seule fois : mot de passe de la base et cle de signature des sessions.
  let mdpBase = secrets.lire("base"), cleJwt = secrets.lire("sessions");
  if (!mdpBase) { mdpBase = crypto.randomBytes(24).toString("hex"); secrets.ecrire("base", mdpBase); }
  if (!cleJwt) { cleJwt = crypto.randomBytes(32).toString("hex"); secrets.ecrire("sessions", cleJwt); }

  const envPg = { ...process.env };
  if (!EST_WINDOWS) envPg.LD_LIBRARY_PATH = path.join(pgDir, "lib") + (process.env.LD_LIBRARY_PATH ? ":" + process.env.LD_LIBRARY_PATH : "");
  const bin = nom => path.join(pgDir, "bin", exe(nom));

  // Premiere utilisation : creation de la base.
  if (!fs.existsSync(path.join(pgdata, "PG_VERSION"))) {
    trace("initialisation de la base");
    const fichierMdp = path.join(donnees, ".mdp-initial");
    fs.writeFileSync(fichierMdp, mdpBase, { mode: 0o600 });
    try {
      await lancer(bin("initdb"), ["-D", pgdata, "-U", "compta", "-A", "scram-sha-256", `--pwfile=${fichierMdp}`, "--encoding=UTF8",
        "--locale-provider=builtin", "--locale=C", "--builtin-locale=C.UTF-8", "--no-instructions"], { env: envPg });
    } finally { try { fs.unlinkSync(fichierMdp); } catch (e) { /* deja supprime */ } }
  }

  const etat = { arret: false, pg: null, api: null, portPg: 0, portApi: 0, relances: 0 };

  async function demarrerBase() {
    etat.portPg = await portLibre(PORT_BASE_PREFERE);
    // Reglages ecrits a chaque demarrage : le port peut changer, la configuration reste maitrisee.
    fs.writeFileSync(path.join(pgdata, "postgresql.auto.conf"), [
      "listen_addresses = '127.0.0.1'", `port = ${etat.portPg}`, "unix_socket_directories = ''", "max_connections = 40",
      "shared_buffers = 128MB", "fsync = on", "synchronous_commit = on", "full_page_writes = on", "log_min_messages = warning",
      "timezone = 'Africa/Abidjan'", ""].join("\n"));
    if (!EST_WINDOWS) fs.writeFileSync(path.join(pgdata, "postgresql.auto.conf"), fs.readFileSync(path.join(pgdata, "postgresql.auto.conf"), "utf8").replace("unix_socket_directories = ''", `unix_socket_directories = '${donnees}'`));
    const sortie = fs.openSync(jPg, "a");
    const p = spawn(bin("postgres"), ["-D", pgdata], { env: envPg, stdio: ["ignore", sortie, sortie], windowsHide: true });
    etat.pg = p;
    p.on("exit", code => {
      trace("postgres arrete (code " + code + ")");
      if (!etat.arret && etat.pg === p) { etat.pg = null; options.surErreur && options.surErreur("La base de données s'est arrêtée de façon inattendue."); }
    });
    for (let i = 0; i < 120; i++) {
      if (!etat.pg) throw new Error("La base de données n'a pas démarré. Voir " + jPg);
      const ouvert = await new Promise(res => { const s = net.connect(etat.portPg, "127.0.0.1"); s.once("connect", () => { s.destroy(); res(true); }); s.once("error", () => res(false)); });
      if (ouvert) return;
      await attendre(500);
    }
    throw new Error("La base de données ne répond pas. Voir " + jPg);
  }

  const dsn = () => `host=127.0.0.1 port=${etat.portPg} user=compta password=${mdpBase} dbname=postgres connect_timeout=10`;
  const envPy = () => ({
    ...process.env, PYTHONPATH: service, PYTHONNOUSERSITE: "1", PYTHONUTF8: "1", PYTHONUNBUFFERED: "1", PYTHONDONTWRITEBYTECODE: "1",
    COMPTA_MODE: "local", COMPTA_DATABASE_URL: dsn(), COMPTA_JWT_SECRET: cleJwt, COMPTA_WEB: web, COMPTA_PORT: String(etat.portApi)
  });

  async function migrer() {
    for (let i = 0; ; i++) {
      try { await lancer(python, ["-m", "api.migrer", dossierSql], { cwd: service, env: envPy() }); return; }
      catch (e) { if (i >= 20 || !/connection|connexion|refused|could not/i.test(e.sortie || e.message)) throw new Error("Mise à jour de la base impossible : " + (e.sortie || e.message)); await attendre(500); }
    }
  }

  async function demarrerService() {
    etat.portApi = await portLibre(PORT_API_PREFERE);
    const sortie = fs.openSync(jApi, "a");
    const p = spawn(python, ["-m", "api.demarrer"], { cwd: service, env: envPy(), stdio: ["ignore", sortie, sortie], windowsHide: true });
    etat.api = p;
    p.on("exit", code => {
      trace("service arrete (code " + code + ")");
      if (etat.arret || etat.api !== p) return;
      etat.api = null;
      if (etat.relances < 3) { etat.relances++; trace("relance du service"); demarrerService().catch(e => options.surErreur && options.surErreur(e.message)); }
      else options.surErreur && options.surErreur("Le moteur comptable s'est arrêté. Fermez puis rouvrez Compta-CI.");
    });
    for (let i = 0; i < 120; i++) {
      if (!etat.api) throw new Error("Le moteur comptable n'a pas démarré. Voir " + jApi);
      if (await reponse200(etat.portApi, "/v1/sante")) return;
      await attendre(500);
    }
    throw new Error("Le moteur comptable ne répond pas. Voir " + jApi);
  }

  async function arreterBase() {
    if (!etat.pg) return;
    const p = etat.pg; etat.pg = null;
    const fini = new Promise(r => p.once("exit", r));
    try { await lancer(bin("pg_ctl"), ["stop", "-D", pgdata, "-m", "fast", "-w", "-t", "60"], { env: envPg }); } catch (e) { trace("pg_ctl stop : " + (e.sortie || e.message)); try { p.kill(); } catch (x) { /* deja arrete */ } }
    await Promise.race([fini, attendre(65000)]);
  }
  async function arreterService() {
    if (!etat.api) return;
    const p = etat.api; etat.api = null;
    const fini = new Promise(r => p.once("exit", r));
    try { p.kill(); } catch (e) { /* deja arrete */ }
    await Promise.race([fini, attendre(8000)]);
  }

  const sauvegardeCli = (...args) => lancer(python, ["-m", "api.sauvegarde", ...args], { cwd: service, env: envPy() });
  const dossierSauvegardes = path.join(donnees, "sauvegardes");

  // Une seule operation de gestion a la fois : fermer l'application pendant une sauvegarde attend la fin de celle-ci.
  let file = Promise.resolve();
  const exclusif = travail => { const r = file.then(travail); file = r.catch(() => {}); return r; };

  async function arreterReellement() {
    if (etat.arret) return;
    etat.arret = true;
    await arreterService();
    await arreterBase();
    try { await sauvegardeCli("auto", pgdata, dossierSauvegardes); } catch (e) { trace("sauvegarde automatique : " + (e.sortie || e.message)); }
    trace("arret propre");
  }

  const arreter = () => exclusif(arreterReellement);

  // Sauvegarde a la demande : la base est arretee quelques secondes pour que la copie soit coherente.
  const sauvegarder = fichier => exclusif(async () => {
    if (etat.arret) throw new Error("Compta-CI se ferme");
    await arreterService(); await arreterBase();
    try { await sauvegardeCli("creer", pgdata, fichier); }
    finally { etat.relances = 0; await demarrerBase(); await demarrerService(); }
    return fichier;
  });
  const restaurer = fichier => exclusif(async () => {
    if (etat.arret) throw new Error("Compta-CI se ferme");
    await sauvegardeCli("verifier", fichier);
    await arreterService(); await arreterBase();
    try { await sauvegardeCli("restaurer", pgdata, fichier); }
    finally { etat.relances = 0; await demarrerBase(); await migrer(); await demarrerService(); }
  });

  try {
    await demarrerBase();
    await migrer();
    await demarrerService();
  } catch (e) { trace("echec : " + e.message); await arreter().catch(() => {}); throw e; }
  trace(`pret : api ${etat.portApi}, base ${etat.portPg}`);
  return { get url() { return `http://127.0.0.1:${etat.portApi}/`; }, get port() { return etat.portApi; }, arreter, sauvegarder, restaurer, dossierSauvegardes, journaux, etat };
}

module.exports = { demarrer };
