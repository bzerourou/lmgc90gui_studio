# Assistant de maçonnerie

L’assistant **Maçonnerie** construit un assemblage de briques polygonales et peut créer le groupe, la loi de contact et la table de visibilité associés. Ouvrez-le depuis **Tools → Assistant Maçonnerie…** (`Ctrl+Shift+M`) ou depuis l’onglet **Masonry**.

![](../captures/maçon_page1.png)

## Suivre l’assistant

1. Dans **Introduction**, cliquez sur **Suivant**.
2. **Dimension et construction** : choisissez 2D ou 3D, puis la méthode proposée pour cette dimension. Les motifs paneresse sont réservés à la 3D.

![](../captures/maçon_page2.png)

3. **Matériau** : créez ou sélectionnez un matériau `RIGID` pour les briques rigides, ou `ELAS` pour les briques déformables et éclatées.
![](../captures/maçon_page3.png)

4. **Modèle** : créez ou réutilisez un modèle compatible : `Rxx2D`/`Rxx3D` pour le rigide, `Q4xxx`, `Q8xxx` ou `T3xxx` pour le maillage déformable.
![](../captures/maçon_page4.png)

5. **Dimensions de la brique** : indiquez le nom (cinq caractères maximum), `lx`, `ly` et la profondeur `lz` en 3D.
![](../captures/maçon_page5.png)

6. **Appareil et disposition** : choisissez le motif, les courses, les colonnes, la largeur du joint, les offsets et la couleur.
7. Choisissez si vous souhaitez enregistrer un **groupe** et définissez son nom.
8. L’option **Ajouter loi IQS_CLB + see-table** est cochée par défaut. Ajustez le nom de loi et la friction, ou décochez-la si vous configurerez les interactions vous-même.
9. **Transformations** : activez **Translation globale** et renseignez `tx`, `ty`, `tz` si nécessaire. Pour dupliquer l’assemblage, activez **Copies additionnelles**, saisissez le nombre de copies et leur décalage `dx`, `dy`, `dz`.
![](../captures/maçon_page6.png)

10. **Résumé et génération** : vérifiez dimensions, matériau, modèle, motif, taille de l’assemblage, groupe, loi et transformations.
11. Cliquez sur **Générer**. Une confirmation indique le nombre de briques créées.
![](../captures/maçon_page7.png)

Les boutons **Retour**, **Suivant** et **Annuler** permettent de naviguer dans l’assistant avant la validation finale.

## Motifs disponibles

| Motif | Disposition générale |
|---|---|
| `Standard` | Décalage d’une demi-brique sur les rangs alternés ; option de demi-briques aux extrémités. |
| `Running Bond` | Décalage progressif des joints entre rangs. |
| `Stack Bond` | Joints alignés verticalement. |
| `Flemish Bond` | Alternance de briques en longueur et en boutisse. |
| `Paneresse simple (pylmgc90)` | Appareillage 3D spécialisé, options dans le groupe paneresse. |
| `Paneresse double (pylmgc90)` | Deux feuilles 3D, options dans le groupe paneresse. |

Les choix spécifiques au motif s’affichent dans l’étape de disposition : disposition paneresse, première brique, mode de longueur et option sans demi-briques.

## Limites et résultat

- En 2D, les constructions rigide, déformable (`brick2D.deformableBrick`) et éclatée (`brick2D.explodedDeformableBrick`) sont disponibles. Les maillages déformables acceptent `Q4`, `Q8`, `2T3` et `4T3`.
- En 3D, choisissez `brick3D.rigidBrick` pour construire directement les briques, ou `extrudeRigids` pour extruder un assemblage rigide 2D. Le mur est dans le plan XZ : la longueur suit X, la hauteur Z et la profondeur Y.
- Les routines natives ajoutent les contacteurs de surface adaptés : `POLYG`/`POLYR` pour les briques rigides et `CLxxx`/`ALpxx` pour les briques déformables. Les contacteurs ponctuels `PT2Dx`/`PT3Dx` ne sont pas ajoutés automatiquement : ajoutez-les dans **Contactors** pour un lien ponctuel (par exemple un câble), puis configurez une loi et une table `PTPT2`/`PTPT3` compatibles.
- La rotation pure n’est pas appliquée dans la version actuelle ; l’interface le précise à l’étape **Transformations**.
- Une nouvelle génération ajoute des briques au projet et ne remplace pas les précédentes.
- Si l’assistant crée la loi et la see-table, vérifiez la couleur et le contacteur utilisés dans **Visibility** après génération.
- Les briques sont des avatars du projet. Vous pouvez inspecter le groupe dans **Groups** et actualiser la scène dans **Visualisation 3D**.
