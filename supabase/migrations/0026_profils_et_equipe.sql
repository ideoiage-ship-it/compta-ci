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
