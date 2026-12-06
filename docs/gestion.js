// Gestion complementaire : clients et fournisseurs, devis et projets, immobilisations, capital, courriers, pilotage, cloture, archives, aide.
export function installerGestion({ VUES, MENU_PRO, ICONES, etat, api, post, base, rendre, entete, tableau, vide, pastille, f, esc, auj, montant, dire, chargement, aller, apercu, telecharger, apiBrut, $, $$ }) {
  Object.assign(ICONES, {
    demarrage: "M13 2L3 14h9l-1 8 10-12h-9z", tiers: "M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
    devis: "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M9 13h6M9 17h4", projets: "M3 7h18v13H3zM8 7V4h8v3M3 13h18",
    immos: "M2 20h20M5 20V9l7-5 7 5v11M9 20v-6h6v6", capital: "M12 2v20M17 6H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6",
    courriers: "M4 4h16v16H4zM4 7l8 6 8-6", pilotage: "M3 3v18h18M7 14l4-4 3 3 5-6", cloture: "M5 11V7a7 7 0 0 1 14 0v4M4 11h16v10H4z",
    declarations: "M9 11l3 3L22 4M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11", archives: "M21 8v13H3V8M1 3h22v5H1zM10 12h4", aide: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01" });

  const un = (id, titre, aide, contenu) => `<div class="carte"><h2>${esc(titre)}</h2>${aide ? `<p class="aide">${esc(aide)}</p>` : ""}${contenu}</div>`;
  const champ = (id, libelle, extra = "") => `<label class="champ">${esc(libelle)}<input id="${id}" ${extra}></label>`;
  const chiffre = s => Number(String(s ?? "").replace(/[\s  ]/g, "").replace(",", ".")) || 0;
  const pct = v => (v === null || v === undefined ? "n.d." : `${String(v).replace(".", ",")} %`);
  const jours = v => (v === null || v === undefined ? "n.d." : `${v} j`);
  const soumettre = (formId, boutonId, action, ok) => {
    $(formId).onsubmit = async ev => {
      ev.preventDefault();
      try { await chargement($(boutonId), action); if (ok) await ok(); } catch (e) { dire(e.message, true); }
    };
  };

  Object.assign(VUES, {
    async demarrage() {
      const mon = etat.nav;
      const [s, tiers, devis, assoc, imm] = await Promise.all([api(`${base()}/synthese?au=${auj()}`), api(`${base()}/tiers`), api(`${base()}/devis`), api(`${base()}/associes`), api(`${base()}/immobilisations`)]);
      const etapes = [
        ["Créer l'entreprise", true, "nouvelle", "Raison sociale, NCC et début d'exercice sont déjà enregistrés."],
        ["Ajouter vos clients et fournisseurs", tiers.length > 0, "tiers", "Ils servent aux factures, à la balance âgée et aux lettres de confirmation."],
        ["Saisir ou déposer vos premières pièces", s.chiffre_d_affaires !== 0 || s.tresorerie !== 0, "recues", "Une photo de facture suffit : elle est lue et proposée en écriture."],
        ["Déclarer vos associés et le capital", assoc.associes.length > 0, "associes", "Le registre des associés est un document légal."],
        ["Inscrire vos immobilisations", imm.length > 0, "immos", "Les dotations aux amortissements se passent ensuite en un clic."],
        ["Faire un devis", devis.length > 0, "devis", "Accepté, il devient un projet avec ses jalons."]];
      const faits = etapes.filter(e => e[1]).length;
      rendre(mon, entete("Démarrage guidé", "Six étapes pour que votre dossier soit complet. Chacune se fait à votre rythme.") +
        un("", `Avancement : ${faits} sur ${etapes.length}`, "", `<div class="progression" role="progressbar" aria-valuemin="0" aria-valuemax="${etapes.length}" aria-valuenow="${faits}" aria-label="Avancement du démarrage"><i style="width:${Math.round(100 * faits / etapes.length)}%"></i></div>
          <ul class="taches">${etapes.map(([t, ok, v, a]) => `<li><span>${ok ? "✓ " : "○ "}<b>${esc(t)}</b><br><small>${esc(a)}</small></span>${ok ? '<span class="pastille bon">Fait</span>' : `<button class="bouton" data-vue="${v}" type="button">Commencer</button>`}</li>`).join("")}</ul>`));
      $$("#vue [data-vue]").forEach(b => b.onclick = () => aller(b.dataset.vue));
    },

    async tiers() {
      const mon = etat.nav;
      const liste = await api(`${base()}/tiers`);
      const noms = { client: "Client", fournisseur: "Fournisseur", autre: "Autre" };
      rendre(mon, entete("Clients et fournisseurs", "Le fichier de vos relations commerciales. Un nom n'est saisi qu'une fois.") +
        un("", `Mes tiers (${liste.length})`, "", `<label class="champ" style="max-width:340px">Rechercher<input id="t-rech" type="search" placeholder="Nom ou numéro de contribuable" autocomplete="off"></label>
          <div id="t-liste">${tableau([["Nom"], ["Type"], ["N° contribuable"], ["Téléphone"]], liste.map(t => [esc(t.nom), noms[t.type] || esc(t.type), esc(t.ncc || ""), esc(t.telephone || "")]), "Aucun tiers pour le moment.")}</div>`) +
        un("", "Nouveau tiers", "", `<form id="t-form"><div class="formulaire"><label class="champ">Type<select id="t-type"><option value="client">Client</option><option value="fournisseur">Fournisseur</option><option value="autre">Autre</option></select></label>
          ${champ("t-nom", "Nom", 'required maxlength="200"')}${champ("t-ncc", "N° contribuable (NCC)", 'maxlength="30"')}${champ("t-tel", "Téléphone", 'maxlength="30" inputmode="tel"')}</div>
          <div class="actions" style="margin-top:10px"><button class="bouton" id="t-ok" type="submit">Enregistrer</button></div></form>`));
      $("#t-rech").oninput = ev => {
        const q = ev.target.value.trim().toLowerCase();
        const l = liste.filter(t => !q || t.nom.toLowerCase().includes(q) || (t.ncc || "").toLowerCase().includes(q));
        $("#t-liste").innerHTML = tableau([["Nom"], ["Type"], ["N° contribuable"], ["Téléphone"]], l.map(t => [esc(t.nom), noms[t.type] || esc(t.type), esc(t.ncc || ""), esc(t.telephone || "")]), "Aucun résultat.");
      };
      soumettre("#t-form", "#t-ok", () => post(`${base()}/tiers`, { type: $("#t-type").value, nom: $("#t-nom").value.trim(), ncc: $("#t-ncc").value.trim() || null, telephone: $("#t-tel").value.trim() || null }),
        async () => { await aller("tiers"); dire("Tiers enregistré."); });
    },

    async devis() {
      const mon = etat.nav;
      const liste = await api(`${base()}/devis`);
      const noms = { brouillon: ["attente", "Brouillon"], envoye: ["attente", "Envoyé"], accepte: ["bon", "Accepté"], refuse: ["alerte", "Refusé"] };
      rendre(mon, entete("Devis", "Un devis accepté devient un projet suivi par jalons. Le numéro est attribué à l'enregistrement.") +
        un("", "Mes devis", "", tableau([["N°"], ["Client"], ["Date"], ["Total HT", 1], ["Total TTC", 1], ["État"], [""]],
          liste.map(d => [esc(d.numero), esc(d.client), esc(d.date), f(d.total_ht), f(d.total_ttc), `<span class="pastille ${noms[d.statut][0]}">${noms[d.statut][1]}</span>`,
            `<button class="bouton discret imp" data-id="${esc(d.id)}" type="button">Imprimer</button>` + (d.statut === "brouillon" ? ` <button class="bouton discret env" data-id="${esc(d.id)}" type="button">Marquer envoyé</button>` : "") +
            (["brouillon", "envoye"].includes(d.statut) ? ` <button class="bouton acc" data-id="${esc(d.id)}" type="button">Accepté</button> <button class="bouton discret ref" data-id="${esc(d.id)}" type="button">Refusé</button>` : "")]), "Aucun devis pour le moment.")) +
        un("", "Nouveau devis", "", `<form id="d-form"><div class="formulaire">${champ("d-client", "Client", 'required maxlength="200"')}${champ("d-date", "Date", `type="date" required value="${auj()}"`)}
          ${champ("d-val", "Validité (jours)", 'type="number" min="1" max="365" value="30"')}${champ("d-objet", "Objet", 'maxlength="300"')}</div>
          <div class="defile" style="margin-top:10px"><table id="d-lignes"><thead><tr><th>Désignation</th><th class="n">Quantité</th><th class="n">Prix unitaire</th><th class="n">TVA %</th></tr></thead><tbody></tbody></table></div>
          <div class="actions" style="margin-top:10px"><button class="bouton discret" id="d-plus" type="button">Ajouter une ligne</button><button class="bouton" id="d-ok" type="submit">Enregistrer le devis</button></div>
          <p class="aide" id="d-total" aria-live="polite"></p></form>`));
      const ajouterLigne = () => {
        const tr = document.createElement("tr");
        tr.innerHTML = `<td><input class="l-des" maxlength="300" aria-label="Désignation"></td><td class="n"><input class="l-qte" inputmode="decimal" value="1" aria-label="Quantité" style="width:80px"></td>
          <td class="n"><input class="l-pu" inputmode="numeric" aria-label="Prix unitaire" style="width:120px"></td><td class="n"><input class="l-tva" inputmode="decimal" value="18" aria-label="TVA en pourcentage" style="width:60px"></td>`;
        $("#d-lignes tbody").appendChild(tr); tr.oninput = total;
      };
      const lignes = () => $$("#d-lignes tbody tr").map(tr => ({ designation: $(".l-des", tr).value.trim(), quantite: chiffre($(".l-qte", tr).value), prix_unitaire: montant($(".l-pu", tr).value), tva_taux: chiffre($(".l-tva", tr).value) })).filter(l => l.designation);
      function total() {
        const ls = lignes(); let ht = 0, tva = 0;
        ls.forEach(l => { const m = Math.round(l.quantite * l.prix_unitaire); ht += m; tva += Math.round(m * l.tva_taux / 100); });
        $("#d-total").textContent = ls.length ? `Total HT ${f(ht)} F CFA, TVA ${f(tva)} F CFA, total TTC ${f(ht + tva)} F CFA.` : "";
      }
      ajouterLigne(); $("#d-plus").onclick = ajouterLigne;
      soumettre("#d-form", "#d-ok", () => {
        const ls = lignes(); if (!ls.length) throw new Error("Ajoutez au moins une ligne au devis.");
        if (ls.some(l => !(l.quantite > 0))) throw new Error("Chaque ligne doit avoir une quantité.");
        return post(`${base()}/devis`, { client: $("#d-client").value.trim(), date: $("#d-date").value, validite_jours: Number($("#d-val").value) || 30, objet: $("#d-objet").value.trim() || null, lignes: ls });
      }, async () => { await aller("devis"); dire("Devis enregistré."); });
      const agir = (classe, action) => $$(classe).forEach(b => b.onclick = async () => { try { await action(b.dataset.id); } catch (e) { dire(e.message, true); } });
      agir(".imp", id => apercu("devis", { reference: id }));
      agir(".env", async id => { await post(`${base()}/devis/${id}/statut`, { statut: "envoye" }); await aller("devis"); });
      agir(".ref", async id => { await post(`${base()}/devis/${id}/statut`, { statut: "refuse" }); await aller("devis"); });
      agir(".acc", async id => { await post(`${base()}/devis/${id}/acceptation`, {}); await aller("projets"); dire("Devis accepté : le projet est créé."); });
    },

    async projets() {
      const mon = etat.nav;
      const liste = await api(`${base()}/projets`);
      const jalonsDe = p => tableau([["Jalon"], ["Échéance"], ["Part"], ["Montant HT", 1], [""]], p.jalons.map(j => [esc(j.libelle), esc(j.echeance || ""), `${String(j.part_pourcent).replace(".", ",")} %`, f(j.montant),
        j.fait_le ? `<span class="pastille bon">Livré le ${esc(j.fait_le)}</span>` : `<button class="bouton discret fin" data-id="${esc(j.id)}" type="button">Marquer livré</button>`]));
      const barre = p => `<div class="progression" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(p.avancement)}" aria-label="Avancement de ${esc(p.code)}"><i style="width:${Math.min(100, p.avancement)}%"></i></div>`;
      const carte = p => un("", `${p.code} · ${p.nom}`, `Client : ${p.client}. Budget HT : ${f(p.budget_ht)} F CFA. Avancement : ${String(p.avancement).replace(".", ",")} %.`, barre(p) + jalonsDe(p));
      rendre(mon, entete("Projets", "Chaque devis accepté ouvre un projet. Marquez un jalon livré quand il l'est.") +
        (liste.length ? liste.map(carte).join("") : un("", "Aucun projet", "", vide("Acceptez un devis pour ouvrir un projet."))));
      $$(".fin").forEach(b => b.onclick = async () => { try { await post(`${base()}/jalons/${b.dataset.id}/fin`, { date: auj() }); await aller("projets"); dire("Jalon livré."); } catch (e) { dire(e.message, true); } });
    },

    async immos() {
      const mon = etat.nav;
      const liste = await api(`${base()}/immobilisations`);
      rendre(mon, entete("Immobilisations", "Vos biens durables et leur amortissement linéaire. Les dotations se passent en comptabilité d'un clic.") +
        un("", "Mes immobilisations", "", tableau([["Bien"], ["Compte"], ["Mise en service"], ["Durée"], ["Valeur", 1]], liste.map(i => [esc(i.libelle), esc(i.compte), esc(i.mise_en_service), `${i.duree_mois} mois`, f(i.valeur)]), "Aucune immobilisation pour le moment.") +
          `<form id="dot" class="actions" style="margin-top:12px">${champ("dot-au", "Passer les dotations jusqu'au", `type="date" value="${auj()}" required`)}<div style="align-self:end"><button class="bouton" id="dot-ok" type="submit">Passer les dotations</button></div></form>`) +
        un("", "Nouvelle immobilisation", "", `<form id="i-form"><div class="formulaire">${champ("i-lib", "Désignation", 'required maxlength="200"')}${champ("i-cpt", "Compte (classe 2)", 'required inputmode="numeric" placeholder="245" maxlength="9"')}
          ${champ("i-val", "Valeur d'acquisition (F CFA)", 'required inputmode="numeric"')}${champ("i-date", "Mise en service", `type="date" required value="${auj()}"`)}${champ("i-duree", "Durée (mois)", 'type="number" min="1" max="600" required value="60"')}</div>
          <div class="actions" style="margin-top:10px"><button class="bouton" id="i-ok" type="submit">Enregistrer</button></div></form>`));
      soumettre("#i-form", "#i-ok", () => post(`${base()}/immobilisations`, { libelle: $("#i-lib").value.trim(), compte: $("#i-cpt").value.trim(), valeur: montant($("#i-val").value), mise_en_service: $("#i-date").value, duree_mois: Number($("#i-duree").value) }),
        async () => { await aller("immos"); dire("Immobilisation enregistrée."); });
      let n = 0;
      soumettre("#dot", "#dot-ok", async () => { n = (await post(`${base()}/immobilisations/dotations`, { jusqu_au: $("#dot-au").value })).dotations; }, async () => { dire(n ? `${n} dotation(s) comptabilisée(s).` : "Aucune dotation nouvelle à passer."); });
    },

    async associes() {
      const mon = etat.nav;
      const [reg, ops] = await Promise.all([api(`${base()}/associes`), api(`${base()}/capital/operations`)]);
      const natures = { souscription: "Souscription de parts", liberation: "Libération du capital", dividende: "Dividendes déclarés", paiement_dividende: "Paiement de dividendes", apport_cca: "Apport en compte courant", remboursement_cca: "Remboursement de compte courant" };
      rendre(mon, entete("Associés et capital", "Registre des associés, libération du capital, dividendes et comptes courants. Chaque mouvement passe en comptabilité.") +
        un("", "Registre des associés", `Capital souscrit ${f(reg.capital_souscrit)} F CFA, libéré ${f(reg.capital_libere)} F CFA, comptes courants ${f(reg.comptes_courants)} F CFA.`,
          tableau([["Associé"], ["Parts", 1], ["Part du capital", 1], ["Souscrit", 1], ["Libéré", 1], ["Dividendes à payer", 1], ["Compte courant", 1]],
            reg.associes.map(a => [esc(a.nom), f(a.parts), pct(a.pourcentage), f(a.capital_souscrit), f(a.capital_libere), f(a.dividendes_declares - a.dividendes_payes), f(a.solde_compte_courant)]), "Aucun associé enregistré.") +
          `<div class="actions" style="margin-top:10px"><button class="bouton discret" id="reg-imp" type="button">Imprimer le registre</button></div>`) +
        un("", "Nouvel associé", "", `<form id="a-form"><div class="formulaire">${champ("a-nom", "Nom ou dénomination", 'required maxlength="200"')}<label class="champ">Nature<select id="a-forme"><option value="personne_physique">Personne physique</option><option value="personne_morale">Personne morale</option></select></label>${champ("a-ncc", "NCC", 'maxlength="30"')}</div>
          <div class="actions" style="margin-top:10px"><button class="bouton" id="a-ok" type="submit">Ajouter</button></div></form>`) +
        (reg.associes.length ? un("", "Nouvelle opération", "", `<form id="o-form"><div class="formulaire"><label class="champ">Associé<select id="o-as">${reg.associes.map(a => `<option value="${esc(a.id)}">${esc(a.nom)}</option>`).join("")}</select></label>
          <label class="champ">Opération<select id="o-nat">${Object.entries(natures).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>${champ("o-date", "Date", `type="date" required value="${auj()}"`)}
          <label class="champ" id="o-pw">Nombre de parts<input id="o-parts" inputmode="numeric" value="0"></label>${champ("o-mt", "Montant (F CFA)", 'inputmode="numeric" value="0"')}</div>
          <div class="actions" style="margin-top:10px"><button class="bouton" id="op-ok" type="submit">Enregistrer l'opération</button></div></form>`) : "") +
        un("", "Dernières opérations", "", tableau([["Date"], ["Associé"], ["Opération"], ["Parts", 1], ["Montant", 1], ["Pièce"]], ops.map(o => [esc(o.date), esc(o.associe), esc(natures[o.nature] || o.nature), f(o.parts), f(o.montant), esc(o.piece)]), "Aucune opération.")));
      $("#reg-imp").onclick = async () => { try { await apercu("registre_des_associes", {}); } catch (e) { dire(e.message, true); } };
      soumettre("#a-form", "#a-ok", () => post(`${base()}/associes`, { nom: $("#a-nom").value.trim(), forme: $("#a-forme").value, ncc: $("#a-ncc").value.trim() || null }), async () => { await aller("associes"); dire("Associé ajouté."); });
      if ($("#o-form")) {
        const maj = () => { const s = $("#o-nat").value === "souscription"; $("#o-pw").style.display = s ? "" : "none"; };
        $("#o-nat").onchange = maj; maj();
        soumettre("#o-form", "#op-ok", () => post(`${base()}/capital/operations`, { associe: $("#o-as").value, nature: $("#o-nat").value, date: $("#o-date").value, parts: Number($("#o-parts").value.replace(/\s/g, "")) || 0, montant: montant($("#o-mt").value) }),
          async () => { await aller("associes"); dire("Opération enregistrée et comptabilisée."); });
      }
    },

    async courriers() {
      const mon = etat.nav;
      const liste = await api(`${base()}/courriers`);
      rendre(mon, entete("Courriers", "Lettres officielles à l'en-tête de l'entreprise. Une lettre validée reçoit son numéro et ne se modifie plus.") +
        un("", "Mes courriers", "", tableau([["N°"], ["Objet"], ["Destinataire"], ["Date"], ["État"], [""]], liste.map(c => [esc(c.numero || "—"), esc(c.objet), esc(c.destinataire), esc(c.date),
          c.statut === "valide" ? '<span class="pastille bon">Validé</span>' : '<span class="pastille attente">Brouillon</span>',
          `<button class="bouton discret imp" data-id="${esc(c.id)}" type="button">${c.statut === "valide" ? "Imprimer" : "Aperçu"}</button>` + (c.statut === "brouillon" ? ` <button class="bouton val" data-id="${esc(c.id)}" type="button">Valider</button>` : "")]), "Aucun courrier.")) +
        un("", "Nouveau courrier", "Les retours à la ligne sont conservés. Rédigez la formule d'appel et la formule de politesse.", `<form id="c-form"><div class="formulaire">${champ("c-dest", "Destinataire", 'required maxlength="300"')}${champ("c-objet", "Objet", 'required maxlength="300"')}${champ("c-date", "Date", `type="date" required value="${auj()}"`)}</div>
          <label class="champ" style="margin-top:10px">Texte<textarea id="c-corps" rows="9" required maxlength="20000"></textarea></label>
          <div class="actions" style="margin-top:10px"><button class="bouton" id="cr-ok" type="submit">Enregistrer le brouillon</button></div></form>`));
      soumettre("#c-form", "#cr-ok", () => post(`${base()}/courriers`, { destinataire: $("#c-dest").value.trim(), objet: $("#c-objet").value.trim(), corps: $("#c-corps").value, date: $("#c-date").value }), async () => { await aller("courriers"); dire("Brouillon enregistré."); });
      $$(".imp").forEach(b => b.onclick = async () => { try { await apercu("courrier", { reference: b.dataset.id }); } catch (e) { dire(e.message, true); } });
      $$(".val").forEach(b => b.onclick = async () => { try { const r = await post(`${base()}/courriers/${b.dataset.id}/validation`, {}); await aller("courriers"); dire(`Courrier validé : ${r.numero}.`); } catch (e) { dire(e.message, true); } });
    },

    async pilotage() {
      const mon = etat.nav;
      const i = await api(`${base()}/pilotage/indicateurs?au=${auj()}`);
      const tuile = (t, v, u = "F CFA") => `<div class="carte vivante"><h2>${esc(t)}</h2><div class="gros"><span data-n="${v}">0</span><small>${esc(u)}</small></div></div>`;
      rendre(mon, entete("Pilotage", `Exercice du ${i.du.split("-").reverse().join("/")} au ${auj().split("-").reverse().join("/")}. Les chiffres viennent de votre comptabilité.`) +
        `<div class="grille tuiles">${tuile("Chiffre d'affaires", i.chiffre_d_affaires)}${tuile("Capacité d'autofinancement", i.caf)}${tuile("Fonds de roulement", i.fonds_de_roulement)}${tuile("Besoin en fonds de roulement", i.besoin_en_fonds_de_roulement)}</div>` +
        un("", "Délais et solidité", "", tableau([["Indicateur"], ["Valeur", 1], ["Ce que cela dit"]], [
          ["Trésorerie nette", `${f(i.tresorerie_nette)} F CFA`, "Argent disponible, banque et caisse."],
          ["Crédit clients", jours(i.jours_de_clients), "Nombre de jours de chiffre d'affaires que vos clients vous doivent."],
          ["Crédit fournisseurs", jours(i.jours_de_fournisseurs), "Nombre de jours d'achats que vous devez à vos fournisseurs."],
          ["Endettement", i.endettement === null ? "n.d." : String(i.endettement).replace(".", ","), "Dettes financières divisées par les capitaux propres."],
          ["Dette nette", `${f(i.dette_nette)} F CFA`, "Dettes financières moins la trésorerie."]].map(l => l.map((c, k) => k === 2 ? esc(c) : String(c))))) +
        un("", "Valeur de l'entreprise", "Deux scénarios : le plan tenu, et un scénario prudent où la croissance est réduite de moitié. Modifiez les hypothèses, elles sont à vous.",
          `<form id="v-form"><div class="formulaire">${champ("v-flux", "Flux annuel de départ (F CFA)", `inputmode="numeric" value="${Math.max(i.caf, 0)}"`)}${champ("v-g", "Croissance annuelle (%)", 'inputmode="decimal" value="5"')}${champ("v-t", "Taux d'actualisation (%)", 'inputmode="decimal" value="12"')}
          ${champ("v-gt", "Croissance à long terme (%)", 'inputmode="decimal" value="2"')}${champ("v-h", "Horizon (années)", 'type="number" min="1" max="15" value="5"')}${champ("v-m", "Multiple du secteur (facultatif)", 'inputmode="decimal"')}</div>
          <div class="actions" style="margin-top:10px"><button class="bouton" id="v-ok" type="submit">Calculer</button><button class="bouton discret" id="v-imp" type="button">Dossier de pilotage à imprimer</button></div></form><div id="v-res" aria-live="polite"></div>`) +
        un("", "Capacité d'emprunt", "La part de la CAF qui peut servir à rembourser un prêt, après les annuités déjà dues.",
          `<form id="e-form"><div class="formulaire">${champ("e-t", "Taux du prêt (%)", 'inputmode="decimal" value="10"')}${champ("e-d", "Durée (années)", 'type="number" min="1" max="30" value="5"')}${champ("e-a", "Annuités déjà dues (F CFA)", 'inputmode="numeric" value="0"')}${champ("e-p", "Part maximale de la CAF (%)", 'inputmode="decimal" value="60"')}</div>
          <div class="actions" style="margin-top:10px"><button class="bouton" id="e-ok" type="submit">Calculer</button></div></form><div id="e-res" aria-live="polite"></div>`) +
        un("", "Où en est votre développement ?", "Deux grilles de réflexion classiques, à remplir à la main : rien n'est enregistré.", `<div class="grille deux">
          <div><h3>Croissance : matrice d'Ansoff</h3><table><thead><tr><th></th><th>Produits actuels</th><th>Produits nouveaux</th></tr></thead><tbody><tr><th scope="row">Marchés actuels</th><td>Pénétration : vendre plus aux mêmes clients</td><td>Développement de produits</td></tr><tr><th scope="row">Marchés nouveaux</th><td>Développement de marchés</td><td>Diversification</td></tr></tbody></table></div>
          <div><h3>Portefeuille : matrice BCG</h3><table><thead><tr><th></th><th>Part de marché forte</th><th>Part de marché faible</th></tr></thead><tbody><tr><th scope="row">Marché en croissance</th><td>Vedette : investir</td><td>Dilemme : choisir ou abandonner</td></tr><tr><th scope="row">Marché stable</th><td>Vache à lait : financer le reste</td><td>Poids mort : céder</td></tr></tbody></table></div></div>`));
      const hyp = () => ({ flux: Math.round(chiffre($("#v-flux").value)), croissance: chiffre($("#v-g").value), taux: chiffre($("#v-t").value), terminale: chiffre($("#v-gt").value), horizon: Number($("#v-h").value) || 5, multiple: chiffre($("#v-m").value) });
      soumettre("#v-form", "#v-ok", async () => {
        const h = hyp(), q = new URLSearchParams({ au: auj(), flux: h.flux, croissance: h.croissance, taux: h.taux, terminale: h.terminale, horizon: h.horizon }); if (h.multiple > 0) q.set("multiple", h.multiple);
        const r = await api(`${base()}/pilotage/valorisation?${q}`);
        const ligne = (nom, s) => [nom, f(s.valeur_flux), f(s.valeur_terminale), `<strong>${f(s.valeur_entreprise)}</strong>`, `<strong>${f(s.capitaux_propres)}</strong>`];
        $("#v-res").innerHTML = tableau([["Scénario"], ["Flux actualisés", 1], ["Valeur finale", 1], ["Valeur de l'entreprise", 1], ["Valeur pour les associés", 1]], [ligne("Prudent", r.prudent), ligne("Plan tenu", r.plan_execute)].concat(r.multiple ? [["Par multiple", "", "", `<strong>${f(r.multiple.valeur_entreprise)}</strong>`, `<strong>${f(r.multiple.capitaux_propres)}</strong>`]] : [])) +
          `<p class="aide">Estimation par actualisation des flux : un ordre de grandeur pour discuter, pas une expertise d'évaluation.</p>`;
      });
      $("#v-imp").onclick = async () => { try { const h = hyp(); const ref = Object.entries({ flux: h.flux, croissance: h.croissance, taux: h.taux, terminale: h.terminale, horizon: h.horizon, ...(h.multiple > 0 ? { multiple: h.multiple } : {}) }).map(([k, v]) => `${k}=${v}`).join(";"); await apercu("dossier_de_pilotage", { au: auj(), reference: ref }); } catch (e) { dire(e.message, true); } };
      soumettre("#e-form", "#e-ok", async () => {
        const q = new URLSearchParams({ au: auj(), taux: chiffre($("#e-t").value), duree: Number($("#e-d").value) || 5, annuites: Math.round(chiffre($("#e-a").value)), part: chiffre($("#e-p").value) });
        const r = await api(`${base()}/pilotage/capacite-d-emprunt?${q}`);
        $("#e-res").innerHTML = `<p>Annuité disponible : <strong>${f(r.annuite_disponible)} F CFA</strong> par an, soit ${f(r.mensualite_disponible)} F CFA par mois. Vous pouvez emprunter environ <strong>${f(r.capacite)} F CFA</strong>.</p>`;
      });
    },

    async cloture() {
      const mon = etat.nav;
      const e = (etat.entreprises.find(x => x.id === etat.org) || {});
      const an = Number(auj().slice(0, 4));
      const debut = `${an}-01-01`, fin = `${an}-12-31`;
      const ctl = await api(`${base()}/cloture/controles?debut=${debut}&fin=${fin}`);
      const bloque = ctl.some(c => c.bloquant);
      rendre(mon, entete("Clôture de l'exercice", `Exercice ${an}. La clôture fige les écritures et ouvre l'exercice suivant avec ses à-nouveaux.`) +
        un("", "Contrôles avant clôture", "", ctl.length ? `<ul class="taches">${ctl.map(c => `<li><span>${esc(c.message)}</span><span class="pastille ${c.bloquant ? "alerte" : "attente"}">${c.bloquant ? "À régler" : "À savoir"}</span></li>`).join("")}</ul>` : '<p class="message bon">Aucun point bloquant : l\'exercice peut être clôturé.</p>') +
        un("", "Clôturer", "Cette action ne se défait pas. Passez d'abord les dotations aux amortissements et téléchargez l'archive du dossier.",
          `<div class="actions"><button class="bouton" id="cl-ok" type="button" ${bloque ? "disabled" : ""}>Clôturer l'exercice ${an}</button>${bloque ? '<small class="aide"> Réglez d\'abord les points marqués « À régler ».</small>' : ""}</div>`));
      $("#cl-ok").onclick = async () => {
        if (!confirm(`Clôturer l'exercice ${an} de ${e.raison_sociale || "l'entreprise"} ? Les écritures ne pourront plus être modifiées.`)) return;
        try { await chargement($("#cl-ok"), () => post(`${base()}/cloture`, { jour: fin })); await aller("cloture"); dire("Exercice clôturé. Le suivant est ouvert."); } catch (x) { dire(x.message, true); }
      };
    },

    async archives() {
      const mon = etat.nav;
      const an = Number(auj().slice(0, 4));
      rendre(mon, entete("Archives et reprise", "Gardez une copie complète de votre dossier, et reprenez l'historique d'un autre logiciel.") +
        un("", "Archive du dossier", "Un fichier ZIP : écritures, balance, états financiers, immobilisations et registre des associés, avec une empreinte qui prouve qu'il n'a pas été modifié.",
          `<form id="ar-form"><div class="formulaire">${champ("ar-du", "Du", `type="date" required value="${an}-01-01"`)}${champ("ar-au", "Au", `type="date" required value="${an}-12-31"`)}</div>
          <div class="actions" style="margin-top:10px"><button class="bouton" id="ar-ok" type="submit">Télécharger l'archive</button><button class="bouton discret" id="ar-csv" type="button">Exporter les écritures (CSV)</button></div></form>`) +
        un("", "Reprise de l'historique", "Importez les écritures d'un ancien logiciel. Le fichier CSV utilise le séparateur point-virgule et les colonnes de l'export ci-dessus. Tout est vérifié avant d'écrire : une seule erreur annule l'import.",
          `<form id="im-form"><label class="champ">Fichier CSV<input id="im-fic" type="file" accept=".csv,text/csv" required></label>
          <div class="actions" style="margin-top:10px"><button class="bouton" id="im-ok" type="submit">Importer</button><button class="bouton discret" id="im-modele" type="button">Télécharger un modèle</button></div></form>`));
      const brut = apiBrut;
      soumettre("#ar-form", "#ar-ok", async () => {
        const r = await brut(`${base()}/archive?debut=${$("#ar-du").value}&fin=${$("#ar-au").value}`);
        telecharger(await r.blob(), `archive-${$("#ar-du").value}-${$("#ar-au").value}.zip`, "application/zip");
        dire(`Archive téléchargée. Empreinte : ${(r.headers.get("X-Empreinte-Manifeste") || "").slice(0, 16)}…`);
      });
      $("#ar-csv").onclick = async () => { try { const r = await brut(`${base()}/ecritures/export?debut=${$("#ar-du").value}&fin=${$("#ar-au").value}`); telecharger("﻿" + await r.text(), `ecritures-${$("#ar-du").value}-${$("#ar-au").value}.csv`, "text/csv"); } catch (e) { dire(e.message, true); } };
      $("#im-modele").onclick = () => telecharger("﻿date;journal;piece;libelle;compte;debit;credit\n2026-01-15;OD;REP-001;Reprise de stock;311;500000;0\n2026-01-15;OD;REP-001;Reprise de stock;101;0;500000\n", "modele-reprise.csv", "text/csv");
      soumettre("#im-form", "#im-ok", async () => {
        const fic = $("#im-fic").files[0]; if (!fic) throw new Error("Choisissez un fichier.");
        if (fic.size > 4_000_000) throw new Error("Fichier trop volumineux (4 Mo au plus).");
        const r = await post(`${base()}/ecritures/import`, { contenu: (await fic.text()).replace(/^﻿/, "") });
        dire(`Import réussi : ${r.ecritures ?? r.nombre ?? ""} écriture(s).`.replace(": écriture", " : écriture"));
      });
    },

    async declarations() {
      const mon = etat.nav;
      const an = etat.anneeDecl || Number(auj().slice(0, 4)) - (Number(auj().slice(5, 7)) < 3 ? 1 : 0);
      const d = await api(`${base()}/declarations/${an}`);
      const { disa, dasc, revue } = d;
      const pct4 = v => `${(v * 100).toFixed(2).replace(".", ",")} %`;
      rendre(mon, entete("Déclarations sociales", `Exercice ${an}. DISA et DASC calculées depuis votre paie, au modèle de la CNPS, et revue des rapprochements fiscaux.`) +
        `<div class="actions" style="margin-bottom:12px"><label class="champ">Exercice<select id="dc-an">${[...new Set([an + 1, an, an - 1, an - 2])].sort((x, y) => y - x).map(a => `<option ${a === an ? "selected" : ""}>${a}</option>`).join("")}</select></label></div>` +
        (disa.anomalies.length ? `<p class="message alerte" role="alert">À compléter avant dépôt : ${esc(disa.anomalies.join(" ; "))}. Renseignez-les dans Personnel.</p>` : "") +
        un("", `DISA : ${disa.salaries.length} salarié(s)`, "Base retraite plafonnée chaque mois, base prestations familiales et accidents du travail plafonnée chaque mois.",
          tableau([["Nom et prénoms"], ["N° CNPS"], ["Brut", 1], ["Mois", 1], ["Base PF/AT", 1], ["Base retraite", 1]], disa.salaries.map(l => [esc(`${l.nom} ${l.prenoms}`), esc(l.numero_cnps || "Absent"), f(l.brut), String(l.duree), f(l.base_pf_at), f(l.base_retraite)]), "Aucun bulletin comptabilisé sur cet exercice.") +
          `<div class="actions" style="margin-top:10px"><button class="bouton" id="dc-disa" type="button">Imprimer la DISA</button><button class="bouton discret" id="dc-csv" type="button">Exporter pour e-DISA (CSV)</button></div>`) +
        un("", "DASC : régularisation annuelle", "Cotisations dues sur les bases de la DISA, moins les cotisations déjà déclarées chaque mois.",
          tableau([["Régime"], ["Taux", 1], ["Salaires soumis", 1], ["Cotisations", 1]], dasc.regimes.map(r => [esc(r.regime), pct4(r.taux), f(r.base), f(r.cotisation)])) +
          `<p>Déjà déclaré : <strong>${f(dasc.total_declare)} F CFA</strong>. Dû : <strong>${f(dasc.total_du)} F CFA</strong>. Régularisation : <strong>${f(Math.abs(dasc.regularisation))} F CFA</strong> ${dasc.regularisation > 0 ? "à payer" : "en votre faveur"}.</p>` +
          `<div class="actions"><button class="bouton" id="dc-dasc" type="button">Imprimer la DASC</button></div>`) +
        un("", "Revue fiscale et comptable", "Rapprochements entre la paie, la TVA et le grand livre. Un écart est un point à expliquer.",
          tableau([["Contrôle"], ["Attendu", 1], ["Constaté", 1], ["Écart", 1], ["Résultat"]], revue.map(c => [esc(c.controle), f(c.attendu), f(c.constate), f(c.ecart), `<span class="pastille ${c.ok ? "bon" : "alerte"}">${c.ok ? "Conforme" : "À vérifier"}</span>`])) +
          `<div class="actions" style="margin-top:10px"><button class="bouton discret" id="dc-rev" type="button">Imprimer la revue</button></div>`));
      $("#dc-an").onchange = ev => { etat.anneeDecl = Number(ev.target.value); aller("declarations"); };
      const imp = (id, doc) => $(id).onclick = async () => { try { await apercu(doc, { au: `${an}-12-31` }); } catch (e) { dire(e.message, true); } };
      imp("#dc-disa", "disa"); imp("#dc-dasc", "dasc"); imp("#dc-rev", "revue_fiscale");
      $("#dc-csv").onclick = async () => { try { const r = await apiBrut(`${base()}/declarations/${an}/disa.csv`); telecharger("\ufeff" + await r.text(), `disa-${an}.csv`, "text/csv"); } catch (e) { dire(e.message, true); } };
    },

    async aide() {
      const mon = etat.nav;
      const mots = [["SYSCOHADA", "Le référentiel comptable commun aux 17 États de l'OHADA. Il fixe le plan de comptes et la forme des états financiers."],
        ["Plan de comptes", "La liste numérotée de tous les comptes : classe 1 capitaux, 2 immobilisations, 3 stocks, 4 tiers, 5 trésorerie, 6 charges, 7 produits, 8 autres charges et produits."],
        ["Balance", "Le total, compte par compte, de ce qui a été débité et crédité sur la période."],
        ["Bilan", "La photo du patrimoine à une date : ce que l'entreprise possède (actif) et comment c'est financé (passif)."],
        ["Compte de résultat", "Le film de l'exercice : produits moins charges, soit le résultat."],
        ["CAF", "Capacité d'autofinancement : ce que l'activité génère en trésorerie avant les investissements."],
        ["Fonds de roulement", "Ressources durables moins emplois durables. Il finance le cycle d'exploitation."],
        ["BFR", "Besoin en fonds de roulement : stocks plus créances clients moins dettes fournisseurs. C'est le crédit que l'entreprise fait à son activité."],
        ["Amortissement", "Étalement de la valeur d'un bien durable sur sa durée d'usage. Il se constate chaque mois en dotation."],
        ["Compte courant d'associé", "Somme qu'un associé prête à l'entreprise. Elle est remboursable, à la différence du capital."],
        ["Libération du capital", "Versement effectif des parts souscrites. Un capital peut être souscrit sans être entièrement libéré."],
        ["À-nouveaux", "Soldes reportés à l'ouverture de l'exercice suivant après la clôture."],
        ["NCC", "Numéro de compte contribuable, l'identifiant fiscal de l'entreprise en Côte d'Ivoire."],
        ["TVA", "Taxe sur la valeur ajoutée, 18 % en Côte d'Ivoire. Elle se déclare chaque mois."]];
      rendre(mon, entete("Aide et vocabulaire", "Le sens des mots de la comptabilité, sans jargon superflu. Tout fonctionne sans connexion Internet.") +
        un("", "Où trouver quoi", "", `<ul class="taches"><li><span><b>Je veux faire une facture ou un devis</b></span><button class="bouton discret" data-vue="ventes" type="button">Factures</button></li>
          <li><span><b>Je veux imprimer un état ou un document</b></span><button class="bouton discret" data-vue="documents" type="button">Documents</button></li>
          <li><span><b>Je veux savoir où j'en suis</b></span><button class="bouton discret" data-vue="pilotage" type="button">Pilotage</button></li>
          <li><span><b>Je veux compléter mon dossier pas à pas</b></span><button class="bouton discret" data-vue="demarrage" type="button">Démarrage guidé</button></li></ul>`) +
        un("", "Vocabulaire", "", `<label class="champ" style="max-width:340px">Chercher un mot<input id="g-rech" type="search" autocomplete="off"></label><dl id="g-liste" class="glossaire">${mots.map(([m, d]) => `<dt>${esc(m)}</dt><dd>${esc(d)}</dd>`).join("")}</dl>`) +
        un("", "Raccourcis clavier", "", `<p class="aide">Tab et Maj+Tab pour passer d'un champ à l'autre, Entrée pour valider un formulaire, Échap pour fermer un aperçu.</p>`));
      $$("#vue [data-vue]").forEach(b => b.onclick = () => aller(b.dataset.vue));
      $("#g-rech").oninput = ev => {
        const q = ev.target.value.trim().toLowerCase();
        $("#g-liste").innerHTML = mots.filter(([m, d]) => !q || m.toLowerCase().includes(q) || d.toLowerCase().includes(q)).map(([m, d]) => `<dt>${esc(m)}</dt><dd>${esc(d)}</dd>`).join("") || "<dd>Aucun résultat.</dd>";
      };
    },
  });

  // Menu du comptable : on y range les nouveaux ecrans a cote des anciens.
  const groupe = nom => MENU_PRO.find(g => g[0] === nom);
  MENU_PRO.unshift(["Démarrer", [["demarrage", "Démarrage guidé"], ["aide", "Aide et vocabulaire"]]]);
  groupe("Gestion")[1].push(["tiers", "Clients et fournisseurs"], ["devis", "Devis"], ["projets", "Projets"], ["immos", "Immobilisations"]);
  MENU_PRO.splice(MENU_PRO.findIndex(g => g[0] === "Sorties"), 0, ["Capital et pilotage", [["associes", "Associés et capital"], ["pilotage", "Pilotage"], ["courriers", "Courriers"]]]);
  groupe("Dossier")[1].unshift(["declarations", "Déclarations sociales"], ["cloture", "Clôture"], ["archives", "Archives et reprise"]);
}
