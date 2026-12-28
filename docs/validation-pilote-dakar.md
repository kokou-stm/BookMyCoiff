# Grille de validation MVP bêta — pilote de Dakar

Cette grille sert à préparer une validation manuelle du parcours principal avant le pilote. Elle décrit des vérifications à réaliser; elle ne remplace pas les contrôles automatisés du dépôt et ne signifie pas que chaque fonction est déjà intégrée à `master`.

## Périmètre du pilote

- Ouest-Foire
- Yoff Aéroport
- Scat Urbam
- Liberté et environs

La découverte terrain vise environ 8 à 12 entretiens avec des barbiers et 15 à 20 retours de clients. Ces volumes sont des objectifs de recherche produit, pas des critères techniques bloquants de mise en ligne.

## Parcours client

### Découverte et fiche salon

- [ ] Rechercher un salon par nom, prestation ou quartier.
- [ ] Utiliser « Autour de moi » et vérifier que les résultats sont triés par distance.
- [ ] Ouvrir une fiche et vérifier les prestations, tarifs, durées, horaires, équipe, adresse et moyens de contact.
- [ ] Vérifier que les notes de base et les avis clients sont identifiés séparément lorsqu’ils sont disponibles.
- [ ] Tester la fiche sur téléphone, avec une largeur d’écran réduite.

### Réservation et suivi

- [ ] Réserver sans compte avec une prestation, une date et un créneau disponible.
- [ ] Vérifier qu’un créneau déjà pris n’est plus proposé.
- [ ] Vérifier l’affichage du code et du QR code de réservation.
- [ ] Retrouver la réservation avec le code et le téléphone utilisés lors de la réservation.
- [ ] Déplacer ou annuler la réservation et vérifier le statut affiché.
- [ ] Répéter la réservation avec un compte client et vérifier qu’elle apparaît dans « Mes réservations ».
- [ ] Signaler un retard et vérifier qu’il apparaît dans l’espace salon.

## Parcours salon

- [ ] Créer ou ouvrir un compte gérant et confirmer que seuls ses salons sont accessibles.
- [ ] Configurer au moins une prestation, un professionnel réservable, ses horaires et les horaires du salon.
- [ ] Vérifier qu’un salon incomplet ne propose pas de créneaux indisponibles.
- [ ] Consulter les rendez-vous du jour, puis marquer un rendez-vous « Venu » ou « Absent ».
- [ ] Vérifier que les rendez-vous annulés restent distingués des rendez-vous actifs dans l’agenda.
- [ ] Modifier les informations du salon et confirmer leur affichage sur la fiche publique.

## Notifications et échanges

- [ ] En environnement configuré, vérifier l’e-mail de confirmation, de déplacement et d’annulation.
- [ ] Vérifier le rappel envoyé la veille du rendez-vous et éviter un doublon après un envoi réussi.
- [ ] Sur les branches de revue, vérifier que le client et le gérant n’accèdent qu’aux conversations de leurs salons.
- [ ] Après intégration des avis, vérifier qu’un avis est disponible uniquement pour le client propriétaire d’une réservation marquée « Venu ».

Le chat est proposé dans [la PR #2](https://github.com/kokou-stm/BookMyCoiff/pull/2). Le parcours d’avis est proposé dans [la PR #3](https://github.com/kokou-stm/BookMyCoiff/pull/3). Leur présence sur une branche ou dans une PR ne vaut pas intégration à `master`.

## À relever pendant la validation terrain

- Les services et appellations que les clients recherchent spontanément.
- Les prestations, durées, prix et horaires que les salons veulent afficher.
- Les clients qui se présentent spontanément, à interroger avec les clients et les barbiers.
- Les points où un client ou un gérant hésite, abandonne ou demande une explication.
- Les écarts entre la disponibilité affichée et la disponibilité réellement tenue par le salon.
- Les besoins de notification réellement utiles aux deux côtés.

La fidélité, le parrainage, le paiement en ligne et la boutique restent hors du parcours principal de cette grille; ils sont à traiter après validation du pilote ou selon une décision produit distincte.
