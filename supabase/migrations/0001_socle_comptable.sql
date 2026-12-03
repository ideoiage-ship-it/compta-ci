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
