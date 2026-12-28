# BookMyCoiff
 
**Plateforme de réservation, de fidélisation clients et de vente d'articles pour la coiffure.**
 
BookMyCoiff est une plateforme web développée avec Django qui connecte les clients aux salons de coiffure et barbiers, facilite la réservation en ligne, améliore la fidélisation et permet la vente de produits professionnels.
 
---
 
## Description
 
BookMyCoiff répond aux besoins des clients (trouver le bon salon rapidement, réserver sans attente, gagner en confiance) et des prestataires (visibilité, gestion du temps et de la capacité, relation client et monétisation).
 
La vision produit couvre la recherche et la réservation auprès de salons, ainsi que des fonctions de fidélisation, de messagerie et de vente. Les fonctions déjà disponibles et celles qui restent à construire sont distinguées ci-dessous.

---

## État d’avancement

### Côté client — disponible

- Recherche et consultation des salons publiés, avec filtres et fiche détaillée.
- Réservation sans compte : prestation, professionnel, date et heure.
- Code de réservation et QR code.
- Consultation, annulation et déplacement d’une réservation.
- Création de compte client et accès à ses réservations.
- Signalement d’un retard.
- Notifications par e-mail pour les événements de réservation et rappel la veille. L’envoi en production dépend de la configuration SMTP.

### Côté salon — disponible

- Inscription du salon et connexion du gérant.
- Gestion des réservations, prestations, professionnels, horaires et absences.
- Mise à jour de la fiche du salon.
- Changement et réinitialisation du mot de passe.

### À construire

- Messagerie simple entre client et salon.
- Avis et notes.
- Fidélité et parrainage.
- Paiement en ligne, boutique et gestion des commandes.
- Services à domicile et parcours de validation des prestataires indépendants.

Les fonctions disponibles sont décrites d’après le code et les routes présentes dans le dépôt. La configuration de production et les services externes peuvent conditionner leur fonctionnement.

## Docs
Documentation Word (brouillon) : [lien vers le document](https://docs.google.com/document/d/1vaJXxq72N8pdWMHnOw1gvr8BpvN97334knPUoGiQbbg/edit?tab=t.0).

La validation manuelle du pilote est décrite dans [la grille MVP bêta de Dakar](docs/validation-pilote-dakar.md).

## Vision fonctionnelle à terme
 
Cette section présente les fonctions visées par le produit; elles ne sont pas toutes implémentées.
 
### Côté Client
- Recherche de salons proches avec géolocalisation, distance et notes (note de base + avis clients)
- Filtres rapides (budget, services, note, distance, etc.)
- Fiche salon complète :
  - Photos du cadre et des réalisations
  - Catalogue des services avec prix et durée
  - Liste des équipements
  - Professionnels et leurs notes individuelles
  - Témoignages clients
  - Créneaux disponibles par professionnel
- Réservation d'un créneau précis (avec un barbier préféré)
- Option services à domicile
- Chat ou contact direct avec le salon
- Programme de fidélité (points) et système de parrainage
- Avis et notations (salon + professionnel)
### Côté Prestataire (Salon & Indépendants)
- Visibilité accrue sur le marché local
- Gestion des horaires d'ouverture / fermeture
- Définition manuelle des créneaux disponibles chaque jour
- Attribution d'une durée précise à chaque service (+ marge d'incertitude)
- Gestion de la capacité (nombre de postes et de professionnels)
- Publication de promotions (notifiées aux clients)
- Suivi des avis et notes
- Outils de fidélisation (tarifs spéciaux, points de fidélité)
- Possibilité pour les indépendants (sans salon physique) de proposer leurs services (avec validation de profil)
### Espace Boutique
- Vente d'articles de coiffure (peignes, ciseaux, produits afro, etc.)
- Recommandations de produits aux clients
- Gestion des stocks et commandes (côté admin / prestataire)
### Fonctionnalités transverses
- Système de paiement (avec répartition commission plateforme / salon)
- Gestion des annulations et modifications de réservation
- Politique de retard (ex. : 15 minutes de retard = annulation automatique)
- Notifications (promotions, rappels de rendez-vous, etc.)
- Administration Django complète
---
 
## Technologies utilisées

- **Backend** : Django 6.1.3
- **Base de données** : SQLite en développement; PostgreSQL en production
- **Interface** : templates Django, HTML, CSS et JavaScript
- **API** : Django REST Framework
- **Images** : Pillow
- **QR codes** : Segno
- **Déploiement** : Azure App Service, avec GitHub Actions
- **E-mails** : backend SMTP en production; sortie console en développement

## Installation

### Prérequis

- Python 3.11 ou version compatible avec les dépendances du projet
- pip et Git

### Lancer en développement

Le projet utilise SQLite par défaut en développement. Aucune copie de `.env.example` n’est nécessaire : ce fichier n’est pas présent dans le dépôt.

```bash
git clone https://github.com/kokou-stm/BookMyCoiff.git
cd BookMyCoiff
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Le site est accessible à l’adresse http://127.0.0.1:8000 et l’administration à http://127.0.0.1:8000/admin.

En production, définir les variables d’environnement requises, notamment `DJANGO_SECRET_KEY` et `DATABASE_URL`. Les étapes de déploiement Azure et les autres paramètres sont détaillés dans [DEPLOY.md](DEPLOY.md).

## Structure du projet

```text
BookMyCoiff/
├── barbershopApp/       # modèles, vues, formulaires et logique métier
│   ├── migrations/      # migrations de base de données
│   ├── templates/       # pages HTML et e-mails
│   └── static/          # CSS, JavaScript et images
├── barbershopProject/   # paramètres et routes Django
├── .github/workflows/   # déploiement Azure et rappels
├── manage.py
└── requirements.txt
```

## Contribution
 
Les contributions sont les bienvenues !
 
### Comment contribuer
1. Forkez le projet
2. Créez une branche :
```bash
   git checkout -b feature/nom-de-la-fonctionnalite
```
3. Committez clairement :
```bash
   git commit -m "feat: ajout de la gestion des créneaux par professionnel"
```
4. Poussez et ouvrez une Pull Request
### Bonnes pratiques
- Respectez PEP 8
- Écrivez des messages de commit clairs (style Conventional Commits)
- Ajoutez des tests quand c'est pertinent
- Documentez les nouvelles fonctionnalités
- Une PR = une fonctionnalité ou un correctif
### Signalement de bugs / idées
Utilisez les Issues GitHub en précisant :
- Description claire
- Étapes de reproduction
- Comportement attendu vs observé
- Environnement (OS, version Python/Django)
---
 
## Roadmap

### MVP bêta — parcours principal

- Recherche et fiche salon
- Réservation, consultation, annulation et déplacement
- Espace gérant et gestion des disponibilités
- Comptes clients et notifications de réservation
- Messagerie simple client ↔ salon

### Après le pilote

- Avis et notes
- Fidélité et parrainage
- Paiements et commissions
- Services à domicile, prestataires indépendants et boutique

## Licence
 
Ce projet est sous licence MIT. Voir le fichier `LICENSE`.
 
---
 
## Contact & équipe
 


Projet en phase de démarrage.
 
Équipe initiale prévue : 2 barbiers bêta-testeurs + développeur + commercial.
 
Pour toute question ou proposition de collaboration, ouvrez une issue ou contactez le mainteneur du dépôt.
Johniamzc8@gmail.com 
sekpona30@gmail.com
