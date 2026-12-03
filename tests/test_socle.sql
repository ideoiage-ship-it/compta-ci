-- Tests du socle comptable. Chaque bloc leve une exception si la regle n'est pas respectee.
\set ON_ERROR_STOP on

insert into auth.users (id) values
  ('00000000-0000-0000-0000-00000000000a'),
  ('00000000-0000-0000-0000-00000000000b'),
  ('00000000-0000-0000-0000-00000000000c');

set role authenticated;
select set_config('request.jwt.claim.sub', '00000000-0000-0000-0000-00000000000a', false);

select creer_organisation('Menuiserie Test SARL', '1234567A', 'SARL', 'reel_normal', 'entreprise', date '2026-01-01') as org \gset

do $$
declare
  org uuid := (select id from organisations limit 1);
  jach uuid; e1 uuid; e2 uuid; e3 uuid; cp uuid;
  c601 uuid; c4452 uuid; c401 uuid;
  n int; ok boolean;
begin
  select count(*) into n from periodes where organisation_id = org;
  assert n = 12, 'attendu 12 periodes, obtenu ' || n;
  select count(*) into n from comptes where organisation_id = org;
  assert n > 100, 'plan de comptes non copie';

  select id into jach from journaux where organisation_id = org and code = 'ACH';
  select id into c601 from comptes where organisation_id = org and numero = '601';
  select id into c4452 from comptes where organisation_id = org and numero = '4452';
  select id into c401 from comptes where organisation_id = org and numero = '401';

  -- 1. Ecriture equilibree : achat 100 000 HT, TVA 18 000, fournisseur 118 000
  insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle)
  values (org, jach, (select id from periodes limit 1), date '2026-03-15', 'Achat marchandises') returning id into e1;
  insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values
    (org, e1, c601, 100000, 0), (org, e1, c4452, 18000, 0), (org, e1, c401, 0, 118000);
  update ecritures set statut = 'validee' where id = e1;
  assert (select extract(month from p.date_debut) from ecritures e join periodes p on p.id = e.periode_id where e.id = e1) = 3,
    'periode non rattachee automatiquement';
  raise notice 'OK 1 : ecriture equilibree validee, periode rattachee';

  -- 2. Ecriture desequilibree refusee
  insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle)
  values (org, jach, (select id from periodes limit 1), date '2026-03-16', 'Desequilibree') returning id into e2;
  insert into lignes_ecriture (organisation_id, ecriture_id, compte_id, debit, credit) values
    (org, e2, c601, 50000, 0), (org, e2, c401, 0, 40000);
  ok := false;
  begin update ecritures set statut = 'validee' where id = e2; exception when others then ok := true; end;
  assert ok, 'ecriture desequilibree acceptee';
  raise notice 'OK 2 : ecriture desequilibree refusee';

  -- 3. Ecriture validee intangible
  ok := false;
  begin update ecritures set libelle = 'Modifie' where id = e1; exception when others then ok := true; end;
  assert ok, 'modification d''une ecriture validee acceptee';
  ok := false;
  begin update lignes_ecriture set debit = 1 where ecriture_id = e1 and compte_id = c601; exception when others then ok := true; end;
  assert ok, 'modification d''une ligne validee acceptee';
  ok := false;
  begin delete from ecritures where id = e1; exception when others then ok := true; end;
  assert ok, 'suppression d''une ecriture validee acceptee';
  raise notice 'OK 3 : ecriture validee intangible';

  -- 4. Contre-passation
  cp := contrepasser_ecriture(e1, date '2026-03-20');
  select count(*) into n from balance where organisation_id = org and solde <> 0;
  assert n = 0, 'la contre-passation ne solde pas les comptes';
  raise notice 'OK 4 : contre-passation solde les comptes';

  -- 5. Periode cloturee
  update periodes set statut = 'cloturee' where organisation_id = org and date_debut = date '2026-01-01';
  ok := false;
  begin
    insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle)
    values (org, jach, (select id from periodes limit 1), date '2026-01-10', 'Hors delai');
  exception when others then ok := true; end;
  assert ok, 'ecriture acceptee dans une periode cloturee';
  raise notice 'OK 5 : periode cloturee verrouillee';

  -- 6. Piste d'audit
  select count(*) into n from journal_audit where organisation_id = org;
  assert n > 5, 'piste d''audit vide';
  raise notice 'OK 6 : piste d''audit alimentee (% lignes)', n;
end $$;

-- 7. Cloisonnement : un autre utilisateur ne voit rien et ne peut rien ecrire
select set_config('request.jwt.claim.sub', '00000000-0000-0000-0000-00000000000b', false);
do $$
declare n int; ok boolean := false; org uuid;
begin
  select count(*) into n from organisations; assert n = 0, 'organisation visible par un tiers';
  select count(*) into n from ecritures; assert n = 0, 'ecritures visibles par un tiers';
  select count(*) into n from grand_livre; assert n = 0, 'grand livre visible par un tiers';
  select count(*) into n from journal_audit; assert n = 0, 'audit visible par un tiers';
  raise notice 'OK 7 : cloisonnement entre organisations';
end $$;

-- 8. Role lecteur : lit mais n'ecrit pas
reset role;
insert into membres (organisation_id, utilisateur_id, role)
select id, '00000000-0000-0000-0000-00000000000c', 'lecteur' from organisations;
set role authenticated;
select set_config('request.jwt.claim.sub', '00000000-0000-0000-0000-00000000000c', false);
do $$
declare n int; ok boolean := false; org uuid;
begin
  select id into org from organisations;
  assert org is not null, 'le lecteur ne voit pas son organisation';
  select count(*) into n from grand_livre; assert n = 6, 'le lecteur devrait voir 6 lignes, vu ' || n;
  begin
    insert into ecritures (organisation_id, journal_id, periode_id, date_ecriture, libelle)
    values (org, (select id from journaux limit 1), (select id from periodes limit 1), date '2026-04-01', 'Interdit');
  exception when others then ok := true; end;
  assert ok, 'le lecteur a pu ecrire';
  raise notice 'OK 8 : le lecteur lit sans ecrire';
end $$;
