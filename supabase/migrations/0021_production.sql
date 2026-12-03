-- Production : nomenclatures et ordres de fabrication. Terminer un ordre sort les matieres du stock
-- et entre le produit fini a son cout de revient (matieres consommees au cout moyen, plus les couts directs saisis).

-- Une entree peut porter sa valeur totale exacte, pour qu'aucun franc ne se perde dans un cout unitaire arrondi.
drop function mouvementer_stock(uuid, date, type_mouvement_stock, numeric, bigint, text, uuid);
create function mouvementer_stock(
  p_article uuid, p_date date, p_type type_mouvement_stock, p_quantite numeric,
  p_cout_unitaire bigint default null, p_reference text default null, p_inventaire uuid default null,
  p_valeur_totale bigint default null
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
    if p_quantite <= 0 or (p_cout_unitaire is null and p_valeur_totale is null) or coalesce(p_cout_unitaire, 0) < 0 or coalesce(p_valeur_totale, 0) < 0 then
      raise exception 'Une entree demande une quantite positive et un cout';
    end if;
    q := p_quantite;
    v := coalesce(p_valeur_totale, round(p_quantite * p_cout_unitaire));
  else
    q := case when p_type = 'sortie' then -p_quantite else p_quantite end;
    if p_type = 'sortie' and p_quantite <= 0 then
      raise exception 'Une sortie demande une quantite positive';
    end if;
    if a.quantite + q < 0 then
      raise exception 'Stock insuffisant pour % : % disponible', a.libelle, a.quantite;
    end if;
    if q < 0 then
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
grant execute on function mouvementer_stock(uuid, date, type_mouvement_stock, numeric, bigint, text, uuid, bigint) to authenticated;

create type statut_ordre as enum ('planifie', 'termine', 'annule');

create table nomenclatures (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  article_id uuid not null references articles (id),          -- le produit fabrique
  quantite_de_base numeric(18, 3) not null check (quantite_de_base > 0),
  libelle text,
  active boolean not null default true
);
create unique index nomenclatures_active_idx on nomenclatures (article_id) where active;

create table lignes_nomenclature (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  nomenclature_id uuid not null references nomenclatures (id) on delete cascade,
  composant_id uuid not null references articles (id),
  quantite numeric(18, 3) not null check (quantite > 0),       -- pour la quantite de base
  unique (nomenclature_id, composant_id)
);

create table ordres_fabrication (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  numero int not null,
  nomenclature_id uuid not null references nomenclatures (id),
  quantite_prevue numeric(18, 3) not null check (quantite_prevue > 0),
  date_prevue date not null,
  statut statut_ordre not null default 'planifie',
  date_fin date,
  quantite_produite numeric(18, 3),
  cout_matieres bigint,
  autres_couts bigint,
  unique (organisation_id, numero)
);

-- Termine un ordre : consomme les composants en proportion de la quantite lancee, entre le produit fini.
-- Les autres couts (main-d'oeuvre directe, energie) sont saisis par l'utilisateur ; ils restent en charges
-- et entrent dans la valeur du produit fini, donc dans la production stockee.
create function terminer_ordre(p_ordre uuid, p_date date, p_quantite_produite numeric, p_autres_couts bigint default 0) returns bigint
language plpgsql as $$
declare
  o ordres_fabrication%rowtype;
  n nomenclatures%rowtype;
  l record;
  m uuid;
  matieres bigint := 0;
  ref text;
begin
  select * into o from ordres_fabrication where id = p_ordre for update;
  if not found or o.statut <> 'planifie' then
    raise exception 'Ordre de fabrication introuvable ou deja traite';
  end if;
  if p_quantite_produite <= 0 or p_autres_couts < 0 then
    raise exception 'Quantite produite et couts doivent etre positifs';
  end if;
  select * into n from nomenclatures where id = o.nomenclature_id;
  ref := 'OF ' || o.numero;
  for l in select composant_id, quantite from lignes_nomenclature where nomenclature_id = n.id loop
    m := mouvementer_stock(l.composant_id, p_date, 'sortie', round(l.quantite * o.quantite_prevue / n.quantite_de_base, 3), null, ref);
    matieres := matieres - (select valeur from mouvements_stock where id = m);
  end loop;
  if matieres = 0 and p_autres_couts = 0 then
    raise exception 'Nomenclature sans composant : le produit n''aurait aucun cout';
  end if;
  perform mouvementer_stock(n.article_id, p_date, 'entree', p_quantite_produite, null, ref, null, matieres + p_autres_couts);
  update ordres_fabrication set statut = 'termine', date_fin = p_date, quantite_produite = p_quantite_produite,
         cout_matieres = matieres, autres_couts = p_autres_couts where id = p_ordre;
  return matieres + p_autres_couts;
end;
$$;

create function ordres_fabrication_garde() returns trigger
language plpgsql as $$
begin
  if old.statut <> 'planifie' then
    raise exception 'Un ordre termine ou annule ne se modifie pas';
  end if;
  return coalesce(new, old);
end;
$$;
create trigger ordres_fabrication_garde before update or delete on ordres_fabrication for each row execute function ordres_fabrication_garde();

do $$
declare t text;
begin
  foreach t in array array['nomenclatures', 'lignes_nomenclature', 'ordres_fabrication'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy %I on %I for select to authenticated using (est_membre(organisation_id))', t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''collaborateur'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''collaborateur'']::role_membre[]))',
      t || '_gestion', t);
    execute format('grant select, insert, update, delete on %I to authenticated', t);
  end loop;
end $$;
create trigger audit_ordres_fabrication after insert or update or delete on ordres_fabrication for each row execute function tracer_audit();
grant execute on function terminer_ordre(uuid, date, numeric, bigint) to authenticated;
