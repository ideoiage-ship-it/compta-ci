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
