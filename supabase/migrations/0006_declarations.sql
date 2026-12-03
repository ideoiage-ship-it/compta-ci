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
