-- Separation des taches : celui qui saisit n'est pas celui qui valide, et la cloture releve d'un responsable.
-- La regle s'active par organisation : une petite structure avec une seule personne ne peut pas l'appliquer,
-- un cabinet ou une entreprise auditee doit l'appliquer.

alter table organisations add column separation_des_taches boolean not null default false;

-- Validation : refusee a l'auteur d'une ecriture saisie a la main ou proposee par la lecture automatique.
-- Les ecritures produites par un module (dotations, a-nouveaux, paie, stocks) sont creees et validees
-- dans la meme operation par le traitement lui-meme : elles sont exemptees et restent tracees.
create function ecritures_separation() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if new.statut = 'validee' and old.statut = 'brouillon' and new.origine <> 'module'
     and auth.uid() is not null and old.cree_par = auth.uid()
     and (select separation_des_taches from organisations where id = new.organisation_id) then
    raise exception 'Separation des taches : une ecriture se valide par une autre personne que celle qui l''a saisie';
  end if;
  return new;
end;
$$;
create trigger ecritures_separation before update on ecritures for each row execute function ecritures_separation();

-- L'exemption des ecritures de module ne doit pas devenir un contournement :
-- l'origine d'une ecriture est fixee a sa creation et ne change plus.
create function ecritures_origine_garde() returns trigger
language plpgsql as $$
begin
  if new.origine <> old.origine then
    raise exception 'L''origine d''une ecriture ne se modifie pas';
  end if;
  return new;
end;
$$;
create trigger ecritures_origine_garde before update on ecritures for each row execute function ecritures_origine_garde();

-- Cloture et reouverture : reservees au proprietaire et a l'expert-comptable quand la separation est active.
create function cloture_separation() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if new.statut <> old.statut and auth.uid() is not null
     and (select separation_des_taches from organisations where id = new.organisation_id)
     and not a_role(new.organisation_id, array['proprietaire', 'expert_comptable']::role_membre[]) then
    raise exception 'Separation des taches : la cloture et la reouverture relevent du proprietaire ou de l''expert-comptable';
  end if;
  return new;
end;
$$;
create trigger exercices_separation before update of statut on exercices for each row execute function cloture_separation();
create trigger periodes_separation before update of statut on periodes for each row execute function cloture_separation();

-- Activer ou desactiver la regle est une decision du proprietaire, tracee dans la piste d'audit.
create function organisations_separation_garde() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if new.separation_des_taches is distinct from old.separation_des_taches then
    if auth.uid() is not null and not a_role(new.id, array['proprietaire']::role_membre[]) then
      raise exception 'Seul le proprietaire active ou desactive la separation des taches';
    end if;
    insert into journal_audit (organisation_id, utilisateur_id, action, nom_table, ligne_id, avant, apres)
    values (new.id, auth.uid(), 'UPDATE', 'organisations', new.id,
            jsonb_build_object('separation_des_taches', old.separation_des_taches),
            jsonb_build_object('separation_des_taches', new.separation_des_taches));
  end if;
  return new;
end;
$$;
create trigger organisations_separation_garde before update on organisations for each row execute function organisations_separation_garde();

-- Constat pour l'auditeur, que la regle soit active ou non : qui a valide ses propres saisies.
create view conflits_de_taches with (security_invoker = true) as
select e.organisation_id, e.id as ecriture_id, e.date_ecriture, e.libelle, e.rang, e.cree_par as utilisateur_id, e.validee_le,
       (select coalesce(sum(l.debit), 0) from lignes_ecriture l where l.ecriture_id = e.id) as montant
from ecritures e
where e.statut = 'validee' and e.origine <> 'module' and e.cree_par is not null and e.cree_par = e.validee_par;

grant select on conflits_de_taches to authenticated;
