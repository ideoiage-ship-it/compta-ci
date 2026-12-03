# Code signing policy (politique de signature du code)

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org/).

Signature de code gratuite fournie par SignPath.io, certificat de la SignPath Foundation. Cette signature est demandee pour les installateurs Windows de Compta-CI, construits automatiquement a partir du code public de ce depot (voir `.github/workflows/installateur-windows.yml`).

## Roles

| Role | Personne |
|---|---|
| Auteur (committer de confiance) | Atse Gerard Adopo, `ideoiage-ship-it` |
| Relecteur (modifications venant d'autres personnes) | Atse Gerard Adopo |
| Approbateur (chaque demande de signature) | Atse Gerard Adopo |

Tous les membres de l'equipe utilisent l'authentification a plusieurs facteurs pour GitHub et SignPath.

## Ce qui est signe

Uniquement les binaires de Compta-CI construits depuis ce depot. Chaque version est approuvee a la main avant signature.

## Confidentialite

Voir [CONFIDENTIALITE.md](CONFIDENTIALITE.md) : le programme ne transmet pas d'informations a d'autres systemes en ligne sans demande de l'utilisateur.
