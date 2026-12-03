-- Creation d'entreprise de A a Z : un dossier guide l'entrepreneur etape par etape, puis ouvre
-- sa comptabilite avec l'ecriture de constitution du capital.
-- Les etapes sont des donnees par pays et par forme juridique. A CONFIRMER aupres du CEPICI avant mise en service :
-- liste des pieces, ordre des etapes et capital minimum. Aucun frais ni delai n'est affiche tant qu'il n'est pas verifie.

create table modeles_demarches (
  id uuid primary key default gen_random_uuid(),
  pays text not null,
  forme_juridique text not null,
  libelle text not null,
  capital_minimum bigint not null default 0,
  associes_minimum int not null default 1,
  source text not null,
  etapes jsonb not null,           -- [{code, libelle, organisme, pieces: [...]}]
  unique (pays, forme_juridique)
);
alter table modeles_demarches enable row level security;
create policy modeles_demarches_lecture on modeles_demarches for select to authenticated using (true);
grant select on modeles_demarches to authenticated;

create type statut_dossier_creation as enum ('en_cours', 'immatriculee');

create table dossiers_creation (
  id uuid primary key default gen_random_uuid(),
  utilisateur_id uuid not null references auth.users (id) default auth.uid(),
  pays text not null default 'CI',
  forme_juridique text not null,
  denomination text not null,
  objet_social text,
  siege text,
  secteur text not null default 'general',
  capital bigint not null check (capital >= 0),
  associes jsonb not null default '[]',         -- [{nom, apport}]
  etapes_faites jsonb not null default '{}',    -- {code: date}
  rccm text,
  ncc text,
  statut statut_dossier_creation not null default 'en_cours',
  organisation_id uuid references organisations (id),
  cree_le timestamptz not null default now()
);
alter table dossiers_creation enable row level security;
create policy dossiers_creation_proprietaire on dossiers_creation for all to authenticated
  using (utilisateur_id = auth.uid()) with check (utilisateur_id = auth.uid());
grant select, insert, update, delete on dossiers_creation to authenticated;

do $$
declare
  commun jsonb := $j$[
    {"code": "forme", "libelle": "Choisir la forme juridique et répartir le capital entre les associés", "organisme": "Entrepreneur", "pieces": []},
    {"code": "denomination", "libelle": "Vérifier que la dénomination est disponible", "organisme": "CEPICI, registre du commerce", "pieces": ["Dénomination envisagée", "Nom commercial s'il diffère"]},
    {"code": "statuts", "libelle": "Rédiger et signer les statuts", "organisme": "Associés, notaire si nécessaire", "pieces": ["Pièces d'identité des associés et du gérant", "Justificatif du siège social (bail ou titre de propriété)"]},
    {"code": "capital", "libelle": "Déposer le capital et établir la déclaration de souscription et de versement", "organisme": "Banque ou notaire", "pieces": ["Attestation de dépôt des fonds", "Liste des souscripteurs"]},
    {"code": "guichet", "libelle": "Déposer le dossier au guichet unique : registre du commerce, déclaration fiscale d'existence, immatriculation de l'employeur", "organisme": "CEPICI", "pieces": ["Statuts signés", "Déclaration de souscription et de versement", "Casier judiciaire ou déclaration sur l'honneur du dirigeant", "Pièces d'identité", "Justificatif du siège"]},
    {"code": "annonce", "libelle": "Publier l'avis de constitution", "organisme": "Journal d'annonces légales", "pieces": ["Extrait des statuts"]},
    {"code": "banque", "libelle": "Ouvrir le compte bancaire de la société et faire libérer le capital", "organisme": "Banque", "pieces": ["Registre du commerce", "Statuts", "Déclaration fiscale d'existence"]},
    {"code": "impots", "libelle": "Activer l'espace e-impôts et la facture normalisée électronique", "organisme": "Direction générale des impôts", "pieces": ["Numéro de compte contribuable"]},
    {"code": "cnps", "libelle": "Déclarer les premiers salariés", "organisme": "CNPS", "pieces": ["Numéro d'employeur", "Contrats de travail"]}
  ]$j$;
begin
  insert into modeles_demarches (pays, forme_juridique, libelle, capital_minimum, associes_minimum, source, etapes) values
    ('CI', 'SARL', 'Société à responsabilité limitée', 0, 1, 'Acte uniforme OHADA sur les sociétés commerciales et pratique du CEPICI. A confirmer.', commun),
    ('CI', 'SAS', 'Société par actions simplifiée', 0, 1, 'Acte uniforme OHADA sur les sociétés commerciales et pratique du CEPICI. A confirmer.', commun),
    ('CI', 'SA', 'Société anonyme', 10000000, 1, 'Acte uniforme OHADA sur les sociétés commerciales : capital minimum de 10 000 000 F CFA. A confirmer.', commun),
    ('CI', 'EI', 'Entreprise individuelle', 0, 1, 'Pratique du CEPICI. A confirmer.',
     (select jsonb_agg(e) from jsonb_array_elements(commun) e where e->>'code' in ('denomination', 'guichet', 'banque', 'impots', 'cnps')));
end $$;
