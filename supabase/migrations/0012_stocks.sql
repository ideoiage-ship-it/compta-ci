-- Stocks et inventaire.
-- Valorisation au cout moyen pondere. Chaque mouvement est definitif : une erreur se corrige par un mouvement inverse.
-- La comptabilite suit la methode de l'inventaire intermittent du SYSCOHADA : les achats restent en charges
-- et la variation de stock est constatee en fin de periode (comptes 603 pour les achats, 73 pour la production).

create type type_mouvement_stock as enum ('entree', 'sortie', 'ajustement');
create type statut_inventaire as enum ('en_cours', 'valide');

create table articles (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  code text not null,
  libelle text not null,
  unite text not null default 'unite',
  compte_stock text not null default '31',
  compte_variation text not null default '6031',
  quantite numeric(18, 3) not null default 0 check (quantite >= 0),
  valeur bigint not null default 0 check (valeur >= 0),
  seuil_alerte numeric(18, 3),
  actif boolean not null default true,
  unique (organisation_id, code)
);

create table mouvements_stock (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  article_id uuid not null references articles (id),
  date_mouvement date not null,
  type type_mouvement_stock not null,
  quantite numeric(18, 3) not null check (quantite <> 0),   -- positive en entree, negative en sortie
  valeur bigint not null,                                   -- meme signe que la quantite
  reference text,
  inventaire_id uuid,
  cree_par uuid references auth.users (id) default auth.uid(),
  cree_le timestamptz not null default now()
);
create index mouvements_stock_article_idx on mouvements_stock (article_id, date_mouvement);

create table inventaires (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  date_inventaire date not null,
  libelle text not null,
  statut statut_inventaire not null default 'en_cours',
  valide_par uuid references auth.users (id),
  valide_le timestamptz
);
alter table mouvements_stock add foreign key (inventaire_id) references inventaires (id);

create table lignes_inventaire (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  inventaire_id uuid not null references inventaires (id) on delete cascade,
  article_id uuid not null references articles (id),
  quantite_theorique numeric(18, 3) not null,
  quantite_comptee numeric(18, 3) check (quantite_comptee >= 0),
  unique (inventaire_id, article_id)
);

-- Variations de stock deja comptabilisees, pour ne jamais passer deux fois la meme date.
create table variations_stock (
  organisation_id uuid not null references organisations (id) on delete cascade,
  date_arrete date not null,
  ecriture_id uuid references ecritures (id),
  primary key (organisation_id, date_arrete)
);

-- Le stock d'un article ne change que par un mouvement : les colonnes quantite et valeur ne sont pas
-- ouvertes en ecriture, et la table des mouvements n'accepte que la fonction mouvementer_stock.
create function articles_garde() returns trigger
language plpgsql as $$
begin
  if tg_op = 'INSERT' and (new.quantite <> 0 or new.valeur <> 0) then
    raise exception 'Un article se cree a zero : le stock initial entre par un mouvement';
  end if;
  if tg_op = 'DELETE' and exists (select 1 from mouvements_stock where article_id = old.id) then
    raise exception 'Un article mouvemente ne se supprime pas : le desactiver';
  end if;
  return coalesce(new, old);
end;
$$;
create trigger articles_garde before insert or delete on articles for each row execute function articles_garde();

create function mouvements_stock_garde() returns trigger
language plpgsql as $$
begin
  raise exception 'Un mouvement de stock est definitif : corriger par un mouvement inverse';
end;
$$;
create trigger mouvements_stock_garde before update or delete on mouvements_stock for each row execute function mouvements_stock_garde();

-- Enregistre un mouvement et met a jour le cout moyen pondere.
-- Entree : quantite positive et cout unitaire obligatoires. Sortie : quantite positive, valorisee au cout moyen.
-- Ajustement : quantite positive ou negative, valorisee au cout moyen (ou au cout fourni si le stock est vide).
create function mouvementer_stock(
  p_article uuid, p_date date, p_type type_mouvement_stock, p_quantite numeric,
  p_cout_unitaire bigint default null, p_reference text default null, p_inventaire uuid default null
) returns uuid
language plpgsql security definer set search_path = public as $$
declare
  a articles%rowtype;
  q numeric(18, 3);
  v bigint;
  m uuid;
begin
  select * into a from articles where id = p_article for update;
  if not found then
    raise exception 'Article introuvable';
  end if;
  if auth.uid() is not null and not a_role(a.organisation_id, array['proprietaire', 'comptable', 'collaborateur']::role_membre[]) then
    raise exception 'Droits insuffisants pour mouvementer le stock';
  end if;
  if exists (select 1 from mouvements_stock where article_id = p_article and date_mouvement > p_date) then
    raise exception 'Un mouvement plus recent existe deja pour cet article : le cout moyen ne se recalcule pas en arriere';
  end if;
  if exists (select 1 from periodes where organisation_id = a.organisation_id and p_date between date_debut and date_fin and statut = 'cloturee') then
    raise exception 'Periode cloturee : aucun mouvement de stock possible au %', p_date;
  end if;

  if p_type = 'entree' then
    if p_quantite <= 0 or p_cout_unitaire is null or p_cout_unitaire < 0 then
      raise exception 'Une entree demande une quantite positive et un cout unitaire';
    end if;
    q := p_quantite;
    v := round(p_quantite * p_cout_unitaire);
  else
    q := case when p_type = 'sortie' then -p_quantite else p_quantite end;
    if p_type = 'sortie' and p_quantite <= 0 then
      raise exception 'Une sortie demande une quantite positive';
    end if;
    if a.quantite + q < 0 then
      raise exception 'Stock insuffisant pour % : % disponible', a.libelle, a.quantite;
    end if;
    if q < 0 then
      -- Le dernier article sorti emporte le reste de la valeur : aucun reliquat d'arrondi ne traine.
      v := case when a.quantite + q = 0 then -a.valeur else -round(-q * a.valeur / a.quantite) end;
    elsif a.quantite > 0 then
      v := round(q * a.valeur / a.quantite);
    elsif p_cout_unitaire is not null then
      v := round(q * p_cout_unitaire);
    else
      raise exception 'Stock vide : un ajustement positif demande un cout unitaire';
    end if;
  end if;

  insert into mouvements_stock (organisation_id, article_id, date_mouvement, type, quantite, valeur, reference, inventaire_id)
  values (a.organisation_id, p_article, p_date, p_type, q, v, p_reference, p_inventaire) returning id into m;
  update articles set quantite = quantite + q, valeur = valeur + v where id = p_article;
  return m;
end;
$$;

-- Ouvre un inventaire : fige les quantites theoriques de tous les articles actifs.
create function ouvrir_inventaire(p_org uuid, p_date date, p_libelle text default null) returns uuid
language plpgsql as $$
declare inv uuid;
begin
  if exists (select 1 from inventaires where organisation_id = p_org and statut = 'en_cours') then
    raise exception 'Un inventaire est deja en cours';
  end if;
  insert into inventaires (organisation_id, date_inventaire, libelle)
  values (p_org, p_date, coalesce(p_libelle, 'Inventaire du ' || to_char(p_date, 'DD/MM/YYYY'))) returning id into inv;
  insert into lignes_inventaire (organisation_id, inventaire_id, article_id, quantite_theorique)
  select p_org, inv, id, quantite from articles where organisation_id = p_org and actif;
  return inv;
end;
$$;

-- Valide l'inventaire : chaque ecart devient un mouvement d'ajustement. Tout article doit avoir ete compte.
create function valider_inventaire(p_inventaire uuid) returns int
language plpgsql as $$
declare
  inv inventaires%rowtype;
  l record;
  n int := 0;
begin
  select * into inv from inventaires where id = p_inventaire for update;
  if not found or inv.statut <> 'en_cours' then
    raise exception 'Inventaire introuvable ou deja valide';
  end if;
  if exists (select 1 from lignes_inventaire where inventaire_id = p_inventaire and quantite_comptee is null) then
    raise exception 'Inventaire incomplet : des articles ne sont pas comptes';
  end if;
  for l in select li.article_id, li.quantite_comptee, a.quantite as en_stock
           from lignes_inventaire li join articles a on a.id = li.article_id
           where li.inventaire_id = p_inventaire and li.quantite_comptee <> a.quantite loop
    perform mouvementer_stock(l.article_id, inv.date_inventaire, 'ajustement', l.quantite_comptee - l.en_stock,
                              null, 'Écart d''inventaire', p_inventaire);
    n := n + 1;
  end loop;
  update inventaires set statut = 'valide', valide_par = auth.uid(), valide_le = now() where id = p_inventaire;
  return n;
end;
$$;

create function inventaires_garde() returns trigger
language plpgsql as $$
begin
  if tg_table_name = 'inventaires' then
    if old.statut = 'valide' then
      raise exception 'Un inventaire valide ne se modifie pas';
    end if;
    return coalesce(new, old);
  end if;
  if (select statut from inventaires where id = coalesce(new.inventaire_id, old.inventaire_id)) = 'valide' then
    raise exception 'Un inventaire valide ne se modifie pas';
  end if;
  if tg_op = 'UPDATE' and new.quantite_theorique <> old.quantite_theorique then
    raise exception 'La quantite theorique est figee a l''ouverture de l''inventaire';
  end if;
  return coalesce(new, old);
end;
$$;
create trigger inventaires_garde before update or delete on inventaires for each row execute function inventaires_garde();
create trigger lignes_inventaire_garde before update or delete on lignes_inventaire for each row execute function inventaires_garde();

-- Valeur du stock a une date, par compte de stock.
create function valeur_stock(p_org uuid, p_date date)
returns table (compte_stock text, compte_variation text, valeur bigint)
language sql stable as $$
  select a.compte_stock, a.compte_variation, coalesce(sum(m.valeur), 0)::bigint
  from articles a left join mouvements_stock m on m.article_id = a.id and m.date_mouvement <= p_date
  where a.organisation_id = p_org
  group by a.compte_stock, a.compte_variation;
$$;

do $$
declare t text;
begin
  foreach t in array array['articles', 'mouvements_stock', 'inventaires', 'lignes_inventaire', 'variations_stock'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy %I on %I for select to authenticated using (est_membre(organisation_id))', t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''collaborateur'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''collaborateur'']::role_membre[]))',
      t || '_gestion', t);
    execute format('grant select on %I to authenticated', t);
  end loop;
end $$;

grant insert (organisation_id, code, libelle, unite, compte_stock, compte_variation, seuil_alerte, actif) on articles to authenticated;
grant update (code, libelle, unite, compte_stock, compte_variation, seuil_alerte, actif) on articles to authenticated;
grant delete on articles to authenticated;
grant insert, update, delete on inventaires, lignes_inventaire to authenticated;
grant insert on variations_stock to authenticated;

create trigger audit_articles after insert or update or delete on articles for each row execute function tracer_audit();
create trigger audit_mouvements_stock after insert on mouvements_stock for each row execute function tracer_audit();
create trigger audit_inventaires after insert or update or delete on inventaires for each row execute function tracer_audit();

grant execute on function mouvementer_stock(uuid, date, type_mouvement_stock, numeric, bigint, text, uuid) to authenticated;
grant execute on function ouvrir_inventaire(uuid, date, text) to authenticated;
grant execute on function valider_inventaire(uuid) to authenticated;
grant execute on function valeur_stock(uuid, date) to authenticated;
