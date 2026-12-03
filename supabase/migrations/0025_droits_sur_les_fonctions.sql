-- Les fonctions ne sont appelables que par les utilisateurs connectes. Les fonctions de declenchement n'ont besoin d'aucun droit d'appel.
do $$
declare f record;
begin
  for f in
    select p.oid::regprocedure as signature, p.prorettype = 'trigger'::regtype as declencheur
    from pg_proc p
    join pg_namespace n on n.oid = p.pronamespace
    where n.nspname = 'public' and p.prokind = 'f'
      and not exists (select 1 from pg_depend d where d.objid = p.oid and d.deptype = 'e')
  loop
    execute format('revoke execute on function %s from public', f.signature);
    if exists (select 1 from pg_roles where rolname = 'anon') then
      execute format('revoke execute on function %s from anon', f.signature);
    end if;
    if f.declencheur then
      execute format('revoke execute on function %s from authenticated', f.signature);
    else
      execute format('grant execute on function %s to authenticated', f.signature);
    end if;
  end loop;
end $$;
