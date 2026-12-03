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
