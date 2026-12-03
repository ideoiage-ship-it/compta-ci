-- Ventes (factures clients, avoirs, encaissements), immobilisations et dotations.

create type statut_facture as enum ('brouillon', 'emise', 'payee');

-- Numerotation sans trou : le compteur avance dans la meme transaction que la facture.
create table compteurs (
  organisation_id uuid not null references organisations (id) on delete cascade,
  cle text not null,
  valeur int not null default 0,
  primary key (organisation_id, cle)
);

create function prochain_numero(p_org uuid, p_cle text) returns int
language sql as $$
  insert into compteurs (organisation_id, cle, valeur) values (p_org, p_cle, 1)
  on conflict (organisation_id, cle) do update set valeur = compteurs.valeur + 1
  returning valeur;
$$;

create table factures (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  tiers_id uuid not null references tiers (id),
  numero text,
  est_avoir boolean not null default false,
  facture_origine_id uuid references factures (id),
  date_facture date not null,
  echeance date not null,
  statut statut_facture not null default 'brouillon',
  total_ht bigint not null default 0,
  total_tva bigint not null default 0,
  total_ttc bigint not null default 0,
  montant_regle bigint not null default 0,
  numero_fne text,
  reponse_fne jsonb,
  ecriture_id uuid references ecritures (id),
  cree_le timestamptz not null default now(),
  unique (organisation_id, numero)
);
create index factures_tiers_idx on factures (organisation_id, tiers_id, statut);

create table lignes_facture (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  facture_id uuid not null references factures (id) on delete cascade,
  designation text not null,
  quantite numeric(14, 3) not null check (quantite > 0),
  prix_unitaire bigint not null check (prix_unitaire >= 0),
  taux_tva numeric(5, 4) not null check (taux_tva >= 0),
  compte_produit text not null,
  montant_ht bigint not null,
  montant_tva bigint not null
);

create table reglements (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  facture_id uuid not null references factures (id),
  date_reglement date not null,
  montant bigint not null check (montant > 0),
  mode text not null,
  ecriture_id uuid references ecritures (id),
  cree_le timestamptz not null default now()
);

-- Une facture emise ne se modifie plus : elle se corrige par un avoir.
create function factures_garde() returns trigger
language plpgsql as $$
begin
  if tg_op = 'DELETE' then
    if old.statut <> 'brouillon' then
      raise exception 'Facture emise : suppression interdite, etablir un avoir';
    end if;
    return old;
  end if;
  if old.statut <> 'brouillon'
     and (to_jsonb(new) - 'statut' - 'montant_regle') <> (to_jsonb(old) - 'statut' - 'montant_regle') then
    raise exception 'Facture emise : modification interdite, etablir un avoir';
  end if;
  return new;
end;
$$;
create trigger factures_garde before update or delete on factures for each row execute function factures_garde();

create function lignes_facture_garde() returns trigger
language plpgsql as $$
declare s statut_facture;
begin
  if tg_op = 'DELETE' then
    select statut into s from factures where id = old.facture_id;
  else
    select statut into s from factures where id = new.facture_id;
  end if;
  if found and s <> 'brouillon' then
    raise exception 'Facture emise : ses lignes ne peuvent plus changer';
  end if;
  if tg_op = 'DELETE' then
    return old;
  end if;
  return new;
end;
$$;
create trigger lignes_facture_garde before insert or update or delete on lignes_facture for each row execute function lignes_facture_garde();

-- Immobilisations et plan d'amortissement lineaire mensuel.
create table immobilisations (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  libelle text not null,
  compte_immobilisation text not null,
  compte_amortissement text not null,
  compte_dotation text not null default '681',
  valeur_origine bigint not null check (valeur_origine > 0),
  date_mise_en_service date not null,
  duree_mois int not null check (duree_mois > 0),
  sortie_le date
);

create table dotations (
  immobilisation_id uuid not null references immobilisations (id) on delete cascade,
  organisation_id uuid not null references organisations (id) on delete cascade,
  mois date not null,
  montant bigint not null,
  ecriture_id uuid references ecritures (id),
  primary key (immobilisation_id, mois)
);

do $$
declare t text;
begin
  foreach t in array array['compteurs', 'factures', 'lignes_facture', 'reglements', 'immobilisations', 'dotations'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy %I on %I for select to authenticated using (est_membre(organisation_id))', t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[]))',
      t || '_gestion', t);
    execute format('grant select, insert, update, delete on %I to authenticated', t);
  end loop;
end $$;

create trigger audit_factures after insert or update or delete on factures for each row execute function tracer_audit();
create trigger audit_reglements after insert or update or delete on reglements for each row execute function tracer_audit();
create trigger audit_immobilisations after insert or update or delete on immobilisations for each row execute function tracer_audit();

grant execute on function prochain_numero(uuid, text) to authenticated;
