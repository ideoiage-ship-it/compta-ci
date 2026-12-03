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
