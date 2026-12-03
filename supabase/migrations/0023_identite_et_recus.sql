-- Identite de l'entreprise sur les documents imprimes : coordonnees, logo, signataire.
-- Recus de reglement numerotes sans rupture.

alter table organisations add column adresse text;
alter table organisations add column telephone text;
alter table organisations add column email text;
alter table organisations add column rccm text;
alter table organisations add column signataire_nom text;
alter table organisations add column signataire_qualite text;
-- Le logo est garde avec l'organisation, en PNG ou en JPEG : ces formats ne peuvent pas contenir de script.
-- La taille est bornee pour ne pas alourdir chaque document imprime.
alter table organisations add column logo text
  check (logo is null or (logo ~ '^data:image/(png|jpeg);base64,[A-Za-z0-9+/=]+$' and length(logo) <= 200000));

alter table reglements add column numero text;
create unique index reglements_numero_idx on reglements (organisation_id, numero);

-- Un reglement enregistre ne se modifie ni ne se supprime : une erreur se corrige par une contre-passation.
create function reglements_garde() returns trigger
language plpgsql as $$
begin
  raise exception 'Un reglement enregistre est definitif';
end;
$$;
create trigger reglements_garde before update or delete on reglements for each row execute function reglements_garde();
