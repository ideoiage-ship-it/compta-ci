-- Comptes d'utilisateurs de la version installée sur ordinateur (sans serveur d'authentification externe).
create schema if not exists local_auth;
create table if not exists local_auth.comptes (
  id uuid primary key references auth.users (id) on delete cascade,
  courriel text not null unique check (courriel = lower(courriel) and position('@' in courriel) > 1),
  empreinte text not null,
  cree_le timestamptz not null default now(),
  echecs integer not null default 0,
  bloque_jusqua timestamptz
);
-- Personne d'autre que le service local ne lit cette table : le rôle des utilisateurs connectés n'y a aucun droit.
revoke all on schema local_auth from public;
revoke all on local_auth.comptes from public;
