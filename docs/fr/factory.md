# Assistant Factory d’avatars

L’assistant **Factory** crée une population de particules qui reste invisible au départ, puis révèle des vagues de corps aux pas de calcul choisis. Ouvrez-le depuis **Tools → Factory wizard…** (`Ctrl+Shift+F`) ou depuis l’onglet **Factories**.

La factory est utile pour injecter progressivement des particules dans une simulation, éviter les chevauchements initiaux et faire apparaître des distributions pendant le calcul.

## Flux de création

1. **Factory** : nommez la factory et choisissez 2D (`rigidDisk`) ou 3D (`rigidSphere`).
2. **Zone** : choisissez le type de dépôt :
   - 2D : `Box2D` ou `Disk2D` ;
   - 3D : `Box3D` ou `Cylinder3D`.
3. Réglez le centre, les dimensions, le rayon ou la hauteur selon le dépôt choisi.
4. **Particles** : indiquez le nombre, le rayon minimum, le rayon maximum, la graine, le matériau, le modèle et la couleur.
5. **Schedule** : indiquez le nombre de particules par vague, le premier pas et l’intervalle entre vagues.
6. **Summary** : vérifiez les paramètres et consultez les onglets `pre.py` et `command.py`.
7. Cliquez sur **Create factory**.

## Matériau et modèle

La page **Particles** propose les matériaux et modèles déjà présents dans le projet.

Les boutons **New material…** et **New model…** ouvrent des dialogues rapides :

- matériau : nom, densité, type LMGC90, dictionnaire de propriétés ;
- modèle : nom, physique, élément `Rxx2D`/`Rxx3D`, dictionnaire d’options.

Si aucun matériau ou modèle n’existe, la factory crée automatiquement :

- matériau rigide `factory`, densité `2500.0` ;
- modèle `rigid`, élément compatible avec la dimension.

Le nom de matériau/modèle LMGC90 est limité à cinq caractères. Le nom de factory peut contenir jusqu’à 32 caractères alphanumériques/underscores.

## Types de dépôt

| Dimension | Dépôt | Paramètres principaux |
|---|---|---|
| 2D | `Box2D` | largeur X, largeur Y, origine X/Y |
| 2D | `Disk2D` | rayon, centre X/Y |
| 3D | `Box3D` | largeur X, largeur Y, hauteur Z, origine X/Y/Z |
| 3D | `Cylinder3D` | rayon, hauteur Z, centre X/Y/Z |

Les origines sont appliquées aux centres déposés. Une boîte 2D/3D utilise les dimensions du conteneur et les coordonnées d’origine.

## Vagues d’apparition

La factory crée une population granulo réelle. Tous les corps sont présents dans le DATBOX, mais restent invisibles au départ.

Le planning construit une vague pour chaque tranche :

```text
body_start
body_count
start_step
```

Exemple :

```text
100 particules
10 particules par vague
première vague au pas 1
intervalle 50
```

produit :

```text
pas 1   : corps 0..9
pas 51  : corps 10..19
pas 101 : corps 20..29
...
```

Le dernier lot peut être plus petit que la taille de vague.

## Aperçu du code

La page **Summary** affiche deux onglets :

- `pre.py` : génération de la population, dépôt, création des avatars ;
- `command.py` : chargement `body_collection.pkl`, planning des vagues, invisibilité initiale et révélation progressive.

L’aperçu est généré depuis un projet temporaire. La factory réelle n’est pas créée avant le clic final.

## Sauvegarde et restauration

La factory est enregistrée dans `dynamic_vars["factories"]` avec :

- nom ;
- population_id ;
- enabled ;
- waves.

La population granulo et ses centres/rayons sont enregistrés dans le projet `.lmgc90` et le sidecar `.populations.npz`.

Le projet reste unsaved après restauration d’un recovery. Utilisez Save As pour donner un chemin `.lmgc90`.

## `body_collection.pkl`

`command.py` charge `body_collection.pkl` pour obtenir les numéros RBDY réels.

Prepare écrit directement `body_collection.pkl` dans le work directory. Il n’est plus nécessaire d’exécuter `pre.py` avant Run pour produire ce fichier.

Le fichier doit rester dans le même cwd que `command.py`. Le Run actuel démarre avec cwd = work directory.

## Limites

- La factory générale crée une population unique et découpe cette population en vagues par offsets.
- La scène spéciale `factory_injection` utilise une configuration différente avec réservoir et vagues latérales.
- Les vagues sont révélées par numéro RBDY.
- Une population non déposable entièrement peut produire moins de corps que demandé.
- Les factories sont désactivées si `enabled=false`.
- Le recovery ne doit pas être utilisé comme projet principal sans Save As.
- Les fonctions `pre.*` très spécialisées restent disponibles via Python/script manuel.

## Vérifications avant calcul

1. Vérifiez le nombre réellement placé dans la population.
2. Vérifiez les vagues et les pas de départ.
3. Vérifiez que `body_collection.pkl` existe dans le work directory.
4. Vérifiez que `pre.py`/`command.py` sont cohérents avec le projet.
5. Sauvegardez le projet `.lmgc90` et le sidecar `.populations.npz`.
6. Lancez un premier calcul court avant une étude longue.
