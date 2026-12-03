-- Modeles officiels de declaration, par pays. Chaque declaration produite par l'application
-- suit les rubriques et les lignes du formulaire de l'administration concernee.
-- Un nouveau pays ou une nouvelle version de formulaire s'ajoute par une ligne de donnees.

create table modeles_declarations (
  id uuid primary key default gen_random_uuid(),
  pays text not null,
  type text not null,
  administration text not null,
  libelle text not null,
  version text not null,
  date_debut date not null,
  date_fin date,
  source text not null,
  -- [{code, libelle, rubrique, mode: 'calcule' | 'saisie' | 'formule', cle?: nom de la valeur calculee}]
  lignes jsonb not null,
  unique (pays, type, version)
);

alter table modeles_declarations enable row level security;
create policy modeles_declarations_lecture on modeles_declarations for select to authenticated using (true);
grant select on modeles_declarations to authenticated;

-- Declaration de TVA, Cote d'Ivoire. Lignes reprises du guide utilisateur du portail e-impots de la DGI.
-- Le guide porte un copyright de 2016 : la version en vigueur est a confirmer sur le portail avant tout depot.
insert into modeles_declarations (pays, type, administration, libelle, version, date_debut, source, lignes) values
('CI', 'TVA', 'DGI', 'Taxe sur la valeur ajoutée', 'guide-e-impots', date '2016-01-01',
 'https://e-impots.gouv.ci/guide/guide-utilisateur-connecte.pdf',
 '[
  {"code": "1.1", "rubrique": "Chiffre d''affaires", "libelle": "Chiffre d''affaires total HT", "mode": "calcule", "cle": "ca_total"},
  {"code": "1.2", "rubrique": "Chiffre d''affaires", "libelle": "Exportations", "mode": "saisie"},
  {"code": "1.3", "rubrique": "Chiffre d''affaires", "libelle": "Opérations exonérées légales", "mode": "saisie"},
  {"code": "1.4", "rubrique": "Chiffre d''affaires", "libelle": "Opérations exonérées conventionnelles", "mode": "saisie"},
  {"code": "1.5", "rubrique": "Chiffre d''affaires", "libelle": "Autres opérations non taxables", "mode": "calcule", "cle": "ca_non_taxable"},
  {"code": "1.6", "rubrique": "Chiffre d''affaires", "libelle": "Différence", "mode": "formule", "cle": "ca_difference"},
  {"code": "1.7", "rubrique": "Chiffre d''affaires", "libelle": "Livraisons à soi même taxables", "mode": "saisie"},
  {"code": "1.8", "rubrique": "Chiffre d''affaires", "libelle": "Chiffre d''affaires taxable HT", "mode": "formule", "cle": "ca_taxable"},
  {"code": "2.1", "rubrique": "Liquidation de la taxe", "libelle": "Chiffre d''affaires taxable HT (taux 18%)", "mode": "calcule", "cle": "base_18"},
  {"code": "2.2", "rubrique": "Liquidation de la taxe", "libelle": "Chiffre d''affaires taxable HT (taux 9%)", "mode": "saisie"},
  {"code": "2.3", "rubrique": "Liquidation de la taxe", "libelle": "Chiffre d''affaires taxable HT (taux 21.31%)", "mode": "saisie"},
  {"code": "2.4", "rubrique": "Liquidation de la taxe", "libelle": "Montant de la Taxe", "mode": "calcule", "cle": "taxe_18"},
  {"code": "2.5", "rubrique": "Liquidation de la taxe", "libelle": "Montant de la Taxe", "mode": "saisie"},
  {"code": "2.6", "rubrique": "Liquidation de la taxe", "libelle": "Montant de la Taxe", "mode": "saisie"},
  {"code": "3.1", "rubrique": "Liquidation de la taxe", "libelle": "Régularisation TVA antérieurement déduite à reverser", "mode": "saisie"},
  {"code": "4.1", "rubrique": "Liquidation de la taxe", "libelle": "Total TVA brute", "mode": "formule", "cle": "tva_brute"},
  {"code": "5.1", "rubrique": "Déductions et solde", "libelle": "Taxes déductibles du mois", "mode": "calcule", "cle": "deductible"},
  {"code": "5.2", "rubrique": "Déductions et solde", "libelle": "Crédit reporté du mois précédent", "mode": "calcule", "cle": "credit_anterieur"},
  {"code": "5.3", "rubrique": "Déductions et solde", "libelle": "Total déduction", "mode": "formule", "cle": "total_deduction"},
  {"code": "6.1", "rubrique": "Déductions et solde", "libelle": "TVA nette à payer", "mode": "formule", "cle": "a_payer"},
  {"code": "6.2", "rubrique": "Déductions et solde", "libelle": "Crédit à reporter", "mode": "formule", "cle": "credit_a_reporter"},
  {"code": "6.3", "rubrique": "Déductions et solde", "libelle": "Crédit demandé en remboursement", "mode": "saisie"}
 ]'),

-- Impots sur les traitements et salaires : structure des rubriques seulement, en attendant le module de paie.
('CI', 'ITS', 'DGI', 'Impôts sur les traitements et salaires', 'guide-e-impots', date '2016-01-01',
 'https://e-impots.gouv.ci/guide/guide-utilisateur-connecte.pdf',
 '[
  {"code": "1", "rubrique": "Rémunérations et avantages", "libelle": "Rémunérations versées, avantages en nature, montant total brut, revenu net imposable (lignes 1.1 à 1.10)", "mode": "saisie"},
  {"code": "2", "rubrique": "Impôt sur salaire, contribution nationale et IGR", "libelle": "Bases et montants (lignes 2.1 à 2.6)", "mode": "saisie"},
  {"code": "6", "rubrique": "Total des retenues aux salariés", "libelle": "Total des retenues (ligne 6.1)", "mode": "saisie"},
  {"code": "7", "rubrique": "Contributions pour le personnel local et expatrié", "libelle": "Contributions employeur (lignes 7.1 à 7.11)", "mode": "saisie"},
  {"code": "8", "rubrique": "Contribution nationale sur l''ensemble du personnel", "libelle": "Lignes 8.1 à 8.3", "mode": "saisie"},
  {"code": "9", "rubrique": "Total des contributions", "libelle": "Ligne 9.1", "mode": "saisie"},
  {"code": "11", "rubrique": "Régularisation", "libelle": "Ligne 11.1", "mode": "saisie"},
  {"code": "12", "rubrique": "Montant total de l''ITS à payer", "libelle": "Ligne 12.1", "mode": "saisie"}
 ]');
