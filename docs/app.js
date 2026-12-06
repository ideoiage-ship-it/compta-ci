import { installerRH } from "./rh.js";
import { installerGestion } from "./gestion.js";
const C = window.COMPTA_CONFIG;
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = t => String(t ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const f = n => (n === null || n === undefined || n === "") ? "" : new Intl.NumberFormat("fr-FR").format(n).replace(/[  ]/g, " ");
const auj = () => new Date().toISOString().slice(0, 10);
const debutAnnee = () => auj().slice(0, 4) + "-01-01";
const montant = s => { const n = parseInt(String(s ?? "").replace(/[\s  ]/g, ""), 10); return Number.isFinite(n) && n > 0 ? n : 0; };
const stock = { lire: k => { try { return localStorage.getItem(k); } catch (e) { return null; } }, ecrire: (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* stockage indisponible */ } } };

let jeton = null, supabase = null, inscription = false;
const etat = { nav: 0, entreprises: [], org: null, vue: "accueil", profil: "comptable" };

// Version installee sur ordinateur : comptes locaux, memes gestes que Supabase Auth, aucun reseau externe.
function clientLocal() {
  const CLE = "compta_session_locale";
  const lire = () => { try { const s = JSON.parse(stock.lire(CLE) || "null"); return s && s.expires_at * 1000 > Date.now() ? s : null; } catch (e) { return null; } };
  const appeler = async (chemin, corps) => {
    let r; try { r = await fetch(C.api + chemin, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corps) }); }
    catch (e) { return { data: { session: null }, error: { message: "Le moteur local ne répond pas. Fermez puis rouvrez Compta-CI." } }; }
    const j = await r.json().catch(() => ({}));
    if (!r.ok) return { data: { session: null }, error: { message: messageErreur(j) } };
    stock.ecrire(CLE, JSON.stringify(j.session)); return { data: { session: j.session, code: j.code_recuperation || null }, error: null };
  };
  return { auth: {
    getSession: async () => ({ data: { session: lire() } }),
    onAuthStateChange: () => {},
    signUp: ({ email, password }) => appeler("/local/inscription", { email, password }),
    signInWithPassword: ({ email, password }) => appeler("/local/connexion", { email, password }),
    reinitialiser: ({ email, code, password }) => appeler("/local/reinitialiser", { email, code, password }),
    signOut: async () => { stock.ecrire(CLE, "null"); }
  } };
}

// --- Session : jeton de test injecte par les tests, sinon Supabase Auth ---------------------------------------------
async function initSession() {
  if (window.COMPTA_TEST_TOKEN) { jeton = window.COMPTA_TEST_TOKEN; return true; }
  if (C.mode === "local") supabase = clientLocal();
  else {
    const { createClient } = await import("https://esm.sh/@supabase/supabase-js@2");
    supabase = createClient(C.supabaseUrl, C.cle_publique);
  }
  const { data } = await supabase.auth.getSession();
  jeton = data.session ? data.session.access_token : null;
  supabase.auth.onAuthStateChange((e, s) => { if (e === "PASSWORD_RECOVERY") { afficherOubli("nouveau"); return; } jeton = s ? s.access_token : null; });
  return !!jeton;
}

function messageErreur(corps) {
  if (typeof corps !== "object" || corps === null) return "Erreur";
  if (corps.erreur) return corps.erreur;
  if (typeof corps.detail === "string") return corps.detail;
  if (Array.isArray(corps.detail)) return "Saisie invalide : " + corps.detail.map(d => d.msg).join(", ");
  return "Erreur";
}
async function api(chemin, options = {}) {
  const entetes = { Authorization: "Bearer " + jeton };
  if (options.body && !(options.body instanceof FormData)) entetes["Content-Type"] = "application/json";
  let r;
  try { r = await fetch(C.api + chemin, { ...options, headers: entetes }); }
  catch (e) { throw new Error("Le serveur ne répond pas. S'il vient de se réveiller, patientez une minute puis réessayez."); }
  if (r.status === 401) { await deconnecter(); throw new Error("Session expirée"); }
  const type = r.headers.get("content-type") || "";
  const corps = type.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error(messageErreur(corps));
  return corps;
}
const post = (c, o) => api(c, { method: "POST", body: JSON.stringify(o) });
// Telechargement d'un fichier : renvoie la reponse brute (blob, texte) ou leve une erreur lisible.
async function apiBrut(chemin) {
  let r;
  try { r = await fetch(C.api + chemin, { headers: { Authorization: "Bearer " + jeton } }); }
  catch (e) { throw new Error("Le serveur ne répond pas. Patientez une minute puis réessayez."); }
  if (r.status === 401) { await deconnecter(); throw new Error("Session expirée"); }
  if (!r.ok) { let m = "Téléchargement impossible"; try { m = messageErreur(await r.json()); } catch (e) { /* corps non JSON */ } throw new Error(m); }
  return r;
}
const base = () => `/entreprises/${etat.org}`;

// --- Retours a l'ecran ------------------------------------------------------------------------------------------------
function toast(texte, erreur = false) {
  const t = document.createElement("div");
  t.className = "toast"; t.setAttribute("role", erreur ? "alert" : "status");
  if (erreur) t.style.background = "var(--alerte)";
  t.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3"><path d="${erreur ? "M6 6l12 12M18 6L6 18" : "M4 12l5 5L20 6"}"/></svg><span></span>`;
  t.lastChild.textContent = texte;
  $("#toasts").append(t); setTimeout(() => t.remove(), 3400);
}
function dire(texte, erreur = false) {
  toast(texte, erreur);
  const m = $("#vue .message") || (() => { const d = document.createElement("div"); d.className = "message"; $("#vue").prepend(d); return d; })();
  m.className = "message" + (erreur ? " erreur" : ""); m.textContent = texte; m.hidden = false;
}
function animerChiffres(racine = document) {
  $$("[data-n]", racine).forEach(el => {
    const cible = Number(el.dataset.n); if (!Number.isFinite(cible)) return;
    const debut = performance.now(), duree = 800;
    const pas = t => { const p = Math.min(1, (t - debut) / duree); el.textContent = f(Math.round(cible * (1 - Math.pow(1 - p, 3)))); if (p < 1) requestAnimationFrame(pas); };
    requestAnimationFrame(pas);
  });
}
async function chargement(btn, travail) {
  if (btn) { btn.disabled = true; btn.classList.add("charge"); }
  try { return await travail(); } finally { if (btn) { btn.disabled = false; btn.classList.remove("charge"); } }
}

// --- Connexion --------------------------------------------------------------------------------------------------------
const msgConnexion = (texte, erreur = true) => { const m = $("#msg-connexion"); m.textContent = texte; m.className = erreur ? "message erreur" : "message"; m.hidden = !texte; };
// Remet l'ecran de connexion dans son etat d'origine : rien ne reste de la personne precedente.
function remiseAZero() {
  delete document.body.dataset.profil;
  inscription = false;
  $("#form-connexion").reset(); $("#form-oubli").reset();
  $("#choix-profil").hidden = true; const c = document.querySelector("input[name=profil][value=comptable]"); if (c) c.checked = true;
  $("#valider").textContent = "Se connecter"; $("#bascule").textContent = "Créer un compte";
  $("#form-connexion").hidden = false; $("#bascule").hidden = false; $("#oubli").hidden = false; $("#form-oubli").hidden = true;
  msgConnexion("");
}
$("#bascule").onclick = () => { inscription = !inscription; $("#choix-profil").hidden = !inscription; $("#valider").textContent = inscription ? "Créer mon compte" : "Se connecter"; $("#bascule").textContent = inscription ? "J'ai déjà un compte" : "Créer un compte"; msgConnexion(""); };

// Mot de passe oublie : code de recuperation (version ordinateur), courriel de reinitialisation (version en ligne).
function afficherOubli(mode) {
  const local = C.mode === "local";
  $("#form-connexion").hidden = true; $("#bascule").hidden = true; $("#oubli").hidden = true; $("#form-oubli").hidden = false; msgConnexion("");
  $("#form-oubli").dataset.mode = mode;
  $("#o-mel-c").hidden = mode === "nouveau"; $("#o-code-c").hidden = !(local && mode !== "nouveau"); $("#o-mdp-c").hidden = !(local || mode === "nouveau");
  $("#o-mel").required = mode !== "nouveau"; $("#o-code").required = local && mode !== "nouveau"; $("#o-mdp").required = local || mode === "nouveau";
  $("#oubli-aide").textContent = mode === "nouveau" ? "Choisissez votre nouveau mot de passe."
    : local ? "Saisissez votre adresse, le code de récupération remis à l'inscription et un nouveau mot de passe."
    : "Saisissez votre adresse : un courriel vous permettra de choisir un nouveau mot de passe.";
  $("#o-ok").textContent = !local && mode !== "nouveau" ? "Envoyer le courriel" : "Réinitialiser";
}
$("#oubli").onclick = () => afficherOubli("demande");
$("#o-retour").onclick = remiseAZero;
$("#form-oubli").onsubmit = async ev => {
  ev.preventDefault(); const mode = $("#form-oubli").dataset.mode;
  if (!supabase) return msgConnexion("Service de connexion indisponible.");
  try {
    if (C.mode === "local") {
      const { data, error } = await supabase.auth.reinitialiser({ email: $("#o-mel").value, code: $("#o-code").value, password: $("#o-mdp").value });
      if (error) return msgConnexion(error.message);
      jeton = data.session.access_token; await montrerCode(data.code); await ouvrirAvecTransition(); remiseAZero();
    } else if (mode === "nouveau") {
      const { error } = await supabase.auth.updateUser({ password: $("#o-mdp").value });
      if (error) return msgConnexion(error.message);
      remiseAZero(); msgConnexion("Mot de passe modifié. Vous pouvez vous connecter.", false);
    } else {
      const { error } = await supabase.auth.resetPasswordForEmail($("#o-mel").value, { redirectTo: location.origin + location.pathname });
      if (error) return msgConnexion(error.message);
      msgConnexion("Si cette adresse a un compte, un courriel vient d'être envoyé.", false);
    }
  } catch (e) { msgConnexion(e.message); }
};

// Code de recuperation : montre une seule fois, jusqu'a ce que la personne confirme l'avoir note.
function montrerCode(code) {
  if (!code) return Promise.resolve();
  return new Promise(fin => {
    $("#code-valeur").textContent = code; $("#code-recup").hidden = false; $("#code-copier").textContent = "Copier le code";
    $("#code-copier").onclick = async () => { try { await navigator.clipboard.writeText(code); $("#code-copier").textContent = "Code copié"; } catch (e) { /* copie indisponible */ } };
    $("#code-ok").onclick = () => { $("#code-recup").hidden = true; $("#code-valeur").textContent = ""; fin(); };
  });
}

$("#form-connexion").onsubmit = async ev => {
  ev.preventDefault(); msgConnexion("");
  if (!supabase) return msgConnexion("Service de connexion indisponible.");
  const identifiants = { email: $("#courriel").value, password: $("#mdp").value };
  const { data, error } = inscription ? await supabase.auth.signUp(identifiants) : await supabase.auth.signInWithPassword(identifiants);
  if (error) return msgConnexion(error.message);
  if (!data.session) return msgConnexion("Compte créé. Confirmez votre adresse par le courriel reçu, puis connectez-vous.", false);
  jeton = data.session.access_token;
  if (inscription) { const choix = document.querySelector("input[name=profil]:checked"); try { await post("/moi/profil", { profil: choix ? choix.value : "comptable" }); } catch (e) { /* le profil se règle une seule fois ; un compte existant garde le sien */ } }
  await montrerCode(data.code);
  await ouvrirAvecTransition();
  remiseAZero();
};
async function deconnecter() { if (supabase) await supabase.auth.signOut(); jeton = null; remiseAZero(); $("#appli").classList.remove("ouvert"); $("#connexion").style.display = ""; }
$("#sortir").onclick = deconnecter;

// --- Menus : une plateforme par profil (comptable ou responsable RH) -----------------------------------------------
const MENU_PRO = [["Travail", [["accueil", "Tableau de bord"], ["ecritures", "Journal et saisie"], ["verifier", "Pièces à réviser"], ["recues", "Dépôt de pièces"]]],
  ["Gestion", [["ventes", "Factures clients"], ["banque", "Rapprochement bancaire"]]],
  ["Sorties", [["etats", "États financiers"], ["documents", "Documents imprimables"]]],
  ["Dossier", [["equipe", "Équipe"], ["nouvelle", "Nouvelle entreprise"]]]];
const MENU_RH = [["Ressources humaines", [["accueil", "Tableau de bord"], ["personnel", "Salariés"], ["paie", "Paie"], ["conges", "Congés et absences"], ["docsrh", "Documents RH"]]],
  ["Dossier", [["equipe", "Équipe"], ["nouvelle", "Nouvelle entreprise"]]]];
const ICONES = {
  accueil: "M3 13h8V3H3zM13 21h8v-8h-8zM13 3v6h8V3zM3 21h8v-6H3z", ecritures: "M4 19.5A2.5 2.5 0 0 1 6.5 17H20M4 19.5V5a2 2 0 0 1 2-2h14v14H6.5A2.5 2.5 0 0 0 4 19.5z",
  verifier: "M22 11.08V12a10 10 0 1 1-5.93-9.14M22 4L12 14.01l-3-3", recues: "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12",
  ventes: "M4 2v20l3-2 3 2 3-2 3 2 3-2 1 1V2l-1 1-3-2-3 2-3-2-3 2zM8 8h8M8 12h8M8 16h5", banque: "M3 21h18M5 21V10M19 21V10M9 21V10M15 21V10M2 10l10-7 10 7z",
  personnel: "M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75",
  paie: "M2 6h20v12H2zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 12h.01M18 12h.01", conges: "M3 4h18v18H3zM16 2v4M8 2v4M3 10h18",
  etats: "M3 3v18h18M7 16v-5M12 16V7M17 16v-8", documents: "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M8 13h8M8 17h8",
  docsrh: "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M9 15l2 2 4-4", equipe: "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM22 21v-2a4 4 0 0 0-3-3M16 3.13a4 4 0 0 1 0 7.75",
  nouvelle: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 8v8M8 12h8" };
const icone = v => `<svg class="ic" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${ICONES[v] || "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z"}"/></svg>`;
function dessinerMenu() {
  document.body.dataset.espace = "pro"; document.body.dataset.profil = etat.profil;
  const lien = ([v, t]) => `<a href="#${v}" data-vue="${v}" ${etat.vue === v ? 'aria-current="page"' : ""}>${icone(v)}<span>${esc(t)}</span></a>`;
  const menu = etat.profil === "rh" ? MENU_RH : MENU_PRO;
  $("#menu").innerHTML = menu.map(([titre, liens]) => `<small>${esc(titre)}</small>${liens.map(lien).join("")}`).join("");
  $$("#menu a").forEach(a => a.onclick = ev => { ev.preventDefault(); aller(a.dataset.vue); });
}

// --- Application ------------------------------------------------------------------------------------------------------
// Transition apres la connexion : l'ecran se ferme sur une animation sobre, le temps de charger l'espace, puis s'ouvre.
async function ouvrirAvecTransition() {
  const t = $("#transition"), reduit = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduit) { await ouvrir(); return; }
  const etapes = ["Connexion sécurisée", "Chargement de vos entreprises", "Préparation de votre espace"];
  t.classList.remove("sortie"); t.classList.add("actif"); t.setAttribute("aria-hidden", "false");
  let i = 0; $("#tr-etape").textContent = etapes[0];
  const cycle = setInterval(() => { i = Math.min(i + 1, etapes.length - 1); const e = $("#tr-etape"); e.classList.remove("change"); void e.offsetWidth; e.textContent = etapes[i]; e.classList.add("change"); }, 620);
  const pause = ms => new Promise(r => setTimeout(r, ms));
  try { await Promise.all([ouvrir(), pause(1900)]); } finally { clearInterval(cycle); }
  t.classList.add("sortie");
  await pause(650);
  t.classList.remove("actif", "sortie"); t.setAttribute("aria-hidden", "true");
}
async function ouvrir() {
  $("#connexion").style.display = "none"; $("#appli").classList.add("ouvert");
  try {
    try { etat.profil = (await api("/moi")).profil === "rh" ? "rh" : "comptable"; } catch (e) { etat.profil = "comptable"; }
    document.body.dataset.profil = etat.profil;
    etat.entreprises = await api("/entreprises");
    const sel = $("#choix-entreprise");
    sel.innerHTML = etat.entreprises.map(e => `<option value="${esc(e.id)}">${esc(e.raison_sociale)}</option>`).join("");
    etat.org = etat.entreprises.length ? (etat.org && etat.entreprises.some(e => e.id === etat.org) ? etat.org : etat.entreprises[0].id) : null;
    sel.value = etat.org || "";
    await aller(etat.org ? etat.vue : "nouvelle");
  } catch (e) { dessinerMenu(); $("#vue").innerHTML = `<div class="message erreur">${esc(e.message)}</div>`; }
}
$("#choix-entreprise").onchange = ev => { etat.org = ev.target.value; aller(etat.vue); };

async function aller(vue) {
  if (!etat.org) vue = "nouvelle";
  if (!VUES[vue]) vue = "accueil";
  const mon = ++etat.nav;
  etat.vue = vue; dessinerMenu();
  $("#vue").innerHTML = `<div class="squelette" aria-busy="true" aria-label="Chargement"><i class="l1"></i><i class="l2"></i><div class="sq-grille"><i></i><i></i><i></i><i></i></div><i class="gd"></i></div>`;
  try { await VUES[vue](); if (mon === etat.nav) animerChiffres($("#vue")); }
  catch (e) { if (mon === etat.nav) $("#vue").innerHTML = `<div class="message erreur" role="alert">${esc(e.message)}</div>`; }
}
// Un ecran dont la reponse arrive apres que l'utilisateur est parti ailleurs ne touche plus a la page.
class Perime extends Error {}
const rendre = (mon, html) => { if (mon !== etat.nav) throw new Perime("ecran perime"); $("#vue").innerHTML = html; };
const courant = mon => { if (mon !== etat.nav) throw new Perime("ecran perime"); };
const entete = (titre, sous) => `<div class="entete"><h1>${esc(titre)}</h1>${sous ? `<p>${esc(sous)}</p>` : ""}<div class="message" hidden></div></div>`;
const vide = t => `<div class="vide">${esc(t)}</div>`;
const pastille = statut => {
  const t = { brouillon: ["attente", "À vérifier"], validee: ["bon", "Validée"], emise: ["attente", "À encaisser"], payee: ["bon", "Payée"], comptabilise: ["bon", "Comptabilisée"], a_reviser: ["attente", "À vérifier"], doublon: ["alerte", "Déjà reçue"] }[statut] || ["attente", statut];
  return `<span class="pastille ${t[0]}">${esc(t[1])}</span>`;
};
const tableau = (entetes, lignes, videTexte = "Rien pour le moment.") => `<div class="defile"><table><thead><tr>${entetes.map(([t, n]) => `<th class="${n ? "n" : ""}">${esc(t)}</th>`).join("")}</tr></thead><tbody>${lignes.map(l => `<tr>${l.map((c, i) => `<td class="${entetes[i][1] ? "n" : ""}">${c}</td>`).join("")}</tr>`).join("") || `<tr><td colspan="${entetes.length}" class="vide">${esc(videTexte)}</td></tr>`}</tbody></table></div>`;
const periode = () => `<div class="formulaire"><label class="champ">Du<input id="du" type="date" value="${debutAnnee()}"></label><label class="champ">Au<input id="au" type="date" value="${auj()}"></label><div style="align-self:end"><button class="bouton" id="ok" type="button">Afficher</button></div></div>`;

// --- Apercu avant impression --------------------------------------------------------------------------------------------
let documentOuvert = { html: "", titre: "document" };
async function apercu(document_, params) {
  const brut = await api(`${base()}/documents/${document_}?${new URLSearchParams(params)}`);
  const titre = (/<title>([^<]*)<\/title>/.exec(brut) || [, "document"])[1].replace(/&amp;/g, "&").replace(/&#x27;|&#39;/g, "'");
  documentOuvert = { html: brut, titre };
  // Le document s'affiche sans aucun script (sandbox sans allow-scripts) : son propre bouton est masque, l'impression se fait d'ici.
  $("#cadre").srcdoc = brut.replace("</head>", "<style>.barre{display:none!important}body{background:#fff!important}.feuille{box-shadow:none!important;margin:0 auto!important}</style></head>");
  $("#apercu").classList.add("ouvert");
}
$("#ap-fermer").onclick = () => $("#apercu").classList.remove("ouvert");
$("#ap-imprimer").onclick = () => { const fr = $("#cadre"); try { fr.contentWindow.focus(); fr.contentWindow.print(); } catch (e) { dire("Impression indisponible : utilisez Télécharger puis ouvrez le fichier.", true); } };
function telecharger(contenu, nom, type) {
  const url = URL.createObjectURL(new Blob([contenu], { type })), a = document.createElement("a");
  a.href = url; a.download = nom; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 4000);
}
const nomFichier = () => documentOuvert.titre.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^A-Za-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 80) || "document";
$("#ap-word").onclick = () => {
  // Fichier .doc : du HTML que Word ouvre et permet de modifier, mise en page A4 conservee.
  const h = documentOuvert.html.replace("<html", '<html xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:w="urn:schemas-microsoft-com:office:word"').replace("</head>", "<!--[if gte mso 9]><xml><w:WordDocument><w:View>Print</w:View></w:WordDocument></xml><![endif]--></head>")
    .replace(/<div class="barre">.*?<\/div>/s, "");
  telecharger("\ufeff" + h, nomFichier() + ".doc", "application/msword");
};
$("#ap-html").onclick = () => telecharger(documentOuvert.html.replace(/<div class="barre">.*?<\/div>/s, ""), nomFichier() + ".html", "text/html");

const VUES = {
  async accueil() {
    const mon = etat.nav;
    const [s, cr] = await Promise.all([api(`${base()}/synthese?au=${auj()}`), api(`${base()}/creances?au=${auj()}`)]);
    const nom = (etat.entreprises.find(e => e.id === etat.org) || {}).raison_sociale || "";
    const tuile = (t, v) => `<div class="carte vivante"><h2>${esc(t)}</h2><div class="gros"><span data-n="${v}">0</span><small>F CFA</small></div></div>`;
    const classes = [["non_echu", "Pas échu", "var(--bon)"], ["retard_1_30", "1 à 30 j", "var(--attente)"], ["retard_31_60", "31 à 60 j", "var(--charge)"], ["retard_61_90", "61 à 90 j", "var(--alerte)"], ["retard_plus_90", "Plus de 90 j", "var(--alerte)"]]
      .map(([k, t, c]) => [t, cr.reduce((a, x) => a + (x[k] || 0), 0), c]);
    const maxi = Math.max(1, ...classes.map(c => c[1]));
    rendre(mon, entete(nom, `Situation au ${new Date().toLocaleDateString("fr-FR")}`) + `
      <div class="grille actions-accueil">
        <a class="grand premier" href="#recues" data-vue="recues"><b>Ajouter une facture reçue</b><span>Photo ou PDF, je m'occupe du reste</span></a>
        <a class="grand" href="#ventes" data-vue="ventes"><b>Faire une facture client</b><span>Numérotée et comptabilisée</span></a>
        <a class="grand" href="#ecritures" data-vue="ecritures"><b>Saisir une écriture</b><span>Opération diverse, à la main</span></a>
        <a class="grand" href="#documents" data-vue="documents"><b>Voir mes états</b><span>Bilan, résultat, TVA, à imprimer</span></a>
      </div>
      <div class="grille tuiles">${tuile("Chiffre d'affaires", s.chiffre_d_affaires)}${tuile("Résultat net", s.resultat_net)}${tuile("Trésorerie", s.tresorerie)}${tuile("Créances clients", s.creances)}</div>
      <div class="grille deux">
        <div class="carte" id="taches"><h2>À faire</h2><ul class="taches">${s.ecritures_a_valider ? `<li><span><b>${s.ecritures_a_valider}</b> écriture(s) à vérifier</span><button class="bouton" data-vue="verifier" type="button">Voir</button></li>` : `<li>Rien en attente. Tout est à jour.</li>`}</ul></div>
        <div class="carte"><h2>Ce que les clients doivent <small>par ancienneté</small></h2>${classes.map(([t, v, c]) => `<div class="barre"><span>${esc(t)}</span><div><i style="width:${Math.round(100 * v / maxi)}%;background:${c}"></i></div><b>${f(v)}</b></div>`).join("")}</div>
      </div>`);
    $$("#vue [data-vue]").forEach(a => a.onclick = ev => { ev.preventDefault(); aller(a.dataset.vue); });
  },

  async recues() {
    $("#vue").innerHTML = entete("Factures reçues", "Déposez la photo ou le PDF d'une facture fournisseur. Elle est lue, contrôlée et proposée en écriture.") + `
      <div class="carte"><div class="deposer" id="zone"><p><b>Glissez un fichier ici</b> ou choisissez-le</p>
        <p style="margin-top:12px"><input id="fic-piece" type="file" accept=".pdf,.png,.jpg,.jpeg,.webp" aria-label="Facture reçue"></p>
        <p style="margin-top:12px"><button class="bouton" id="envoyer-piece" type="button">Envoyer la facture</button></p></div></div><div id="res-piece"></div>`;
    const zone = $("#zone");
    ["dragover", "dragenter"].forEach(n => zone.addEventListener(n, e => { e.preventDefault(); zone.classList.add("survol"); }));
    ["dragleave", "drop"].forEach(n => zone.addEventListener(n, e => { e.preventDefault(); zone.classList.remove("survol"); }));
    zone.addEventListener("drop", e => { if (e.dataTransfer.files.length) $("#fic-piece").files = e.dataTransfer.files; });
    $("#envoyer-piece").onclick = async ev => {
      const fic = $("#fic-piece").files[0]; if (!fic) return dire("Choisissez d'abord un fichier.", true);
      const fd = new FormData(); fd.append("fichier", fic);
      try {
        const r = await chargement(ev.target, () => api(`${base()}/pieces`, { method: "POST", body: fd }));
        const anomalies = (r.anomalies || []).map(a => `<li class="${a.bloquante ? "bloque" : ""}">${esc(a.message || a.libelle || JSON.stringify(a))}</li>`).join("");
        $("#res-piece").innerHTML = `<div class="carte"><h2>Résultat ${pastille(r.statut)}</h2><p class="note">Confiance de lecture : ${Math.round((r.confiance || 0) * 100)} %</p>${anomalies ? `<ul class="anomalies">${anomalies}</ul>` : ""}</div>`;
        toast(r.statut === "comptabilise" ? "Facture comptabilisée" : r.statut === "doublon" ? "Cette facture avait déjà été reçue" : "Facture à vérifier");
      } catch (e) { dire(e.message, true); }
    };
  },

  async verifier() {
    const mon = etat.nav;
    const toutes = await api(`${base()}/ecritures`);
    const brouillons = toutes.filter(e => e.statut === "brouillon");
    rendre(mon, entete("À vérifier", "Les écritures proposées qui attendent votre accord.") + `<div class="carte">${brouillons.length ? tableau([["", 0], ["Date"], ["Journal"], ["Pièce"], ["Libellé"], ["Montant", 1]],
      brouillons.map(e => [`<input type="checkbox" class="sel" value="${esc(e.id)}" aria-label="Sélectionner ${esc(e.libelle)}">`, esc(e.date), esc(e.journal), esc(e.piece), esc(e.libelle), f(e.montant)])) + `<div class="actions" style="margin-top:12px"><button class="bouton" id="valider-lot" type="button">Valider la sélection</button><button class="bouton discret" id="tout" type="button">Tout sélectionner</button></div>` : vide("Rien à vérifier. Tout est validé.")}</div>`);
    if (!brouillons.length) return;
    $("#tout").onclick = () => $$(".sel").forEach(c => c.checked = true);
    $("#valider-lot").onclick = async ev => {
      const ids = $$(".sel").filter(c => c.checked).map(c => c.value); if (!ids.length) return dire("Cochez au moins une écriture.", true);
      try {
        const r = await chargement(ev.target, () => post(`${base()}/ecritures/validation`, { ids }));
        const n = (r.validees || []).length, k = (r.refusees || []).length;
        await aller("verifier");
        dire(k ? `${n} validée(s), ${k} refusée(s) : ${(r.refusees[0] || [])[1] || ""}` : `${n} écriture(s) validée(s).`, k > 0 && n === 0);
      } catch (e) { dire(e.message, true); }
    };
  },

  async ventes() {
    const mon = etat.nav;
    const l = await api(`${base()}/factures`);
    const ligneVide = () => `<tr class="lf"><td><input class="d" maxlength="300" aria-label="Désignation" required></td><td><input class="q" type="number" min="0.01" step="any" value="1" aria-label="Quantité"></td><td><input class="p" type="number" min="0" aria-label="Prix unitaire"></td><td><select class="t" aria-label="TVA"><option value="">TVA du secteur</option><option value="0.18">18 %</option><option value="0">Exonéré</option></select></td></tr>`;
    rendre(mon, entete("Factures clients", "Créez, émettez et encaissez vos factures.") + `
      <div class="carte"><h2>Mes factures</h2>${tableau([["N°"], ["Client"], ["Date"], ["Échéance"], ["Total", 1], ["Reste", 1], ["État"], [""]],
        l.map(x => [esc(x.numero || "Brouillon"), esc(x.client), esc(x.date), esc(x.echeance), f(x.ttc), f(x.ttc - x.regle), pastille(x.statut),
          x.statut === "brouillon" ? `<button class="bouton em" data-id="${esc(x.id)}" type="button">Émettre</button>` : x.statut === "emise" ? `<button class="bouton enc" data-id="${esc(x.id)}" data-reste="${x.ttc - x.regle}" type="button">Encaisser</button>` : ""]), "Aucune facture pour le moment.")}</div>
      <div class="carte"><h2>Nouvelle facture</h2><form id="fact"><div class="formulaire"><label class="champ">Client<input id="cl" required maxlength="200"></label><label class="champ">Date<input id="dt" type="date" value="${auj()}" required></label><label class="champ">Délai de paiement (jours)<input id="dl" type="number" min="0" value="30"></label></div>
        <div class="defile"><table class="lignes-saisie"><thead><tr><th>Désignation</th><th>Quantité</th><th>Prix unitaire</th><th>TVA</th></tr></thead><tbody id="lf">${ligneVide()}</tbody></table></div>
        <div class="actions" style="margin-top:10px"><button class="bouton discret" id="plus-lf" type="button">Ajouter une ligne</button><button class="bouton" id="creer-facture" type="submit">Créer et émettre</button></div></form></div>`);
    $("#plus-lf").onclick = () => $("#lf").insertAdjacentHTML("beforeend", ligneVide());
    $("#fact").onsubmit = async ev => {
      ev.preventDefault();
      const lignes = $$("#lf .lf").map(tr => ({ designation: $(".d", tr).value.trim(), quantite: Number($(".q", tr).value), prix_unitaire: montant($(".p", tr).value), taux_tva: $(".t", tr).value === "" ? null : Number($(".t", tr).value) })).filter(x => x.designation);
      if (!lignes.length) return dire("Ajoutez au moins une ligne.", true);
      try {
        const e = await chargement($("#creer-facture"), async () => { const r = await post(`${base()}/factures`, { client: $("#cl").value.trim(), date: $("#dt").value, delai_jours: Number($("#dl").value) || 0, lignes }); return post(`${base()}/factures/${r.id}/emission`, {}); });
        await aller("ventes"); dire(`Facture ${e.numero} émise (certification ${e.certification}).`);
      } catch (e) { dire(e.message, true); }
    };
    $$(".em").forEach(b => b.onclick = async () => { try { const e = await chargement(b, () => post(`${base()}/factures/${b.dataset.id}/emission`, {})); await aller("ventes"); dire(`Facture ${e.numero} émise.`); } catch (e) { dire(e.message, true); } });
    $$(".enc").forEach(b => b.onclick = async () => {
      b.closest("td").innerHTML = `<form class="actions encf"><input class="em-m" type="number" min="1" max="${b.dataset.reste}" value="${b.dataset.reste}" aria-label="Montant encaissé" style="width:120px"><select class="em-mode" aria-label="Mode"><option value="banque">Banque</option><option value="caisse">Caisse</option><option value="mobile_money">Mobile money</option></select><button class="bouton" type="submit">Valider</button></form>`;
      const id = b.dataset.id;
      $$(".encf").forEach(fm => fm.onsubmit = async ev => { ev.preventDefault();
        try { const r = await post(`${base()}/factures/${id}/encaissements`, { date: auj(), montant: montant($(".em-m", fm).value), mode: $(".em-mode", fm).value }); await aller("ventes"); dire(r.soldee ? "Facture soldée." : `Encaissement enregistré. Reste ${f(r.reste_a_encaisser)} F CFA.`); } catch (e) { dire(e.message, true); } });
    });
  },

  async banque() {
    $("#vue").innerHTML = entete("Ma banque", "Importez le relevé (CSV ou Excel) puis rapprochez-le de la comptabilité.") + `
      <div class="carte"><h2>Importer un relevé</h2><div class="formulaire"><label class="champ">Compte de trésorerie<input id="cpt" value="521" pattern="5\\d{1,9}"></label><label class="champ">Relevé<input id="fic" type="file" accept=".csv,.xlsx,.xls"></label><div style="align-self:end"><button class="bouton" id="imp" type="button">Importer</button></div></div></div>
      <div class="carte"><h2>Rapprochement</h2><div class="formulaire"><label class="champ">Date de fin<input id="fin" type="date" value="${auj()}"></label><label class="champ">Solde du relevé (F CFA)<input id="sol" type="number"></label><div style="align-self:end"><button class="bouton" id="rap" type="button">Rapprocher</button></div></div><div id="res"></div></div>`;
    $("#imp").onclick = async ev => {
      const fic = $("#fic").files[0]; if (!fic) return dire("Choisissez un fichier.", true);
      const fd = new FormData(); fd.append("fichier", fic);
      try { const r = await chargement(ev.target, () => api(`${base()}/banque/releves?compte=${encodeURIComponent($("#cpt").value)}`, { method: "POST", body: fd })); dire(`${r.importees} opération(s) importée(s), ${r.deja_presentes || 0} déjà présente(s).`); } catch (e) { dire(e.message, true); }
    };
    $("#rap").onclick = async ev => {
      if ($("#sol").value === "") return dire("Indiquez le solde du relevé.", true);
      try {
        const r = await chargement(ev.target, () => post(`${base()}/banque/rapprochements`, { compte: $("#cpt").value, date_fin: $("#fin").value, solde_releve: Math.round(Number($("#sol").value)) }));
        $("#res").innerHTML = `<div class="message" id="res-rap">${r.ecart === 0 ? "Rapproché : aucun écart." : `Écart de ${f(r.ecart)} F CFA.`} ${f(r.rapprochees)} opération(s) rapprochée(s). Solde comptable : ${f(r.solde_comptable)} F CFA.</div>`
          + `<h3>Sur le relevé, sans écriture</h3>` + tableau([["Libellé"], ["Montant", 1]], (r.releve_sans_ecriture || []).map(x => [esc(x.libelle), f(x.montant)]), "Rien.")
          + `<h3 style="margin-top:12px">En comptabilité, pas sur le relevé</h3>` + tableau([["Libellé"], ["Montant", 1]], (r.ecritures_sans_releve || []).map(x => [esc(x.libelle), f(x.montant)]), "Rien.");
      } catch (e) { dire(e.message, true); }
    };
  },

  async ecritures() {
    const mon = etat.nav;
    const [comptes, journaux] = await Promise.all([api(`${base()}/comptes`), api(`${base()}/journaux`)]);
    const ligne = () => `<tr class="le"><td><input class="c" list="plan" inputmode="numeric" aria-label="Compte" autocomplete="off"></td><td><input class="db" inputmode="numeric" aria-label="Débit"></td><td><input class="cr" inputmode="numeric" aria-label="Crédit"></td><td><input class="lb" maxlength="300" aria-label="Libellé de la ligne"></td></tr>`;
    rendre(mon, entete("Mon comptable", "Saisissez une opération. Les montants doivent s'équilibrer avant l'enregistrement.") + `
      <div class="carte"><h2>Nouvelle écriture</h2><form id="saisie">
        <div class="formulaire"><label class="champ">Date<input id="e-date" type="date" value="${auj()}" required></label>
          <label class="champ">Journal<select id="e-jrn">${journaux.map(j => `<option value="${esc(j.code)}">${esc(j.code)} : ${esc(j.libelle)}</option>`).join("")}</select></label>
          <label class="champ">Pièce<input id="e-piece" maxlength="60"></label><label class="champ">Libellé<input id="e-lib" maxlength="300" required></label></div>
        <datalist id="plan">${comptes.map(c => `<option value="${esc(c.numero)}">${esc(c.libelle)}</option>`).join("")}</datalist>
        <div class="defile"><table class="lignes-saisie"><thead><tr><th>Compte</th><th>Débit</th><th>Crédit</th><th>Libellé</th></tr></thead><tbody id="le">${ligne()}${ligne()}</tbody></table></div>
        <div class="actions" style="margin-top:10px"><button class="bouton discret" id="plus-le" type="button">Ajouter une ligne</button>
          <div class="equilibre" id="eq" aria-live="polite"></div><button class="bouton" id="enregistrer" type="submit" style="margin-left:auto" disabled>Enregistrer l'écriture</button></div></form></div>
      <div class="carte"><h2>Chercher dans le journal</h2><div class="formulaire"><label class="champ">Texte<input id="q" maxlength="100"></label><label class="champ">Montant<input id="mt" type="number" min="0"></label><div style="align-self:end"><button class="bouton" id="chercher" type="button">Chercher</button></div></div><div id="res"></div></div>`);
    const lire = () => $$("#le .le").map(tr => ({ compte: $(".c", tr).value.trim(), debit: montant($(".db", tr).value), credit: montant($(".cr", tr).value), libelle: $(".lb", tr).value.trim() })).filter(x => x.compte || x.debit || x.credit);
    const verifier = () => {
      const l = lire(), d = l.reduce((a, x) => a + x.debit, 0), c = l.reduce((a, x) => a + x.credit, 0);
      const comptesOk = l.every(x => /^\d{2,10}$/.test(x.compte) && (x.debit > 0) !== (x.credit > 0));
      const bon = l.length >= 2 && d > 0 && d === c && comptesOk;
      $("#eq").innerHTML = `<span>Débit <b id="tot-d">${f(d)}</b></span><span>Crédit <b id="tot-c">${f(c)}</b></span><span class="${d === c && d > 0 ? "ok" : "ko"}" id="ecart">${d === c && d > 0 ? "Équilibrée" : `Écart ${f(Math.abs(d - c))}`}</span>`;
      $("#enregistrer").disabled = !bon;
    };
    $("#saisie").addEventListener("input", verifier); verifier();
    $("#plus-le").onclick = () => { $("#le").insertAdjacentHTML("beforeend", ligne()); };
    $("#saisie").onsubmit = async ev => {
      ev.preventDefault();
      try {
        await chargement($("#enregistrer"), () => post(`${base()}/ecritures`, { date: $("#e-date").value, journal: $("#e-jrn").value, piece: $("#e-piece").value.trim() || null, libelle: $("#e-lib").value.trim(), lignes: lire().map(x => ({ compte: x.compte, debit: x.debit, credit: x.credit, libelle: x.libelle || null })) }));
        await aller("ecritures"); dire("Écriture enregistrée.");
      } catch (e) { dire(e.message, true); }
    };
    const lancer = async () => {
      const p = new URLSearchParams(); if ($("#q").value) p.set("texte", $("#q").value); if ($("#mt").value) p.set("montant", $("#mt").value);
      const l = await api(`${base()}/ecritures?${p}`); courant(mon);
      $("#res").innerHTML = tableau([["Date"], ["Journal"], ["Pièce"], ["Libellé"], ["Montant", 1], ["État"]], l.map(e => [esc(e.date), esc(e.journal), esc(e.piece), esc(e.libelle), f(e.montant), pastille(e.statut)]), "Aucune écriture.");
    };
    $("#chercher").onclick = () => lancer().catch(e => { if (!(e instanceof Perime)) dire(e.message, true); }); await lancer();
  },

  async etats() {
    const mon = etat.nav;
    $("#vue").innerHTML = entete("États financiers", "Balance générale selon le SYSCOHADA révisé.") + `<div class="carte">${periode()}<div id="res"></div></div>`;
    const lancer = async () => {
      const l = await api(`${base()}/balance?debut=${$("#du").value}&fin=${$("#au").value}`); courant(mon);
      const td = l.reduce((a, x) => a + x.debit, 0), tc = l.reduce((a, x) => a + x.credit, 0);
      $("#res").innerHTML = tableau([["Compte"], ["Intitulé"], ["Débit", 1], ["Crédit", 1], ["Solde", 1]], l.map(x => [esc(x.compte), esc(x.libelle), f(x.debit), f(x.credit), f(x.solde)]), "Aucun mouvement sur la période.")
        + (l.length ? `<p class="n" style="margin-top:8px"><b>Total débit ${f(td)} | Total crédit ${f(tc)}</b></p>` : "");
    };
    $("#ok").onclick = () => lancer().catch(e => { if (!(e instanceof Perime)) dire(e.message, true); }); await lancer();
  },

  async documents() {
    const docs = [["etats_financiers", "États financiers", "au"], ["bilan", "Bilan", "au"], ["compte_de_resultat", "Compte de résultat", "periode"], ["tableau_des_flux", "Tableau des flux", "au"], ["balance", "Balance", "periode"], ["journal", "Journal", "periode"], ["grand_livre", "Grand livre", "periode"], ["declaration_tva", "Déclaration de TVA", "periode"], ["balance_agee", "Balance âgée", "au"]];
    $("#vue").innerHTML = entete("Documents imprimables", "Aperçu à l'écran, puis impression ou enregistrement en PDF.") + `<div class="carte"><div class="formulaire"><label class="champ">Document<select id="doc">${docs.map(d => `<option value="${d[0]}" data-p="${d[2]}">${esc(d[1])}</option>`).join("")}</select></label><label class="champ">Du<input id="du" type="date" value="${debutAnnee()}"></label><label class="champ">Au<input id="au" type="date" value="${auj()}"></label><div style="align-self:end"><button class="bouton" id="ok" type="button">Aperçu</button></div></div></div>`;
    $("#ok").onclick = async ev => {
      const t = $("#doc").selectedOptions[0].dataset.p, p = {};
      if (t === "au") p.au = $("#au").value; else { p.debut = $("#du").value; p.fin = $("#au").value; }
      try { await chargement(ev.target, () => apercu($("#doc").value, p)); } catch (e) { dire(e.message, true); }
    };
  },

  async nouvelle() {
    $("#vue").innerHTML = entete("Nouvelle entreprise", "Créez l'espace comptable d'une entreprise.") + `<div class="carte"><form id="ent"><div class="formulaire"><label class="champ">Raison sociale<input id="rs" required minlength="2" maxlength="200"></label><label class="champ">NCC<input id="ncc" maxlength="30"></label>
      <label class="champ">Forme juridique<select id="fj"><option>SARL</option><option>SAS</option><option>SA</option><option>EI</option></select></label><label class="champ">Début d'exercice<input id="dx" type="date" value="${debutAnnee()}" required></label>
      <label class="champ">Secteur d'activité<select id="sc"><option value="general">Général</option></select><small id="sc-d" class="note"></small></label></div><div style="margin-top:14px"><button class="bouton" type="submit">Créer l'entreprise</button></div></form></div>`;
    try { const sect = await api("/secteurs"); $("#sc").innerHTML = sect.map(x => `<option value="${esc(x.code)}">${esc(x.libelle)}</option>`).join(""); const majd = () => { const x = sect.find(y => y.code === $("#sc").value); $("#sc-d").textContent = x ? x.description : ""; }; $("#sc").onchange = majd; majd(); } catch (e) { /* liste de repli : Général */ }
    $("#ent").onsubmit = async ev => { ev.preventDefault(); try { const r = await post("/entreprises", { raison_sociale: $("#rs").value, ncc: $("#ncc").value || null, forme_juridique: $("#fj").value, debut_exercice: $("#dx").value, secteur: $("#sc").value }); etat.org = r.id; etat.vue = "accueil"; await ouvrir(); toast("Entreprise créée"); } catch (e) { dire(e.message, true); } };
  }
};

// --- Application installable (PWA) : service worker, bouton Installer, bandeau hors connexion -------------------------
let invite = null;
const installee = () => window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;
function majInstaller() {
  const montrer = !!invite && !installee();
  $("#installer").hidden = !montrer;
  $("#installer-connexion").hidden = !montrer;
  const ios = /iphone|ipad|ipod/i.test(navigator.userAgent) && !installee();
  $("#aide-ios").hidden = !ios;
}
window.addEventListener("beforeinstallprompt", ev => { ev.preventDefault(); invite = ev; majInstaller(); });
window.addEventListener("appinstalled", () => { invite = null; majInstaller(); toast("Application installée"); });
async function installer() {
  if (!invite) return;
  invite.prompt();
  try { await invite.userChoice; } catch (e) { /* choix ignore */ }
  invite = null; majInstaller();
}
installerRH({ VUES, MENU_PRO, MENU_RH, etat, api, post, base, rendre, entete, tableau, vide, pastille, f, esc, auj, montant, dire, chargement, aller, apercu, $, $$ });
installerGestion({ VUES, MENU_PRO, ICONES, etat, api, post, base, rendre, entete, tableau, vide, pastille, f, esc, auj, montant, dire, chargement, aller, apercu, telecharger, apiBrut, $, $$ });
$("#installer").onclick = installer;
$("#installer-connexion").onclick = installer;
const majReseau = () => { $("#hors-ligne").hidden = navigator.onLine; };
window.addEventListener("online", majReseau);
window.addEventListener("offline", majReseau);
majReseau(); majInstaller();
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => { navigator.serviceWorker.register("sw.js").catch(() => { /* l'application reste utilisable sans service worker */ }); });
}

initSession().then(ok => ok ? ouvrir() : null).catch(() => { $("#msg-connexion").textContent = "Service de connexion injoignable."; $("#msg-connexion").className = "message erreur"; $("#msg-connexion").hidden = false; });
