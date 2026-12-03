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
