-- Recuperation du mot de passe sans courriel : code personnel remis une seule fois, conserve sous forme d'empreinte.
alter table local_auth.comptes add column if not exists code_recuperation text;
-- Plus aucun blocage : les comptes bloques par l'ancienne regle sont liberes.
update local_auth.comptes set echecs = 0, bloque_jusqua = null;
