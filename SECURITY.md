# Sécurité

DragonControl — par Leksa667 from Netari.

## Signaler une faille

Merci de **ne pas ouvrir d'issue publique** pour une faille de sécurité.
Utilise le signalement privé de GitHub : onglet **Security** du dépôt →
**Report a vulnerability**.

Indique la version (`dc --version`), la version de Windows, les étapes pour
reproduire et l'impact.

## Périmètre

DragonControl est conçu pour relier deux PC qui appartiennent à la même
personne. Une fois deux PC associés, chacun a un contrôle total sur l'autre :
c'est le fonctionnement voulu, pas une faille. Sont en revanche dans le
périmètre : contourner l'association, se connecter sans la clé partagée,
déchiffrer ou modifier le trafic, sortir du dossier de réception, ou piloter
un PC dont le partage a été coupé.
