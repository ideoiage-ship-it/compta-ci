// Test du cycle de vie du moteur local (demarrage, donnees, arret, crash, sauvegarde, restauration, ports occupes).
// Lancer en tant qu'utilisateur non administrateur : su postgres -c "node test_moteur.js"
"use strict";
const fs = require("fs"), path = require("path"), net = require("net"), os = require("os");
const { execSync } = require("child_process");
const { demarrer } = require("./moteur.js");

const DEPOT = process.env.DEPOT || "/home/claude/compta-ci";
const options = base => ({
  racine: base, donnees: path.join(base, "donnees"), pg: process.env.PGDIR || "/tmp/pg17/package/native", python: "python3",
  sql: process.env.SQLPACK || "/tmp/sqlpack", service: path.join(DEPOT, "service"), web: path.join(DEPOT, "web"),
  secrets: { lire: n => { try { return fs.readFileSync(path.join(base, "secret-" + n), "utf8"); } catch (e) { return null; } }, ecrire: (n, v) => fs.writeFileSync(path.join(base, "secret-" + n), v, { mode: 0o600 }) },
  surErreur: m => console.log("   [erreur moteur]", m)
});
let ok = 0, ko = 0;
const verif = (c, nom, d = "") => { c ? ok++ : ko++; console.log((c ? "OK   " : "ECHEC") + " " + nom + (c ? "" : " " + d)); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const appel = async (m, url, corps, jeton) => {
  const r = await fetch(url, { method: m, headers: { "Content-Type": "application/json", ...(jeton ? { Authorization: "Bearer " + jeton } : {}) }, body: corps ? JSON.stringify(corps) : undefined });
  let j = null; try { j = await r.json(); } catch (e) { /* pas de corps json */ }
  return { s: r.status, j };
};
const pidsDe = motif => { try { return execSync(`pgrep -f "[${motif[0]}]${motif.slice(1)}"`).toString().trim().split("\n").filter(Boolean).map(Number); } catch (e) { return []; } };

(async () => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "moteur-"));
  console.log("dossier de test :", base);
  let m;
  const t0 = Date.now();
  m = await demarrer(options(base));
  verif(true, `premier demarrage complet en ${((Date.now() - t0) / 1000).toFixed(1)} s`);
  verif((await appel("GET", m.url + "v1/sante")).s === 200, "sante du moteur");
  const page = await fetch(m.url); verif(page.status === 200 && (await page.text()).includes("Compta-CI"), "l'application est servie par le moteur");
  const cfg = await (await fetch(m.url + "config.js")).text(); verif(cfg.includes('"mode":"local"'), "configuration en mode local");
  verif(await new Promise(r => require("http").get({ host: "127.0.0.1", port: m.port, path: "/", headers: { Host: "evil.example" } }, x => { x.resume(); r(x.statusCode === 403); }).on("error", () => r(false))), "adresse etrangere refusee");

  const ins = await appel("POST", m.url + "v1/local/inscription", { email: "Dirigeant@Exemple.CI", password: "MotDePasse2026" });
  verif(ins.s === 201, "inscription", JSON.stringify(ins.j));
  const jeton = ins.j.session.access_token;
  const ent = await appel("POST", m.url + "v1/entreprises", { raison_sociale: "Cacao du Sud SA", ncc: "2601234A", forme_juridique: "SARL", debut_exercice: "2026-01-01", secteur: "general" }, jeton);
  verif(ent.s === 201, "creation d'entreprise", JSON.stringify(ent.j));
  const org = ent.j.id || ent.j.organisation_id || ent.j.org;
  const ecr = async (lib, mt) => appel("POST", `${m.url}v1/entreprises/${org}/ecritures`, { journal: "OD", date: "2026-03-01", libelle: lib, lignes: [{ compte: "521", debit: mt, credit: 0 }, { compte: "101", debit: 0, credit: mt }] }, jeton);
  const e1 = await ecr("Apport initial", 1000000); verif(e1.s === 201, "ecriture 1", JSON.stringify(e1.j));
  const bal = async () => (await appel("GET", `${m.url}v1/entreprises/${org}/balance?debut=2026-01-01&fin=2026-12-31`, null, jeton));
  const n1 = JSON.stringify((await bal()).j);
  verif(n1.includes("1000000") || n1.includes("1 000 000"), "balance calculee", n1.slice(0, 120));

  // Arret propre puis relance : les donnees et les comptes persistent, la sauvegarde automatique est faite.
  await m.arreter();
  verif(pidsDe("postgres -D " + path.join(base, "donnees")).length === 0, "arret propre : plus de processus base");
  verif(fs.readdirSync(m.dossierSauvegardes).some(f => f.startsWith("auto-")), "sauvegarde automatique creee a l'arret");
  m = await demarrer(options(base));
  const conn = await appel("POST", m.url + "v1/local/connexion", { email: "dirigeant@exemple.ci", password: "MotDePasse2026" });
  verif(conn.s === 200, "apres relance : connexion", JSON.stringify(conn.j));
  const jeton2 = conn.j.session.access_token;
  const liste = await appel("GET", m.url + "v1/entreprises", null, jeton2);
  verif(Array.isArray(liste.j) && liste.j.some(x => (x.raison_sociale || "").includes("Cacao")), "apres relance : l'entreprise est la");

  // Sauvegarde, nouvelle ecriture, restauration : on revient a l'etat sauvegarde.
  const zip = path.join(base, "copie.zip");
  await m.sauvegarder(zip); verif(fs.existsSync(zip) && fs.statSync(zip).size > 1e6, "sauvegarde manuelle creee (" + Math.round(fs.statSync(zip).size / 1024) + " Ko)");
  verif((await appel("GET", m.url + "v1/sante")).s === 200, "moteur de nouveau disponible apres sauvegarde");
  const c3 = await appel("POST", m.url + "v1/local/connexion", { email: "dirigeant@exemple.ci", password: "MotDePasse2026" }); const j3 = c3.j.session.access_token;
  const e2 = await appel("POST", `${m.url}v1/entreprises/${org}/ecritures`, { journal: "OD", date: "2026-03-02", libelle: "Ecriture apres sauvegarde", lignes: [{ compte: "521", debit: 5000, credit: 0 }, { compte: "101", debit: 0, credit: 5000 }] }, j3);
  verif(e2.s === 201, "ecriture apres sauvegarde");
  const avant = await appel("GET", `${m.url}v1/entreprises/${org}/ecritures`, null, j3);
  await m.restaurer(zip);
  const c4 = await appel("POST", m.url + "v1/local/connexion", { email: "dirigeant@exemple.ci", password: "MotDePasse2026" }); const j4 = c4.j.session.access_token;
  const apres = await appel("GET", `${m.url}v1/entreprises/${org}/ecritures`, null, j4);
  verif(avant.j.length === apres.j.length + 1, `restauration : retour a l'etat sauvegarde (${avant.j.length} -> ${apres.j.length})`);
  let refus = false; try { fs.writeFileSync(path.join(base, "faux.zip"), "pas un zip"); await m.restaurer(path.join(base, "faux.zip")); } catch (e) { refus = true; }
  verif(refus, "fichier de sauvegarde invalide refuse");
  verif((await appel("GET", `${m.url}v1/entreprises/${org}/ecritures`, null, j4)).j.length === apres.j.length, "refus : donnees intactes");

  // Plantage du service : relance automatique.
  const pidApi = pidsDe("api.demarrer"); pidApi.forEach(p => process.kill(p, "SIGKILL"));
  let revenu = false; for (let i = 0; i < 40 && !revenu; i++) { await sleep(500); revenu = (await appel("GET", m.url.replace(/:\d+\//, ":" + m.etat.portApi + "/") + "v1/sante").catch(() => ({ s: 0 }))).s === 200; }
  verif(revenu, "service relance automatiquement apres plantage");

  // Coupure brutale (courant coupe) : la base se repare toute seule.
  const nbAvant = (await appel("GET", `${m.url.replace(/:\d+\//, ":" + m.etat.portApi + "/")}v1/entreprises/${org}/ecritures`, null, j4)).j.length;
  pidsDe("api.demarrer").forEach(p => process.kill(p, "SIGKILL"));
  m.etat.arret = true;
  pidsDe("postgres -D " + path.join(base, "donnees")).forEach(p => process.kill(p, "SIGKILL"));
  await sleep(1500);
  m = await demarrer(options(base));
  const c5 = await appel("POST", m.url + "v1/local/connexion", { email: "dirigeant@exemple.ci", password: "MotDePasse2026" });
  const l5 = await appel("GET", `${m.url}v1/entreprises/${org}/ecritures`, null, c5.j.session.access_token);
  verif(c5.s === 200 && l5.j.length === nbAvant, `apres coupure brutale : donnees intactes (${nbAvant} ecritures)`);
  await m.arreter();

  // Ports habituels deja pris par un autre programme : le moteur choisit d'autres ports.
  const occupes = await Promise.all([47831, 54329].map(p => new Promise(r => { const s = net.createServer(); s.listen(p, "127.0.0.1", () => r(s)); })));
  m = await demarrer(options(base));
  verif(m.port !== 47831 && (await appel("GET", m.url + "v1/sante")).s === 200, "ports occupes : autres ports utilises (" + m.port + ")");
  await m.arreter(); occupes.forEach(s => s.close());

  // Dossier utilisateur avec accents (ex. « Gérard ») : le moteur passe par un lien ASCII.
  const accent = fs.mkdtempSync(path.join(os.tmpdir(), "Gérard-"));
  fs.mkdirSync(path.join(accent, "Données"));
  const oa = { ...options(path.join(accent, "Données")), liensAscii: true, dossierLiens: path.join(os.tmpdir(), "liens-ascii-" + process.pid) };
  m = await demarrer(oa);
  verif((await appel("GET", m.url + "v1/sante")).s === 200, "dossier avec accents : le moteur demarre par un lien ASCII");
  const lj = fs.readFileSync(path.join(accent, "Données", "donnees", "journaux", "moteur.log"), "utf8");
  verif(lj.includes("pret"), "dossier avec accents : base creee et prete");
  await m.arreter();
  fs.rmSync(accent, { recursive: true, force: true });

  console.log(`\n${ok}/${ok + ko} verifications`);
  fs.rmSync(base, { recursive: true, force: true });
  process.exit(ko ? 1 : 0);
})().catch(e => { console.error("ECHEC FATAL", e); process.exit(2); });
