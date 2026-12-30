# Avatar Factory wizard

The **Factory** wizard creates a particle population that remains invisible at the start, then reveals waves of bodies at selected calculation steps. Open it from **Tools → Factory wizard…** (`Ctrl+Shift+F`) or from the **Factories** tab.

The factory is useful for progressively injecting particles into a simulation, avoiding initial overlaps and making distributions appear during the calculation.

## Creation flow

1. **Factory**: name the factory and choose 2D (`rigidDisk`) or 3D (`rigidSphere`).
2. **Zone**: choose the deposition type:
   - 2D: `Box2D` or `Disk2D`;
   - 3D: `Box3D` or `Cylinder3D`.
3. Set the centre, dimensions, radius or height according to the selected deposition.
4. **Particles**: set count, minimum radius, maximum radius, seed, material, model and color.
5. **Schedule**: set particles per wave, first step and interval between waves.
6. **Summary**: review parameters and inspect `pre.py` and `command.py` tabs.
7. Click **Create factory**.

## Material and model

The **Particles** page offers existing materials and models from the project.

**New material…** and **New model…** open quick dialogs:

- material: name, density, LMGC90 type and properties dictionary;
- model: name, physics, `Rxx2D`/`Rxx3D` element and options dictionary.

If no material/model exists, the factory automatically creates:

- rigid material `factory`, density `2500.0`;
- model `rigid`, element compatible with the project dimension.

LMGC90 material/model names are limited to five characters. The factory name can contain up to 32 alphanumeric/underscore characters.

## Deposition types

| Dimension | Deposition | Main parameters |
|---|---|---|
| 2D | `Box2D` | X width, Y width, X/Y origin |
| 2D | `Disk2D` | radius, X/Y centre |
| 3D | `Box3D` | X width, Y width, Z height, X/Y/Z origin |
| 3D | `Cylinder3D` | radius, Z height, X/Y/Z centre |

Origins are applied to deposited centres. A 2D/3D box uses container dimensions and origin coordinates.

## Appearance waves

The factory creates a real granulo population. Every body is present in the DATBOX but remains invisible at the start.

The schedule creates one wave per slice:

```text
body_start
body_count
start_step
```

Example:

```text
100 particles
10 particles per wave
first wave at step 1
interval 50
```

creates:

```text
step 1   : bodies 0..9
step 51  : bodies 10..19
step 101 : bodies 20..29
...
```

The last batch can be smaller than the configured wave size.

## Code preview

The **Summary** page has two tabs:

- `pre.py`: population generation, deposition and avatar creation;
- `command.py`: `body_collection.pkl` loading, wave schedule, initial invisibility and progressive reveal.

The preview is generated from a temporary project. The real factory is not created before the final click.

## Save and restore

The factory is stored in `dynamic_vars["factories"]` with:

- name;
- population_id;
- enabled;
- waves.

The granulo population and exact centres/radii are stored in the `.lmgc90` project and `.populations.npz` sidecar.

A project restored from recovery remains unsaved. Use Save As to give it a `.lmgc90` path.

## `body_collection.pkl`

`command.py` loads `body_collection.pkl` to obtain real RBDY body numbers.

Prepare writes `body_collection.pkl` directly into the work directory. Executing `pre.py` is no longer required before Run to create this file.

The file must remain in the same cwd as `command.py`. The current Run starts with cwd = work directory.

## Limits

- The general factory creates one population and splits that population into waves by offsets.
- The special `factory_injection` scene uses a different configuration with tank and side waves.
- Waves are revealed by RBDY body number.
- A population that could not be fully deposited may contain fewer bodies than requested.
- Factories are disabled when `enabled=false`.
- Recovery must not be treated as the main project without Save As.
- Highly specialised `pre.*` functions remain available through manual Python/script editing.

## Checks before calculation

1. Check the count actually placed in the population.
2. Check wave offsets and start steps.
3. Check that `body_collection.pkl` exists in the work directory.
4. Check that `pre.py`/`command.py` match the project.
5. Save the `.lmgc90` project and `.populations.npz` sidecar.
6. Run a short calculation before a long study.
