-- Profils sectoriels : le meme moteur comptable, parametre selon le metier de l'entreprise.
-- Un profil apporte des sous-comptes, des journaux, des axes analytiques, des natures de depense
-- avec leur imputation, les modules a activer et les indicateurs a suivre.
-- Les sous-comptes proposes sont des subdivisions internes de comptes SYSCOHADA. Ils sont a valider
-- par un expert-comptable du secteur avant la mise en service.

create table profils_sectoriels (
  code text primary key,
  libelle text not null,
  description text not null,
  comptes jsonb not null default '[]',      -- [{numero, libelle, lettrable}]
  journaux jsonb not null default '[]',     -- [{code, libelle, type}]
  axes jsonb not null default '[]',         -- [{code, libelle, type}]
  natures jsonb not null default '{}',      -- {nature: [compte, compte_tva, compte_fournisseur]}
  modules text[] not null default '{}',
  indicateurs text[] not null default '{}'
);

create table correspondances_nature (
  organisation_id uuid not null references organisations (id) on delete cascade,
  nature text not null,
  compte_charge text not null,
  compte_tva text not null,
  compte_fournisseur text not null,
  primary key (organisation_id, nature)
);

create table axes_analytiques (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  code text not null,
  libelle text not null,
  type text not null,
  unique (organisation_id, code)
);

alter table lignes_ecriture add column axe_id uuid references axes_analytiques (id);
alter table organisations add column secteur text not null default 'general' references profils_sectoriels (code) deferrable initially deferred;
alter table organisations add column modules text[] not null default '{}';

alter table profils_sectoriels enable row level security;
alter table correspondances_nature enable row level security;
alter table axes_analytiques enable row level security;

create policy profils_sectoriels_lecture on profils_sectoriels for select to authenticated using (true);
create policy correspondances_nature_lecture on correspondances_nature for select to authenticated using (est_membre(organisation_id));
create policy correspondances_nature_gestion on correspondances_nature for all to authenticated
  using (a_role(organisation_id, array['proprietaire', 'comptable']::role_membre[]))
  with check (a_role(organisation_id, array['proprietaire', 'comptable']::role_membre[]));
create policy axes_analytiques_lecture on axes_analytiques for select to authenticated using (est_membre(organisation_id));
create policy axes_analytiques_gestion on axes_analytiques for all to authenticated
  using (a_role(organisation_id, array['proprietaire', 'comptable']::role_membre[]))
  with check (a_role(organisation_id, array['proprietaire', 'comptable']::role_membre[]));

grant select on profils_sectoriels to authenticated;
grant select, insert, update, delete on correspondances_nature, axes_analytiques to authenticated;

-- Comptes du plan general utiles a plusieurs secteurs.
insert into modeles_comptes (referentiel, numero, libelle, lettrable) values
('SYSCOHADA', '621', 'Sous-traitance générale', false),
('SYSCOHADA', '626', 'Études, recherches et documentation', false);

-- ---------------------------------------------------------------------------
-- Profils
-- ---------------------------------------------------------------------------
insert into profils_sectoriels (code, libelle, description, natures, modules, indicateurs) values
('general', 'Général', 'Paramétrage de base, valable pour toute entreprise.',
 '{
   "marchandises": ["601", "4452", "401"],
   "matieres_premieres": ["602", "4452", "401"],
   "fournitures_bureau": ["6055", "4452", "401"],
   "electricite": ["6052", "4452", "401"],
   "eau": ["6051", "4452", "401"],
   "carburant": ["6053", "4452", "401"],
   "telecommunications": ["628", "4454", "401"],
   "loyer": ["622", "4454", "401"],
   "entretien": ["624", "4454", "401"],
   "assurance": ["625", "4454", "401"],
   "publicite": ["627", "4454", "401"],
   "honoraires": ["632", "4454", "401"],
   "transport": ["61", "4453", "401"],
   "frais_bancaires": ["631", "4454", "401"],
   "materiel_immobilise": ["244", "4451", "481"],
   "autre": ["638", "4454", "401"]
 }',
 array['comptabilite', 'achats', 'ventes', 'tresorerie', 'fiscalite'],
 array['chiffre_affaires', 'resultat_net', 'tresorerie', 'tva_a_payer']);

insert into profils_sectoriels (code, libelle, description, comptes, journaux, axes, natures, modules, indicateurs) values
('commerce_detail', 'Commerce de détail',
 'Boutique ou point de vente : beaucoup de petites ventes au comptant, suivi de la caisse et du stock.',
 '[]',
 '[{"code": "CA2", "libelle": "Caisse du point de vente", "type": "caisse"}]',
 '[{"code": "PDV1", "libelle": "Point de vente principal", "type": "point_de_vente"}]',
 '{"emballages": ["608", "4452", "401"]}',
 array['caisse', 'stock', 'recu_normalise'],
 array['marge_commerciale', 'ventes_par_jour', 'rotation_des_stocks', 'ecart_de_caisse']),

('supermarche', 'Supermarché',
 'Grande surface : plusieurs caisses, des milliers d''articles, marge suivie par rayon, pertes et démarque.',
 '[]',
 '[{"code": "CA2", "libelle": "Caisse 2", "type": "caisse"}, {"code": "CA3", "libelle": "Caisse 3", "type": "caisse"}]',
 '[{"code": "EPI", "libelle": "Épicerie", "type": "rayon"}, {"code": "FRA", "libelle": "Produits frais", "type": "rayon"},
   {"code": "BOI", "libelle": "Boissons", "type": "rayon"}, {"code": "HYG", "libelle": "Hygiène et entretien", "type": "rayon"},
   {"code": "BAZ", "libelle": "Bazar", "type": "rayon"}]',
 '{"emballages": ["608", "4452", "401"]}',
 array['caisse', 'stock', 'inventaire_tournant', 'recu_normalise', 'peremption'],
 array['marge_par_rayon', 'demarque', 'rotation_des_stocks', 'panier_moyen', 'ecart_de_caisse']),

('usine', 'Usine de production',
 'Industrie : matières premières, en-cours, produits finis, coût de revient par atelier et par produit.',
 '[]',
 '[{"code": "PRD", "libelle": "Production", "type": "operations_diverses"}]',
 '[{"code": "AT1", "libelle": "Atelier 1", "type": "atelier"}, {"code": "AT2", "libelle": "Atelier 2", "type": "atelier"},
   {"code": "MNT", "libelle": "Maintenance", "type": "atelier"}]',
 '{"fournitures_atelier": ["604", "4452", "401"],
   "emballages": ["608", "4452", "401"],
   "sous_traitance": ["621", "4454", "401"],
   "maintenance_machines": ["624", "4454", "401"],
   "machines_et_outillage": ["241", "4451", "481"]}',
 array['stock', 'production', 'immobilisations', 'cout_de_revient'],
 array['cout_de_revient_par_produit', 'rendement_matiere', 'taux_de_rebut', 'marge_sur_cout_de_production']),

('clinique', 'Clinique',
 'Établissement de soins privé : actes par service, part patient et part assurance, consommables médicaux.',
 '[{"numero": "70611", "libelle": "Consultations", "lettrable": false},
   {"numero": "70612", "libelle": "Hospitalisations", "lettrable": false},
   {"numero": "70613", "libelle": "Analyses et imagerie", "lettrable": false},
   {"numero": "70614", "libelle": "Actes chirurgicaux", "lettrable": false},
   {"numero": "41111", "libelle": "Patients", "lettrable": true},
   {"numero": "41112", "libelle": "Assurances et mutuelles", "lettrable": true}]',
 '[{"code": "ACT", "libelle": "Actes et soins", "type": "ventes"}]',
 '[{"code": "CONS", "libelle": "Consultations", "type": "service"}, {"code": "HOSP", "libelle": "Hospitalisation", "type": "service"},
   {"code": "LABO", "libelle": "Laboratoire et imagerie", "type": "service"}, {"code": "BLOC", "libelle": "Bloc opératoire", "type": "service"},
   {"code": "PHAR", "libelle": "Pharmacie", "type": "service"}]',
 '{"consommables_medicaux": ["604", "4452", "401"],
   "medicaments": ["601", "4452", "401"],
   "materiel_medical": ["241", "4451", "481"],
   "blanchisserie_et_dechets": ["638", "4454", "401"]}',
 array['facturation_actes', 'tiers_payant', 'stock', 'peremption', 'immobilisations'],
 array['recettes_par_service', 'creances_assurances', 'delai_de_remboursement', 'cout_par_acte']),

('hopital', 'Hôpital',
 'Établissement de soins de grande taille : mêmes besoins que la clinique, avec plus de services et un suivi par financeur.',
 '[{"numero": "70611", "libelle": "Consultations", "lettrable": false},
   {"numero": "70612", "libelle": "Hospitalisations", "lettrable": false},
   {"numero": "70613", "libelle": "Analyses et imagerie", "lettrable": false},
   {"numero": "70614", "libelle": "Actes chirurgicaux", "lettrable": false},
   {"numero": "70615", "libelle": "Urgences", "lettrable": false},
   {"numero": "41111", "libelle": "Patients", "lettrable": true},
   {"numero": "41112", "libelle": "Assurances et mutuelles", "lettrable": true},
   {"numero": "41113", "libelle": "Organismes publics de prise en charge", "lettrable": true}]',
 '[{"code": "ACT", "libelle": "Actes et soins", "type": "ventes"}]',
 '[{"code": "URG", "libelle": "Urgences", "type": "service"}, {"code": "MED", "libelle": "Médecine générale", "type": "service"},
   {"code": "CHIR", "libelle": "Chirurgie", "type": "service"}, {"code": "MAT", "libelle": "Maternité", "type": "service"},
   {"code": "PED", "libelle": "Pédiatrie", "type": "service"}, {"code": "LABO", "libelle": "Laboratoire et imagerie", "type": "service"},
   {"code": "PHAR", "libelle": "Pharmacie", "type": "service"}]',
 '{"consommables_medicaux": ["604", "4452", "401"],
   "medicaments": ["601", "4452", "401"],
   "materiel_medical": ["241", "4451", "481"],
   "blanchisserie_et_dechets": ["638", "4454", "401"],
   "restauration_patients": ["604", "4452", "401"]}',
 array['facturation_actes', 'tiers_payant', 'stock', 'peremption', 'immobilisations', 'suivi_par_financeur'],
 array['recettes_par_service', 'creances_par_financeur', 'taux_occupation_des_lits', 'cout_par_sejour']),

('cabinet_juridique', 'Cabinet juridique',
 'Avocats, notaires, conseils : honoraires par dossier, temps passé, frais avancés pour les clients.',
 '[{"numero": "70611", "libelle": "Honoraires de conseil", "lettrable": false},
   {"numero": "70612", "libelle": "Honoraires de contentieux", "lettrable": false},
   {"numero": "70613", "libelle": "Rédaction d''actes", "lettrable": false},
   {"numero": "47191", "libelle": "Débours avancés pour le compte des clients", "lettrable": true}]',
 '[{"code": "HON", "libelle": "Honoraires", "type": "ventes"}]',
 '[{"code": "CONSEIL", "libelle": "Conseil", "type": "activite"}, {"code": "CONTENT", "libelle": "Contentieux", "type": "activite"},
   {"code": "ACTES", "libelle": "Rédaction d''actes", "type": "activite"}]',
 '{"documentation_juridique": ["626", "4454", "401"],
   "frais_de_greffe_et_actes": ["646", "4454", "401"],
   "debours_clients": ["47191", "4454", "401"]}',
 array['dossiers_clients', 'suivi_du_temps', 'debours', 'facturation_honoraires'],
 array['honoraires_par_dossier', 'temps_facture', 'encours_non_facture', 'delai_d_encaissement']);

-- ---------------------------------------------------------------------------
-- Application d'un profil a une organisation
-- ---------------------------------------------------------------------------
create function appliquer_profil(p_org uuid, p_code text) returns void
language plpgsql as $$
declare
  p profils_sectoriels%rowtype;
begin
  select * into p from profils_sectoriels where code = p_code;
  if not found then
    raise exception 'Profil sectoriel inconnu : %', p_code;
  end if;

  insert into comptes (organisation_id, numero, libelle, lettrable)
  select p_org, c->>'numero', c->>'libelle', coalesce((c->>'lettrable')::boolean, false)
  from jsonb_array_elements(p.comptes) c
  on conflict (organisation_id, numero) do nothing;

  insert into journaux (organisation_id, code, libelle, type)
  select p_org, j->>'code', j->>'libelle', (j->>'type')::type_journal
  from jsonb_array_elements(p.journaux) j
  on conflict (organisation_id, code) do nothing;

  insert into axes_analytiques (organisation_id, code, libelle, type)
  select p_org, a->>'code', a->>'libelle', a->>'type'
  from jsonb_array_elements(p.axes) a
  on conflict (organisation_id, code) do nothing;

  insert into correspondances_nature (organisation_id, nature, compte_charge, compte_tva, compte_fournisseur)
  select p_org, n.key, n.value->>0, n.value->>1, n.value->>2
  from jsonb_each(p.natures) n
  on conflict (organisation_id, nature) do update
    set compte_charge = excluded.compte_charge, compte_tva = excluded.compte_tva, compte_fournisseur = excluded.compte_fournisseur;

  update organisations
  set modules = (select array(select distinct unnest(organisations.modules || p.modules) order by 1))
  where id = p_org;
end;
$$;

-- La creation d'une organisation prend desormais son secteur.
drop function creer_organisation(text, text, text, text, text, date);

create function creer_organisation(
  p_raison_sociale text,
  p_ncc text default null,
  p_forme_juridique text default null,
  p_regime_fiscal text default null,
  p_type_entite text default 'entreprise',
  p_debut_exercice date default date_trunc('year', current_date)::date,
  p_secteur text default 'general'
) returns uuid
language plpgsql security definer set search_path = public as $$
declare
  org uuid;
begin
  if auth.uid() is null then
    raise exception 'Utilisateur non authentifie';
  end if;
  if not exists (select 1 from profils_sectoriels where code = p_secteur) then
    raise exception 'Profil sectoriel inconnu : %', p_secteur;
  end if;
  insert into organisations (raison_sociale, ncc, forme_juridique, regime_fiscal, type_entite, secteur)
  values (p_raison_sociale, p_ncc, p_forme_juridique, p_regime_fiscal, p_type_entite, p_secteur)
  returning id into org;

  insert into membres (organisation_id, utilisateur_id, role) values (org, auth.uid(), 'proprietaire');

  insert into comptes (organisation_id, numero, libelle, lettrable)
  select org, numero, libelle, lettrable from modeles_comptes where referentiel = 'SYSCOHADA';

  insert into journaux (organisation_id, code, libelle, type) values
    (org, 'ACH', 'Achats', 'achats'),
    (org, 'VTE', 'Ventes', 'ventes'),
    (org, 'BQ1', 'Banque', 'banque'),
    (org, 'CAI', 'Caisse', 'caisse'),
    (org, 'MOB', 'Mobile money', 'banque'),
    (org, 'PAI', 'Paie', 'paie'),
    (org, 'OD', 'Operations diverses', 'operations_diverses'),
    (org, 'AN', 'A-nouveaux', 'a_nouveaux');

  perform appliquer_profil(org, 'general');
  if p_secteur <> 'general' then
    perform appliquer_profil(org, p_secteur);
  end if;

  perform creer_exercice(org, p_debut_exercice, (p_debut_exercice + interval '1 year - 1 day')::date);
  return org;
end;
$$;

grant execute on function appliquer_profil(uuid, text) to authenticated;
grant execute on function creer_organisation(text, text, text, text, text, date, text) to authenticated;
