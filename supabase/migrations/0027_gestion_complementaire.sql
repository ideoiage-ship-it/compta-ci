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
