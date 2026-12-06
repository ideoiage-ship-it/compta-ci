// Ressources humaines : personnel, paie, conges. Ces ecrans s'ajoutent aux vues de app.js et alimentent la comptabilite.
export function installerRH({ VUES, MENU_PRO, MENU_RH, etat, api, post, base, rendre, entete, tableau, vide, pastille, f, esc, auj, montant, dire, chargement, aller, apercu, $, $$ }) {
  const MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"];
  const moisCourant = () => auj().slice(0, 7);
  const choixMois = (id, valeur) => `<label class="champ">Mois<input id="${id}" type="month" value="${valeur}"></label>`;
  const decoupe = v => { const [a, m] = v.split("-"); return [Number(a), Number(m)]; };
  const libelleMois = v => { const [a, m] = decoupe(v); return `${MOIS[m - 1]} ${a}`; };

  Object.assign(VUES, {
    async personnel() {
      const mon = etat.nav;
      const [liste, synthese] = await Promise.all([api(`${base()}/rh/salaries?au=${auj()}`), api(`${base()}/rh/synthese?au=${auj()}`)]);
      const tuile = (t, v, u) => `<div class="carte vivante"><h2>${esc(t)}</h2><div class="gros"><span data-n="${v}">0</span><small>${esc(u)}</small></div></div>`;
      rendre(mon, entete("Personnel", "Fiches des salariés. Leur salaire alimente la paie, puis la comptabilité.") +
        `<div class="grille tuiles">${tuile("Effectif", synthese.effectif, "salariés")}${tuile("Masse salariale mensuelle", synthese.masse_salariale_mensuelle, "F CFA")}${tuile("Congés à traiter", synthese.conges_en_attente, "demandes")}${tuile("Alertes", synthese.alertes, "à voir")}</div>` +
        `<div class="carte"><h2>Mes salariés</h2>${tableau([["Matricule"], ["Nom"], ["Emploi"], ["Embauché le"], ["Contrat"], ["Salaire de base", 1], [""]],
          liste.map(s => [esc(s.matricule), esc(s.nom), esc(s.emploi || ""), esc(s.date_embauche), esc(s.contrat || "à saisir"), f(s.salaire_base),
            (s.present ? `<button class="bouton discret mod" data-m="${esc(s.matricule)}" data-sb="${s.salaire_base}" type="button" title="Modifier le salaire de base">Salaire</button> ` : `<span class="pastille attente">Sorti</span> `) +
              ["contrat_de_travail|Contrat", "attestation_de_travail|Attest. de travail", "attestation_de_salaire|Attest. de salaire"].map(d => `<button class="bouton discret doc" data-d="${d.split("|")[0]}" data-m="${esc(s.matricule)}" type="button">${d.split("|")[1]}</button>`).join(" ")]), "Aucun salarié pour le moment.")}</div>` +
        `<div class="carte"><h2>Nouveau salarié</h2><form id="sal"><div class="formulaire">
          <label class="champ">Matricule<input id="s-mat" required maxlength="40"></label><label class="champ">Nom et prénoms<input id="s-nom" required maxlength="200"></label>
          <label class="champ">Emploi<input id="s-emp" maxlength="120"></label><label class="champ">N° CNPS<input id="s-cnps" maxlength="40"></label>
          <label class="champ">Date d'embauche<input id="s-emb" type="date" value="${auj()}" required></label><label class="champ">Salaire de base (F CFA)<input id="s-sb" inputmode="numeric" required></label>
          <label class="champ">Indemnité de transport<input id="s-tr" inputmode="numeric" value="0"></label><label class="champ">Parts fiscales<input id="s-parts" type="number" min="1" max="5" step="0.5" value="1"></label>
          <label class="champ">Type de contrat<select id="s-ct"><option value="cdi">CDI</option><option value="cdd">CDD</option></select></label><label class="champ">Fin du CDD<input id="s-fin" type="date"></label>
          <label class="champ">Année de naissance<input id="s-naiss" type="number" min="1900" max="2100" inputmode="numeric"></label><label class="champ">Sexe<select id="s-sexe"><option value="">Non précisé</option><option value="M">Masculin</option><option value="F">Féminin</option></select></label></div>
          <div class="actions" style="margin-top:10px"><button class="bouton" id="s-ok" type="submit">Enregistrer le salarié</button></div></form></div>`);
      $("#sal").onsubmit = async ev => {
        ev.preventDefault();
        const type = $("#s-ct").value, fin = $("#s-fin").value || null;
        if (type === "cdd" && !fin) return dire("Un CDD doit avoir une date de fin.", true);
        const mat = $("#s-mat").value.trim();
        try {
          await chargement($("#s-ok"), async () => {
            await post(`${base()}/rh/salaries`, { matricule: mat, nom: $("#s-nom").value.trim(), emploi: $("#s-emp").value.trim() || null, numero_cnps: $("#s-cnps").value.trim() || null,
              date_embauche: $("#s-emb").value, salaire_base: montant($("#s-sb").value), indemnite_transport: Number($("#s-tr").value.replace(/\s/g, "")) || 0, parts: Number($("#s-parts").value) || 1,
              annee_naissance: Number($("#s-naiss").value) || null, sexe: $("#s-sexe").value || null });
            await post(`${base()}/rh/contrats`, { matricule: mat, type, debut: $("#s-emb").value, fin: type === "cdd" ? fin : null });
          });
          await aller("personnel"); dire(`Salarié ${mat} enregistré.`);
        } catch (e) { dire(e.message, true); }
      };
      $$(".doc").forEach(b => b.onclick = async () => { try { await apercu(b.dataset.d, { matricule: b.dataset.m }); } catch (e) { dire(e.message, true); } });
      $$(".mod").forEach(b => b.onclick = () => {
        b.parentElement.innerHTML = `<form class="actions modf"><input class="m-sb" inputmode="numeric" value="${esc(b.dataset.sb)}" aria-label="Nouveau salaire de base" style="width:130px"><button class="bouton" type="submit">Valider</button></form>`;
        const mat = b.dataset.m;
        $$(".modf").forEach(fm => fm.onsubmit = async ev => { ev.preventDefault();
          try { await api(`${base()}/rh/salaries/${encodeURIComponent(mat)}`, { method: "PATCH", body: JSON.stringify({ salaire_base: montant($(".m-sb", fm).value) }) }); await aller("personnel"); dire("Salaire mis à jour pour les prochaines paies."); } catch (e) { dire(e.message, true); } });
      });
    },

    async paie() {
      const mon = etat.nav;
      const mois = etat.moisPaie || moisCourant();
      const [a, m] = decoupe(mois);
      const [salaries, livre] = await Promise.all([api(`${base()}/rh/salaries?au=${mois}-28`), api(`${base()}/paie/${a}/${m}`)]);
      const present = salaries.filter(s => s.present);
      const rh = etat.profil === "rh";
      let reglements = [];
      if (livre.length && !rh) reglements = await api(`${base()}/rh/paie/${a}/${m}/reglements`).catch(() => []);
      const controle = rh ? null : await api(`${base()}/rh/controle/${a}`);
      const total = k => livre.reduce((t, x) => t + x[k], 0);
      rendre(mon, entete("Paie", "Calcul des bulletins, écriture comptable, puis règlement des salaires et des organismes.") +
        `<div class="carte"><h2>Paie de ${esc(libelleMois(mois))}</h2><div class="formulaire">${choixMois("p-mois", mois)}</div>
          ${present.length ? `<div class="defile"><table><thead><tr><th>Salarié</th><th class="n">Prime du mois (F CFA)</th></tr></thead><tbody>${present.map(s => `<tr><td>${esc(s.matricule)} ${esc(s.nom)}</td><td class="n"><input class="prime" data-m="${esc(s.matricule)}" inputmode="numeric" value="0" aria-label="Prime ${esc(s.nom)}" style="width:120px"></td></tr>`).join("")}</tbody></table></div>
          <div class="actions" style="margin-top:10px"><button class="bouton" id="p-lancer" type="button">${livre.length ? "Recalculer la paie" : "Calculer et comptabiliser la paie"}</button></div>` : vide("Ajoutez d'abord des salariés dans Personnel.")}</div>` +
        (livre.length ? `<div class="carte"><h2>Livre de paie</h2>${tableau([["Matricule"], ["Nom"], ["Brut imposable", 1], ["Indemnités", 1], ["ITS", 1], ["CNPS salarié", 1], ["CMU salarié", 1], ["Net à payer", 1], [""]],
          livre.map(x => [esc(x.matricule), esc(x.nom), f(x.brut_imposable), f(x.indemnites), f(x.its), f(x.cnps_salarie), f(x.cmu_salarie), `<strong>${f(x.net_a_payer)}</strong>`, `<button class="bouton discret bul" data-m="${esc(x.matricule)}" type="button">Bulletin</button>`]))}
          <p class="aide">Total net à payer : <strong>${f(total("net_a_payer"))} F CFA</strong>.</p>
          <div class="actions"><button class="bouton discret" id="p-imprimer" type="button">Livre de paie</button> <button class="bouton discret" id="p-cnps" type="button">État CNPS du mois</button> <button class="bouton discret" id="p-its" type="button">État ITS du mois</button></div></div>
        ${rh ? "" : `<div class="carte"><h2>Règlements</h2>${tableau([["À régler"], ["Compte"], ["Dû", 1], ["Déjà réglé", 1], ["Reste", 1], [""]],
          reglements.map(r => [esc(r.libelle), esc(r.compte), f(r.du), f(r.regle), f(r.reste), r.reste > 0 ? `<input type="checkbox" class="rg" value="${esc(r.element)}" aria-label="Régler ${esc(r.libelle)}" checked>` : pastille("payee")]))}
          <div class="formulaire" style="margin-top:10px"><label class="champ">Date<input id="r-date" type="date" value="${auj()}"></label><label class="champ">Payé par<select id="r-mode"><option value="banque">Banque</option><option value="caisse">Caisse</option><option value="mobile_money">Mobile money</option></select></label>
          <div style="align-self:end"><button class="bouton" id="r-ok" type="button">Enregistrer le règlement</button></div></div></div>`}` : "") +
        (rh ? "" : `<div class="carte"><h2>Contrôle paie et comptabilité ${a}</h2><p class="aide">${controle.mois_comptabilises} mois de paie comptabilisés. ${controle.concordant ? '<span class="pastille bon">Les bulletins correspondent aux comptes</span>' : '<span class="pastille alerte">Écart à examiner</span>'}</p>
          ${tableau([["Compte"], ["Bulletins", 1], ["Comptabilité", 1], ["Écart", 1]], controle.lignes.map(l => [esc(l.compte), f(l.bulletins), f(l.comptabilite), f(l.ecart)]))}</div>`));
      const ch = $("#p-mois"); ch.onchange = () => { if (ch.value) { etat.moisPaie = ch.value; aller("paie"); } };
      const lancer = $("#p-lancer");
      if (lancer) lancer.onclick = async () => {
        const primes = {}; $$(".prime").forEach(i => { const v = montant(i.value); if (v) primes[i.dataset.m] = v; });
        try { const r = await chargement(lancer, () => post(`${base()}/paie/${a}/${m}`, { primes })); await aller("paie"); dire(`Paie comptabilisée : net à payer ${f(r.net_a_payer)} F CFA pour ${r.salaries} salarié(s).`); }
        catch (e) { dire(e.message, true); }
      };
      const voir = (doc, extra = {}) => async () => { try { await apercu(doc, { mois: `${mois}-01`, ...extra }); } catch (e) { dire(e.message, true); } };
      const imp = $("#p-imprimer"); if (imp) imp.onclick = voir("livre_de_paie");
      const cn = $("#p-cnps"); if (cn) cn.onclick = voir("etat_cnps");
      const it = $("#p-its"); if (it) it.onclick = voir("etat_its");
      $$(".bul").forEach(b => { b.onclick = voir("bulletin", { matricule: b.dataset.m }); });
      const ok = $("#r-ok");
      if (ok) ok.onclick = async () => {
        const elements = $$(".rg").filter(c => c.checked).map(c => c.value);
        if (!elements.length) return dire("Cochez ce que vous réglez.", true);
        try { const r = await chargement(ok, () => post(`${base()}/rh/paie/${a}/${m}/reglements`, { date: $("#r-date").value, elements, mode: $("#r-mode").value })); await aller("paie"); dire(`Règlement enregistré : ${f(r.montant)} F CFA.`); }
        catch (e) { dire(e.message, true); }
      };
    },

    async conges() {
      const mon = etat.nav;
      const [liste, salaries, alertes] = await Promise.all([api(`${base()}/rh/conges`), api(`${base()}/rh/salaries?au=${auj()}`), api(`${base()}/rh/alertes?au=${auj()}`)]);
      const present = salaries.filter(s => s.present);
      const statut = s => ({ demande: pastille("brouillon").replace("À vérifier", "À décider"), approuve: pastille("validee").replace("Validée", "Accordé"), refuse: '<span class="pastille alerte">Refusé</span>' }[s] || esc(s));
      rendre(mon, entete("Congés et absences", "Demandes, décisions et alertes sur le personnel.") +
        `<div class="carte"><h2>Demandes</h2>${tableau([["Salarié"], ["Type"], ["Du"], ["Au"], ["Jours", 1], ["État"], [""]],
          liste.map(c => [esc(c.matricule + " " + c.nom), esc(c.type), esc(c.debut), esc(c.fin), f(c.jours), statut(c.statut),
            c.statut === "demande" ? `<span class="actions"><button class="bouton oui" data-id="${esc(c.id)}" type="button">Accorder</button><button class="bouton discret non" data-id="${esc(c.id)}" type="button">Refuser</button></span>` : ""]), "Aucune demande pour le moment.")}</div>` +
        `<div class="carte"><h2>Nouvelle demande</h2>${present.length ? `<form id="cg"><div class="formulaire"><label class="champ">Salarié<select id="c-mat">${present.map(s => `<option value="${esc(s.matricule)}">${esc(s.matricule + " " + s.nom)}</option>`).join("")}</select></label>
          <label class="champ">Type<select id="c-type"><option value="annuel">Congé annuel</option><option value="maladie">Maladie</option><option value="maternite">Maternité</option><option value="permission">Permission</option></select></label>
          <label class="champ">Du<input id="c-du" type="date" value="${auj()}" required></label><label class="champ">Au<input id="c-au" type="date" value="${auj()}" required></label>
          <label class="champ">Motif<input id="c-motif" maxlength="300"></label></div><div class="actions" style="margin-top:10px"><button class="bouton" id="c-ok" type="submit">Envoyer la demande</button></div></form>` : vide("Aucun salarié en poste.")}</div>` +
        `<div class="carte"><h2>Alertes</h2>${alertes.length ? tableau([["Salarié"], ["Alerte"], ["Date"]], alertes.map(x => [esc(x.matricule || ""), esc(x.message || x.code), esc(x.echeance || "")])) : vide("Aucune alerte dans les 30 prochains jours.")}</div>`);
      const form = $("#cg");
      if (form) form.onsubmit = async ev => { ev.preventDefault();
        try { await chargement($("#c-ok"), () => post(`${base()}/rh/conges`, { matricule: $("#c-mat").value, type: $("#c-type").value, debut: $("#c-du").value, fin: $("#c-au").value, motif: $("#c-motif").value.trim() || null })); await aller("conges"); dire("Demande enregistrée."); }
        catch (e) { dire(e.message, true); } };
      const decider = (cls, approuve) => $$(cls).forEach(b => b.onclick = async () => { try { await chargement(b, () => post(`${base()}/rh/conges/${b.dataset.id}/decision`, { approuve })); await aller("conges"); dire(approuve ? "Congé accordé." : "Demande refusée."); } catch (e) { dire(e.message, true); } });
      decider(".oui", true); decider(".non", false);
    },
  });
  // --- Plateforme du responsable RH : accueil, documents du personnel, equipe -------------------------------------------
  const accueilCompta = VUES.accueil;
  // [code, libelle, champs, etiquettes] ; champs : sal (salarie), mois, debut, fin, date (jour), texte (saisie libre)
  const GROUPES_RH = [
    ["Embauche et contrats", [["contrat_de_travail", "Contrat de travail", "sal"], ["lettre_d_embauche", "Lettre d'embauche", "sal"],
      ["avenant_au_contrat", "Avenant au contrat", "sal texte date", { texte: "Objet de la modification (poste, salaire, horaires)", date: "Date d'effet" }]]],
    ["Attestations", [["attestation_de_travail", "Attestation de travail", "sal"], ["attestation_d_emploi", "Attestation d'emploi", "sal"], ["attestation_de_salaire", "Attestation de salaire", "sal"]]],
    ["Congés", [["demande_de_conge", "Demande de congé (à remplir)", "sal"], ["decision_de_conge", "Décision de congé", "sal debut fin", { debut: "Premier jour de congé", fin: "Dernier jour de congé" }]]],
    ["Discipline et départ", [["lettre_d_avertissement", "Lettre d'avertissement", "sal texte date", { texte: "Motif", date: "Date des faits" }],
      ["convocation_a_entretien", "Convocation à un entretien", "sal texte date", { texte: "Objet de l'entretien", date: "Date de l'entretien" }],
      ["accuse_de_demission", "Accusé de réception de démission", "sal date", { date: "Date de départ" }],
      ["certificat_de_travail", "Certificat de travail", "sal date", { date: "Date de sortie" }],
      ["solde_de_tout_compte", "Reçu pour solde de tout compte", "sal date", { date: "Date de sortie" }]]],
    ["Paie", [["bulletin", "Bulletin de paie", "sal mois"], ["livre_de_paie", "Livre de paie", "mois"], ["etat_cnps", "État CNPS du mois", "mois"], ["etat_its", "État ITS du mois", "mois"]]],
    ["Registre", [["registre_du_personnel", "Registre du personnel", "date", { date: "Situation au" }]]]];
  const DOCS_RH = GROUPES_RH.flatMap(g => g[1]);
  Object.assign(VUES, {
    async accueil() {
      if (etat.profil !== "rh") return accueilCompta();
      const mon = etat.nav;
      const [s, alertes] = await Promise.all([api(`${base()}/rh/synthese?au=${auj()}`), api(`${base()}/rh/alertes?au=${auj()}`).catch(() => [])]);
      const nom = (etat.entreprises.find(e => e.id === etat.org) || {}).raison_sociale || "";
      const tuile = (t, v, u) => `<div class="carte vivante"><h2>${esc(t)}</h2><div class="gros"><span data-n="${v}">0</span><small>${esc(u)}</small></div></div>`;
      rendre(mon, entete(nom, `Ressources humaines, situation au ${new Date().toLocaleDateString("fr-FR")}`) +
        `<div class="grille actions-accueil">
          <a class="grand premier" href="#personnel" data-vue="personnel"><b>Ajouter un salarié</b><span>Fiche, contrat et salaire de base</span></a>
          <a class="grand" href="#paie" data-vue="paie"><b>Préparer la paie</b><span>Bulletins, états CNPS et ITS</span></a>
          <a class="grand" href="#conges" data-vue="conges"><b>Traiter les congés</b><span>Demandes, décisions, alertes</span></a>
          <a class="grand" href="#docsrh" data-vue="docsrh"><b>Documents RH</b><span>Contrats, attestations, bulletins</span></a>
        </div>
        <div class="grille tuiles">${tuile("Effectif", s.effectif, "salariés")}${tuile("Masse salariale mensuelle", s.masse_salariale_mensuelle, "F CFA")}${tuile("Congés à traiter", s.conges_en_attente, "demandes")}${tuile("Alertes", alertes.length, "à suivre")}</div>
        <div class="carte"><h2>Alertes du personnel</h2>${alertes.length ? tableau([["Salarié"], ["Alerte"], ["Date"]], alertes.map(x => [esc(x.matricule || ""), esc(x.message || x.code), esc(x.echeance || "")])) : vide("Aucune alerte dans les 30 prochains jours.")}</div>`);
      $$("#vue [data-vue]").forEach(a => a.onclick = ev => { ev.preventDefault(); aller(a.dataset.vue); });
    },

    async docsrh() {
      const mon = etat.nav;
      const salaries = await api(`${base()}/rh/salaries?au=${auj()}`);
      const champ = (id, lib, saisie) => `<label class="champ" id="${id}-c">${lib}${saisie}</label>`;
      rendre(mon, entete("Documents RH", "Contrats, attestations, courriers du personnel, paie et registre : aperçu, impression, PDF ou fichier Word.") +
        `<div class="carte"><div class="formulaire">
          <label class="champ">Document<select id="dr-doc">${GROUPES_RH.map(g => `<optgroup label="${esc(g[0])}">${g[1].map(d => `<option value="${d[0]}">${esc(d[1])}</option>`).join("")}</optgroup>`).join("")}</select></label>
          ${champ("dr-s", "Salarié", `<select id="dr-mat">${salaries.map(s => `<option value="${esc(s.matricule)}">${esc(s.matricule)} ${esc(s.nom)}${s.present ? "" : " (sorti)"}</option>`).join("")}</select>`)}
          ${champ("dr-m", "Mois", `<input id="dr-mois" type="month" value="${moisCourant()}">`)}
          ${champ("dr-d1", "Du", `<input id="dr-debut" type="date" value="${auj()}">`)}
          ${champ("dr-d2", "Au", `<input id="dr-fin" type="date" value="${auj()}">`)}
          ${champ("dr-dt", "Date", `<input id="dr-date" type="date" value="${auj()}">`)}
          ${champ("dr-tx", "Texte", `<input id="dr-texte" maxlength="300" autocomplete="off">`)}
          <div style="align-self:end"><button class="bouton" id="dr-ok" type="button">Aperçu</button></div></div>
          ${salaries.length ? "" : '<p class="aide">Ajoutez d\'abord un salarié dans la rubrique Salariés : la plupart des documents sont établis à son nom.</p>'}</div>`);
      const doc = () => DOCS_RH.find(d => d[0] === $("#dr-doc").value);
      const ajuster = () => {
        const [, , champs, lib = {}] = doc(), c = champs.split(" ");
        $("#dr-s-c").hidden = !c.includes("sal"); $("#dr-m-c").hidden = !c.includes("mois"); $("#dr-d1-c").hidden = !c.includes("debut"); $("#dr-d2-c").hidden = !c.includes("fin");
        $("#dr-dt-c").hidden = !c.includes("date"); $("#dr-tx-c").hidden = !c.includes("texte");
        const nom = (id, texte) => { const l = $(`#${id}-c`); l.firstChild.textContent = texte; };
        nom("dr-d1", lib.debut || "Du"); nom("dr-d2", lib.fin || "Au"); nom("dr-dt", lib.date || "Date"); nom("dr-tx", lib.texte || "Texte");
      };
      $("#dr-doc").onchange = ajuster; ajuster();
      $("#dr-ok").onclick = async ev => {
        const [code, , champs] = doc(), c = champs.split(" "), extra = {};
        if (c.includes("sal")) { if (!$("#dr-mat").value) return dire("Choisissez un salarié.", true); extra.matricule = $("#dr-mat").value; }
        if (c.includes("mois")) extra.mois = `${$("#dr-mois").value}-01`;
        if (c.includes("debut")) extra.debut = $("#dr-debut").value;
        if (c.includes("fin")) extra.fin = $("#dr-fin").value;
        if (c.includes("date")) extra.au = $("#dr-date").value;
        if (c.includes("texte")) { if (!$("#dr-texte").value.trim()) return dire("Renseignez : " + $("#dr-tx-c").firstChild.textContent.toLowerCase() + ".", true); extra.reference = $("#dr-texte").value.trim(); }
        try { await chargement(ev.target, () => apercu(code, extra)); } catch (e) { dire(e.message, true); }
      };
    },

    async equipe() {
      const mon = etat.nav;
      const e = await api(`${base()}/equipe`);
      const autre = etat.profil === "rh" ? ["comptable", "comptable"] : ["rh", "responsable RH"];
      const roles = { proprietaire: "Propriétaire", comptable: "Comptable", rh: "Responsable RH", collaborateur: "Collaborateur", expert_comptable: "Expert-comptable", lecteur: "Lecteur", auditeur: "Auditeur" };
      rendre(mon, entete("Équipe", "Le comptable et le responsable RH travaillent sur les mêmes données, chacun dans sa plateforme.") +
        `<div class="carte"><h2>Qui a accès</h2>${tableau([["Rôle"], ["Personnes", 1]], Object.entries(e.membres).map(([r, n]) => [esc(roles[r] || r), n]), "Aucun membre.")}</div>
        <div class="carte"><h2>Inviter ${autre[0] === "rh" ? "un responsable RH" : "un comptable"}</h2><p class="aide">${autre[0] === "rh" ? "Il aura sa plateforme RH : salariés, paie, congés et documents. Il ne voit pas la comptabilité." : "Il aura la plateforme comptable complète et validera les paies et les règlements."} La personne se connecte avec cette adresse courriel et retrouve l'entreprise.</p>
          <form id="inv"><div class="formulaire"><label class="champ">Adresse courriel<input id="inv-mel" type="email" required></label><div style="align-self:end"><button class="bouton" id="inv-ok" type="submit">Envoyer l'invitation</button></div></div></form></div>
        <div class="carte"><h2>Invitations</h2>${tableau([["Courriel"], ["Rôle"], ["État"]], e.invitations.map(i => [esc(i.courriel), esc(roles[i.role] || i.role), i.acceptee ? '<span class="pastille bon">Acceptée</span>' : '<span class="pastille attente">En attente</span>']), "Aucune invitation.")}</div>`);
      $("#inv").onsubmit = async ev => { ev.preventDefault();
        try { await chargement($("#inv-ok"), () => post(`${base()}/invitations`, { courriel: $("#inv-mel").value, role: autre[0] })); await aller("equipe"); dire("Invitation enregistrée."); }
        catch (x) { dire(x.message, true); } };
    },
  });

  // Le comptable retrouve le personnel dans son menu ; le responsable RH a son propre menu (MENU_RH).
  MENU_PRO.splice(2, 0, ["Personnel", [["personnel", "Salariés"], ["paie", "Paie"], ["conges", "Congés et absences"]]]);
}
