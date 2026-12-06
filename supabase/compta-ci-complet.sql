-- ===== 0001_socle_comptable.sql =====
-- Phase 1 : socle comptable SYSCOHADA
-- Organisations, roles, exercices, plan de comptes, journaux, ecritures, piste d'audit.
-- Regles garanties par la base : partie double, intangibilite, periodes cloturees, cloisonnement (RLS).

create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- Types
-- ---------------------------------------------------------------------------
create type role_membre as enum ('proprietaire', 'comptable', 'collaborateur', 'expert_comptable', 'lecteur');
create type statut_periode as enum ('ouverte', 'cloturee');
create type statut_ecriture as enum ('brouillon', 'validee');
create type origine_ecriture as enum ('manuel', 'ia', 'module');
create type type_journal as enum ('achats', 'ventes', 'banque', 'caisse', 'paie', 'operations_diverses', 'a_nouveaux');
create type type_tiers as enum ('client', 'fournisseur', 'salarie', 'administration', 'associe', 'autre');
create type statut_document as enum ('recu', 'en_lecture', 'a_reviser', 'comptabilise', 'rejete');

-- ---------------------------------------------------------------------------
-- Socle
-- ---------------------------------------------------------------------------
create table organisations (
  id uuid primary key default gen_random_uuid(),
  raison_sociale text not null,
  ncc text,
  forme_juridique text,
  regime_fiscal text,
  type_entite text not null default 'entreprise',
  pays text not null default 'CI',
  referentiel text not null default 'SYSCOHADA',
  devise text not null default 'XOF',
  cree_le timestamptz not null default now()
);

create table membres (
  organisation_id uuid not null references organisations (id) on delete cascade,
  utilisateur_id uuid not null references auth.users (id) on delete cascade,
  role role_membre not null,
  cree_le timestamptz not null default now(),
  primary key (organisation_id, utilisateur_id)
);
create index membres_utilisateur_idx on membres (utilisateur_id);

create table exercices (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  libelle text not null,
  date_debut date not null,
  date_fin date not null,
  statut statut_periode not null default 'ouverte',
  check (date_fin > date_debut),
  unique (organisation_id, date_debut)
);

create table periodes (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  exercice_id uuid not null references exercices (id) on delete cascade,
  date_debut date not null,
  date_fin date not null,
  statut statut_periode not null default 'ouverte',
  check (date_fin >= date_debut),
  unique (organisation_id, date_debut)
);

-- ---------------------------------------------------------------------------
-- Comptabilite
-- ---------------------------------------------------------------------------
create table modeles_comptes (
  referentiel text not null,
  numero text not null,
  libelle text not null,
  lettrable boolean not null default false,
  primary key (referentiel, numero)
);

create table comptes (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  numero text not null check (numero ~ '^[1-9][0-9]{1,9}$'),
  libelle text not null,
  classe smallint generated always as (substr(numero, 1, 1)::smallint) stored,
  lettrable boolean not null default false,
  actif boolean not null default true,
  unique (organisation_id, numero)
);

create table journaux (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  code text not null,
  libelle text not null,
  type type_journal not null,
  unique (organisation_id, code)
);

create table tiers (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  type type_tiers not null,
  nom text not null,
  ncc text,
  telephone text,
  compte_id uuid references comptes (id),
  cree_le timestamptz not null default now()
);
create index tiers_organisation_idx on tiers (organisation_id);

create table documents (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  chemin text not null,
  type text,
  source text not null default 'televersement',
  empreinte text not null,
  statut statut_document not null default 'recu',
  televerse_par uuid references auth.users (id),
  cree_le timestamptz not null default now(),
  unique (organisation_id, empreinte)
);

create table ecritures (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  journal_id uuid not null references journaux (id),
  periode_id uuid not null references periodes (id),
  date_ecriture date not null,
  numero_piece text,
  libelle text not null,
  document_id uuid references documents (id),
  statut statut_ecriture not null default 'brouillon',
  origine origine_ecriture not null default 'manuel',
  contrepasse_id uuid references ecritures (id),
  cree_par uuid references auth.users (id) default auth.uid(),
  cree_le timestamptz not null default now(),
  validee_par uuid references auth.users (id),
  validee_le timestamptz
);
create index ecritures_org_date_idx on ecritures (organisation_id, date_ecriture);

create table lignes_ecriture (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  ecriture_id uuid not null references ecritures (id) on delete cascade,
  compte_id uuid not null references comptes (id),
  tiers_id uuid references tiers (id),
  libelle text,
  -- Montants en francs CFA entiers : le XOF n'a pas de decimales.
  debit bigint not null default 0 check (debit >= 0),
  credit bigint not null default 0 check (credit >= 0),
  lettrage text,
  check ((debit > 0 and credit = 0) or (credit > 0 and debit = 0))
);
create index lignes_ecriture_ecriture_idx on lignes_ecriture (ecriture_id);
create index lignes_ecriture_compte_idx on lignes_ecriture (organisation_id, compte_id);

create table journal_audit (
  id bigint generated always as identity primary key,
  organisation_id uuid not null,
  utilisateur_id uuid,
  action text not null,
  nom_table text not null,
  ligne_id uuid,
  avant jsonb,
  apres jsonb,
  horodatage timestamptz not null default now()
);
create index journal_audit_org_idx on journal_audit (organisation_id, horodatage);

-- ---------------------------------------------------------------------------
-- Fonctions d'acces
-- ---------------------------------------------------------------------------
create function est_membre(org uuid) returns boolean
language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from membres m
    where m.organisation_id = org and m.utilisateur_id = auth.uid()
  );
$$;

create function a_role(org uuid, roles role_membre[]) returns boolean
language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from membres m
    where m.organisation_id = org and m.utilisateur_id = auth.uid() and m.role = any (roles)
  );
$$;

-- ---------------------------------------------------------------------------
-- Regles comptables garanties par la base
-- ---------------------------------------------------------------------------

-- Rattache l'ecriture a sa periode et refuse une periode absente ou cloturee.
create function ecritures_avant_ecriture() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  p periodes%rowtype;
  total_debit bigint;
  total_credit bigint;
  nb_lignes int;
begin
  if tg_op = 'UPDATE' and old.statut = 'validee' then
    raise exception 'Ecriture validee : modification interdite, utiliser une contre-passation';
  end if;

  select * into p from periodes
  where organisation_id = new.organisation_id
    and new.date_ecriture between date_debut and date_fin;
  if not found then
    raise exception 'Aucune periode comptable pour la date %', new.date_ecriture;
  end if;
  if p.statut = 'cloturee' then
    raise exception 'Periode cloturee : aucune ecriture possible au %', new.date_ecriture;
  end if;
  new.periode_id := p.id;

  if tg_op = 'INSERT' and new.statut = 'validee' then
    raise exception 'Une ecriture se cree en brouillon, puis se valide';
  end if;

  if tg_op = 'UPDATE' and new.statut = 'validee' then
    select coalesce(sum(debit), 0), coalesce(sum(credit), 0), count(*)
      into total_debit, total_credit, nb_lignes
    from lignes_ecriture where ecriture_id = new.id;
    if nb_lignes < 2 then
      raise exception 'Une ecriture comporte au moins deux lignes';
    end if;
    if total_debit <> total_credit then
      raise exception 'Ecriture desequilibree : debit % et credit %', total_debit, total_credit;
    end if;
    new.validee_le := now();
    new.validee_par := auth.uid();
  end if;
  return new;
end;
$$;

create trigger ecritures_avant_ecriture
before insert or update on ecritures
for each row execute function ecritures_avant_ecriture();

create function ecritures_avant_suppression() returns trigger
language plpgsql as $$
begin
  if old.statut = 'validee' then
    raise exception 'Ecriture validee : suppression interdite, utiliser une contre-passation';
  end if;
  return old;
end;
$$;

create trigger ecritures_avant_suppression
before delete on ecritures
for each row execute function ecritures_avant_suppression();

-- Les lignes d'une ecriture validee sont figees, et restent dans la meme organisation.
create function lignes_ecriture_garde() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  e ecritures%rowtype;
  cible uuid;
begin
  cible := case when tg_op = 'DELETE' then old.ecriture_id else new.ecriture_id end;
  select * into e from ecritures where id = cible;
  if not found then
    -- Suppression en cascade de l'ecriture brouillon.
    return old;
  end if;
  if e.statut = 'validee' then
    raise exception 'Ecriture validee : ses lignes ne peuvent plus changer';
  end if;
  if tg_op <> 'DELETE' then
    if new.organisation_id <> e.organisation_id then
      raise exception 'La ligne et son ecriture doivent appartenir a la meme organisation';
    end if;
    if not exists (select 1 from comptes c where c.id = new.compte_id and c.organisation_id = e.organisation_id and c.actif) then
      raise exception 'Compte inconnu ou inactif pour cette organisation';
    end if;
    return new;
  end if;
  return old;
end;
$$;

create trigger lignes_ecriture_garde
before insert or update or delete on lignes_ecriture
for each row execute function lignes_ecriture_garde();

-- Contre-passation : seule facon de corriger une ecriture validee.
create function contrepasser_ecriture(p_ecriture uuid, p_date date, p_libelle text default null) returns uuid
language plpgsql as $$
declare
  e ecritures%rowtype;
  nouvelle uuid;
begin
  select * into e from ecritures where id = p_ecriture;
  if not found or e.statut <> 'validee' then
    raise exception 'Seule une ecriture validee peut etre contre-passee';
  end if;
  insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, numero_piece, libelle, document_id, origine, contrepasse_id)
  values (e.organisation_id, e.journal_id, e.periode_id, p_date, e.numero_piece,
          coalesce(p_libelle, 'Contre-passation : ' || e.libelle), e.document_id, 'manuel', e.id)
  returning id into nouvelle;
  insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, tiers_id, libelle, debit, credit)
  select organisation_id, nouvelle, compte_id, tiers_id, libelle, credit, debit
  from lignes_ecriture where ecriture_id = e.id;
  update ecritures set statut = 'validee' where id = nouvelle;
  return nouvelle;
end;
$$;

-- Une periode cloturee ne se rouvre que par le proprietaire ou l'expert-comptable (voir RLS),
-- et un exercice cloture ferme toutes ses periodes.
create function exercices_cloture() returns trigger
language plpgsql as $$
begin
  if new.statut = 'cloturee' and old.statut = 'ouverte' then
    update periodes set statut = 'cloturee' where exercice_id = new.id;
  end if;
  return new;
end;
$$;

create trigger exercices_cloture
after update of statut on exercices
for each row execute function exercices_cloture();

-- ---------------------------------------------------------------------------
-- Piste d'audit
-- ---------------------------------------------------------------------------
create function tracer_audit() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  insert into journal_audit (organisation_id, utilisateur_id, action, nom_table, ligne_id, avant, apres)
  values (
    case when tg_op = 'DELETE' then old.organisation_id else new.organisation_id end,
    auth.uid(),
    tg_op,
    tg_table_name,
    case when tg_op = 'DELETE' then old.id else new.id end,
    case when tg_op = 'INSERT' then null else to_jsonb(old) end,
    case when tg_op = 'DELETE' then null else to_jsonb(new) end
  );
  return null;
end;
$$;

create trigger audit_ecritures after insert or update or delete on ecritures for each row execute function tracer_audit();
create trigger audit_lignes after insert or update or delete on lignes_ecriture for each row execute function tracer_audit();
create trigger audit_comptes after insert or update or delete on comptes for each row execute function tracer_audit();
create trigger audit_periodes after update on periodes for each row execute function tracer_audit();
create trigger audit_exercices after update on exercices for each row execute function tracer_audit();

-- ---------------------------------------------------------------------------
-- Creation d'une organisation : plan de comptes, journaux, exercice et periodes mensuelles
-- ---------------------------------------------------------------------------
create function creer_exercice(p_org uuid, p_debut date, p_fin date, p_libelle text default null) returns uuid
language plpgsql as $$
declare
  ex uuid;
  d date := p_debut;
  fin_mois date;
begin
  insert into exercices (organisation_id, libelle, date_debut, date_fin)
  values (p_org, coalesce(p_libelle, 'Exercice ' || extract(year from p_debut)::text), p_debut, p_fin)
  returning id into ex;
  while d <= p_fin loop
    fin_mois := least((date_trunc('month', d) + interval '1 month - 1 day')::date, p_fin);
    insert into periodes (organisation_id, exercice_id, date_debut, date_fin)
    values (p_org, ex, d, fin_mois);
    d := fin_mois + 1;
  end loop;
  return ex;
end;
$$;

create function creer_organisation(
  p_raison_sociale text,
  p_ncc text default null,
  p_forme_juridique text default null,
  p_regime_fiscal text default null,
  p_type_entite text default 'entreprise',
  p_debut_exercice date default date_trunc('year', current_date)::date
) returns uuid
language plpgsql security definer set search_path = public as $$
declare
  org uuid;
begin
  if auth.uid() is null then
    raise exception 'Utilisateur non authentifie';
  end if;
  insert into organisations (raison_sociale, ncc, forme_juridique, regime_fiscal, type_entite)
  values (p_raison_sociale, p_ncc, p_forme_juridique, p_regime_fiscal, p_type_entite)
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

  perform creer_exercice(org, p_debut_exercice, (p_debut_exercice + interval '1 year - 1 day')::date);
  return org;
end;
$$;

-- ---------------------------------------------------------------------------
-- Vues d'etats : ecritures validees uniquement
-- ---------------------------------------------------------------------------
create view grand_livre with (security_invoker = true) as
select
  l.organisation_id, e.id as ecriture_id, e.date_ecriture, j.code as journal, e.numero_piece,
  c.numero as compte, c.libelle as libelle_compte, coalesce(l.libelle, e.libelle) as libelle,
  l.tiers_id, l.debit, l.credit, l.lettrage, e.document_id
from lignes_ecriture l
join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
join comptes c on c.id = l.compte_id
join journaux j on j.id = e.journal_id;

create view balance with (security_invoker = true) as
select
  l.organisation_id, e.periode_id, c.numero as compte, c.libelle, c.classe,
  sum(l.debit) as total_debit, sum(l.credit) as total_credit,
  sum(l.debit) - sum(l.credit) as solde
from lignes_ecriture l
join ecritures e on e.id = l.ecriture_id and e.statut = 'validee'
join comptes c on c.id = l.compte_id
group by l.organisation_id, e.periode_id, c.numero, c.libelle, c.classe;

-- ---------------------------------------------------------------------------
-- Securite au niveau des lignes
-- ---------------------------------------------------------------------------
alter table organisations enable row level security;
alter table membres enable row level security;
alter table exercices enable row level security;
alter table periodes enable row level security;
alter table modeles_comptes enable row level security;
alter table comptes enable row level security;
alter table journaux enable row level security;
alter table tiers enable row level security;
alter table documents enable row level security;
alter table ecritures enable row level security;
alter table lignes_ecriture enable row level security;
alter table journal_audit enable row level security;

create policy organisations_lecture on organisations for select to authenticated using (est_membre(id));
create policy organisations_maj on organisations for update to authenticated
  using (a_role(id, array['proprietaire']::role_membre[]));

create policy membres_lecture on membres for select to authenticated using (est_membre(organisation_id));
create policy membres_gestion on membres for all to authenticated
  using (a_role(organisation_id, array['proprietaire']::role_membre[]))
  with check (a_role(organisation_id, array['proprietaire']::role_membre[]));

create policy modeles_comptes_lecture on modeles_comptes for select to authenticated using (true);

create policy journal_audit_lecture on journal_audit for select to authenticated
  using (a_role(organisation_id, array['proprietaire', 'comptable', 'expert_comptable']::role_membre[]));

-- Parametrage comptable : lecture pour tous les membres, ecriture pour proprietaire et comptable.
do $$
declare t text;
begin
  foreach t in array array['exercices', 'periodes', 'comptes', 'journaux'] loop
    execute format('create policy %I on %I for select to authenticated using (est_membre(organisation_id))', t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[]))',
      t || '_gestion', t);
  end loop;
  -- Donnees courantes : le collaborateur peut aussi creer tiers et documents.
  foreach t in array array['tiers', 'documents'] loop
    execute format('create policy %I on %I for select to authenticated using (est_membre(organisation_id))', t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''collaborateur'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''collaborateur'']::role_membre[]))',
      t || '_gestion', t);
  end loop;
  foreach t in array array['ecritures', 'lignes_ecriture'] loop
    execute format('create policy %I on %I for select to authenticated using (est_membre(organisation_id))', t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[]))',
      t || '_gestion', t);
  end loop;
end $$;

grant usage on schema public to authenticated;
grant select, insert, update, delete on all tables in schema public to authenticated;
revoke insert, update, delete on journal_audit, modeles_comptes from authenticated;
revoke insert, delete on organisations from authenticated;
grant execute on all functions in schema public to authenticated;

-- ===== 0002_plan_syscohada.sql =====
-- Noyau du plan de comptes SYSCOHADA revise.
-- Comptes les plus courants pour demarrer. A completer et a faire valider par un expert-comptable
-- a partir du plan officiel avant la mise en service.

insert into modeles_comptes (referentiel, numero, libelle, lettrable) values
-- Classe 1 : ressources durables
('SYSCOHADA', '101', 'Capital social', false),
('SYSCOHADA', '104', 'Compte de l''exploitant', false),
('SYSCOHADA', '111', 'Réserve légale', false),
('SYSCOHADA', '118', 'Autres réserves', false),
('SYSCOHADA', '121', 'Report à nouveau créditeur', false),
('SYSCOHADA', '129', 'Report à nouveau débiteur', false),
('SYSCOHADA', '131', 'Résultat net : bénéfice', false),
('SYSCOHADA', '139', 'Résultat net : perte', false),
('SYSCOHADA', '141', 'Subventions d''équipement', false),
('SYSCOHADA', '162', 'Emprunts et dettes auprès des établissements de crédit', false),
('SYSCOHADA', '165', 'Dépôts et cautionnements reçus', false),
('SYSCOHADA', '191', 'Provisions pour litiges', false),
-- Classe 2 : actif immobilisé
('SYSCOHADA', '211', 'Frais de développement', false),
('SYSCOHADA', '213', 'Logiciels et sites internet', false),
('SYSCOHADA', '215', 'Fonds commercial', false),
('SYSCOHADA', '22', 'Terrains', false),
('SYSCOHADA', '23', 'Bâtiments, installations techniques et agencements', false),
('SYSCOHADA', '241', 'Matériel et outillage industriel et commercial', false),
('SYSCOHADA', '244', 'Matériel et mobilier', false),
('SYSCOHADA', '245', 'Matériel de transport', false),
('SYSCOHADA', '275', 'Dépôts et cautionnements versés', false),
('SYSCOHADA', '281', 'Amortissements des immobilisations incorporelles', false),
('SYSCOHADA', '283', 'Amortissements des bâtiments, installations techniques et agencements', false),
('SYSCOHADA', '284', 'Amortissements du matériel', false),
-- Classe 3 : stocks
('SYSCOHADA', '31', 'Marchandises', false),
('SYSCOHADA', '32', 'Matières premières et fournitures liées', false),
('SYSCOHADA', '33', 'Autres approvisionnements', false),
('SYSCOHADA', '34', 'Produits en cours', false),
('SYSCOHADA', '36', 'Produits finis', false),
('SYSCOHADA', '39', 'Dépréciations des stocks', false),
-- Classe 4 : tiers
('SYSCOHADA', '401', 'Fournisseurs, dettes en compte', true),
('SYSCOHADA', '408', 'Fournisseurs, factures non parvenues', false),
('SYSCOHADA', '409', 'Fournisseurs débiteurs', true),
('SYSCOHADA', '411', 'Clients', true),
('SYSCOHADA', '416', 'Créances clients litigieuses ou douteuses', true),
('SYSCOHADA', '418', 'Clients, produits à recevoir', false),
('SYSCOHADA', '419', 'Clients créditeurs', true),
('SYSCOHADA', '421', 'Personnel, avances et acomptes', true),
('SYSCOHADA', '422', 'Personnel, rémunérations dues', true),
('SYSCOHADA', '431', 'Sécurité sociale', false),
('SYSCOHADA', '441', 'État, impôt sur les bénéfices', false),
('SYSCOHADA', '442', 'État, autres impôts et taxes', false),
('SYSCOHADA', '4431', 'État, TVA facturée sur ventes', false),
('SYSCOHADA', '4441', 'État, TVA due', false),
('SYSCOHADA', '4449', 'État, crédit de TVA à reporter', false),
('SYSCOHADA', '4451', 'État, TVA récupérable sur immobilisations', false),
('SYSCOHADA', '4452', 'État, TVA récupérable sur achats', false),
('SYSCOHADA', '4453', 'État, TVA récupérable sur transport', false),
('SYSCOHADA', '4454', 'État, TVA récupérable sur services extérieurs et autres charges', false),
('SYSCOHADA', '447', 'État, impôts retenus à la source', false),
('SYSCOHADA', '462', 'Associés, comptes courants', true),
('SYSCOHADA', '471', 'Débiteurs et créditeurs divers', true),
('SYSCOHADA', '476', 'Charges constatées d''avance', false),
('SYSCOHADA', '477', 'Produits constatés d''avance', false),
('SYSCOHADA', '481', 'Fournisseurs d''investissements', true),
('SYSCOHADA', '491', 'Dépréciations des comptes clients', false),
-- Classe 5 : trésorerie
('SYSCOHADA', '521', 'Banques locales', false),
('SYSCOHADA', '552', 'Monnaie électronique, téléphone portable', false),
('SYSCOHADA', '571', 'Caisse siège social', false),
('SYSCOHADA', '585', 'Virements de fonds', false),
-- Classe 6 : charges des activités ordinaires
('SYSCOHADA', '601', 'Achats de marchandises', false),
('SYSCOHADA', '602', 'Achats de matières premières et fournitures liées', false),
('SYSCOHADA', '6031', 'Variations des stocks de marchandises', false),
('SYSCOHADA', '6032', 'Variations des stocks de matières premières et fournitures liées', false),
('SYSCOHADA', '604', 'Achats stockés de matières et fournitures consommables', false),
('SYSCOHADA', '6051', 'Fournitures non stockables : eau', false),
('SYSCOHADA', '6052', 'Fournitures non stockables : électricité', false),
('SYSCOHADA', '6053', 'Fournitures non stockables : autres énergies', false),
('SYSCOHADA', '6055', 'Fournitures de bureau non stockables', false),
('SYSCOHADA', '6056', 'Achats de petit matériel et outillage', false),
('SYSCOHADA', '608', 'Achats d''emballages', false),
('SYSCOHADA', '61', 'Transports', false),
('SYSCOHADA', '622', 'Locations et charges locatives', false),
('SYSCOHADA', '624', 'Entretien, réparations et maintenance', false),
('SYSCOHADA', '625', 'Primes d''assurance', false),
('SYSCOHADA', '627', 'Publicité, publications, relations publiques', false),
('SYSCOHADA', '628', 'Frais de télécommunications', false),
('SYSCOHADA', '631', 'Frais bancaires', false),
('SYSCOHADA', '632', 'Rémunérations d''intermédiaires et de conseils', false),
('SYSCOHADA', '638', 'Autres charges externes', false),
('SYSCOHADA', '641', 'Impôts et taxes directs', false),
('SYSCOHADA', '646', 'Droits d''enregistrement', false),
('SYSCOHADA', '651', 'Pertes sur créances clients et autres débiteurs', false),
('SYSCOHADA', '661', 'Rémunérations directes versées au personnel national', false),
('SYSCOHADA', '664', 'Charges sociales', false),
('SYSCOHADA', '671', 'Intérêts des emprunts', false),
('SYSCOHADA', '676', 'Pertes de change', false),
('SYSCOHADA', '681', 'Dotations aux amortissements d''exploitation', false),
('SYSCOHADA', '691', 'Dotations aux provisions et aux dépréciations d''exploitation', false),
-- Classe 7 : produits des activités ordinaires
('SYSCOHADA', '701', 'Ventes de marchandises', false),
('SYSCOHADA', '702', 'Ventes de produits finis', false),
('SYSCOHADA', '705', 'Travaux facturés', false),
('SYSCOHADA', '706', 'Services vendus', false),
('SYSCOHADA', '707', 'Produits accessoires', false),
('SYSCOHADA', '71', 'Subventions d''exploitation', false),
('SYSCOHADA', '736', 'Variations des stocks de produits finis', false),
('SYSCOHADA', '758', 'Produits divers', false),
('SYSCOHADA', '771', 'Intérêts de prêts et créances diverses', false),
('SYSCOHADA', '776', 'Gains de change', false),
('SYSCOHADA', '781', 'Transferts de charges d''exploitation', false),
('SYSCOHADA', '791', 'Reprises de provisions et dépréciations d''exploitation', false),
-- Classe 8 : hors activités ordinaires et impôt
('SYSCOHADA', '81', 'Valeurs comptables des cessions d''immobilisations', false),
('SYSCOHADA', '82', 'Produits des cessions d''immobilisations', false),
('SYSCOHADA', '83', 'Charges hors activités ordinaires', false),
('SYSCOHADA', '84', 'Produits hors activités ordinaires', false),
('SYSCOHADA', '891', 'Impôts sur les bénéfices de l''exercice', false);

-- ===== 0003_capture_et_imputation.sql =====
-- Phase 2 : capture des pieces, lecture, imputation et apprentissage.

-- Seuil au-dessus duquel une ecriture proposee est validee sans intervention.
alter table organisations
  add column seuil_validation_auto numeric(3, 2) not null default 0.90
  check (seuil_validation_auto between 0 and 1);

-- Regles fiscales datees : aucun taux n'est ecrit dans le code.
create table regles_fiscales (
  id uuid primary key default gen_random_uuid(),
  pays text not null,
  impot text not null,
  code text not null,
  parametres jsonb not null,
  date_debut date not null,
  date_fin date,
  reference_legale text,
  check (date_fin is null or date_fin >= date_debut),
  unique (pays, impot, code, date_debut)
);

-- Taux normal de TVA. Date d'effet et reference legale a confirmer dans le Code general des impots.
insert into regles_fiscales (pays, impot, code, parametres, date_debut, reference_legale)
values ('CI', 'TVA', 'normal', '{"taux": 0.18}', date '2000-01-01', 'A confirmer : Code general des impots');

-- Resultat de la lecture d'une piece.
create table extractions (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  document_id uuid not null references documents (id) on delete cascade,
  donnees jsonb not null,
  confiance numeric(3, 2) not null check (confiance between 0 and 1),
  anomalies jsonb not null default '[]',
  modele text,
  ecriture_id uuid references ecritures (id) on delete set null,
  cree_le timestamptz not null default now()
);
create index extractions_document_idx on extractions (document_id);

-- Ce que l'application apprend des corrections : un fournisseur, un compte.
create table regles_imputation (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  cle text not null,
  compte_id uuid not null references comptes (id),
  nb_utilisations int not null default 0,
  maj_le timestamptz not null default now(),
  unique (organisation_id, cle)
);

alter table regles_fiscales enable row level security;
alter table extractions enable row level security;
alter table regles_imputation enable row level security;

create policy regles_fiscales_lecture on regles_fiscales for select to authenticated using (true);

create policy extractions_lecture on extractions for select to authenticated using (est_membre(organisation_id));
create policy extractions_gestion on extractions for all to authenticated
  using (a_role(organisation_id, array['proprietaire', 'comptable', 'collaborateur']::role_membre[]))
  with check (a_role(organisation_id, array['proprietaire', 'comptable', 'collaborateur']::role_membre[]));

create policy regles_imputation_lecture on regles_imputation for select to authenticated using (est_membre(organisation_id));
create policy regles_imputation_gestion on regles_imputation for all to authenticated
  using (a_role(organisation_id, array['proprietaire', 'comptable']::role_membre[]))
  with check (a_role(organisation_id, array['proprietaire', 'comptable']::role_membre[]));

create trigger audit_regles_imputation after insert or update or delete on regles_imputation
for each row execute function tracer_audit();

grant select on regles_fiscales to authenticated;
grant select, insert, update, delete on extractions, regles_imputation to authenticated;

-- ===== 0004_profils_sectoriels.sql =====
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

-- ===== 0005_secteurs_marche_ivoirien.sql =====
-- Profils sectoriels ajoutes apres analyse du tissu economique ivoirien et de l'UEMOA :
-- commerce et services dominants, poids de l'agriculture d'exportation et de l'agro-industrie,
-- BTP et transport en croissance, large population de tres petites entreprises.
-- Meme reserve que pour les premiers profils : sous-comptes et imputations a valider par secteur.

insert into modeles_comptes (referentiel, numero, libelle, lettrable) values
('SYSCOHADA', '35', 'Services en cours', false),
('SYSCOHADA', '4117', 'Clients, retenues de garantie', true),
('SYSCOHADA', '605', 'Autres achats', false),
('SYSCOHADA', '6054', 'Fournitures d''entretien non stockables', false),
('SYSCOHADA', '613', 'Transports pour le compte de tiers', false),
('SYSCOHADA', '618', 'Autres frais de transport', false),
('SYSCOHADA', '633', 'Frais de formation du personnel', false),
('SYSCOHADA', '634', 'Redevances pour brevets, licences, logiciels et droits similaires', false),
('SYSCOHADA', '637', 'Rémunérations de personnel extérieur à l''entité', false),
('SYSCOHADA', '658', 'Charges diverses', false);

insert into profils_sectoriels (code, libelle, description, comptes, journaux, axes, natures, modules, indicateurs) values

('micro_commerce', 'Petit commerce et entreprenant',
 'Très petite activité, souvent au forfait : recettes et dépenses du jour, sans vocabulaire comptable.',
 '[]', '[]', '[]', '{}',
 array['recettes_depenses', 'caisse', 'mobile_money', 'recu_normalise'],
 array['recettes_du_jour', 'benefice_estime', 'seuil_de_regime_fiscal']),

('negoce_import_export', 'Négoce, grossiste et import-export',
 'Achat et revente en gros, souvent importé : coût de revient rendu magasin, devises, crédit accordé aux clients.',
 '[]', '[]',
 '[{"code": "FAM1", "libelle": "Famille de produits 1", "type": "famille_de_produits"}, {"code": "FAM2", "libelle": "Famille de produits 2", "type": "famille_de_produits"}]',
 '{"droits_de_douane_et_transit": ["601", "4452", "401"],
   "fret_sur_achats": ["61", "4453", "401"],
   "emballages": ["608", "4452", "401"]}',
 array['stock', 'devises', 'credit_client', 'dossiers_d_importation'],
 array['marge_par_famille', 'cout_de_revient_importe', 'encours_clients', 'ecarts_de_change']),

('cooperative_agricole', 'Coopérative agricole',
 'Cacao, anacarde, hévéa, coton, café : collecte auprès des membres, préfinancement, primes de certification, vente aux exportateurs.',
 '[{"numero": "40111", "libelle": "Producteurs membres", "lettrable": true},
   {"numero": "40911", "libelle": "Avances et préfinancements aux producteurs", "lettrable": true}]',
 '[{"code": "COL", "libelle": "Collecte auprès des producteurs", "type": "achats"}]',
 '[{"code": "CAMP", "libelle": "Campagne principale", "type": "campagne"}, {"code": "INTER", "libelle": "Campagne intermédiaire", "type": "campagne"}]',
 '{"achats_aux_producteurs": ["601", "4452", "40111"],
   "intrants_agricoles": ["601", "4452", "401"],
   "sacherie_et_emballages": ["608", "4452", "401"],
   "transport_bord_champ": ["61", "4453", "401"]}',
 array['membres', 'collecte', 'prefinancement', 'primes_de_certification', 'tracabilite', 'stock'],
 array['tonnage_collecte', 'prix_moyen_paye_au_producteur', 'primes_reversees', 'encours_de_prefinancement']),

('exploitation_agricole', 'Exploitation agricole et élevage',
 'Plantation, maraîchage, volaille, porc, pisciculture : coûts suivis par parcelle ou par bande, cycles de production.',
 '[]',
 '[]',
 '[{"code": "P1", "libelle": "Parcelle ou bande 1", "type": "unite_de_production"}, {"code": "P2", "libelle": "Parcelle ou bande 2", "type": "unite_de_production"}]',
 '{"semences_et_plants": ["602", "4452", "401"],
   "engrais_et_phytosanitaires": ["602", "4452", "401"],
   "aliments_pour_animaux": ["602", "4452", "401"],
   "produits_veterinaires": ["604", "4452", "401"],
   "main_d_oeuvre_occasionnelle": ["637", "4454", "401"]}',
 array['cycles_de_production', 'stock', 'immobilisations', 'cout_de_revient'],
 array['cout_par_hectare', 'cout_par_bande', 'rendement', 'marge_par_speculation']),

('agro_industrie', 'Agro-industrie et transformation',
 'Transformation de produits agricoles : rendement matière, coût au kilo, emballage, énergie.',
 '[]',
 '[{"code": "PRD", "libelle": "Production", "type": "operations_diverses"}]',
 '[{"code": "L1", "libelle": "Ligne de transformation 1", "type": "ligne"}, {"code": "COND", "libelle": "Conditionnement", "type": "ligne"}]',
 '{"matieres_agricoles": ["602", "4452", "401"],
   "emballages": ["608", "4452", "401"],
   "fournitures_atelier": ["604", "4452", "401"],
   "sous_traitance": ["621", "4454", "401"],
   "maintenance_machines": ["624", "4454", "401"],
   "machines_et_outillage": ["241", "4451", "481"]}',
 array['stock', 'production', 'immobilisations', 'cout_de_revient', 'tracabilite'],
 array['rendement_de_transformation', 'cout_de_revient_au_kilo', 'taux_de_perte', 'marge_par_produit']),

('btp', 'Bâtiment et travaux publics',
 'Chantiers longs : marge par chantier, situations de travaux, retenues de garantie, sous-traitants, engins.',
 '[]',
 '[{"code": "TRV", "libelle": "Situations de travaux", "type": "ventes"}]',
 '[{"code": "CH1", "libelle": "Chantier 1", "type": "chantier"}, {"code": "CH2", "libelle": "Chantier 2", "type": "chantier"}, {"code": "SIEGE", "libelle": "Frais de siège", "type": "chantier"}]',
 '{"materiaux_de_construction": ["602", "4452", "401"],
   "location_d_engins": ["622", "4454", "401"],
   "sous_traitance": ["621", "4454", "401"],
   "petit_outillage": ["6056", "4452", "401"],
   "engins_et_materiel_de_chantier": ["241", "4451", "481"]}',
 array['chantiers', 'situations_de_travaux', 'retenues_de_garantie', 'sous_traitants', 'engins', 'marches_publics'],
 array['marge_par_chantier', 'avancement', 'retenues_a_recuperer', 'cout_des_engins']),

('transport_logistique', 'Transport et logistique',
 'Camions, cars, taxis, livraison : rentabilité par véhicule et par voyage, carburant, entretien.',
 '[]', '[]',
 '[{"code": "V1", "libelle": "Véhicule 1", "type": "vehicule"}, {"code": "V2", "libelle": "Véhicule 2", "type": "vehicule"}]',
 '{"pieces_detachees_et_pneus": ["604", "4452", "401"],
   "peages_et_frais_de_route": ["618", "4453", "401"],
   "vehicules": ["245", "4451", "481"]}',
 array['flotte', 'voyages', 'entretien', 'immobilisations'],
 array['recette_par_vehicule', 'cout_au_kilometre', 'consommation_de_carburant', 'rentabilite_par_voyage']),

('restauration', 'Restaurant, maquis et traiteur',
 'Vente au comptant, denrées périssables : coût matière, pertes, ticket moyen.',
 '[]',
 '[]',
 '[{"code": "SALLE", "libelle": "Salle", "type": "canal"}, {"code": "EMP", "libelle": "Vente à emporter et livraison", "type": "canal"}, {"code": "TRAIT", "libelle": "Traiteur", "type": "canal"}]',
 '{"denrees_alimentaires": ["602", "4452", "401"],
   "boissons": ["601", "4452", "401"],
   "gaz_et_charbon": ["6053", "4452", "401"],
   "emballages": ["608", "4452", "401"]}',
 array['caisse', 'stock', 'fiches_recettes', 'recu_normalise'],
 array['cout_matiere', 'ticket_moyen', 'pertes', 'ventes_par_canal']),

('hotellerie', 'Hôtel et hébergement',
 'Nuitées, restauration, séminaires : occupation et revenu par chambre.',
 '[{"numero": "70611", "libelle": "Hébergement", "lettrable": false},
   {"numero": "70612", "libelle": "Restauration et bar", "lettrable": false},
   {"numero": "70613", "libelle": "Séminaires et autres prestations", "lettrable": false}]',
 '[]',
 '[{"code": "HEB", "libelle": "Hébergement", "type": "departement"}, {"code": "REST", "libelle": "Restauration et bar", "type": "departement"}, {"code": "SEM", "libelle": "Séminaires", "type": "departement"}]',
 '{"denrees_alimentaires": ["602", "4452", "401"],
   "boissons": ["601", "4452", "401"],
   "linge_et_produits_d_accueil": ["604", "4452", "401"],
   "blanchisserie": ["638", "4454", "401"]}',
 array['reservations', 'caisse', 'stock', 'immobilisations'],
 array['taux_d_occupation', 'revenu_par_chambre', 'prix_moyen', 'recettes_par_departement']),

('ecole_privee', 'École et centre de formation',
 'Scolarités payées par tranches : échéanciers, relances des parents, coût par élève.',
 '[{"numero": "70611", "libelle": "Frais de scolarité", "lettrable": false},
   {"numero": "70612", "libelle": "Frais d''inscription", "lettrable": false},
   {"numero": "70613", "libelle": "Cantine et transport scolaire", "lettrable": false},
   {"numero": "41111", "libelle": "Parents d''élèves", "lettrable": true}]',
 '[{"code": "SCO", "libelle": "Scolarités", "type": "ventes"}]',
 '[{"code": "MAT", "libelle": "Maternelle", "type": "cycle"}, {"code": "PRI", "libelle": "Primaire", "type": "cycle"}, {"code": "SEC", "libelle": "Secondaire", "type": "cycle"}]',
 '{"fournitures_pedagogiques": ["604", "4452", "401"],
   "vacations_enseignants": ["637", "4454", "401"],
   "denrees_cantine": ["602", "4452", "401"]}',
 array['scolarites', 'echeanciers', 'relances', 'paie'],
 array['taux_de_recouvrement', 'impayes_par_classe', 'cout_par_eleve']),

('pharmacie', 'Pharmacie',
 'Officine : stock important, péremptions, part prise en charge par les assurances.',
 '[{"numero": "41111", "libelle": "Clients au comptoir", "lettrable": true},
   {"numero": "41112", "libelle": "Assurances et mutuelles", "lettrable": true}]',
 '[]',
 '[{"code": "MED", "libelle": "Médicaments", "type": "famille_de_produits"}, {"code": "PARA", "libelle": "Parapharmacie", "type": "famille_de_produits"}]',
 '{"medicaments": ["601", "4452", "401"],
   "parapharmacie": ["601", "4452", "401"]}',
 array['caisse', 'stock', 'peremption', 'tiers_payant'],
 array['marge_commerciale', 'peremptions', 'creances_assurances', 'rotation_des_stocks']),

('ong_association', 'ONG, association et fondation',
 'Entité à but non lucratif : budget par projet, comptes rendus aux bailleurs, fonds dédiés. Le référentiel propre à ces entités reste à intégrer.',
 '[]',
 '[]',
 '[{"code": "PRJ1", "libelle": "Projet 1", "type": "projet"}, {"code": "PRJ2", "libelle": "Projet 2", "type": "projet"}, {"code": "FONC", "libelle": "Fonctionnement", "type": "projet"}]',
 '{"frais_de_mission": ["638", "4454", "401"],
   "ateliers_et_seminaires": ["638", "4454", "401"],
   "consultants": ["632", "4454", "401"]}',
 array['budget_par_projet', 'rapports_bailleurs', 'fonds_dedies', 'paie'],
 array['execution_budgetaire_par_projet', 'fonds_recus_par_bailleur', 'fonds_restant_a_consommer']),

('immobilier', 'Agence immobilière et gestion locative',
 'Loyers encaissés pour le compte des propriétaires, honoraires de gestion, commissions.',
 '[{"numero": "70611", "libelle": "Honoraires de gestion", "lettrable": false},
   {"numero": "70612", "libelle": "Commissions de location et de vente", "lettrable": false},
   {"numero": "47192", "libelle": "Fonds détenus pour le compte des propriétaires", "lettrable": true}]',
 '[{"code": "LOY", "libelle": "Loyers encaissés", "type": "banque"}]',
 '[{"code": "IMM1", "libelle": "Immeuble 1", "type": "immeuble"}, {"code": "IMM2", "libelle": "Immeuble 2", "type": "immeuble"}]',
 '{"travaux_pour_les_proprietaires": ["47192", "4454", "401"]}',
 array['mandats', 'loyers', 'reversements_aux_proprietaires', 'relances'],
 array['loyers_encaisses', 'reversements_dus', 'taux_d_impayes', 'honoraires']),

('services_numeriques', 'Prestataire de services et numérique',
 'Conseil, agence, informatique, communication : marge par projet, temps passé, revenus récurrents.',
 '[]',
 '[]',
 '[{"code": "PRJ1", "libelle": "Projet 1", "type": "projet"}, {"code": "INT", "libelle": "Interne", "type": "projet"}]',
 '{"abonnements_logiciels": ["634", "4454", "401"],
   "sous_traitance": ["621", "4454", "401"],
   "materiel_informatique": ["244", "4451", "481"]}',
 array['projets', 'suivi_du_temps', 'facturation_recurrente'],
 array['marge_par_projet', 'taux_de_facturation', 'revenu_recurrent', 'delai_d_encaissement']),

('mobile_money', 'Distributeur de mobile money et transfert d''argent',
 'Points de vente Wave, Orange, MTN, Moov : unités de valeur par opérateur, commissions, contrôle quotidien.',
 '[{"numero": "5521", "libelle": "Unités de valeur Wave", "lettrable": false},
   {"numero": "5522", "libelle": "Unités de valeur Orange Money", "lettrable": false},
   {"numero": "5523", "libelle": "Unités de valeur MTN MoMo", "lettrable": false},
   {"numero": "5524", "libelle": "Unités de valeur Moov Money", "lettrable": false},
   {"numero": "70611", "libelle": "Commissions sur opérations", "lettrable": false}]',
 '[{"code": "UV", "libelle": "Mouvements d''unités de valeur", "type": "banque"}]',
 '[{"code": "PDV1", "libelle": "Point de vente 1", "type": "point_de_vente"}, {"code": "PDV2", "libelle": "Point de vente 2", "type": "point_de_vente"}]',
 '{}',
 array['unites_de_valeur', 'commissions', 'rapprochement_quotidien', 'caisse'],
 array['commissions_par_operateur', 'unites_disponibles', 'ecarts_de_caisse', 'volume_par_point_de_vente']);

-- ===== 0006_declarations.sql =====
-- Declarations fiscales preparees par l'application, avec la trace de leur calcul.

create type statut_declaration as enum ('preparee', 'liquidee', 'deposee');

create table declarations (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  type text not null,
  date_debut date not null,
  date_fin date not null,
  montants jsonb not null,
  statut statut_declaration not null default 'preparee',
  ecriture_id uuid references ecritures (id),
  cree_le timestamptz not null default now(),
  check (date_fin >= date_debut),
  unique (organisation_id, type, date_debut)
);

alter table declarations enable row level security;
create policy declarations_lecture on declarations for select to authenticated using (est_membre(organisation_id));
create policy declarations_gestion on declarations for all to authenticated
  using (a_role(organisation_id, array['proprietaire', 'comptable']::role_membre[]))
  with check (a_role(organisation_id, array['proprietaire', 'comptable']::role_membre[]));

create trigger audit_declarations after insert or update or delete on declarations
for each row execute function tracer_audit();

grant select, insert, update, delete on declarations to authenticated;

-- ===== 0007_robustesse.sql =====
-- Ameliorations tirees des retours d'utilisateurs de QuickBooks et de Sage :
-- role d'auditeur en lecture seule avec acces a la piste d'audit, recherche d'ecritures,
-- ecritures recurrentes avec date de debut et de fin, rapprochement bancaire annulable en bloc,
-- historique complet d'une ecriture, index pour garder des ecrans rapides.

alter type role_membre add value if not exists 'auditeur';

-- La piste d'audit devient lisible par l'auditeur, sans droit d'ecriture nulle part.
drop policy journal_audit_lecture on journal_audit;
create policy journal_audit_lecture on journal_audit for select to authenticated
  using (a_role(organisation_id, array['proprietaire', 'comptable', 'expert_comptable', 'auditeur']::role_membre[]));

alter table organisations add column double_authentification_obligatoire boolean not null default false;

-- Rapidite : les ecrans filtrent presque toujours par organisation, statut et date.
create index ecritures_org_statut_date_idx on ecritures (organisation_id, statut, date_ecriture);
create index ecritures_piece_idx on ecritures (organisation_id, numero_piece);
create index lignes_ecriture_tiers_idx on lignes_ecriture (tiers_id) where tiers_id is not null;

-- ---------------------------------------------------------------------------
-- Recherche : retrouver une ecriture par un mot, un montant, un compte ou une periode
-- ---------------------------------------------------------------------------
create function rechercher_ecritures(
  p_org uuid, p_texte text default null, p_montant bigint default null, p_debut date default null, p_fin date default null
) returns table (ecriture_id uuid, date_ecriture date, journal text, numero_piece text, libelle text, statut statut_ecriture, montant bigint)
language sql stable as $$
  select e.id, e.date_ecriture, j.code, e.numero_piece, e.libelle, e.statut,
         (select coalesce(sum(x.debit), 0)::bigint from lignes_ecriture x where x.ecriture_id = e.id)
  from ecritures e
  join journaux j on j.id = e.journal_id
  where e.organisation_id = p_org
    and (p_debut is null or e.date_ecriture >= p_debut)
    and (p_fin is null or e.date_ecriture <= p_fin)
    and (p_montant is null or exists (
      select 1 from lignes_ecriture l where l.ecriture_id = e.id and (l.debit = p_montant or l.credit = p_montant)))
    and (p_texte is null
      or e.libelle ilike '%' || p_texte || '%'
      or e.numero_piece ilike '%' || p_texte || '%'
      or exists (
        select 1 from lignes_ecriture l
        left join tiers t on t.id = l.tiers_id
        join comptes c on c.id = l.compte_id
        where l.ecriture_id = e.id and (t.nom ilike '%' || p_texte || '%' or c.numero like p_texte || '%')))
  order by e.date_ecriture desc, e.cree_le desc
  limit 200;
$$;

-- Historique complet d'une ecriture : qui a fait quoi, quand, en un seul appel exportable.
create function historique_ecriture(p_ecriture uuid)
returns table (horodatage timestamptz, utilisateur_id uuid, action text, nom_table text, avant jsonb, apres jsonb)
language sql stable as $$
  select a.horodatage, a.utilisateur_id, a.action, a.nom_table, a.avant, a.apres
  from journal_audit a
  where (a.nom_table = 'ecritures' and a.ligne_id = p_ecriture)
     or (a.nom_table = 'lignes_ecriture' and coalesce(a.apres->>'ecriture_id', a.avant->>'ecriture_id') = p_ecriture::text)
  order by a.id;
$$;

-- ---------------------------------------------------------------------------
-- Ecritures recurrentes : loyer, abonnements, amortissements mensuels
-- ---------------------------------------------------------------------------
create table ecritures_recurrentes (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  journal_id uuid not null references journaux (id),
  libelle text not null,
  lignes jsonb not null,                      -- [{compte, debit, credit}]
  jour_du_mois int not null default 1 check (jour_du_mois between 1 and 28),
  date_debut date not null,
  date_fin date,
  derniere_generation date,
  actif boolean not null default true,
  check (date_fin is null or date_fin >= date_debut)
);

-- ---------------------------------------------------------------------------
-- Rapprochement bancaire, annulable en entier
-- ---------------------------------------------------------------------------
create type statut_rapprochement as enum ('ouvert', 'valide', 'annule');

create table rapprochements (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  compte_id uuid not null references comptes (id),
  date_fin date not null,
  solde_releve bigint not null,
  ecart bigint not null default 0,
  statut statut_rapprochement not null default 'ouvert',
  cree_par uuid references auth.users (id) default auth.uid(),
  cree_le timestamptz not null default now()
);

create table transactions_bancaires (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  compte_id uuid not null references comptes (id),
  date_operation date not null,
  libelle text not null,
  montant bigint not null check (montant <> 0),   -- positif : encaissement, negatif : decaissement
  reference text,
  empreinte text not null,
  rapprochement_id uuid references rapprochements (id) on delete set null,
  ligne_ecriture_id uuid references lignes_ecriture (id) on delete set null,
  unique (organisation_id, empreinte)
);

alter table lignes_ecriture add column rapprochement_id uuid references rapprochements (id) on delete set null;

-- Une ligne validee reste figee, sauf pour ses marques de pointage (lettrage et rapprochement).
create or replace function lignes_ecriture_garde() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  e ecritures%rowtype;
  cible uuid;
begin
  cible := case when tg_op = 'DELETE' then old.ecriture_id else new.ecriture_id end;
  select * into e from ecritures where id = cible;
  if not found then
    return old;
  end if;
  if e.statut = 'validee' then
    if tg_op = 'UPDATE'
       and (to_jsonb(new) - 'lettrage' - 'rapprochement_id') = (to_jsonb(old) - 'lettrage' - 'rapprochement_id') then
      return new;
    end if;
    raise exception 'Ecriture validee : ses lignes ne peuvent plus changer';
  end if;
  if tg_op <> 'DELETE' then
    if new.organisation_id <> e.organisation_id then
      raise exception 'La ligne et son ecriture doivent appartenir a la meme organisation';
    end if;
    if not exists (select 1 from comptes c where c.id = new.compte_id and c.organisation_id = e.organisation_id and c.actif) then
      raise exception 'Compte inconnu ou inactif pour cette organisation';
    end if;
    return new;
  end if;
  return old;
end;
$$;

-- ---------------------------------------------------------------------------
-- Securite
-- ---------------------------------------------------------------------------
alter table ecritures_recurrentes enable row level security;
alter table rapprochements enable row level security;
alter table transactions_bancaires enable row level security;

do $$
declare t text;
begin
  foreach t in array array['ecritures_recurrentes', 'rapprochements', 'transactions_bancaires'] loop
    execute format('create policy %I on %I for select to authenticated using (est_membre(organisation_id))', t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[]))',
      t || '_gestion', t);
    execute format('grant select, insert, update, delete on %I to authenticated', t);
  end loop;
end $$;

create trigger audit_rapprochements after insert or update or delete on rapprochements for each row execute function tracer_audit();
create trigger audit_recurrentes after insert or update or delete on ecritures_recurrentes for each row execute function tracer_audit();

grant execute on function rechercher_ecritures(uuid, text, bigint, date, date) to authenticated;
grant execute on function historique_ecriture(uuid) to authenticated;

-- ===== 0008_ventes_immobilisations_cloture.sql =====
-- Ventes (factures clients, avoirs, encaissements), immobilisations et dotations.

create type statut_facture as enum ('brouillon', 'emise', 'payee');

-- Numerotation sans trou : le compteur avance dans la meme transaction que la facture.
create table compteurs (
  organisation_id uuid not null references organisations (id) on delete cascade,
  cle text not null,
  valeur int not null default 0,
  primary key (organisation_id, cle)
);

create function prochain_numero(p_org uuid, p_cle text) returns int
language sql as $$
  insert into compteurs (organisation_id, cle, valeur) values (p_org, p_cle, 1)
  on conflict (organisation_id, cle) do update set valeur = compteurs.valeur + 1
  returning valeur;
$$;

create table factures (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  tiers_id uuid not null references tiers (id),
  numero text,
  est_avoir boolean not null default false,
  facture_origine_id uuid references factures (id),
  date_facture date not null,
  echeance date not null,
  statut statut_facture not null default 'brouillon',
  total_ht bigint not null default 0,
  total_tva bigint not null default 0,
  total_ttc bigint not null default 0,
  montant_regle bigint not null default 0,
  numero_fne text,
  reponse_fne jsonb,
  ecriture_id uuid references ecritures (id),
  cree_le timestamptz not null default now(),
  unique (organisation_id, numero)
);
create index factures_tiers_idx on factures (organisation_id, tiers_id, statut);

create table lignes_facture (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  facture_id uuid not null references factures (id) on delete cascade,
  designation text not null,
  quantite numeric(14, 3) not null check (quantite > 0),
  prix_unitaire bigint not null check (prix_unitaire >= 0),
  taux_tva numeric(5, 4) not null check (taux_tva >= 0),
  compte_produit text not null,
  montant_ht bigint not null,
  montant_tva bigint not null
);

create table reglements (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  facture_id uuid not null references factures (id),
  date_reglement date not null,
  montant bigint not null check (montant > 0),
  mode text not null,
  ecriture_id uuid references ecritures (id),
  cree_le timestamptz not null default now()
);

-- Une facture emise ne se modifie plus : elle se corrige par un avoir.
create function factures_garde() returns trigger
language plpgsql as $$
begin
  if tg_op = 'DELETE' then
    if old.statut <> 'brouillon' then
      raise exception 'Facture emise : suppression interdite, etablir un avoir';
    end if;
    return old;
  end if;
  if old.statut <> 'brouillon'
     and (to_jsonb(new) - 'statut' - 'montant_regle') <> (to_jsonb(old) - 'statut' - 'montant_regle') then
    raise exception 'Facture emise : modification interdite, etablir un avoir';
  end if;
  return new;
end;
$$;
create trigger factures_garde before update or delete on factures for each row execute function factures_garde();

create function lignes_facture_garde() returns trigger
language plpgsql as $$
declare s statut_facture;
begin
  if tg_op = 'DELETE' then
    select statut into s from factures where id = old.facture_id;
  else
    select statut into s from factures where id = new.facture_id;
  end if;
  if found and s <> 'brouillon' then
    raise exception 'Facture emise : ses lignes ne peuvent plus changer';
  end if;
  if tg_op = 'DELETE' then
    return old;
  end if;
  return new;
end;
$$;
create trigger lignes_facture_garde before insert or update or delete on lignes_facture for each row execute function lignes_facture_garde();

-- Immobilisations et plan d'amortissement lineaire mensuel.
create table immobilisations (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  libelle text not null,
  compte_immobilisation text not null,
  compte_amortissement text not null,
  compte_dotation text not null default '681',
  valeur_origine bigint not null check (valeur_origine > 0),
  date_mise_en_service date not null,
  duree_mois int not null check (duree_mois > 0),
  sortie_le date
);

create table dotations (
  immobilisation_id uuid not null references immobilisations (id) on delete cascade,
  organisation_id uuid not null references organisations (id) on delete cascade,
  mois date not null,
  montant bigint not null,
  ecriture_id uuid references ecritures (id),
  primary key (immobilisation_id, mois)
);

do $$
declare t text;
begin
  foreach t in array array['compteurs', 'factures', 'lignes_facture', 'reglements', 'immobilisations', 'dotations'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy %I on %I for select to authenticated using (est_membre(organisation_id))', t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[]))',
      t || '_gestion', t);
    execute format('grant select, insert, update, delete on %I to authenticated', t);
  end loop;
end $$;

create trigger audit_factures after insert or update or delete on factures for each row execute function tracer_audit();
create trigger audit_reglements after insert or update or delete on reglements for each row execute function tracer_audit();
create trigger audit_immobilisations after insert or update or delete on immobilisations for each row execute function tracer_audit();

grant execute on function prochain_numero(uuid, text) to authenticated;

-- ===== 0009_modeles_declarations.sql =====
-- Modeles officiels de declaration, par pays. Chaque declaration produite par l'application
-- suit les rubriques et les lignes du formulaire de l'administration concernee.
-- Un nouveau pays ou une nouvelle version de formulaire s'ajoute par une ligne de donnees.

create table modeles_declarations (
  id uuid primary key default gen_random_uuid(),
  pays text not null,
  type text not null,
  administration text not null,
  libelle text not null,
  version text not null,
  date_debut date not null,
  date_fin date,
  source text not null,
  -- [{code, libelle, rubrique, mode: 'calcule' | 'saisie' | 'formule', cle?: nom de la valeur calculee}]
  lignes jsonb not null,
  unique (pays, type, version)
);

alter table modeles_declarations enable row level security;
create policy modeles_declarations_lecture on modeles_declarations for select to authenticated using (true);
grant select on modeles_declarations to authenticated;

-- Declaration de TVA, Cote d'Ivoire. Lignes reprises du guide utilisateur du portail e-impots de la DGI.
-- Le guide porte un copyright de 2016 : la version en vigueur est a confirmer sur le portail avant tout depot.
insert into modeles_declarations (pays, type, administration, libelle, version, date_debut, source, lignes) values
('CI', 'TVA', 'DGI', 'Taxe sur la valeur ajoutée', 'guide-e-impots', date '2016-01-01',
 'https://e-impots.gouv.ci/guide/guide-utilisateur-connecte.pdf',
 '[
  {"code": "1.1", "rubrique": "Chiffre d''affaires", "libelle": "Chiffre d''affaires total HT", "mode": "calcule", "cle": "ca_total"},
  {"code": "1.2", "rubrique": "Chiffre d''affaires", "libelle": "Exportations", "mode": "saisie"},
  {"code": "1.3", "rubrique": "Chiffre d''affaires", "libelle": "Opérations exonérées légales", "mode": "saisie"},
  {"code": "1.4", "rubrique": "Chiffre d''affaires", "libelle": "Opérations exonérées conventionnelles", "mode": "saisie"},
  {"code": "1.5", "rubrique": "Chiffre d''affaires", "libelle": "Autres opérations non taxables", "mode": "calcule", "cle": "ca_non_taxable"},
  {"code": "1.6", "rubrique": "Chiffre d''affaires", "libelle": "Différence", "mode": "formule", "cle": "ca_difference"},
  {"code": "1.7", "rubrique": "Chiffre d''affaires", "libelle": "Livraisons à soi même taxables", "mode": "saisie"},
  {"code": "1.8", "rubrique": "Chiffre d''affaires", "libelle": "Chiffre d''affaires taxable HT", "mode": "formule", "cle": "ca_taxable"},
  {"code": "2.1", "rubrique": "Liquidation de la taxe", "libelle": "Chiffre d''affaires taxable HT (taux 18%)", "mode": "calcule", "cle": "base_18"},
  {"code": "2.2", "rubrique": "Liquidation de la taxe", "libelle": "Chiffre d''affaires taxable HT (taux 9%)", "mode": "saisie"},
  {"code": "2.3", "rubrique": "Liquidation de la taxe", "libelle": "Chiffre d''affaires taxable HT (taux 21.31%)", "mode": "saisie"},
  {"code": "2.4", "rubrique": "Liquidation de la taxe", "libelle": "Montant de la Taxe", "mode": "calcule", "cle": "taxe_18"},
  {"code": "2.5", "rubrique": "Liquidation de la taxe", "libelle": "Montant de la Taxe", "mode": "saisie"},
  {"code": "2.6", "rubrique": "Liquidation de la taxe", "libelle": "Montant de la Taxe", "mode": "saisie"},
  {"code": "3.1", "rubrique": "Liquidation de la taxe", "libelle": "Régularisation TVA antérieurement déduite à reverser", "mode": "saisie"},
  {"code": "4.1", "rubrique": "Liquidation de la taxe", "libelle": "Total TVA brute", "mode": "formule", "cle": "tva_brute"},
  {"code": "5.1", "rubrique": "Déductions et solde", "libelle": "Taxes déductibles du mois", "mode": "calcule", "cle": "deductible"},
  {"code": "5.2", "rubrique": "Déductions et solde", "libelle": "Crédit reporté du mois précédent", "mode": "calcule", "cle": "credit_anterieur"},
  {"code": "5.3", "rubrique": "Déductions et solde", "libelle": "Total déduction", "mode": "formule", "cle": "total_deduction"},
  {"code": "6.1", "rubrique": "Déductions et solde", "libelle": "TVA nette à payer", "mode": "formule", "cle": "a_payer"},
  {"code": "6.2", "rubrique": "Déductions et solde", "libelle": "Crédit à reporter", "mode": "formule", "cle": "credit_a_reporter"},
  {"code": "6.3", "rubrique": "Déductions et solde", "libelle": "Crédit demandé en remboursement", "mode": "saisie"}
 ]'),

-- Impots sur les traitements et salaires : structure des rubriques seulement, en attendant le module de paie.
('CI', 'ITS', 'DGI', 'Impôts sur les traitements et salaires', 'guide-e-impots', date '2016-01-01',
 'https://e-impots.gouv.ci/guide/guide-utilisateur-connecte.pdf',
 '[
  {"code": "1", "rubrique": "Rémunérations et avantages", "libelle": "Rémunérations versées, avantages en nature, montant total brut, revenu net imposable (lignes 1.1 à 1.10)", "mode": "saisie"},
  {"code": "2", "rubrique": "Impôt sur salaire, contribution nationale et IGR", "libelle": "Bases et montants (lignes 2.1 à 2.6)", "mode": "saisie"},
  {"code": "6", "rubrique": "Total des retenues aux salariés", "libelle": "Total des retenues (ligne 6.1)", "mode": "saisie"},
  {"code": "7", "rubrique": "Contributions pour le personnel local et expatrié", "libelle": "Contributions employeur (lignes 7.1 à 7.11)", "mode": "saisie"},
  {"code": "8", "rubrique": "Contribution nationale sur l''ensemble du personnel", "libelle": "Lignes 8.1 à 8.3", "mode": "saisie"},
  {"code": "9", "rubrique": "Total des contributions", "libelle": "Ligne 9.1", "mode": "saisie"},
  {"code": "11", "rubrique": "Régularisation", "libelle": "Ligne 11.1", "mode": "saisie"},
  {"code": "12", "rubrique": "Montant total de l''ITS à payer", "libelle": "Ligne 12.1", "mode": "saisie"}
 ]');

-- ===== 0010_audit.sql =====
-- Niveau professionnel : preuve d'integrite des ecritures et notes de revision.
-- Chaque ecriture validee recoit un sceau calcule a partir de son contenu et du sceau de la precedente.
-- Modifier ou supprimer une ecriture apres coup, meme en accedant directement a la base, casse la chaine
-- et la verification le montre.

alter table ecritures add column rang bigint;
alter table ecritures add column sceau text;
alter table ecritures add column sceau_precedent text;
create unique index ecritures_rang_idx on ecritures (organisation_id, rang) where rang is not null;

create function contenu_scelle(p_ecriture uuid) returns text
language sql stable as $$
  select e.organisation_id::text || '|' || e.rang::text || '|' || e.date_ecriture::text || '|' || e.journal_id::text || '|'
         || coalesce(e.numero_piece, '') || '|' || e.libelle || '|'
         || coalesce((select string_agg(c.numero || ':' || l.debit::text || ':' || l.credit::text, ';' order by c.numero, l.debit, l.credit, l.id)
                      from lignes_ecriture l join comptes c on c.id = l.compte_id where l.ecriture_id = e.id), '')
  from ecritures e where e.id = p_ecriture;
$$;

create or replace function ecritures_avant_ecriture() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  p periodes%rowtype;
  total_debit bigint;
  total_credit bigint;
  nb_lignes int;
  dernier record;
  contenu text;
begin
  if tg_op = 'UPDATE' and old.statut = 'validee' then
    raise exception 'Ecriture validee : modification interdite, utiliser une contre-passation';
  end if;

  select * into p from periodes
  where organisation_id = new.organisation_id
    and new.date_ecriture between date_debut and date_fin;
  if not found then
    raise exception 'Aucune periode comptable pour la date %', new.date_ecriture;
  end if;
  if p.statut = 'cloturee' then
    raise exception 'Periode cloturee : aucune ecriture possible au %', new.date_ecriture;
  end if;
  new.periode_id := p.id;

  if tg_op = 'INSERT' and new.statut = 'validee' then
    raise exception 'Une ecriture se cree en brouillon, puis se valide';
  end if;

  if tg_op = 'UPDATE' and new.statut = 'validee' then
    select coalesce(sum(debit), 0), coalesce(sum(credit), 0), count(*)
      into total_debit, total_credit, nb_lignes
    from lignes_ecriture where ecriture_id = new.id;
    if nb_lignes < 2 then
      raise exception 'Une ecriture comporte au moins deux lignes';
    end if;
    if total_debit <> total_credit then
      raise exception 'Ecriture desequilibree : debit % et credit %', total_debit, total_credit;
    end if;
    new.validee_le := now();
    new.validee_par := auth.uid();

    -- Scellement : une seule validation a la fois par organisation, pour une chaine sans trou.
    perform pg_advisory_xact_lock(hashtext(new.organisation_id::text));
    select rang, sceau into dernier from ecritures
    where organisation_id = new.organisation_id and rang is not null order by rang desc limit 1;
    new.rang := coalesce(dernier.rang, 0) + 1;
    new.sceau_precedent := coalesce(dernier.sceau, '');
    contenu := new.organisation_id::text || '|' || new.rang::text || '|' || new.date_ecriture::text || '|' || new.journal_id::text || '|'
               || coalesce(new.numero_piece, '') || '|' || new.libelle || '|'
               || coalesce((select string_agg(c.numero || ':' || l.debit::text || ':' || l.credit::text, ';' order by c.numero, l.debit, l.credit, l.id)
                            from lignes_ecriture l join comptes c on c.id = l.compte_id where l.ecriture_id = new.id), '');
    new.sceau := encode(sha256(convert_to(new.sceau_precedent || contenu, 'UTF8')), 'hex');
  end if;
  return new;
end;
$$;

-- Verification de la chaine : recalcule chaque sceau et signale la premiere rupture.
create function verifier_chaine(p_org uuid)
returns table (ecritures_scellees bigint, intacte boolean, rang_rupture bigint, ecriture_rupture uuid, motif text)
language plpgsql stable as $$
declare
  e record;
  attendu bigint := 1;
  precedent text := '';
  n bigint := 0;
begin
  for e in select id, rang, sceau, sceau_precedent from ecritures where organisation_id = p_org and rang is not null order by rang loop
    n := n + 1;
    if e.rang <> attendu then
      return query select n, false, attendu, e.id, 'Ecriture manquante dans la chaine'::text; return;
    end if;
    if e.sceau_precedent <> precedent then
      return query select n, false, e.rang, e.id, 'Le lien avec l''ecriture precedente est rompu'::text; return;
    end if;
    if e.sceau <> encode(sha256(convert_to(e.sceau_precedent || contenu_scelle(e.id), 'UTF8')), 'hex') then
      return query select n, false, e.rang, e.id, 'Le contenu de l''ecriture a change depuis sa validation'::text; return;
    end if;
    precedent := e.sceau;
    attendu := attendu + 1;
  end loop;
  return query select n, true, null::bigint, null::uuid, null::text;
end;
$$;

-- Notes de revision : l'auditeur ou l'expert-comptable commente une ecriture sans pouvoir la modifier.
create table notes_revision (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  ecriture_id uuid references ecritures (id) on delete cascade,
  auteur uuid not null references auth.users (id) default auth.uid(),
  texte text not null,
  resolue boolean not null default false,
  reponse text,
  cree_le timestamptz not null default now()
);
alter table notes_revision enable row level security;
create policy notes_revision_lecture on notes_revision for select to authenticated using (est_membre(organisation_id));
create policy notes_revision_ecriture on notes_revision for insert to authenticated
  with check (a_role(organisation_id, array['proprietaire', 'comptable', 'expert_comptable', 'auditeur']::role_membre[]));
create policy notes_revision_suivi on notes_revision for update to authenticated
  using (a_role(organisation_id, array['proprietaire', 'comptable', 'expert_comptable', 'auditeur']::role_membre[]));
create trigger audit_notes_revision after insert or update or delete on notes_revision for each row execute function tracer_audit();

grant select, insert, update on notes_revision to authenticated;
grant execute on function verifier_chaine(uuid) to authenticated;
grant execute on function contenu_scelle(uuid) to authenticated;

-- ===== 0011_separation_des_taches.sql =====
-- Separation des taches : celui qui saisit n'est pas celui qui valide, et la cloture releve d'un responsable.
-- La regle s'active par organisation : une petite structure avec une seule personne ne peut pas l'appliquer,
-- un cabinet ou une entreprise auditee doit l'appliquer.

alter table organisations add column separation_des_taches boolean not null default false;

-- Validation : refusee a l'auteur d'une ecriture saisie a la main ou proposee par la lecture automatique.
-- Les ecritures produites par un module (dotations, a-nouveaux, paie, stocks) sont creees et validees
-- dans la meme operation par le traitement lui-meme : elles sont exemptees et restent tracees.
create function ecritures_separation() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if new.statut = 'validee' and old.statut = 'brouillon' and new.origine <> 'module'
     and auth.uid() is not null and old.cree_par = auth.uid()
     and (select separation_des_taches from organisations where id = new.organisation_id) then
    raise exception 'Separation des taches : une ecriture se valide par une autre personne que celle qui l''a saisie';
  end if;
  return new;
end;
$$;
create trigger ecritures_separation before update on ecritures for each row execute function ecritures_separation();

-- L'exemption des ecritures de module ne doit pas devenir un contournement :
-- l'origine d'une ecriture est fixee a sa creation et ne change plus.
create function ecritures_origine_garde() returns trigger
language plpgsql as $$
begin
  if new.origine <> old.origine then
    raise exception 'L''origine d''une ecriture ne se modifie pas';
  end if;
  return new;
end;
$$;
create trigger ecritures_origine_garde before update on ecritures for each row execute function ecritures_origine_garde();

-- Cloture et reouverture : reservees au proprietaire et a l'expert-comptable quand la separation est active.
create function cloture_separation() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if new.statut <> old.statut and auth.uid() is not null
     and (select separation_des_taches from organisations where id = new.organisation_id)
     and not a_role(new.organisation_id, array['proprietaire', 'expert_comptable']::role_membre[]) then
    raise exception 'Separation des taches : la cloture et la reouverture relevent du proprietaire ou de l''expert-comptable';
  end if;
  return new;
end;
$$;
create trigger exercices_separation before update of statut on exercices for each row execute function cloture_separation();
create trigger periodes_separation before update of statut on periodes for each row execute function cloture_separation();

-- Activer ou desactiver la regle est une decision du proprietaire, tracee dans la piste d'audit.
create function organisations_separation_garde() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if new.separation_des_taches is distinct from old.separation_des_taches then
    if auth.uid() is not null and not a_role(new.id, array['proprietaire']::role_membre[]) then
      raise exception 'Seul le proprietaire active ou desactive la separation des taches';
    end if;
    insert into journal_audit (organisation_id, utilisateur_id, action, nom_table, ligne_id, avant, apres)
    values (new.id, auth.uid(), 'UPDATE', 'organisations', new.id,
            jsonb_build_object('separation_des_taches', old.separation_des_taches),
            jsonb_build_object('separation_des_taches', new.separation_des_taches));
  end if;
  return new;
end;
$$;
create trigger organisations_separation_garde before update on organisations for each row execute function organisations_separation_garde();

-- Constat pour l'auditeur, que la regle soit active ou non : qui a valide ses propres saisies.
create view conflits_de_taches with (security_invoker = true) as
select e.organisation_id, e.id as ecriture_id, e.date_ecriture, e.libelle, e.rang, e.cree_par as utilisateur_id, e.validee_le,
       (select coalesce(sum(l.debit), 0) from lignes_ecriture l where l.ecriture_id = e.id) as montant
from ecritures e
where e.statut = 'validee' and e.origine <> 'module' and e.cree_par is not null and e.cree_par = e.validee_par;

grant select on conflits_de_taches to authenticated;

-- ===== 0012_stocks.sql =====
-- Stocks et inventaire.
-- Valorisation au cout moyen pondere. Chaque mouvement est definitif : une erreur se corrige par un mouvement inverse.
-- La comptabilite suit la methode de l'inventaire intermittent du SYSCOHADA : les achats restent en charges
-- et la variation de stock est constatee en fin de periode (comptes 603 pour les achats, 73 pour la production).

create type type_mouvement_stock as enum ('entree', 'sortie', 'ajustement');
create type statut_inventaire as enum ('en_cours', 'valide');

create table articles (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  code text not null,
  libelle text not null,
  unite text not null default 'unite',
  compte_stock text not null default '31',
  compte_variation text not null default '6031',
  quantite numeric(18, 3) not null default 0 check (quantite >= 0),
  valeur bigint not null default 0 check (valeur >= 0),
  seuil_alerte numeric(18, 3),
  actif boolean not null default true,
  unique (organisation_id, code)
);

create table mouvements_stock (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  article_id uuid not null references articles (id),
  date_mouvement date not null,
  type type_mouvement_stock not null,
  quantite numeric(18, 3) not null check (quantite <> 0),   -- positive en entree, negative en sortie
  valeur bigint not null,                                   -- meme signe que la quantite
  reference text,
  inventaire_id uuid,
  cree_par uuid references auth.users (id) default auth.uid(),
  cree_le timestamptz not null default now()
);
create index mouvements_stock_article_idx on mouvements_stock (article_id, date_mouvement);

create table inventaires (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  date_inventaire date not null,
  libelle text not null,
  statut statut_inventaire not null default 'en_cours',
  valide_par uuid references auth.users (id),
  valide_le timestamptz
);
alter table mouvements_stock add foreign key (inventaire_id) references inventaires (id);

create table lignes_inventaire (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  inventaire_id uuid not null references inventaires (id) on delete cascade,
  article_id uuid not null references articles (id),
  quantite_theorique numeric(18, 3) not null,
  quantite_comptee numeric(18, 3) check (quantite_comptee >= 0),
  unique (inventaire_id, article_id)
);

-- Variations de stock deja comptabilisees, pour ne jamais passer deux fois la meme date.
create table variations_stock (
  organisation_id uuid not null references organisations (id) on delete cascade,
  date_arrete date not null,
  ecriture_id uuid references ecritures (id),
  primary key (organisation_id, date_arrete)
);

-- Le stock d'un article ne change que par un mouvement : les colonnes quantite et valeur ne sont pas
-- ouvertes en ecriture, et la table des mouvements n'accepte que la fonction mouvementer_stock.
create function articles_garde() returns trigger
language plpgsql as $$
begin
  if tg_op = 'INSERT' and (new.quantite <> 0 or new.valeur <> 0) then
    raise exception 'Un article se cree a zero : le stock initial entre par un mouvement';
  end if;
  if tg_op = 'DELETE' and exists (select 1 from mouvements_stock where article_id = old.id) then
    raise exception 'Un article mouvemente ne se supprime pas : le desactiver';
  end if;
  return coalesce(new, old);
end;
$$;
create trigger articles_garde before insert or delete on articles for each row execute function articles_garde();

create function mouvements_stock_garde() returns trigger
language plpgsql as $$
begin
  raise exception 'Un mouvement de stock est definitif : corriger par un mouvement inverse';
end;
$$;
create trigger mouvements_stock_garde before update or delete on mouvements_stock for each row execute function mouvements_stock_garde();

-- Enregistre un mouvement et met a jour le cout moyen pondere.
-- Entree : quantite positive et cout unitaire obligatoires. Sortie : quantite positive, valorisee au cout moyen.
-- Ajustement : quantite positive ou negative, valorisee au cout moyen (ou au cout fourni si le stock est vide).
create function mouvementer_stock(
  p_article uuid, p_date date, p_type type_mouvement_stock, p_quantite numeric,
  p_cout_unitaire bigint default null, p_reference text default null, p_inventaire uuid default null
) returns uuid
language plpgsql security definer set search_path = public as $$
declare
  a articles%rowtype;
  q numeric(18, 3);
  v bigint;
  m uuid;
begin
  select * into a from articles where id = p_article for update;
  if not found then
    raise exception 'Article introuvable';
  end if;
  if auth.uid() is not null and not a_role(a.organisation_id, array['proprietaire', 'comptable', 'collaborateur']::role_membre[]) then
    raise exception 'Droits insuffisants pour mouvementer le stock';
  end if;
  if exists (select 1 from mouvements_stock where article_id = p_article and date_mouvement > p_date) then
    raise exception 'Un mouvement plus recent existe deja pour cet article : le cout moyen ne se recalcule pas en arriere';
  end if;
  if exists (select 1 from periodes where organisation_id = a.organisation_id and p_date between date_debut and date_fin and statut = 'cloturee') then
    raise exception 'Periode cloturee : aucun mouvement de stock possible au %', p_date;
  end if;

  if p_type = 'entree' then
    if p_quantite <= 0 or p_cout_unitaire is null or p_cout_unitaire < 0 then
      raise exception 'Une entree demande une quantite positive et un cout unitaire';
    end if;
    q := p_quantite;
    v := round(p_quantite * p_cout_unitaire);
  else
    q := case when p_type = 'sortie' then -p_quantite else p_quantite end;
    if p_type = 'sortie' and p_quantite <= 0 then
      raise exception 'Une sortie demande une quantite positive';
    end if;
    if a.quantite + q < 0 then
      raise exception 'Stock insuffisant pour % : % disponible', a.libelle, a.quantite;
    end if;
    if q < 0 then
      -- Le dernier article sorti emporte le reste de la valeur : aucun reliquat d'arrondi ne traine.
      v := case when a.quantite + q = 0 then -a.valeur else -round(-q * a.valeur / a.quantite) end;
    elsif a.quantite > 0 then
      v := round(q * a.valeur / a.quantite);
    elsif p_cout_unitaire is not null then
      v := round(q * p_cout_unitaire);
    else
      raise exception 'Stock vide : un ajustement positif demande un cout unitaire';
    end if;
  end if;

  insert into mouvements_stock (organisation_id, article_id, date_mouvement, type, quantite, valeur, reference, inventaire_id)
  values (a.organisation_id, p_article, p_date, p_type, q, v, p_reference, p_inventaire) returning id into m;
  update articles set quantite = quantite + q, valeur = valeur + v where id = p_article;
  return m;
end;
$$;

-- Ouvre un inventaire : fige les quantites theoriques de tous les articles actifs.
create function ouvrir_inventaire(p_org uuid, p_date date, p_libelle text default null) returns uuid
language plpgsql as $$
declare inv uuid;
begin
  if exists (select 1 from inventaires where organisation_id = p_org and statut = 'en_cours') then
    raise exception 'Un inventaire est deja en cours';
  end if;
  insert into inventaires (organisation_id, date_inventaire, libelle)
  values (p_org, p_date, coalesce(p_libelle, 'Inventaire du ' || to_char(p_date, 'DD/MM/YYYY'))) returning id into inv;
  insert into lignes_inventaire (organisation_id, inventaire_id, article_id, quantite_theorique)
  select p_org, inv, id, quantite from articles where organisation_id = p_org and actif;
  return inv;
end;
$$;

-- Valide l'inventaire : chaque ecart devient un mouvement d'ajustement. Tout article doit avoir ete compte.
create function valider_inventaire(p_inventaire uuid) returns int
language plpgsql as $$
declare
  inv inventaires%rowtype;
  l record;
  n int := 0;
begin
  select * into inv from inventaires where id = p_inventaire for update;
  if not found or inv.statut <> 'en_cours' then
    raise exception 'Inventaire introuvable ou deja valide';
  end if;
  if exists (select 1 from lignes_inventaire where inventaire_id = p_inventaire and quantite_comptee is null) then
    raise exception 'Inventaire incomplet : des articles ne sont pas comptes';
  end if;
  for l in select li.article_id, li.quantite_comptee, a.quantite as en_stock
           from lignes_inventaire li join articles a on a.id = li.article_id
           where li.inventaire_id = p_inventaire and li.quantite_comptee <> a.quantite loop
    perform mouvementer_stock(l.article_id, inv.date_inventaire, 'ajustement', l.quantite_comptee - l.en_stock,
                              null, 'Écart d''inventaire', p_inventaire);
    n := n + 1;
  end loop;
  update inventaires set statut = 'valide', valide_par = auth.uid(), valide_le = now() where id = p_inventaire;
  return n;
end;
$$;

create function inventaires_garde() returns trigger
language plpgsql as $$
begin
  if tg_table_name = 'inventaires' then
    if old.statut = 'valide' then
      raise exception 'Un inventaire valide ne se modifie pas';
    end if;
    return coalesce(new, old);
  end if;
  if (select statut from inventaires where id = coalesce(new.inventaire_id, old.inventaire_id)) = 'valide' then
    raise exception 'Un inventaire valide ne se modifie pas';
  end if;
  if tg_op = 'UPDATE' and new.quantite_theorique <> old.quantite_theorique then
    raise exception 'La quantite theorique est figee a l''ouverture de l''inventaire';
  end if;
  return coalesce(new, old);
end;
$$;
create trigger inventaires_garde before update or delete on inventaires for each row execute function inventaires_garde();
create trigger lignes_inventaire_garde before update or delete on lignes_inventaire for each row execute function inventaires_garde();

-- Valeur du stock a une date, par compte de stock.
create function valeur_stock(p_org uuid, p_date date)
returns table (compte_stock text, compte_variation text, valeur bigint)
language sql stable as $$
  select a.compte_stock, a.compte_variation, coalesce(sum(m.valeur), 0)::bigint
  from articles a left join mouvements_stock m on m.article_id = a.id and m.date_mouvement <= p_date
  where a.organisation_id = p_org
  group by a.compte_stock, a.compte_variation;
$$;

do $$
declare t text;
begin
  foreach t in array array['articles', 'mouvements_stock', 'inventaires', 'lignes_inventaire', 'variations_stock'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy %I on %I for select to authenticated using (est_membre(organisation_id))', t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''collaborateur'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''collaborateur'']::role_membre[]))',
      t || '_gestion', t);
    execute format('grant select on %I to authenticated', t);
  end loop;
end $$;

grant insert (organisation_id, code, libelle, unite, compte_stock, compte_variation, seuil_alerte, actif) on articles to authenticated;
grant update (code, libelle, unite, compte_stock, compte_variation, seuil_alerte, actif) on articles to authenticated;
grant delete on articles to authenticated;
grant insert, update, delete on inventaires, lignes_inventaire to authenticated;
grant insert on variations_stock to authenticated;

create trigger audit_articles after insert or update or delete on articles for each row execute function tracer_audit();
create trigger audit_mouvements_stock after insert on mouvements_stock for each row execute function tracer_audit();
create trigger audit_inventaires after insert or update or delete on inventaires for each row execute function tracer_audit();

grant execute on function mouvementer_stock(uuid, date, type_mouvement_stock, numeric, bigint, text, uuid) to authenticated;
grant execute on function ouvrir_inventaire(uuid, date, text) to authenticated;
grant execute on function valider_inventaire(uuid) to authenticated;
grant execute on function valeur_stock(uuid, date) to authenticated;

-- ===== 0013_paie.sql =====
-- Paie : salaries, bulletins, ITS, CNPS, CMU et taxes sur salaires a la charge de l'employeur.
-- Aucun taux n'est ecrit dans le code : tout vient de la table regles_fiscales, datee.
-- Sources consultees en novembre 2026 (publications DGI et CNPS reprises par plusieurs guides de paie).
-- A CONFIRMER par un expert-comptable : plafond des prestations familiales et des accidents du travail
-- (75 000 ou 70 000 selon les sources), repartition de la CMU, taux de la contribution employeur.

insert into regles_fiscales (pays, impot, code, parametres, date_debut, reference_legale) values
('CI', 'ITS', 'bareme_mensuel',
 '{"tranches": [{"jusqu_a": 75000, "taux": 0}, {"jusqu_a": 240000, "taux": 0.16}, {"jusqu_a": 800000, "taux": 0.21},
                {"jusqu_a": 2400000, "taux": 0.24}, {"jusqu_a": 8000000, "taux": 0.28}, {"jusqu_a": null, "taux": 0.32}]}',
 date '2024-01-01', 'CGI art. 119 bis, reforme de l''ITS (annexe fiscale 2024). A confirmer.'),
('CI', 'ITS', 'reduction_charges_famille',
 '{"par_demi_part": 5500, "parts_max": 5}',
 date '2024-01-01', 'CGI art. 120 : reduction d''impot pour charges de famille. A confirmer.'),
('CI', 'CNPS', 'retraite',
 '{"taux_salarie": 0.063, "taux_employeur": 0.077, "plafond": 3375000}',
 date '2023-01-01', 'CNPS : 14 % dont 6,3 % salarie, plafond 45 fois le SMIG. A confirmer.'),
('CI', 'CNPS', 'prestations_familiales',
 '{"taux_employeur": 0.05, "plafond": 75000}',
 date '2023-01-01', 'CNPS. Plafond a confirmer (75 000 ou 70 000 selon les sources).'),
('CI', 'CNPS', 'maternite',
 '{"taux_employeur": 0.0075, "plafond": 75000}',
 date '2023-01-01', 'CNPS. Plafond a confirmer.'),
('CI', 'CNPS', 'accidents_du_travail',
 '{"taux_min": 0.02, "taux_max": 0.05, "plafond": 75000}',
 date '2023-01-01', 'CNPS : taux notifie a chaque employeur selon son activite. Plafond a confirmer.'),
('CI', 'CMU', 'cotisation',
 '{"par_personne_salarie": 500, "par_personne_employeur": 500}',
 date '2019-07-01', 'Couverture maladie universelle : 1 000 F par personne couverte, partages. A confirmer.'),
('CI', 'TAXES_SALAIRES', 'employeur',
 '{"contribution_local": 0.012, "contribution_expatrie": 0.104, "apprentissage": 0.004, "formation_continue": 0.012}',
 date '2024-01-01', 'CGI art. 134 a 146 et FDFP : 2,8 % au total pour le personnel local, 12 % pour le personnel expatrie. A confirmer.');

alter table organisations add column taux_accident_travail numeric(5, 4) not null default 0.02
  check (taux_accident_travail between 0 and 0.2);

-- Compte utilise par la paie et absent du plan de base.
insert into modeles_comptes (referentiel, numero, libelle) values
  ('SYSCOHADA', '663', 'Indemnités forfaitaires versées au personnel')
on conflict do nothing;
insert into comptes (organisation_id, numero, libelle)
select o.id, m.numero, m.libelle from organisations o cross join modeles_comptes m
where m.referentiel = o.referentiel and m.numero = '663'
on conflict do nothing;

create type statut_bulletin as enum ('calcule', 'comptabilise');

create table salaries (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  matricule text not null,
  nom text not null,
  numero_cnps text,
  emploi text,
  date_embauche date not null,
  date_sortie date,
  salaire_base bigint not null check (salaire_base >= 0),
  indemnite_transport bigint not null default 0 check (indemnite_transport >= 0),   -- non imposable, non soumise
  parts numeric(2, 1) not null default 1 check (parts between 1 and 5 and parts * 2 = floor(parts * 2)),
  personnes_cmu int not null default 1 check (personnes_cmu >= 0),
  expatrie boolean not null default false,
  check (date_sortie is null or date_sortie >= date_embauche),
  unique (organisation_id, matricule)
);

create table bulletins (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  salarie_id uuid not null references salaries (id),
  mois date not null check (extract(day from mois) = 1),
  brut_imposable bigint not null,
  indemnites_non_imposables bigint not null default 0,
  its bigint not null,
  cnps_salarie bigint not null,
  cmu_salarie bigint not null,
  net_a_payer bigint not null,
  cnps_employeur bigint not null,
  cmu_employeur bigint not null,
  taxes_employeur bigint not null,
  detail jsonb not null,
  statut statut_bulletin not null default 'calcule',
  ecriture_id uuid references ecritures (id),
  unique (salarie_id, mois)
);
create index bulletins_org_mois_idx on bulletins (organisation_id, mois);

-- Un bulletin comptabilise est definitif.
create function bulletins_garde() returns trigger
language plpgsql as $$
begin
  if old.statut = 'comptabilise' then
    raise exception 'Bulletin comptabilise : il ne se modifie ni ne se supprime';
  end if;
  return coalesce(new, old);
end;
$$;
create trigger bulletins_garde before update or delete on bulletins for each row execute function bulletins_garde();

-- La paie est confidentielle : seuls le proprietaire, le comptable, l'expert-comptable et l'auditeur la lisent.
do $$
declare t text;
begin
  foreach t in array array['salaries', 'bulletins'] loop
    execute format('alter table %I enable row level security', t);
    execute format(
      'create policy %I on %I for select to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''expert_comptable'', ''auditeur'']::role_membre[]))',
      t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[]))',
      t || '_gestion', t);
    execute format('grant select, insert, update, delete on %I to authenticated', t);
  end loop;
end $$;

create trigger audit_salaries after insert or update or delete on salaries for each row execute function tracer_audit();
create trigger audit_bulletins after insert or update or delete on bulletins for each row execute function tracer_audit();

-- ===== 0014_liasse_syscohada.sql =====
-- Etats financiers annuels du SYSCOHADA revise, systeme normal : bilan, compte de resultat et
-- tableau des flux de tresorerie, ligne par ligne avec les references officielles des postes.
-- Le modele est une donnee : il est commun a tous les pays de l'espace OHADA (pays = 'OHADA').
-- A CONFIRMER par un expert-comptable : rattachement des comptes aux postes, surtout pour les comptes
-- peu detailles du plan de depart (281, 283, 23) qui tombent dans un poste par defaut.
--
-- Poste : {ref, libelle, comptes: prefixes, sauf, amort: prefixes des amortissements et depreciations,
--          sens: ne retenir que les comptes debiteurs ou crediteurs}. Total : {ref, libelle, total: refs}.
-- Un compte va au poste dont le prefixe est le plus long parmi ceux qui le reconnaissent.

insert into modeles_declarations (pays, type, administration, libelle, version, date_debut, source, lignes) values
('OHADA', 'BILAN_ACTIF', 'OHADA', 'Bilan : actif', 'syscohada-revise-2017', date '2018-01-01',
 'Acte uniforme relatif au droit comptable et à l''information financière, système normal. A confirmer.',
 $m$[
  {"ref": "AE", "libelle": "Frais de développement et de prospection", "comptes": ["211"], "amort": ["2811", "2911"]},
  {"ref": "AF", "libelle": "Brevets, licences, logiciels et droits similaires", "comptes": ["212", "213", "214"], "amort": ["2812", "2813", "2814", "2912", "2913", "2914"]},
  {"ref": "AG", "libelle": "Fonds commercial et droit au bail", "comptes": ["215", "216"], "amort": ["2815", "2816", "2915", "2916"]},
  {"ref": "AH", "libelle": "Autres immobilisations incorporelles", "comptes": ["217", "218", "219", "21"], "amort": ["2817", "2818", "2917", "2918", "2919", "281", "291"]},
  {"ref": "AD", "libelle": "IMMOBILISATIONS INCORPORELLES", "total": ["AE", "AF", "AG", "AH"]},
  {"ref": "AJ", "libelle": "Terrains", "comptes": ["22"], "amort": ["282", "292"]},
  {"ref": "AK", "libelle": "Bâtiments", "comptes": ["231", "232", "233", "237", "239"], "amort": ["2831", "2832", "2833", "2837", "2839", "2931", "2932", "2933", "2937", "2939"]},
  {"ref": "AL", "libelle": "Aménagements, agencements et installations", "comptes": ["234", "235", "238", "23"], "amort": ["2834", "2835", "2838", "2934", "2935", "2938", "283", "293"]},
  {"ref": "AM", "libelle": "Matériel, mobilier et actifs biologiques", "comptes": ["24"], "amort": ["284", "294"]},
  {"ref": "AN", "libelle": "Matériel de transport", "comptes": ["245"], "amort": ["2845", "2945"]},
  {"ref": "AI", "libelle": "IMMOBILISATIONS CORPORELLES", "total": ["AJ", "AK", "AL", "AM", "AN"]},
  {"ref": "AP", "libelle": "Avances et acomptes versés sur immobilisations", "comptes": ["25"], "amort": ["295"]},
  {"ref": "AR", "libelle": "Titres de participation", "comptes": ["26"], "amort": ["296"]},
  {"ref": "AS", "libelle": "Autres immobilisations financières", "comptes": ["27"], "amort": ["297"]},
  {"ref": "AQ", "libelle": "IMMOBILISATIONS FINANCIÈRES", "total": ["AR", "AS"]},
  {"ref": "AZ", "libelle": "TOTAL ACTIF IMMOBILISÉ", "total": ["AD", "AI", "AP", "AQ"]},
  {"ref": "BA", "libelle": "Actif circulant HAO", "comptes": ["48"], "amort": ["498"], "sens": "debiteur"},
  {"ref": "BB", "libelle": "Stocks et encours", "comptes": ["3"], "sauf": ["39"], "amort": ["39"]},
  {"ref": "BH", "libelle": "Fournisseurs, avances versées", "comptes": ["40"], "amort": ["490"], "sens": "debiteur"},
  {"ref": "BI", "libelle": "Clients", "comptes": ["41"], "amort": ["491"], "sens": "debiteur"},
  {"ref": "BJ", "libelle": "Autres créances", "comptes": ["42", "43", "44", "45", "46", "47"], "sauf": ["478", "479"], "amort": ["492", "493", "494", "495", "496", "497"], "sens": "debiteur"},
  {"ref": "BG", "libelle": "CRÉANCES ET EMPLOIS ASSIMILÉS", "total": ["BH", "BI", "BJ"]},
  {"ref": "BK", "libelle": "TOTAL ACTIF CIRCULANT", "total": ["BA", "BB", "BG"]},
  {"ref": "BQ", "libelle": "Titres de placement", "comptes": ["50"], "amort": ["590"]},
  {"ref": "BR", "libelle": "Valeurs à encaisser", "comptes": ["51"], "amort": ["591"]},
  {"ref": "BS", "libelle": "Banques, chèques postaux, caisse et assimilés", "comptes": ["52", "53", "54", "55", "57", "58"], "amort": ["592", "593", "594"], "sens": "debiteur"},
  {"ref": "BT", "libelle": "TOTAL TRÉSORERIE-ACTIF", "total": ["BQ", "BR", "BS"]},
  {"ref": "BU", "libelle": "Écart de conversion-Actif", "comptes": ["478"]},
  {"ref": "BZ", "libelle": "TOTAL GÉNÉRAL", "total": ["AZ", "BK", "BT", "BU"]}
 ]$m$),
('OHADA', 'BILAN_PASSIF', 'OHADA', 'Bilan : passif', 'syscohada-revise-2017', date '2018-01-01',
 'Acte uniforme relatif au droit comptable et à l''information financière, système normal. A confirmer.',
 $m$[
  {"ref": "CA", "libelle": "Capital", "comptes": ["101", "102", "103", "104", "108"]},
  {"ref": "CB", "libelle": "Apporteurs, capital non appelé (-)", "comptes": ["109"]},
  {"ref": "CD", "libelle": "Primes liées au capital social", "comptes": ["105"]},
  {"ref": "CE", "libelle": "Écarts de réévaluation", "comptes": ["106"]},
  {"ref": "CF", "libelle": "Réserves indisponibles", "comptes": ["111", "112", "113"]},
  {"ref": "CG", "libelle": "Réserves libres", "comptes": ["118", "11"]},
  {"ref": "CH", "libelle": "Report à nouveau (+ ou -)", "comptes": ["12"]},
  {"ref": "CJ", "libelle": "Résultat net de l'exercice (bénéfice + ou perte -)", "comptes": ["13"], "resultat": true},
  {"ref": "CL", "libelle": "Subventions d'investissement", "comptes": ["14"]},
  {"ref": "CM", "libelle": "Provisions réglementées", "comptes": ["15"]},
  {"ref": "CP", "libelle": "TOTAL CAPITAUX PROPRES ET RESSOURCES ASSIMILÉES", "total": ["CA", "CB", "CD", "CE", "CF", "CG", "CH", "CJ", "CL", "CM"]},
  {"ref": "DA", "libelle": "Emprunts et dettes financières diverses", "comptes": ["16", "18"]},
  {"ref": "DB", "libelle": "Dettes de location-acquisition", "comptes": ["17"]},
  {"ref": "DC", "libelle": "Provisions pour risques et charges", "comptes": ["19"]},
  {"ref": "DD", "libelle": "TOTAL DETTES FINANCIÈRES ET RESSOURCES ASSIMILÉES", "total": ["DA", "DB", "DC"]},
  {"ref": "DF", "libelle": "TOTAL RESSOURCES STABLES", "total": ["CP", "DD"]},
  {"ref": "DH", "libelle": "Dettes circulantes HAO", "comptes": ["48"], "sens": "crediteur"},
  {"ref": "DI", "libelle": "Clients, avances reçues", "comptes": ["41"], "sens": "crediteur"},
  {"ref": "DJ", "libelle": "Fournisseurs d'exploitation", "comptes": ["40"], "sens": "crediteur"},
  {"ref": "DK", "libelle": "Dettes fiscales et sociales", "comptes": ["42", "43", "44"], "sens": "crediteur"},
  {"ref": "DM", "libelle": "Autres dettes", "comptes": ["45", "46", "47"], "sauf": ["478", "479"], "sens": "crediteur"},
  {"ref": "DN", "libelle": "Provisions pour risques à court terme", "comptes": ["499", "599"]},
  {"ref": "DP", "libelle": "TOTAL PASSIF CIRCULANT", "total": ["DH", "DI", "DJ", "DK", "DM", "DN"]},
  {"ref": "DQ", "libelle": "Banques, crédits d'escompte", "comptes": ["564", "565"]},
  {"ref": "DR", "libelle": "Banques, établissements financiers et crédits de trésorerie", "comptes": ["52", "53", "54", "55", "56", "57", "58"], "sens": "crediteur"},
  {"ref": "DT", "libelle": "TOTAL TRÉSORERIE-PASSIF", "total": ["DQ", "DR"]},
  {"ref": "DV", "libelle": "Écart de conversion-Passif", "comptes": ["479"]},
  {"ref": "DZ", "libelle": "TOTAL GÉNÉRAL", "total": ["DF", "DP", "DT", "DV"]}
 ]$m$),
('OHADA', 'COMPTE_RESULTAT', 'OHADA', 'Compte de résultat', 'syscohada-revise-2017', date '2018-01-01',
 'Acte uniforme relatif au droit comptable et à l''information financière, système normal. A confirmer.',
 $m$[
  {"ref": "TA", "libelle": "Ventes de marchandises", "comptes": ["701"]},
  {"ref": "RA", "libelle": "Achats de marchandises", "comptes": ["601"]},
  {"ref": "RB", "libelle": "Variation de stocks de marchandises", "comptes": ["6031"]},
  {"ref": "XA", "libelle": "MARGE COMMERCIALE", "total": ["TA", "RA", "RB"]},
  {"ref": "TB", "libelle": "Ventes de produits fabriqués", "comptes": ["702", "703", "704"]},
  {"ref": "TC", "libelle": "Travaux, services vendus", "comptes": ["705", "706"]},
  {"ref": "TD", "libelle": "Produits accessoires", "comptes": ["707"]},
  {"ref": "XB", "libelle": "CHIFFRE D'AFFAIRES", "total": ["TA", "TB", "TC", "TD"]},
  {"ref": "TE", "libelle": "Production stockée (ou déstockage)", "comptes": ["73"]},
  {"ref": "TF", "libelle": "Production immobilisée", "comptes": ["72"]},
  {"ref": "TG", "libelle": "Subventions d'exploitation", "comptes": ["71"]},
  {"ref": "TH", "libelle": "Autres produits", "comptes": ["75"]},
  {"ref": "TI", "libelle": "Transferts de charges d'exploitation", "comptes": ["781"]},
  {"ref": "RC", "libelle": "Achats de matières premières et fournitures liées", "comptes": ["602"]},
  {"ref": "RD", "libelle": "Variation de stocks de matières premières et fournitures liées", "comptes": ["6032"]},
  {"ref": "RE", "libelle": "Autres achats", "comptes": ["604", "605", "608"]},
  {"ref": "RF", "libelle": "Variation de stocks d'autres approvisionnements", "comptes": ["6033"]},
  {"ref": "RG", "libelle": "Transports", "comptes": ["61"]},
  {"ref": "RH", "libelle": "Services extérieurs", "comptes": ["62", "63"]},
  {"ref": "RI", "libelle": "Impôts et taxes", "comptes": ["64"]},
  {"ref": "RJ", "libelle": "Autres charges", "comptes": ["65"]},
  {"ref": "XC", "libelle": "VALEUR AJOUTÉE", "total": ["XB", "RA", "RB", "TE", "TF", "TG", "TH", "TI", "RC", "RD", "RE", "RF", "RG", "RH", "RI", "RJ"]},
  {"ref": "RK", "libelle": "Charges de personnel", "comptes": ["66"]},
  {"ref": "XD", "libelle": "EXCÉDENT BRUT D'EXPLOITATION", "total": ["XC", "RK"]},
  {"ref": "TJ", "libelle": "Reprises d'amortissements, provisions et dépréciations", "comptes": ["791", "798", "799"]},
  {"ref": "RL", "libelle": "Dotations aux amortissements, aux provisions et dépréciations", "comptes": ["681", "691"]},
  {"ref": "XE", "libelle": "RÉSULTAT D'EXPLOITATION", "total": ["XD", "TJ", "RL"]},
  {"ref": "TK", "libelle": "Revenus financiers et assimilés", "comptes": ["77"]},
  {"ref": "TL", "libelle": "Reprises de provisions et dépréciations financières", "comptes": ["797"]},
  {"ref": "TM", "libelle": "Transferts de charges financières", "comptes": ["787"]},
  {"ref": "RM", "libelle": "Frais financiers et charges assimilées", "comptes": ["67"]},
  {"ref": "RN", "libelle": "Dotations aux provisions et aux dépréciations financières", "comptes": ["697"]},
  {"ref": "XF", "libelle": "RÉSULTAT FINANCIER", "total": ["TK", "TL", "TM", "RM", "RN"]},
  {"ref": "XG", "libelle": "RÉSULTAT DES ACTIVITÉS ORDINAIRES", "total": ["XE", "XF"]},
  {"ref": "TN", "libelle": "Produits des cessions d'immobilisations", "comptes": ["82"]},
  {"ref": "TO", "libelle": "Autres produits HAO", "comptes": ["84", "86", "88"]},
  {"ref": "RO", "libelle": "Valeurs comptables des cessions d'immobilisations", "comptes": ["81"]},
  {"ref": "RP", "libelle": "Autres charges HAO", "comptes": ["83", "85"]},
  {"ref": "XH", "libelle": "RÉSULTAT HORS ACTIVITÉS ORDINAIRES", "total": ["TN", "TO", "RO", "RP"]},
  {"ref": "RQ", "libelle": "Participation des travailleurs", "comptes": ["87"]},
  {"ref": "RS", "libelle": "Impôts sur le résultat", "comptes": ["89"]},
  {"ref": "XI", "libelle": "RÉSULTAT NET", "total": ["XG", "XH", "RQ", "RS"]}
 ]$m$),
('OHADA', 'TFT', 'OHADA', 'Tableau des flux de trésorerie', 'syscohada-revise-2017', date '2018-01-01',
 'Acte uniforme relatif au droit comptable et à l''information financière, système normal. A confirmer.',
 $m$[
  {"ref": "ZA", "libelle": "Trésorerie nette au 1er janvier", "cle": "tresorerie_ouverture"},
  {"ref": "FA", "libelle": "Capacité d'autofinancement globale (CAFG)", "cle": "cafg"},
  {"ref": "FB", "libelle": "- Variation de l'actif circulant HAO", "cle": "variation_actif_hao"},
  {"ref": "FC", "libelle": "- Variation des stocks", "cle": "variation_stocks"},
  {"ref": "FD", "libelle": "- Variation des créances", "cle": "variation_creances"},
  {"ref": "FE", "libelle": "+ Variation du passif circulant", "cle": "variation_passif_circulant"},
  {"ref": "ZB", "libelle": "Flux de trésorerie provenant des activités opérationnelles", "total": ["FA", "FB", "FC", "FD", "FE"]},
  {"ref": "FF", "libelle": "- Décaissements liés aux acquisitions d'immobilisations incorporelles", "cle": "acquisitions_incorporelles"},
  {"ref": "FG", "libelle": "- Décaissements liés aux acquisitions d'immobilisations corporelles", "cle": "acquisitions_corporelles"},
  {"ref": "FH", "libelle": "- Décaissements liés aux acquisitions d'immobilisations financières", "cle": "acquisitions_financieres"},
  {"ref": "FI", "libelle": "+ Encaissements liés aux cessions d'immobilisations incorporelles et corporelles", "cle": "cessions_corporelles"},
  {"ref": "FJ", "libelle": "+ Encaissements liés aux cessions d'immobilisations financières", "cle": "cessions_financieres"},
  {"ref": "ZC", "libelle": "Flux de trésorerie provenant des activités d'investissement", "total": ["FF", "FG", "FH", "FI", "FJ"]},
  {"ref": "FK", "libelle": "+ Augmentations de capital par apports nouveaux", "cle": "augmentation_capital"},
  {"ref": "FL", "libelle": "+ Subventions d'investissement reçues", "cle": "subventions_recues"},
  {"ref": "FM", "libelle": "- Prélèvements sur le capital", "cle": "prelevements_capital"},
  {"ref": "FN", "libelle": "- Dividendes versés", "cle": "dividendes"},
  {"ref": "ZD", "libelle": "Flux de trésorerie provenant des capitaux propres", "total": ["FK", "FL", "FM", "FN"]},
  {"ref": "FO", "libelle": "+ Emprunts", "cle": "emprunts"},
  {"ref": "FP", "libelle": "+ Autres dettes financières", "cle": "autres_dettes_financieres"},
  {"ref": "FQ", "libelle": "- Remboursements des emprunts et autres dettes financières", "cle": "remboursements"},
  {"ref": "ZE", "libelle": "Flux de trésorerie provenant des capitaux étrangers", "total": ["FO", "FP", "FQ"]},
  {"ref": "ZF", "libelle": "Flux de trésorerie provenant des activités de financement", "total": ["ZD", "ZE"]},
  {"ref": "ZG", "libelle": "VARIATION DE LA TRÉSORERIE NETTE DE LA PÉRIODE", "total": ["ZB", "ZC", "ZF"]},
  {"ref": "ZH", "libelle": "Trésorerie nette au 31 décembre", "total": ["ZG", "ZA"]}
 ]$m$);

-- Compte utilise pour les dividendes a payer, absent du plan de depart.
insert into modeles_comptes (referentiel, numero, libelle) values ('SYSCOHADA', '465', 'Associés, dividendes à payer') on conflict do nothing;
insert into comptes (organisation_id, numero, libelle)
select o.id, '465', 'Associés, dividendes à payer' from organisations o where o.referentiel = 'SYSCOHADA' on conflict do nothing;

-- ===== 0015_audit_confirmations.sql =====
-- Audit : confirmation directe des soldes aupres des tiers (circularisation) et suivi des pieces demandees au client.

create type statut_confirmation as enum ('a_envoyer', 'envoyee', 'confirmee', 'ecart', 'sans_reponse');

create table confirmations_soldes (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  tiers_id uuid not null references tiers (id),
  date_arrete date not null,
  solde_comptable bigint not null,          -- positif : le tiers nous doit ; negatif : nous lui devons
  solde_confirme bigint,
  statut statut_confirmation not null default 'a_envoyer',
  commentaire text,
  cree_par uuid references auth.users (id) default auth.uid(),
  maj_le timestamptz not null default now(),
  unique (organisation_id, tiers_id, date_arrete)
);

-- La reponse du tiers fixe le statut : l'auditeur ne peut pas declarer conforme un solde qui ne l'est pas.
create function confirmations_soldes_garde() returns trigger
language plpgsql as $$
begin
  if new.solde_comptable <> old.solde_comptable or new.tiers_id <> old.tiers_id or new.date_arrete <> old.date_arrete then
    raise exception 'Le solde comptable d''une demande de confirmation est fige a sa creation';
  end if;
  if new.solde_confirme is not null then
    new.statut := case when new.solde_confirme = new.solde_comptable then 'confirmee' else 'ecart' end;
  elsif new.statut in ('confirmee', 'ecart') then
    raise exception 'Une confirmation ou un ecart demande le solde communique par le tiers';
  end if;
  new.maj_le := now();
  return new;
end;
$$;
create trigger confirmations_soldes_garde before update on confirmations_soldes for each row execute function confirmations_soldes_garde();

create type statut_piece_demandee as enum ('demandee', 'recue', 'sans_objet');

create table pieces_demandees (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  date_arrete date not null,
  code text not null,
  cycle text not null,
  libelle text not null,
  statut statut_piece_demandee not null default 'demandee',
  document_id uuid references documents (id),
  commentaire text,
  maj_le timestamptz not null default now(),
  unique (organisation_id, date_arrete, code)
);

do $$
declare t text;
begin
  foreach t in array array['confirmations_soldes', 'pieces_demandees'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy %I on %I for select to authenticated using (est_membre(organisation_id))', t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''expert_comptable'', ''auditeur'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''expert_comptable'', ''auditeur'']::role_membre[]))',
      t || '_gestion', t);
    execute format('grant select, insert, update on %I to authenticated', t);
    execute format('create trigger %I after insert or update on %I for each row execute function tracer_audit()', 'audit_' || t, t);
  end loop;
end $$;

-- ===== 0016_profils_import.sql =====
-- Reprise de donnees : correspondances de colonnes memorisees par organisation.
-- Chaque banque, chaque operateur de monnaie electronique et chaque logiciel exporte ses fichiers a sa facon.
-- L'application reconnait les colonnes courantes ; quand il faut l'aider, la correspondance se saisit une fois.

create table profils_import (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  nom text not null,                         -- par exemple le nom de la banque ou du logiciel
  type text not null check (type in ('releve', 'ecritures')),
  correspondance jsonb not null,
  maj_le timestamptz not null default now(),
  unique (organisation_id, type, nom)
);

alter table profils_import enable row level security;
create policy profils_import_lecture on profils_import for select to authenticated using (est_membre(organisation_id));
create policy profils_import_gestion on profils_import for all to authenticated
  using (a_role(organisation_id, array['proprietaire', 'comptable']::role_membre[]))
  with check (a_role(organisation_id, array['proprietaire', 'comptable']::role_membre[]));
grant select, insert, update, delete on profils_import to authenticated;

-- ===== 0017_corrections.sql =====
-- Corrections relevees en relisant les modules entre eux.

-- 1. Contre-passation et separation des taches : la contre-passation se validait dans la meme operation,
--    ce que la separation des taches refuse. Elle reste alors en brouillon, a valider par une autre personne.
create or replace function contrepasser_ecriture(p_ecriture uuid, p_date date, p_libelle text default null) returns uuid
language plpgsql as $$
declare
  e ecritures%rowtype;
  nouvelle uuid;
begin
  select * into e from ecritures where id = p_ecriture;
  if not found or e.statut <> 'validee' then
    raise exception 'Seule une ecriture validee peut etre contre-passee';
  end if;
  if exists (select 1 from ecritures where contrepasse_id = e.id) then
    raise exception 'Cette ecriture a deja une contre-passation';
  end if;
  insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, numero_piece, libelle, document_id, origine, contrepasse_id)
  values (e.organisation_id, e.journal_id, e.periode_id, p_date, e.numero_piece,
          coalesce(p_libelle, 'Contre-passation : ' || e.libelle), e.document_id, 'manuel', e.id)
  returning id into nouvelle;
  insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, tiers_id, libelle, debit, credit)
  select organisation_id, nouvelle, compte_id, tiers_id, libelle, credit, debit
  from lignes_ecriture where ecriture_id = e.id;
  if not (select separation_des_taches from organisations where id = e.organisation_id) then
    update ecritures set statut = 'validee' where id = nouvelle;
  end if;
  return nouvelle;
end;
$$;

-- 2. Variation de stock : un compte de stock n'est aligne sur le stock suivi que si des mouvements existent.
--    Sans cela, un stock repris en a-nouveaux mais pas encore saisi article par article etait remis a zero.
create or replace function valeur_stock(p_org uuid, p_date date)
returns table (compte_stock text, compte_variation text, valeur bigint)
language sql stable as $$
  select a.compte_stock, a.compte_variation, sum(m.valeur)::bigint
  from articles a join mouvements_stock m on m.article_id = a.id and m.date_mouvement <= p_date
  where a.organisation_id = p_org
  group by a.compte_stock, a.compte_variation;
$$;

-- ===== 0018_devises.sql =====
-- Operations en devises. La comptabilite reste tenue en francs CFA ; chaque ligne peut porter en plus
-- son montant d'origine en devise. Les cours sont des donnees datees, saisies par l'entreprise.

alter table lignes_ecriture add column devise text check (devise ~ '^[A-Z]{3}$');
alter table lignes_ecriture add column montant_devise numeric(18, 2) check (montant_devise >= 0);
alter table lignes_ecriture add constraint lignes_ecriture_devise_complete check ((devise is null) = (montant_devise is null));

create table cours_devises (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  devise text not null check (devise ~ '^[A-Z]{3}$'),
  date_cours date not null,
  cours numeric(18, 6) not null check (cours > 0),      -- francs CFA pour une unite de la devise
  source text,
  unique (organisation_id, devise, date_cours)
);
alter table cours_devises enable row level security;
create policy cours_devises_lecture on cours_devises for select to authenticated using (est_membre(organisation_id));
create policy cours_devises_gestion on cours_devises for all to authenticated
  using (a_role(organisation_id, array['proprietaire', 'comptable']::role_membre[]))
  with check (a_role(organisation_id, array['proprietaire', 'comptable']::role_membre[]));
grant select, insert, update, delete on cours_devises to authenticated;
create trigger audit_cours_devises after insert or update or delete on cours_devises for each row execute function tracer_audit();

-- Parite fixe entre le franc CFA de l'UEMOA et l'euro.
insert into regles_fiscales (pays, impot, code, parametres, date_debut, reference_legale)
values ('CI', 'CHANGE', 'EUR', '{"cours": 655.957}', date '1999-01-01', 'Parite fixe du franc CFA avec l''euro');

insert into modeles_comptes (referentiel, numero, libelle) values
  ('SYSCOHADA', '478', 'Écarts de conversion-Actif'),
  ('SYSCOHADA', '479', 'Écarts de conversion-Passif')
on conflict do nothing;
insert into comptes (organisation_id, numero, libelle)
select o.id, m.numero, m.libelle from organisations o join modeles_comptes m on m.referentiel = o.referentiel
where m.numero in ('478', '479') on conflict do nothing;

-- ===== 0019_groupes.sql =====
-- Groupes de societes : comptes combines avec elimination des operations reciproques.
-- Un tiers peut etre rattache a une autre organisation du groupe : ses soldes et les achats et ventes
-- passes avec lui sont alors elimines dans les comptes du groupe.

create table groupes (
  id uuid primary key default gen_random_uuid(),
  nom text not null,
  organisation_tete_id uuid not null references organisations (id) on delete cascade,
  cree_le timestamptz not null default now()
);
create table groupes_membres (
  groupe_id uuid not null references groupes (id) on delete cascade,
  organisation_id uuid not null references organisations (id) on delete cascade,
  primary key (groupe_id, organisation_id)
);
alter table tiers add column organisation_liee_id uuid references organisations (id);

alter table groupes enable row level security;
alter table groupes_membres enable row level security;
create policy groupes_lecture on groupes for select to authenticated using (est_membre(organisation_tete_id));
create policy groupes_gestion on groupes for all to authenticated
  using (a_role(organisation_tete_id, array['proprietaire', 'expert_comptable']::role_membre[]))
  with check (a_role(organisation_tete_id, array['proprietaire', 'expert_comptable']::role_membre[]));
-- On ne rattache a un groupe qu'une organisation dont on est soi-meme proprietaire ou expert-comptable.
create policy groupes_membres_lecture on groupes_membres for select to authenticated
  using (exists (select 1 from groupes g where g.id = groupe_id and est_membre(g.organisation_tete_id)));
create policy groupes_membres_gestion on groupes_membres for all to authenticated
  using (exists (select 1 from groupes g where g.id = groupe_id and a_role(g.organisation_tete_id, array['proprietaire', 'expert_comptable']::role_membre[])))
  with check (a_role(organisation_id, array['proprietaire', 'expert_comptable']::role_membre[])
              and exists (select 1 from groupes g where g.id = groupe_id and a_role(g.organisation_tete_id, array['proprietaire', 'expert_comptable']::role_membre[])));
grant select, insert, update, delete on groupes, groupes_membres to authenticated;

-- ===== 0020_ressources_humaines.sql =====
-- Ressources humaines : contrats, conges et absences. Les donnees servent la paie et les alertes.
-- A CONFIRMER : droit a conge de 2,2 jours ouvrables par mois de service (Code du travail ivoirien),
-- majorations d'anciennete et jours feries non geres.

insert into regles_fiscales (pays, impot, code, parametres, date_debut, reference_legale)
values ('CI', 'RH', 'conges_payes', '{"jours_par_mois": 2.2}', date '2015-01-01', 'Code du travail, conge annuel. A confirmer.');

create type type_contrat as enum ('cdi', 'cdd', 'stage', 'journalier');
create type type_conge as enum ('annuel', 'maladie', 'maternite', 'permission', 'sans_solde');
create type statut_conge as enum ('demande', 'approuve', 'refuse');

create table contrats (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  salarie_id uuid not null references salaries (id) on delete cascade,
  type type_contrat not null,
  date_debut date not null,
  date_fin date,
  fin_periode_essai date,
  document_id uuid references documents (id),
  check (date_fin is null or date_fin >= date_debut),
  check (type = 'cdi' or date_fin is not null)       -- tout contrat autre qu'a duree indeterminee a un terme
);

create table conges (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  salarie_id uuid not null references salaries (id) on delete cascade,
  type type_conge not null,
  date_debut date not null,
  date_fin date not null,
  jours numeric(5, 1) not null check (jours > 0),
  statut statut_conge not null default 'demande',
  motif text,
  demande_par uuid references auth.users (id) default auth.uid(),
  decide_par uuid references auth.users (id),
  decide_le timestamptz,
  check (date_fin >= date_debut)
);

-- Deux absences approuvees ou en attente ne se chevauchent pas, et une decision ne se modifie plus.
create function conges_garde() returns trigger
language plpgsql as $$
begin
  if tg_op = 'UPDATE' and old.statut <> 'demande' then
    raise exception 'Cette demande de conge est deja decidee';
  end if;
  if new.statut <> 'refuse' and exists (
      select 1 from conges c where c.salarie_id = new.salarie_id and c.id <> new.id and c.statut <> 'refuse'
        and c.date_debut <= new.date_fin and c.date_fin >= new.date_debut) then
    raise exception 'Ce salarie a deja une absence sur ces dates';
  end if;
  if tg_op = 'UPDATE' and new.statut <> 'demande' then
    new.decide_par := auth.uid();
    new.decide_le := now();
  end if;
  return new;
end;
$$;
create trigger conges_garde before insert or update on conges for each row execute function conges_garde();

do $$
declare t text;
begin
  foreach t in array array['contrats', 'conges'] loop
    execute format('alter table %I enable row level security', t);
    execute format(
      'create policy %I on %I for select to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''expert_comptable'', ''auditeur'']::role_membre[]))',
      t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[]))',
      t || '_gestion', t);
    execute format('grant select, insert, update, delete on %I to authenticated', t);
    execute format('create trigger %I after insert or update or delete on %I for each row execute function tracer_audit()', 'audit_' || t, t);
  end loop;
end $$;

-- ===== 0021_production.sql =====
-- Production : nomenclatures et ordres de fabrication. Terminer un ordre sort les matieres du stock
-- et entre le produit fini a son cout de revient (matieres consommees au cout moyen, plus les couts directs saisis).

-- Une entree peut porter sa valeur totale exacte, pour qu'aucun franc ne se perde dans un cout unitaire arrondi.
drop function mouvementer_stock(uuid, date, type_mouvement_stock, numeric, bigint, text, uuid);
create function mouvementer_stock(
  p_article uuid, p_date date, p_type type_mouvement_stock, p_quantite numeric,
  p_cout_unitaire bigint default null, p_reference text default null, p_inventaire uuid default null,
  p_valeur_totale bigint default null
) returns uuid
language plpgsql security definer set search_path = public as $$
declare
  a articles%rowtype;
  q numeric(18, 3);
  v bigint;
  m uuid;
begin
  select * into a from articles where id = p_article for update;
  if not found then
    raise exception 'Article introuvable';
  end if;
  if auth.uid() is not null and not a_role(a.organisation_id, array['proprietaire', 'comptable', 'collaborateur']::role_membre[]) then
    raise exception 'Droits insuffisants pour mouvementer le stock';
  end if;
  if exists (select 1 from mouvements_stock where article_id = p_article and date_mouvement > p_date) then
    raise exception 'Un mouvement plus recent existe deja pour cet article : le cout moyen ne se recalcule pas en arriere';
  end if;
  if exists (select 1 from periodes where organisation_id = a.organisation_id and p_date between date_debut and date_fin and statut = 'cloturee') then
    raise exception 'Periode cloturee : aucun mouvement de stock possible au %', p_date;
  end if;

  if p_type = 'entree' then
    if p_quantite <= 0 or (p_cout_unitaire is null and p_valeur_totale is null) or coalesce(p_cout_unitaire, 0) < 0 or coalesce(p_valeur_totale, 0) < 0 then
      raise exception 'Une entree demande une quantite positive et un cout';
    end if;
    q := p_quantite;
    v := coalesce(p_valeur_totale, round(p_quantite * p_cout_unitaire));
  else
    q := case when p_type = 'sortie' then -p_quantite else p_quantite end;
    if p_type = 'sortie' and p_quantite <= 0 then
      raise exception 'Une sortie demande une quantite positive';
    end if;
    if a.quantite + q < 0 then
      raise exception 'Stock insuffisant pour % : % disponible', a.libelle, a.quantite;
    end if;
    if q < 0 then
      v := case when a.quantite + q = 0 then -a.valeur else -round(-q * a.valeur / a.quantite) end;
    elsif a.quantite > 0 then
      v := round(q * a.valeur / a.quantite);
    elsif p_cout_unitaire is not null then
      v := round(q * p_cout_unitaire);
    else
      raise exception 'Stock vide : un ajustement positif demande un cout unitaire';
    end if;
  end if;

  insert into mouvements_stock (organisation_id, article_id, date_mouvement, type, quantite, valeur, reference, inventaire_id)
  values (a.organisation_id, p_article, p_date, p_type, q, v, p_reference, p_inventaire) returning id into m;
  update articles set quantite = quantite + q, valeur = valeur + v where id = p_article;
  return m;
end;
$$;
grant execute on function mouvementer_stock(uuid, date, type_mouvement_stock, numeric, bigint, text, uuid, bigint) to authenticated;

create type statut_ordre as enum ('planifie', 'termine', 'annule');

create table nomenclatures (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  article_id uuid not null references articles (id),          -- le produit fabrique
  quantite_de_base numeric(18, 3) not null check (quantite_de_base > 0),
  libelle text,
  active boolean not null default true
);
create unique index nomenclatures_active_idx on nomenclatures (article_id) where active;

create table lignes_nomenclature (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  nomenclature_id uuid not null references nomenclatures (id) on delete cascade,
  composant_id uuid not null references articles (id),
  quantite numeric(18, 3) not null check (quantite > 0),       -- pour la quantite de base
  unique (nomenclature_id, composant_id)
);

create table ordres_fabrication (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  numero int not null,
  nomenclature_id uuid not null references nomenclatures (id),
  quantite_prevue numeric(18, 3) not null check (quantite_prevue > 0),
  date_prevue date not null,
  statut statut_ordre not null default 'planifie',
  date_fin date,
  quantite_produite numeric(18, 3),
  cout_matieres bigint,
  autres_couts bigint,
  unique (organisation_id, numero)
);

-- Termine un ordre : consomme les composants en proportion de la quantite lancee, entre le produit fini.
-- Les autres couts (main-d'oeuvre directe, energie) sont saisis par l'utilisateur ; ils restent en charges
-- et entrent dans la valeur du produit fini, donc dans la production stockee.
create function terminer_ordre(p_ordre uuid, p_date date, p_quantite_produite numeric, p_autres_couts bigint default 0) returns bigint
language plpgsql as $$
declare
  o ordres_fabrication%rowtype;
  n nomenclatures%rowtype;
  l record;
  m uuid;
  matieres bigint := 0;
  ref text;
begin
  select * into o from ordres_fabrication where id = p_ordre for update;
  if not found or o.statut <> 'planifie' then
    raise exception 'Ordre de fabrication introuvable ou deja traite';
  end if;
  if p_quantite_produite <= 0 or p_autres_couts < 0 then
    raise exception 'Quantite produite et couts doivent etre positifs';
  end if;
  select * into n from nomenclatures where id = o.nomenclature_id;
  ref := 'OF ' || o.numero;
  for l in select composant_id, quantite from lignes_nomenclature where nomenclature_id = n.id loop
    m := mouvementer_stock(l.composant_id, p_date, 'sortie', round(l.quantite * o.quantite_prevue / n.quantite_de_base, 3), null, ref);
    matieres := matieres - (select valeur from mouvements_stock where id = m);
  end loop;
  if matieres = 0 and p_autres_couts = 0 then
    raise exception 'Nomenclature sans composant : le produit n''aurait aucun cout';
  end if;
  perform mouvementer_stock(n.article_id, p_date, 'entree', p_quantite_produite, null, ref, null, matieres + p_autres_couts);
  update ordres_fabrication set statut = 'termine', date_fin = p_date, quantite_produite = p_quantite_produite,
         cout_matieres = matieres, autres_couts = p_autres_couts where id = p_ordre;
  return matieres + p_autres_couts;
end;
$$;

create function ordres_fabrication_garde() returns trigger
language plpgsql as $$
begin
  if old.statut <> 'planifie' then
    raise exception 'Un ordre termine ou annule ne se modifie pas';
  end if;
  return coalesce(new, old);
end;
$$;
create trigger ordres_fabrication_garde before update or delete on ordres_fabrication for each row execute function ordres_fabrication_garde();

do $$
declare t text;
begin
  foreach t in array array['nomenclatures', 'lignes_nomenclature', 'ordres_fabrication'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy %I on %I for select to authenticated using (est_membre(organisation_id))', t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''collaborateur'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''collaborateur'']::role_membre[]))',
      t || '_gestion', t);
    execute format('grant select, insert, update, delete on %I to authenticated', t);
  end loop;
end $$;
create trigger audit_ordres_fabrication after insert or update or delete on ordres_fabrication for each row execute function tracer_audit();
grant execute on function terminer_ordre(uuid, date, numeric, bigint) to authenticated;

-- ===== 0022_creation_entreprise.sql =====
-- Creation d'entreprise de A a Z : un dossier guide l'entrepreneur etape par etape, puis ouvre
-- sa comptabilite avec l'ecriture de constitution du capital.
-- Les etapes sont des donnees par pays et par forme juridique. A CONFIRMER aupres du CEPICI avant mise en service :
-- liste des pieces, ordre des etapes et capital minimum. Aucun frais ni delai n'est affiche tant qu'il n'est pas verifie.

create table modeles_demarches (
  id uuid primary key default gen_random_uuid(),
  pays text not null,
  forme_juridique text not null,
  libelle text not null,
  capital_minimum bigint not null default 0,
  associes_minimum int not null default 1,
  source text not null,
  etapes jsonb not null,           -- [{code, libelle, organisme, pieces: [...]}]
  unique (pays, forme_juridique)
);
alter table modeles_demarches enable row level security;
create policy modeles_demarches_lecture on modeles_demarches for select to authenticated using (true);
grant select on modeles_demarches to authenticated;

create type statut_dossier_creation as enum ('en_cours', 'immatriculee');

create table dossiers_creation (
  id uuid primary key default gen_random_uuid(),
  utilisateur_id uuid not null references auth.users (id) default auth.uid(),
  pays text not null default 'CI',
  forme_juridique text not null,
  denomination text not null,
  objet_social text,
  siege text,
  secteur text not null default 'general',
  capital bigint not null check (capital >= 0),
  associes jsonb not null default '[]',         -- [{nom, apport}]
  etapes_faites jsonb not null default '{}',    -- {code: date}
  rccm text,
  ncc text,
  statut statut_dossier_creation not null default 'en_cours',
  organisation_id uuid references organisations (id),
  cree_le timestamptz not null default now()
);
alter table dossiers_creation enable row level security;
create policy dossiers_creation_proprietaire on dossiers_creation for all to authenticated
  using (utilisateur_id = auth.uid()) with check (utilisateur_id = auth.uid());
grant select, insert, update, delete on dossiers_creation to authenticated;

do $$
declare
  commun jsonb := $j$[
    {"code": "forme", "libelle": "Choisir la forme juridique et répartir le capital entre les associés", "organisme": "Entrepreneur", "pieces": []},
    {"code": "denomination", "libelle": "Vérifier que la dénomination est disponible", "organisme": "CEPICI, registre du commerce", "pieces": ["Dénomination envisagée", "Nom commercial s'il diffère"]},
    {"code": "statuts", "libelle": "Rédiger et signer les statuts", "organisme": "Associés, notaire si nécessaire", "pieces": ["Pièces d'identité des associés et du gérant", "Justificatif du siège social (bail ou titre de propriété)"]},
    {"code": "capital", "libelle": "Déposer le capital et établir la déclaration de souscription et de versement", "organisme": "Banque ou notaire", "pieces": ["Attestation de dépôt des fonds", "Liste des souscripteurs"]},
    {"code": "guichet", "libelle": "Déposer le dossier au guichet unique : registre du commerce, déclaration fiscale d'existence, immatriculation de l'employeur", "organisme": "CEPICI", "pieces": ["Statuts signés", "Déclaration de souscription et de versement", "Casier judiciaire ou déclaration sur l'honneur du dirigeant", "Pièces d'identité", "Justificatif du siège"]},
    {"code": "annonce", "libelle": "Publier l'avis de constitution", "organisme": "Journal d'annonces légales", "pieces": ["Extrait des statuts"]},
    {"code": "banque", "libelle": "Ouvrir le compte bancaire de la société et faire libérer le capital", "organisme": "Banque", "pieces": ["Registre du commerce", "Statuts", "Déclaration fiscale d'existence"]},
    {"code": "impots", "libelle": "Activer l'espace e-impôts et la facture normalisée électronique", "organisme": "Direction générale des impôts", "pieces": ["Numéro de compte contribuable"]},
    {"code": "cnps", "libelle": "Déclarer les premiers salariés", "organisme": "CNPS", "pieces": ["Numéro d'employeur", "Contrats de travail"]}
  ]$j$;
begin
  insert into modeles_demarches (pays, forme_juridique, libelle, capital_minimum, associes_minimum, source, etapes) values
    ('CI', 'SARL', 'Société à responsabilité limitée', 0, 1, 'Acte uniforme OHADA sur les sociétés commerciales et pratique du CEPICI. A confirmer.', commun),
    ('CI', 'SAS', 'Société par actions simplifiée', 0, 1, 'Acte uniforme OHADA sur les sociétés commerciales et pratique du CEPICI. A confirmer.', commun),
    ('CI', 'SA', 'Société anonyme', 10000000, 1, 'Acte uniforme OHADA sur les sociétés commerciales : capital minimum de 10 000 000 F CFA. A confirmer.', commun),
    ('CI', 'EI', 'Entreprise individuelle', 0, 1, 'Pratique du CEPICI. A confirmer.',
     (select jsonb_agg(e) from jsonb_array_elements(commun) e where e->>'code' in ('denomination', 'guichet', 'banque', 'impots', 'cnps')));
end $$;

-- ===== 0023_identite_et_recus.sql =====
-- Identite de l'entreprise sur les documents imprimes : coordonnees, logo, signataire.
-- Recus de reglement numerotes sans rupture.

alter table organisations add column adresse text;
alter table organisations add column telephone text;
alter table organisations add column email text;
alter table organisations add column rccm text;
alter table organisations add column signataire_nom text;
alter table organisations add column signataire_qualite text;
-- Le logo est garde avec l'organisation, en PNG ou en JPEG : ces formats ne peuvent pas contenir de script.
-- La taille est bornee pour ne pas alourdir chaque document imprime.
alter table organisations add column logo text
  check (logo is null or (logo ~ '^data:image/(png|jpeg);base64,[A-Za-z0-9+/=]+$' and length(logo) <= 200000));

alter table reglements add column numero text;
create unique index reglements_numero_idx on reglements (organisation_id, numero);

-- Un reglement enregistre ne se modifie ni ne se supprime : une erreur se corrige par une contre-passation.
create function reglements_garde() returns trigger
language plpgsql as $$
begin
  raise exception 'Un reglement enregistre est definitif';
end;
$$;
create trigger reglements_garde before update or delete on reglements for each row execute function reglements_garde();

-- ===== 0024_durcissement_fonctions.sql =====
-- Fixe le chemin de recherche de toutes les fonctions du schema public (avertissement "Function Search Path Mutable").
-- Une fonction sans chemin fixe peut etre detournee par un objet du meme nom place dans un autre schema.
do $$
declare f record;
begin
  for f in
    select p.oid::regprocedure as signature
    from pg_proc p
    join pg_namespace n on n.oid = p.pronamespace
    where n.nspname = 'public' and p.prokind = 'f'
      and not exists (select 1 from pg_depend d where d.objid = p.oid and d.deptype = 'e')
      and (p.proconfig is null or not exists (select 1 from unnest(p.proconfig) c where c like 'search_path=%'))
  loop
    execute format('alter function %s set search_path = public, extensions, pg_temp', f.signature);
  end loop;
end $$;

-- ===== 0025_droits_sur_les_fonctions.sql =====
-- Les fonctions ne sont appelables que par les utilisateurs connectes. Les fonctions de declenchement n'ont besoin d'aucun droit d'appel.
do $$
declare f record;
begin
  for f in
    select p.oid::regprocedure as signature, p.prorettype = 'trigger'::regtype as declencheur
    from pg_proc p
    join pg_namespace n on n.oid = p.pronamespace
    where n.nspname = 'public' and p.prokind = 'f'
      and not exists (select 1 from pg_depend d where d.objid = p.oid and d.deptype = 'e')
  loop
    execute format('revoke execute on function %s from public', f.signature);
    if exists (select 1 from pg_roles where rolname = 'anon') then
      execute format('revoke execute on function %s from anon', f.signature);
    end if;
    if f.declencheur then
      execute format('revoke execute on function %s from authenticated', f.signature);
    else
      execute format('grant execute on function %s to authenticated', f.signature);
    end if;
  end loop;
end $$;

-- ===== 0026_profils_et_equipe.sql =====
-- Deux plateformes sur les memes donnees : le comptable (espace professionnel) et le responsable RH (espace RH).
-- Le role 'rh' voit le personnel, la paie et les conges, pas la comptabilite. Il n'est pas membre au sens de est_membre().
alter type role_membre add value if not exists 'rh';

-- Profil choisi a l'inscription : il decide de l'espace que la personne ouvre.
create table profils_utilisateurs (
  utilisateur_id uuid primary key references auth.users (id) on delete cascade,
  profil text not null check (profil in ('comptable', 'rh')),
  cree_le timestamptz not null default now()
);
alter table profils_utilisateurs enable row level security;
create policy profils_lecture on profils_utilisateurs for select to authenticated using (utilisateur_id = auth.uid());
create policy profils_creation on profils_utilisateurs for insert to authenticated with check (utilisateur_id = auth.uid());
grant select, insert on profils_utilisateurs to authenticated;

-- Acces a l'equipe : tous les roles, RH compris. est_membre() ne couvre plus que les roles de la comptabilite.
create function est_dans_equipe(org uuid) returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from membres m where m.organisation_id = org and m.utilisateur_id = auth.uid());
$$;
create or replace function est_membre(org uuid) returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from membres m where m.organisation_id = org and m.utilisateur_id = auth.uid() and m.role::text <> 'rh');
$$;
drop policy organisations_lecture on organisations;
create policy organisations_lecture on organisations for select to authenticated using (est_dans_equipe(id));
drop policy membres_lecture on membres;
create policy membres_lecture on membres for select to authenticated using (est_dans_equipe(organisation_id));

-- Le RH lit et gere le personnel, les contrats et les conges. Il lit les bulletins ; la paie les calcule pour lui.
do $$
declare t text;
begin
  foreach t in array array['salaries', 'contrats', 'conges'] loop
    execute format('drop policy %I on %I', t || '_lecture', t);
    execute format('drop policy %I on %I', t || '_gestion', t);
    execute format(
      'create policy %I on %I for select to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''expert_comptable'', ''auditeur'', ''rh'']::role_membre[]))',
      t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''rh'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''rh'']::role_membre[]))',
      t || '_gestion', t);
  end loop;
  drop policy bulletins_lecture on bulletins;
  create policy bulletins_lecture on bulletins for select to authenticated
    using (a_role(organisation_id, array['proprietaire', 'comptable', 'expert_comptable', 'auditeur', 'rh']::role_membre[]));
end $$;

-- Invitations : chacun invite l'autre profil par son courriel ; le rattachement se fait a sa premiere connexion.
create table invitations (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  courriel text not null,
  role text not null check (role in ('comptable', 'rh')),
  invite_par uuid references auth.users (id) default auth.uid(),
  cree_le timestamptz not null default now(),
  acceptee_le timestamptz,
  unique (organisation_id, courriel)
);
alter table invitations enable row level security;
create policy invitations_lecture on invitations for select to authenticated using (est_dans_equipe(organisation_id));
grant select on invitations to authenticated;

create function inviter(p_org uuid, p_courriel text, p_role text) returns uuid
language plpgsql security definer set search_path = public as $$
declare c text := lower(trim(p_courriel)); r uuid;
begin
  if not a_role(p_org, array['proprietaire', 'comptable', 'rh']::role_membre[]) then
    raise exception 'Vous ne pouvez pas inviter dans cette entreprise';
  end if;
  if p_role not in ('comptable', 'rh') then raise exception 'Profil inconnu'; end if;
  if position('@' in c) < 2 then raise exception 'Adresse courriel invalide'; end if;
  insert into invitations (organisation_id, courriel, role) values (p_org, c, p_role)
  on conflict (organisation_id, courriel) do update set role = excluded.role, acceptee_le = null
  returning id into r;
  return r;
end;
$$;

-- Rattache la personne connectee aux entreprises qui l'ont invitee. Le courriel vient du jeton verifie, jamais d'un parametre.
create function accepter_invitations() returns integer
language plpgsql security definer set search_path = public as $$
declare c text := lower(coalesce(nullif(current_setting('request.jwt.claims', true), '')::json->>'email', '')); n integer;
begin
  if auth.uid() is null or c = '' then return 0; end if;
  insert into membres (organisation_id, utilisateur_id, role)
  select organisation_id, auth.uid(), role::role_membre from invitations where lower(courriel) = c and acceptee_le is null
  on conflict (organisation_id, utilisateur_id) do nothing;
  get diagnostics n = row_count;
  update invitations set acceptee_le = now() where lower(courriel) = c and acceptee_le is null;
  return n;
end;
$$;

-- Une entreprise creee par un responsable RH lui donne le role RH, pas celui de proprietaire.
create function role_createur_rh(p_org uuid) returns void
language plpgsql security definer set search_path = public as $$
begin
  if (select profil from profils_utilisateurs where utilisateur_id = auth.uid()) is distinct from 'rh' then return; end if;
  if (select count(*) from membres where organisation_id = p_org) <> 1 then return; end if;
  update membres set role = 'rh' where organisation_id = p_org and utilisateur_id = auth.uid() and role = 'proprietaire';
end;
$$;

do $$
declare f text;
begin
  foreach f in array array['est_dans_equipe(uuid)', 'inviter(uuid,text,text)', 'accepter_invitations()', 'role_createur_rh(uuid)'] loop
    execute format('revoke execute on function %s from public', f);
    execute format('grant execute on function %s to authenticated', f);
  end loop;
end $$;


-- ===== 0027_gestion_complementaire.sql =====
-- Gestion complementaire : devis et projets, associes et capital, courriers officiels.
-- A CONFIRMER avec un expert-comptable : comptabilisation du capital (101), des dividendes (131 vers 465) et des comptes courants (462).

insert into modeles_comptes (referentiel, numero, libelle, lettrable) values
  ('SYSCOHADA', '465', 'Associés, dividendes à payer', true)
on conflict do nothing;
insert into comptes (organisation_id, numero, libelle, lettrable)
select o.id, m.numero, m.libelle, m.lettrable from organisations o cross join modeles_comptes m
where m.referentiel = o.referentiel and m.numero = '465'
on conflict do nothing;

-- --- Devis et projets -------------------------------------------------------------------------------------------------

create type statut_devis as enum ('brouillon', 'envoye', 'accepte', 'refuse');
create type statut_projet as enum ('en_cours', 'termine', 'suspendu');

create table devis (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  numero text not null,
  client text not null check (length(client) between 1 and 200),
  date_devis date not null,
  validite_jours int not null default 30 check (validite_jours between 1 and 365),
  objet text check (length(objet) <= 300),
  statut statut_devis not null default 'brouillon',
  cree_par uuid references auth.users (id) default auth.uid(),
  cree_le timestamptz not null default now(),
  unique (organisation_id, numero)
);

create table lignes_devis (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  devis_id uuid not null references devis (id) on delete cascade,
  rang int not null,
  designation text not null check (length(designation) between 1 and 300),
  quantite numeric(12, 3) not null check (quantite > 0),
  prix_unitaire bigint not null check (prix_unitaire >= 0),
  tva_taux numeric(5, 2) not null default 18 check (tva_taux between 0 and 100)
);

create table projets (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  devis_id uuid unique references devis (id),
  code text not null,
  nom text not null check (length(nom) between 1 and 200),
  client text not null,
  budget_ht bigint not null check (budget_ht >= 0),
  statut statut_projet not null default 'en_cours',
  cree_le timestamptz not null default now(),
  unique (organisation_id, code)
);

create table jalons (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  projet_id uuid not null references projets (id) on delete cascade,
  libelle text not null check (length(libelle) between 1 and 200),
  echeance date,
  part_pourcent numeric(5, 2) not null check (part_pourcent > 0 and part_pourcent <= 100),
  fait_le date
);

-- Un devis decide ne change plus : on en refait un nouveau.
create function devis_garde() returns trigger
language plpgsql as $$
begin
  if tg_op = 'UPDATE' and old.statut in ('accepte', 'refuse') then
    raise exception 'Ce devis est deja decide : il ne peut plus etre modifie';
  end if;
  return new;
end;
$$;
create trigger devis_garde before update on devis for each row execute function devis_garde();

create function lignes_devis_garde() returns trigger
language plpgsql as $$
declare s statut_devis;
begin
  select statut into s from devis where id = coalesce(new.devis_id, old.devis_id);
  if s in ('accepte', 'refuse') then
    raise exception 'Ce devis est deja decide : ses lignes ne peuvent plus changer';
  end if;
  return coalesce(new, old);
end;
$$;
create trigger lignes_devis_garde before insert or update or delete on lignes_devis for each row execute function lignes_devis_garde();

-- --- Associes et capital ----------------------------------------------------------------------------------------------

create type nature_capital as enum ('souscription', 'liberation', 'dividende', 'paiement_dividende', 'apport_cca', 'remboursement_cca');

create table associes (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  nom text not null check (length(nom) between 1 and 200),
  forme text not null default 'personne_physique' check (forme in ('personne_physique', 'personne_morale')),
  ncc text,
  cree_le timestamptz not null default now(),
  unique (organisation_id, nom)
);

create table operations_capital (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  associe_id uuid not null references associes (id),
  nature nature_capital not null,
  date_operation date not null,
  parts numeric(14, 0) not null default 0 check (parts >= 0),
  montant bigint not null check (montant >= 0),
  piece text,
  libelle text,
  cree_par uuid references auth.users (id) default auth.uid(),
  cree_le timestamptz not null default now(),
  check (nature <> 'souscription' or parts > 0),
  check (nature = 'souscription' or montant > 0)
);

-- Une operation comptabilisee ne se modifie ni ne se supprime : on la corrige par une operation inverse.
create function operations_capital_garde() returns trigger
language plpgsql as $$
begin
  raise exception 'Une operation sur le capital ne se modifie pas : passez une operation de correction';
end;
$$;
create trigger operations_capital_garde before update or delete on operations_capital for each row execute function operations_capital_garde();

-- --- Courriers officiels ----------------------------------------------------------------------------------------------

create table courriers (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  numero text,
  objet text not null check (length(objet) between 1 and 300),
  destinataire text not null check (length(destinataire) between 1 and 300),
  corps text not null check (length(corps) between 1 and 20000),
  date_courrier date not null,
  statut text not null default 'brouillon' check (statut in ('brouillon', 'valide')),
  cree_par uuid references auth.users (id) default auth.uid(),
  valide_par uuid references auth.users (id),
  valide_le timestamptz,
  cree_le timestamptz not null default now(),
  unique (organisation_id, numero)
);

-- Seule la direction valide un courrier ; apres validation il porte un numero et ne change plus.
create function courriers_garde() returns trigger
language plpgsql as $$
begin
  if tg_op = 'UPDATE' then
    if old.statut = 'valide' then
      raise exception 'Ce courrier est valide : il ne peut plus etre modifie';
    end if;
    if new.statut = 'valide' then
      if not a_role(new.organisation_id, array['proprietaire']::role_membre[]) then
        raise exception 'Seule la direction peut valider un courrier officiel';
      end if;
      new.numero := 'COUR-' || to_char(new.date_courrier, 'YYYY') || '-' || lpad(prochain_numero(new.organisation_id, 'courrier')::text, 4, '0');
      new.valide_par := auth.uid();
      new.valide_le := now();
    end if;
  end if;
  if tg_op = 'INSERT' and new.statut <> 'brouillon' then
    raise exception 'Un courrier se cree en brouillon';
  end if;
  return new;
end;
$$;
create trigger courriers_garde before insert or update on courriers for each row execute function courriers_garde();

create function courriers_pas_de_suppression() returns trigger
language plpgsql as $$
begin
  if old.statut = 'valide' then
    raise exception 'Un courrier valide ne se supprime pas';
  end if;
  return old;
end;
$$;
create trigger courriers_pas_de_suppression before delete on courriers for each row execute function courriers_pas_de_suppression();

-- --- Droits et audit --------------------------------------------------------------------------------------------------

do $$
declare t text;
begin
  foreach t in array array['devis', 'lignes_devis', 'projets', 'jalons', 'associes', 'operations_capital', 'courriers'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy %I on %I for select to authenticated using (est_membre(organisation_id))', t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[]))',
      t || '_gestion', t);
    execute format('grant select, insert, update, delete on %I to authenticated', t);
    execute format('create trigger %I after insert or update or delete on %I for each row execute function tracer_audit()', 'audit_' || t, t);
  end loop;
end $$;

-- ===== 0028_declarations_sociales.sql =====
-- Declarations sociales annuelles (DISA, DASC) : l'annee de naissance et le sexe figurent sur la declaration individuelle.
alter table salaries add column annee_naissance int check (annee_naissance between 1900 and 2100);
alter table salaries add column sexe text check (sexe in ('M', 'F'));
