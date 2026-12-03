# Compta-CI

Logiciel comptable et fiscal pour les entreprises et institutions de Côte d'Ivoire, au référentiel SYSCOHADA révisé.

## Contenu

| Dossier | Rôle |
| --- | --- |
| `supabase/migrations/` | Schéma PostgreSQL, à appliquer dans l'ordre des numéros |
| `service/compta/` | Service Python : lecture des pièces, imputation, états, TVA, ventes, trésorerie, clôture |
| `service/tests/` | Tests du service, sur une base PostgreSQL locale |
| `tests/` | Tests SQL du socle et imitation locale de Supabase |
| `prototype/` | Prototype cliquable, données d'exemple |
| `scripts/test_local.sh` | Reconstruit la base de test et rejoue tous les tests |

## Modules du service

| Fichier | Fonction |
| --- | --- |
| `lecture.py` | Lecture d'une facture par un modèle d'IA (demande une clé d'API) |
| `controles.py` | Contrôles de cohérence d'une facture lue |
| `imputation.py` | Proposition d'écriture et score de confiance |
| `pipeline.py` | Du fichier téléversé à l'écriture, apprentissage des corrections |
| `etats.py` | Balance, compte de résultat, bilan |
| `fiscalite.py` | Déclaration et liquidation de la TVA |
| `ventes.py` | Factures clients, avoirs, encaissements, balance âgée |
| `tresorerie.py` | Import de relevés, rapprochement, annulation |
| `outils.py` | Export, import, validation en lot, écritures récurrentes, contrôles avant clôture |
| `cloture.py` | Amortissements, clôture d'exercice, à-nouveaux |
| `audit.py` | Contrôles sur écritures, ruptures de numérotation, loi de Benford, échantillon, dossier d'audit |
| `devises.py` | Factures et règlements en devise, écarts de change, réévaluation à la clôture |
| `consolidation.py` | Comptes combinés d'un groupe avec élimination des opérations réciproques |
| `rh.py` | Contrats, congés, absences, alertes |
| `production.py` | Nomenclatures, ordres de fabrication, coût de revient |
| `creation.py` | Dossier de création d'entreprise, puis ouverture de la comptabilité |
| `impression.py` | Aperçu et impression au format A4 de 22 documents, avec logo, coordonnées, pagination et montants en toutes lettres : états financiers, livres comptables, déclarations, paie, attestations, contrat, factures, reçus, stock, audit |
| `imports.py` | Relevés de banque et de monnaie électronique en CSV ou Excel, reprise d'écritures depuis un FEC (Sage) ou un journal QuickBooks |
| `liasse.py` | Bilan, compte de résultat et tableau des flux de trésorerie au modèle SYSCOHADA, avec l'exercice précédent |
| `stocks.py` | Articles, mouvements au coût moyen pondéré, inventaire physique, variation de stock |
| `paie.py` | Bulletins, ITS, CNPS, CMU, taxes sur salaires, écriture de paie, états CNPS et ITS |

## API

Le dossier `service/api` expose le moteur aux applications web et mobile : 56 routes sous `/v1` (comptabilité, ventes, banque, paie, stocks et inventaire, production, devises, groupes, RH, audit, création d'entreprise), dont les notes annexes de la liasse (`/v1/entreprises/{org}/annexes`), décrites dans `service/openapi.json`.

- Le jeton de connexion émis par Supabase Auth est vérifié à chaque appel (signature, expiration, public visé).
- La base travaille ensuite au nom de l'utilisateur : le cloisonnement entre entreprises, les rôles et la séparation des tâches sont appliqués par la base, pas par l'API.
- Une entreprise dont l'utilisateur n'est pas membre répond « introuvable ».
- Les refus sont lisibles : 422 pour une saisie ou une règle du moteur, 409 pour une règle garantie par la base, 403 pour un droit manquant.

Pour la lancer, copier `service/.env.exemple` en `.env`, le remplir, puis :

```
cd service && pip install -r requirements.txt && uvicorn api.app:app --env-file .env
```

La certification des factures reste simulée et le dépôt de pièces répond « non activé » tant que la clé de lecture n'est pas posée sur le serveur.

## Documents imprimables

Chaque document sort en une page HTML autonome qui sert d'aperçu à l'écran et s'imprime ou s'enregistre en PDF depuis le navigateur. Le dossier `exemples/` contient 19 documents de l'entreprise de démonstration, en HTML et en PDF. Pour les refaire après les tests :

```
python3 scripts/exemples_impression.py exemples
```

## Lancer les tests

Sur une machine avec PostgreSQL 16 et Python 3 :

```
pip install "psycopg[binary]" pytest
bash scripts/test_local.sh
```

## À valider avant toute mise en service

- Plan de comptes : noyau de départ, à compléter depuis le plan SYSCOHADA révisé officiel.
- Imputations et sous-comptes des profils sectoriels : à relire par un expert-comptable de chaque secteur.
- Règles fiscales : taux, seuils, échéances, exclusions du droit à déduction, à saisir depuis le Code général des impôts.
- Amortissements : calcul mensuel sans prorata en jours.
- Certification FNE : simulée tant que l'accès à l'API de la DGI n'est pas obtenu.
- Lecture par IA : non testée sur de vraies factures.
- Paie : barème ITS, taux CNPS, CMU et taxes sur salaires repris de guides de paie publiés en 2026, à confirmer sur les textes. Le plafond des prestations familiales et des accidents du travail diffère selon les sources (75 000 ou 70 000). Pas de prorata d'entrée ou de sortie, pas d'heures supplémentaires ni d'avantages en nature, pas de régularisation annuelle de l'ITS.
- Stocks : coût moyen pondéré et inventaire intermittent. Les mouvements antidatés sont refusés.
- États financiers officiels : références et rattachement des comptes aux postes repris du SYSCOHADA révisé, à confirmer. Les comptes peu détaillés (281, 283, 23) vont dans un poste par défaut. Les notes annexes ne sont pas produites. Dans le tableau des flux, les dettes sur immobilisations restent dans le passif circulant.
- Audit : la liste des pièces à fournir et la lettre de confirmation sont des modèles de départ, à adapter par le cabinet.
- Reprise de données : les colonnes sont reconnues par leur nom, sans format propre à une banque ou à un opérateur. À essayer sur de vrais relevés (banques ivoiriennes, Wave, Orange Money) et de vrais exports Sage et QuickBooks. Les sous-comptes externes sont rattachés au compte du plan qui commence leur numéro.
- Devises : les écarts de conversion passent par 478 et 479 et sont contre-passés le lendemain ; la provision pour perte de change n'est pas passée. Les factures en devise sont sans TVA.
- Comptes combinés : cumul et élimination des opérations réciproques pour un groupe détenu à 100 %. Ce n'est pas une consolidation complète (pas d'intérêts minoritaires ni de marges internes sur stocks).
- Ressources humaines : 2,2 jours ouvrables de congé par mois de service, à confirmer. Jours fériés et majorations d'ancienneté non gérés.
- Création d'entreprise : étapes, pièces et capital minimum à confirmer auprès du CEPICI. Aucun frais ni délai n'est affiché.
- État annuel des salaires : base de la DISA, pas le formulaire officiel de la CNPS.
- Contrat de travail imprimé : trame de départ à adapter et à faire relire avant signature. Les attestations reprennent une formulation d'usage.
- API : testée en local avec un jeton signé par un secret de test. La vérification par les clés publiques d'un vrai projet Supabase et l'adresse exacte de ces clés restent à confirmer sur le projet. Une connexion est ouverte par appel, sans mise en commun pour l'instant.
- Séparation des tâches : à activer par organisation. Les écritures produites par un traitement (paie, stocks, amortissements, à-nouveaux) en sont exemptées.

## Client web

Le dossier `web/` contient le client web : une page statique (connexion Supabase, entreprises, accueil, écritures, états, ventes, banque, documents imprimables). `web/config.js` ne porte que l'adresse du projet et sa clé publique. `scripts/test_web.py` rejoue un parcours complet dans un navigateur contre l'API locale.

## Licence

Compta-CI est un logiciel libre, publie sous licence GNU GPL version 3 ou ulterieure (voir le fichier LICENSE). Vous pouvez l utiliser, l etudier, le modifier et le redistribuer, a condition de transmettre les memes libertes.

## Installer la version Windows (gratuite)

Telechargez `Compta-CI-Installation-2.1.0.exe` depuis la page Releases du depot, puis lancez-le. Le logiciel fonctionne sans Internet et garde vos donnees sur votre ordinateur. Comme l'installateur n'est pas encore signe, Windows affiche un avertissement : choisissez "Informations complementaires" puis "Executer quand meme".

## Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org/). Roles, perimetre et confidentialite : voir [SIGNATURE.md](SIGNATURE.md) et [CONFIDENTIALITE.md](CONFIDENTIALITE.md).
