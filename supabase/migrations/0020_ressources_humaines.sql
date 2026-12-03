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
