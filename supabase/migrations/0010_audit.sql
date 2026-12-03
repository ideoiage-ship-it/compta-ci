-- Niveau professionnel : preuve d'integrite des ecritures et notes de revision.
-- Chaque ecriture validee recoit un sceau calcule a partir de son contenu et du sceau de la precedente.
-- Modifier ou supprimer une ecriture apres coup, meme en accedant directement a la base, casse la chaine
-- et la verification le montre.

alter table ecritures add column rang bigint;
alter table ecritures add column sceau text;
alter table ecritures add column sceau_precedent text;
create unique index ecritures_rang_idx on ecritures (organisation_id, rang) where rang is not null;

create function contenu_scelle(p_ecriture uuid) returns text
language sql stable as $$
  select e.organisation_id::text || '|' || e.rang::text || '|' || e.date_ecriture::text || '|' || e.journal_id::text || '|'
         || coalesce(e.numero_piece, '') || '|' || e.libelle || '|'
         || coalesce((select string_agg(c.numero || ':' || l.debit::text || ':' || l.credit::text, ';' order by c.numero, l.debit, l.credit, l.id)
                      from lignes_ecriture l join comptes c on c.id = l.compte_id where l.ecriture_id = e.id), '')
  from ecritures e where e.id = p_ecriture;
$$;

create or replace function ecritures_avant_ecriture() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  p periodes%rowtype;
  total_debit bigint;
  total_credit bigint;
  nb_lignes int;
  dernier record;
  contenu text;
begin
  if tg_op = 'UPDATE' and old.statut = 'validee' then
    raise exception 'Ecriture validee : modification interdite, utiliser une contre-passation';
  end if;

  select * into p from periodes
  where organisation_id = new.organisation_id
    and new.date_ecriture between date_debut and date_fin;
  if not found then
    raise exception 'Aucune periode comptable pour la date %', new.date_ecriture;
  end if;
  if p.statut = 'cloturee' then
    raise exception 'Periode cloturee : aucune ecriture possible au %', new.date_ecriture;
  end if;
  new.periode_id := p.id;

  if tg_op = 'INSERT' and new.statut = 'validee' then
    raise exception 'Une ecriture se cree en brouillon, puis se valide';
  end if;

  if tg_op = 'UPDATE' and new.statut = 'validee' then
    select coalesce(sum(debit), 0), coalesce(sum(credit), 0), count(*)
      into total_debit, total_credit, nb_lignes
    from lignes_ecriture where ecriture_id = new.id;
    if nb_lignes < 2 then
      raise exception 'Une ecriture comporte au moins deux lignes';
    end if;
    if total_debit <> total_credit then
      raise exception 'Ecriture desequilibree : debit % et credit %', total_debit, total_credit;
    end if;
    new.validee_le := now();
    new.validee_par := auth.uid();

    -- Scellement : une seule validation a la fois par organisation, pour une chaine sans trou.
    perform pg_advisory_xact_lock(hashtext(new.organisation_id::text));
    select rang, sceau into dernier from ecritures
    where organisation_id = new.organisation_id and rang is not null order by rang desc limit 1;
    new.rang := coalesce(dernier.rang, 0) + 1;
    new.sceau_precedent := coalesce(dernier.sceau, '');
    contenu := new.organisation_id::text || '|' || new.rang::text || '|' || new.date_ecriture::text || '|' || new.journal_id::text || '|'
               || coalesce(new.numero_piece, '') || '|' || new.libelle || '|'
               || coalesce((select string_agg(c.numero || ':' || l.debit::text || ':' || l.credit::text, ';' order by c.numero, l.debit, l.credit, l.id)
                            from lignes_ecriture l join comptes c on c.id = l.compte_id where l.ecriture_id = new.id), '');
    new.sceau := encode(sha256(convert_to(new.sceau_precedent || contenu, 'UTF8')), 'hex');
  end if;
  return new;
end;
$$;

-- Verification de la chaine : recalcule chaque sceau et signale la premiere rupture.
create function verifier_chaine(p_org uuid)
returns table (ecritures_scellees bigint, intacte boolean, rang_rupture bigint, ecriture_rupture uuid, motif text)
language plpgsql stable as $$
declare
  e record;
  attendu bigint := 1;
  precedent text := '';
  n bigint := 0;
begin
  for e in select id, rang, sceau, sceau_precedent from ecritures where organisation_id = p_org and rang is not null order by rang loop
    n := n + 1;
    if e.rang <> attendu then
      return query select n, false, attendu, e.id, 'Ecriture manquante dans la chaine'::text; return;
    end if;
    if e.sceau_precedent <> precedent then
      return query select n, false, e.rang, e.id, 'Le lien avec l''ecriture precedente est rompu'::text; return;
    end if;
    if e.sceau <> encode(sha256(convert_to(e.sceau_precedent || contenu_scelle(e.id), 'UTF8')), 'hex') then
      return query select n, false, e.rang, e.id, 'Le contenu de l''ecriture a change depuis sa validation'::text; return;
    end if;
    precedent := e.sceau;
    attendu := attendu + 1;
  end loop;
  return query select n, true, null::bigint, null::uuid, null::text;
end;
$$;

-- Notes de revision : l'auditeur ou l'expert-comptable commente une ecriture sans pouvoir la modifier.
create table notes_revision (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  ecriture_id uuid references ecritures (id) on delete cascade,
  auteur uuid not null references auth.users (id) default auth.uid(),
  texte text not null,
  resolue boolean not null default false,
  reponse text,
  cree_le timestamptz not null default now()
);
alter table notes_revision enable row level security;
create policy notes_revision_lecture on notes_revision for select to authenticated using (est_membre(organisation_id));
create policy notes_revision_ecriture on notes_revision for insert to authenticated
  with check (a_role(organisation_id, array['proprietaire', 'comptable', 'expert_comptable', 'auditeur']::role_membre[]));
create policy notes_revision_suivi on notes_revision for update to authenticated
  using (a_role(organisation_id, array['proprietaire', 'comptable', 'expert_comptable', 'auditeur']::role_membre[]));
create trigger audit_notes_revision after insert or update or delete on notes_revision for each row execute function tracer_audit();

grant select, insert, update on notes_revision to authenticated;
grant execute on function verifier_chaine(uuid) to authenticated;
grant execute on function contenu_scelle(uuid) to authenticated;
