-- Corrections relevees en relisant les modules entre eux.

-- 1. Contre-passation et separation des taches : la contre-passation se validait dans la meme operation,
--    ce que la separation des taches refuse. Elle reste alors en brouillon, a valider par une autre personne.
create or replace function contrepasser_ecriture(p_ecriture uuid, p_date date, p_libelle text default null) returns uuid
language plpgsql as $$
declare
  e ecritures%rowtype;
  nouvelle uuid;
begin
  select * into e from ecritures where id = p_ecriture;
  if not found or e.statut <> 'validee' then
    raise exception 'Seule une ecriture validee peut etre contre-passee';
  end if;
  if exists (select 1 from ecritures where contrepasse_id = e.id) then
    raise exception 'Cette ecriture a deja une contre-passation';
  end if;
  insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, numero_piece, libelle, document_id, origine, contrepasse_id)
  values (e.organisation_id, e.journal_id, e.periode_id, p_date, e.numero_piece,
          coalesce(p_libelle, 'Contre-passation : ' || e.libelle), e.document_id, 'manuel', e.id)
  returning id into nouvelle;
  insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, tiers_id, libelle, debit, credit)
  select organisation_id, nouvelle, compte_id, tiers_id, libelle, credit, debit
  from lignes_ecriture where ecriture_id = e.id;
  if not (select separation_des_taches from organisations where id = e.organisation_id) then
    update ecritures set statut = 'validee' where id = nouvelle;
  end if;
  return nouvelle;
end;
$$;

-- 2. Variation de stock : un compte de stock n'est aligne sur le stock suivi que si des mouvements existent.
--    Sans cela, un stock repris en a-nouveaux mais pas encore saisi article par article etait remis a zero.
create or replace function valeur_stock(p_org uuid, p_date date)
returns table (compte_stock text, compte_variation text, valeur bigint)
language sql stable as $$
  select a.compte_stock, a.compte_variation, sum(m.valeur)::bigint
  from articles a join mouvements_stock m on m.article_id = a.id and m.date_mouvement <= p_date
  where a.organisation_id = p_org
  group by a.compte_stock, a.compte_variation;
$$;
