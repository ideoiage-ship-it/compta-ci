-- Paie : salaries, bulletins, ITS, CNPS, CMU et taxes sur salaires a la charge de l'employeur.
-- Aucun taux n'est ecrit dans le code : tout vient de la table regles_fiscales, datee.
-- Sources consultees en novembre 2026 (publications DGI et CNPS reprises par plusieurs guides de paie).
-- A CONFIRMER par un expert-comptable : plafond des prestations familiales et des accidents du travail
-- (75 000 ou 70 000 selon les sources), repartition de la CMU, taux de la contribution employeur.

insert into regles_fiscales (pays, impot, code, parametres, date_debut, reference_legale) values
('CI', 'ITS', 'bareme_mensuel',
 '{"tranches": [{"jusqu_a": 75000, "taux": 0}, {"jusqu_a": 240000, "taux": 0.16}, {"jusqu_a": 800000, "taux": 0.21},
                {"jusqu_a": 2400000, "taux": 0.24}, {"jusqu_a": 8000000, "taux": 0.28}, {"jusqu_a": null, "taux": 0.32}]}',
 date '2024-01-01', 'CGI art. 119 bis, reforme de l''ITS (annexe fiscale 2024). A confirmer.'),
('CI', 'ITS', 'reduction_charges_famille',
 '{"par_demi_part": 5500, "parts_max": 5}',
 date '2024-01-01', 'CGI art. 120 : reduction d''impot pour charges de famille. A confirmer.'),
('CI', 'CNPS', 'retraite',
 '{"taux_salarie": 0.063, "taux_employeur": 0.077, "plafond": 3375000}',
 date '2023-01-01', 'CNPS : 14 % dont 6,3 % salarie, plafond 45 fois le SMIG. A confirmer.'),
('CI', 'CNPS', 'prestations_familiales',
 '{"taux_employeur": 0.05, "plafond": 75000}',
 date '2023-01-01', 'CNPS. Plafond a confirmer (75 000 ou 70 000 selon les sources).'),
('CI', 'CNPS', 'maternite',
 '{"taux_employeur": 0.0075, "plafond": 75000}',
 date '2023-01-01', 'CNPS. Plafond a confirmer.'),
('CI', 'CNPS', 'accidents_du_travail',
 '{"taux_min": 0.02, "taux_max": 0.05, "plafond": 75000}',
 date '2023-01-01', 'CNPS : taux notifie a chaque employeur selon son activite. Plafond a confirmer.'),
('CI', 'CMU', 'cotisation',
 '{"par_personne_salarie": 500, "par_personne_employeur": 500}',
 date '2019-07-01', 'Couverture maladie universelle : 1 000 F par personne couverte, partages. A confirmer.'),
('CI', 'TAXES_SALAIRES', 'employeur',
 '{"contribution_local": 0.012, "contribution_expatrie": 0.104, "apprentissage": 0.004, "formation_continue": 0.012}',
 date '2024-01-01', 'CGI art. 134 a 146 et FDFP : 2,8 % au total pour le personnel local, 12 % pour le personnel expatrie. A confirmer.');

alter table organisations add column taux_accident_travail numeric(5, 4) not null default 0.02
  check (taux_accident_travail between 0 and 0.2);

-- Compte utilise par la paie et absent du plan de base.
insert into modeles_comptes (referentiel, numero, libelle) values
  ('SYSCOHADA', '663', 'Indemnités forfaitaires versées au personnel')
on conflict do nothing;
insert into comptes (organisation_id, numero, libelle)
select o.id, m.numero, m.libelle from organisations o cross join modeles_comptes m
where m.referentiel = o.referentiel and m.numero = '663'
on conflict do nothing;

create type statut_bulletin as enum ('calcule', 'comptabilise');

create table salaries (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  matricule text not null,
  nom text not null,
  numero_cnps text,
  emploi text,
  date_embauche date not null,
  date_sortie date,
  salaire_base bigint not null check (salaire_base >= 0),
  indemnite_transport bigint not null default 0 check (indemnite_transport >= 0),   -- non imposable, non soumise
  parts numeric(2, 1) not null default 1 check (parts between 1 and 5 and parts * 2 = floor(parts * 2)),
  personnes_cmu int not null default 1 check (personnes_cmu >= 0),
  expatrie boolean not null default false,
  check (date_sortie is null or date_sortie >= date_embauche),
  unique (organisation_id, matricule)
);

create table bulletins (
  id uuid primary key default gen_random_uuid(),
  organisation_id uuid not null references organisations (id) on delete cascade,
  salarie_id uuid not null references salaries (id),
  mois date not null check (extract(day from mois) = 1),
  brut_imposable bigint not null,
  indemnites_non_imposables bigint not null default 0,
  its bigint not null,
  cnps_salarie bigint not null,
  cmu_salarie bigint not null,
  net_a_payer bigint not null,
  cnps_employeur bigint not null,
  cmu_employeur bigint not null,
  taxes_employeur bigint not null,
  detail jsonb not null,
  statut statut_bulletin not null default 'calcule',
  ecriture_id uuid references ecritures (id),
  unique (salarie_id, mois)
);
create index bulletins_org_mois_idx on bulletins (organisation_id, mois);

-- Un bulletin comptabilise est definitif.
create function bulletins_garde() returns trigger
language plpgsql as $$
begin
  if old.statut = 'comptabilise' then
    raise exception 'Bulletin comptabilise : il ne se modifie ni ne se supprime';
  end if;
  return coalesce(new, old);
end;
$$;
create trigger bulletins_garde before update or delete on bulletins for each row execute function bulletins_garde();

-- La paie est confidentielle : seuls le proprietaire, le comptable, l'expert-comptable et l'auditeur la lisent.
do $$
declare t text;
begin
  foreach t in array array['salaries', 'bulletins'] loop
    execute format('alter table %I enable row level security', t);
    execute format(
      'create policy %I on %I for select to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'', ''expert_comptable'', ''auditeur'']::role_membre[]))',
      t || '_lecture', t);
    execute format(
      'create policy %I on %I for all to authenticated using (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[])) with check (a_role(organisation_id, array[''proprietaire'', ''comptable'']::role_membre[]))',
      t || '_gestion', t);
    execute format('grant select, insert, update, delete on %I to authenticated', t);
  end loop;
end $$;

create trigger audit_salaries after insert or update or delete on salaries for each row execute function tracer_audit();
create trigger audit_bulletins after insert or update or delete on bulletins for each row execute function tracer_audit();
