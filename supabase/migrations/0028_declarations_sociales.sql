-- Declarations sociales annuelles (DISA, DASC) : l'annee de naissance et le sexe figurent sur la declaration individuelle.
alter table salaries add column annee_naissance int check (annee_naissance between 1900 and 2100);
alter table salaries add column sexe text check (sexe in ('M', 'F'));
