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
