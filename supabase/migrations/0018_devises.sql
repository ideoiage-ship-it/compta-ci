-- Operations en devises. La comptabilite reste tenue en francs CFA ; chaque ligne peut porter en plus
-- son montant d'origine en devise. Les cours sont des donnees datees, saisies par l'entreprise.

alter table lignes_ecriture add column devise text check (devise ~ '^[A-Z]{3}$');
alter table lignes_ecriture add column montant_devise numeric(18, 2) check (montant_devise >= 0);
alter table lignes_ecriture add constraint lignes_ecriture_devise_complete check ((devise is null) = (montant_devise is null));

create table cours_devises (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  devise text not null check (devise ~ '^[A-Z]{3}$'),
  date_cours date not null,
  cours numeric(18, 6) not null check (cours > 0),      -- francs CFA pour une unite de la devise
  source text,
  unique (organisation_id, devise, date_cours)
);
alter table cours_devises enable row level security;
create policy cours_devises_lecture on cours_devises for select to authenticated using (est_membre(organisation_id));
create policy cours_devises_gestion on cours_devises for all to authenticated
  using (a_role(organisation_id, array['proprietaire', 'comptable']::role_membre[]))
  with check (a_role(organisation_id, array['proprietaire', 'comptable']::role_membre[]));
grant select, insert, update, delete on cours_devises to authenticated;
create trigger audit_cours_devises after insert or update or delete on cours_devises for each row execute function tracer_audit();

-- Parite fixe entre le franc CFA de l'UEMOA et l'euro.
insert into regles_fiscales (pays, impot, code, parametres, date_debut, reference_legale)
values ('CI', 'CHANGE', 'EUR', '{"cours": 655.957}', date '1999-01-01', 'Parite fixe du franc CFA avec l''euro');

insert into modeles_comptes (referentiel, numero, libelle) values
  ('SYSCOHADA', '478', 'Écarts de conversion-Actif'),
  ('SYSCOHADA', '479', 'Écarts de conversion-Passif')
on conflict do nothing;
insert into comptes (organisation_id, numero, libelle)
select o.id, m.numero, m.libelle from organisations o join modeles_comptes m on m.referentiel = o.referentiel
where m.numero in ('478', '479') on conflict do nothing;
