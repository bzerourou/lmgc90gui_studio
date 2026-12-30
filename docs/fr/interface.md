# Découverte de l'interface graphique
LMGC90_GUI Studio est une interface graphique moderne conçue pour faciliter la création de modèles numériques avec le module **pre** (pré-processeur) de **LMGC90**.

Il est également possible de configurer et lancer vos calculs directement depuis LMGC90_GUI Studio via le module **chipy**.

L'interface est organisée de manière claire et ergonomique pour accompagner l'utilisateur du début à la fin du processus de modélisation : création des éléments, conditions aux limites, post-traitement, génération des fichiers et enfin lancement des calculs.

La vidéo suivante présente une vue d'ensemble des différentes parties de l'interface.

[![Introduction LMGC90_GUI Studio](https://img.youtube.com/vi/2lVIGg3VboA/0.jpg)](https://www.youtube.com/watch?v=WSS62MTns1w)


## Fenêtre principale

![Vue globale de l'interface](../captures/interface.png)

L'interface est divisée en **Six zones principales** :

1. **Menu**
2. **Barre d'outils** (en haut)
3. **Arbre du modèle** (à gauche)
4. **Onglets de création** (centre)
5. **Histrorique des commandes** (à droite)
6. **Barre d'état** (en bas)

La **palette des commandes** est accessible dans la barre d'outils ou avec le raccourci clavier `Ctrl+K`.


![Palette des commandes](../captures/palette_commandes.png)


---

## 1. Menu

### 1.1 File (Fichier)

| Action | Raccourci | Description |
|--------|-----------|-------------|
| **New** | `Ctrl+N` | Crée un nouveau projet. Une boîte de dialogue s'ouvre pour saisir la dimension et le nom du projet. |
| **Open** | `Ctrl+O` | Ouvre un projet existant. Une boîte de dialogue permet de naviguer jusqu'au fichier `.lmgc90` du projet. |
| **Save** | `Ctrl+S` | Sauvegarde le projet courant à son emplacement actuel. |
| **Save As…** | `Ctrl+Shift+S` | Sauvegarde le projet sous un nouveau nom ou dans un nouvel emplacement. |
| **Quit** | `Ctrl+Q` | Ferme l'application. |
 
**Nouveau projet**

Cliquez sur le bouton **New** de la barre d'outils, utilisez le menu **File → New**, ou appuyez sur `Ctrl+N`. Une boîte de dialogue s'ouvre pour renseigner la dimension et le nom du projet.

  ![](../captures/titre_projet.png)

**Ouvrir un projet**
 
Cliquez sur le bouton **Open** de la barre d'outils, utilisez le menu **File → Open**, ou appuyez sur `Ctrl+O`. Il vous suffira ensuite de spécifier le chemin et le nom de votre projet.

  ![](../captures/ouvrir_projet.png)

**Sauvegarder**
Pour sauvegarder le projet, cliquez sur **Save**, utilisez **File → Save** ou appuyez sur `Ctrl+S`.

---


#### 1.2 Project (Projet)

**Définir la dimension** 
Pour conserver la même dimension dans tout le projet, utilisez **Project → Set dimension…**.
![](../captures/dimension.png)
 

#### 1.3 Edit (Édition)

| Action | Raccourci | Description |
|-----------|-----------|-------------|
| **Undo** | `Ctrl+Z` | Annule une action. |
| **Redo** | `Ctrl+Y` | Rétablit l'action annulée. |



#### 1.4 Tools (Outils)

| Action | Raccourci | Description |
|-----------|-----------|-------------|
| **Generate pre.py…** | — | Génère votre script modèle (`pre.py`). |
| **Generate command.py…** | — | Génère votre script calcul (`command.py`). |
| **Export all (pre + command [+ DATBOX])…** | — | Exporte les scripts et, si disponible, le DATBOX. |
| **Pipeline / SLURM…** | — | Génère un script batch pour une machine HPC. |
| **Mesh and deformation wizard…** | `Ctrl+Shift+D` | Guide la création ou l'importation d'éléments déformables (maillages rectangles, disques, sphères, cylindres ou fichiers externes `.msh` / `.geo`, etc.). |
| **Masonry wizard…** | `Ctrl+Shift+M` | Spécialisé dans la création d'empilements de briques 2D et 3D. |
| **Factory wizard…** | `Ctrl+Shift+F` | Crée une population de particules, masque les corps au départ puis révèle des vagues aux pas choisis. |
| **Dynamic variables…** | `Ctrl+V` | Ouvre une boîte de dialogue pour définir des variables réutilisables et inspecter les objets LMGC90 en mémoire. Voir [Variables dynamiques](dynam_variables.md). |
| **visuAvatars (pylmgc90)…** | — | Visualise le modèle avec la fonction native LMGC90 `visuAvatars`, si pylmgc90 est disponible. |
| **Preferences…** | `Ctrl+,` | Ouvre la configuration de l'application. Voir [Préférences](#préférences). |

> **Remarque :** les assistants peuvent être relancés à tout moment pendant la session. Chaque exécution ajoute les éléments générés à la suite du projet existant, sans effacer ce qui a été créé auparavant. 
La duplication des éléments qui portent le même nom entraîne des erreurs, pensez à nommer différemment vos éléments.

---

#### 1.5 Computation (Calcul)
 
| Action | Raccourci | Description |
|--------|-----------|-------------|
| **Generate DATBOX / scripts…** | `Ctrl+F5` | Génère le DATBOX et les scripts modèle/calcul. |
| **Run computation** | `F5` | Ouvre l'onglet Compute et lance le calcul chipy dans un processus séparé. |
| **Application journal** | `F7` | Affiche le journal interne : erreurs non gérées, avertissements Python et appels pylmgc90 échoués. |
  
![](../captures/journal.png)

---

#### 1.6 Onglets
 
| Action | Raccourci | Description |
|--------|-----------|-------------|
| **Open tab…** | — | Ouvre un onglet de modélisation. Voir [Onglets de création](#4-onglets-de-création-zone-centrale). |
| **Close others** | — | Ferme tous les onglets ouverts sauf l'onglet actif. |
| **Close all (except essentials)** | — | Ferme tous les onglets non essentiels. |
| **Default tabs** | `Ctrl+Alt+D` | Restaure la disposition d'onglets par défaut. |
 
 ---

#### 1.7 Examples (Exemples)

Ce menu contient l'action **Example library…** (`Ctrl+Shift+E`). Elle ouvre une boîte de dialogue permettant de parcourir les exemples et catégories actuellement enregistrés ; le catalogue évolue avec les exemples ajoutés. La sélection d'un exemple affiche ses détails dans le panneau de droite.

![](../captures/biblio_exemples.png)

Pour charger un exemple, sélectionnez-le puis cliquez sur **Load**. Une boîte de dialogue permet de remplacer le projet (**Replace**), d'y ajouter l'exemple (**Append to project**) ou d'annuler (**Cancel**).

![](../captures/exemple_capture.png)

---
 
#### 1.8 Help (Aide)
 
| Action | Description |
|--------|-------------|
| **Command palette…** | Ouvre la palette des commandes. |
| **About / shortcuts** | Affiche la version de LMGC90_GUI Studio et les dépendances. |
| **Documentation** | Ouvre la documentation dans le navigateur par défaut. |
 
---
 
### 2. Barre d'outils
 
La barre d'outils regroupe les actions les plus fréquentes pour un accès rapide :

![](../captures/barre_outils.png)

 
| Bouton | Équivalent menu |
|--------|----------------|
| **New** | File → New |
| **Open** | File → Open |
| **Run computation** | Computation → Run computation |
| **Save** | File → Save |
| **Generate DATBOX / scripts** | Computation → Generate DATBOX / scripts |
| **Dynamic variables** | Tools → Dynamic variables |
| **Command palette** | Help → Command palette |
 
---

### 3. Arbre du modèle (à gauche)
 
Zone fixe affichant l'**arborescence du modèle**. Elle se met à jour automatiquement après chaque création, modification ou suppression d'élément.

![](../captures/model_tree.png)

 
#### Sections affichées
 
| Section | Contenu |
|---------|---------|
| **Matériaux** | Liste de tous les matériaux définis dans le projet. |
| **Modèles** | Liste de tous les modèles éléments finis (physique, élément, dimension). |
| **Avatars (AOS)** | Liste de tous les corps du projet : rigides, vides, déformables, Boucle, ForLoop, etc. |
| **Population d'avatars (SOA)** | Liste la granulométrie ou les assistants . |
| **Lois de contact** | Lois de comportement de contact définies (frottement, cohésion, rigidité). |
| **Tables de visibilité** | Règles de visibilité entre avatars pendant le calcul. |
| **DOF** | Liste les CL sur les avatars ou groupes d'avatars. |
| **Groupes** | Liste les groupes d'avatars. |
 
---

### 4. Onglets de création (zone centrale)
 
Zone principale de travail. Chaque onglet est dédié à une étape de modélisation. Pour ouvrir un onglet de modélisation, utilisez **Onglets → Open tab…** et choisissez l'onglet souhaité.

![](../captures/onglets.png)

| Onglet | Raccourci | Description |
|--------|-----------|-------------|
| **Materials** | `Ctrl+1` | Création et gestion des matériaux (RIGID, ELAS, ELAS_PLAS, THERMO_ELAS, PORO_ELAS, etc.). |
| **Models** | `Ctrl+2` | Définition des modèles physiques et éléments finis (MECAx, THERx, POROx, MULTI). |
| **Avatars** | `Ctrl+3` | Création de corps rigides standards : disque, jonc, polygone, mur rugueux, sphère, cylindre, polyèdre, etc. |
| **Loops** | `Ctrl+4` | Génération paramétrique de séries d'avatars : cercle, grille, ligne, spirale ou placement manuel. |
| **ForLoop** | `Ctrl+5` | Crée des boucles For sur vos éléments : matériaux, modèles, avatars, DOF, etc. |
| **Granulo** | `Ctrl+6` | Génération de dépôts avec distribution statistique des rayons et dépôt gravitaire. |
| **Contact** | `Ctrl+7` | Définition des lois de comportement de contact (frottement Coulomb, cohésion, rigidité normale et tangentielle). |
| **Visibility** | `Ctrl+8` | Création de tables de visibilité qui gouvernent les interactions entre avatars pendant le calcul. |
| **DOF** | `Ctrl+9` | Conditions aux limites : translations imposées, rotations bloquées, vitesses imposées, couplages de degrés de liberté. |
| **Post-pro** | — | Configuration des commandes de post-traitement : bilan énergétique, suivi de corps, extraction de champs. |
| **Visualisation 3D** | — | Affichage interactif des avatars du modèle avec modes de navigation, sélection et mesure. |
| **Groups** | — | Paramétrer vos groupes d'avatars. |
| **Contactors** | — | Permet d'ajouter/supprimer des contacteurs pour vos avatars. |
| **Deformable** | — | Assistant pour la création/importation des éléments déformables. |
| **Masonry** | — | Assistant pour la création et configuration d'éléments de maçonnerie. |
| **Factories** | — | Onglet pour créer, lister et supprimer des factories d’avatars. |
| **Compute** | `F5` | Ouvre l'onglet de calcul et lance le calcul configuré dans un processus séparé. |

> **Raccourcis clavier :** les touches `Ctrl+1` à `Ctrl+9` ouvrent directement les neuf premiers onglets de la liste.

La disposition par défaut ouvre Materials, Models, Avatars, Contact,
Visibility, DOF et Visualisation 3D. Les autres onglets de modélisation
s'ouvrent avec **Onglets → Open tab…** ; **Compute** s'ouvre avec `F5`.
 
---

### 5. Zone historique des commandes (à droite)
 
Zone dédiée à la gestion de l'historique des commandes.

![](../captures/historique.png)

---
 
### 6. Barre d'état (en bas)
 
Bande horizontale en bas de la fenêtre affichant des messages contextuels sur les opérations en cours : création d'un avatar, génération d'un script, résultat d'une mesure dans le viewer 3D, erreur de validation, etc.

![](../captures/barre_etat.png)

---

### Modes interactifs du viewer 3D
 
| Mode | Description |
|------|-------------|
| **🖱️ Navigation** | Mode par défaut : rotation (clic gauche + glisser), zoom (molette), panoramique (clic droit + glisser). |
| **👆 Sélection** | Clic sur un avatar pour le mettre en évidence (surlignage jaune) et afficher ses informations dans la barre d'état. |
| **📏 Règle** | Mesure de distance : cliquer sur un premier point (A) puis un second point (B) pour afficher la distance en mètres. |
 
Les vues rapides **XY**, **XZ**, **YZ** et **Iso** sont accessibles depuis la barre d'outils du viewer.
 
---


### Préférences

Accessible via **Tools → Preferences** ou le raccourci `Ctrl+,`. La boîte de dialogue regroupe les paramètres de configuration de l'application.

![](../captures/preferences.png)

| Paramètre | Description |
|-----------|-------------|
| **Calcul** | Contient les valeurs de calculs par défauts |
| **Chemins** | Chemin par défaut utilisé lors de l'ouverture et de la sauvegarde des projets.  |
| **Sauvegarde** | Options pour activer la sauvegarde automatique à intervalles réguliers et à la fermeture de l'application. |
| **Performances** | Active ou désactive l'affichage des avatars dans l'arbre du modèle et dans le tableau de l'onglet Avatar. |

---

## Résumé des raccourcis clavier
 
| Raccourci | Action |
|-----------|--------|
| `Ctrl+N` | Nouveau projet |
| `Ctrl+O` | Ouvrir un projet |
| `Ctrl+S` | Sauvegarder |
| `Ctrl+Shift+S` | Sauvegarder sous… |
| `Ctrl+Q` | Quitter |
| `Ctrl+Shift+D` | Assistant de déformable |
| `Ctrl+Shift+M` | Assistant de maçonnerie |
| `Ctrl+Shift+E` | Bibliothèque d'exemples |
| `Ctrl+V` | Variables dynamiques |
| `Ctrl+,` | Préférences |
| `Ctrl+F5` | Générer DATBOX / scripts |
| `F5` | Lancer le calcul |
| `F7` | Journal de l'application |
| `Ctrl+Alt+D` | Onglets par défaut |
| `Ctrl+1` … `Ctrl+9` | Ouvrir l'onglet correspondant |
| `Ctrl+K` | Ouvrir la palette des commandes |
 
---

 
LMGC90_GUI Studio est conçue pour être **intuitive** et **entièrement visuelle**, tout en conservant une compatibilité totale avec les scripts Python traditionnels de LMGC90.


Pour apprendre les opérations spécifiques, consultez les chapitres de [l’index français](overview.md).
