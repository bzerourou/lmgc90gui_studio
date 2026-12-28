# Masonry wizard

**Tools → Masonry wizard…** (`Ctrl+Shift+M`) builds polygonal brick assemblies and can create group, contact law and visibility table.

![](../captures/maçon_page1.png)

Follow Introduction → Dimension/construction → Material → Model → Brick size → Bond/layout → Transformations → Generate.

Choose a `RIGID` material for rigid bricks and an `ELAS` material for deformable or exploded bricks. Rigid models use `Rxx2D`/`Rxx3D`; deformable models use `Q4xxx`, `Q8xxx` or `T3xxx`.

## Construction methods

- In 2D, the wizard supports rigid `brick2D.rigidBrick`, deformable `brick2D.deformableBrick`, and exploded `brick2D.explodedDeformableBrick` bricks. Deformable meshes can use `Q4`, `Q8`, `2T3` or `4T3`.
- In 3D, use `brick3D.rigidBrick` for direct construction or `extrudeRigids` to extrude a 2D rigid assembly. The wall lies in the XZ plane: length is X, height is Z, and depth is Y.
- The native routines add their normal surface contactors: `POLYG`/`POLYR` for rigid bricks and `CLxxx`/`ALpxx` for deformable bricks. Point contactors `PT2Dx`/`PT3Dx` are not added automatically; add them in **Contactors** for point links (for example cables), then configure compatible `PTPT2`/`PTPT3` laws and visibility tables.

Patterns: Standard, Running Bond, Stack Bond, Flemish Bond, Paneresse (3D).

Review **Avatars**, **Contact** and **Visibility** before computing.
