"""Emit an auditable `pre.py`. This is the reproducibility artefact."""
from __future__ import annotations

import hashlib
import keyword
import math
import numbers
import ast
import pickle
from pathlib import Path
from dataclasses import dataclass
from typing import Any

from .entities import (
    Avatar, ContactLaw, GranuloConfig, Loop, Material, Model, VisibilityRule,
)
from .population import ParticlePopulation
from .project import Project
from .types import (
    AvatarType, LOOP_ALIASES, RIGID_AVATARS_2D, RIGID_AVATARS_3D,
    STUDIO_ONLY_KEYS,
    material_type_name,
)
import re

_IDENT_RE = re.compile(r"[^0-9A-Za-z_]")


def project_gravity(project: Project) -> list[float] | None:
    """Return a validated gravity vector from project dynamic variables."""
    gravity = project.dynamic_vars.get("gravity")
    if gravity is None:
        return None
    if isinstance(gravity, str):
        try:
            gravity = ast.literal_eval(gravity)
        except (SyntaxError, ValueError) as exc:
            raise ValueError("project gravity must be a numeric vector") from exc
    valid_lengths = {3}
    if project.dimension == 2:
        valid_lengths.add(2)
    if (
        not isinstance(gravity, (list, tuple))
        or len(gravity) not in valid_lengths
        or any(
            isinstance(value, bool)
            or not isinstance(value, numbers.Real)
            or not math.isfinite(float(value))
            for value in gravity
        )
    ):
        expected = "2 or 3" if project.dimension == 2 else "3"
        raise ValueError(
            f"project gravity must contain {expected} finite numbers"
        )
    normalized = [float(value) for value in gravity]
    if len(normalized) == 2:
        normalized.append(0.0)
    return normalized


def _factory_population_ids(project: Project) -> set[str]:
    configs: list[dict[str, Any]] = []
    old_config = project.dynamic_vars.get("factory_injection")
    if isinstance(old_config, str):
        try:
            old_config = ast.literal_eval(old_config)
        except (SyntaxError, ValueError) as exc:
            raise ValueError("factory_injection metadata must be a mapping") from exc
    if old_config is not None:
        if not isinstance(old_config, dict):
            raise ValueError("factory_injection metadata must be a mapping")
        configs.append(old_config)

    factories = project.dynamic_vars.get("factories")
    if isinstance(factories, str):
        try:
            factories = ast.literal_eval(factories)
        except (SyntaxError, ValueError) as exc:
            raise ValueError("factories metadata must be a list") from exc
    if factories is not None:
        if isinstance(factories, dict):
            factories = [factories]
        if not isinstance(factories, (list, tuple)):
            raise ValueError("factories metadata must be a list")
        for factory in factories:
            if not isinstance(factory, dict):
                raise ValueError("each factory metadata entry must be a mapping")
            configs.append(factory)

    population_ids: set[str] = set()
    for config in configs:
        population_id = str(config.get("population_id") or "").strip()
        if population_id:
            population_ids.add(population_id)
        group_names = {str(config.get("tank_group") or "").strip()}
        waves = config.get("waves", [])
        if not isinstance(waves, (list, tuple)):
            raise ValueError("factory waves must be a list")
        for wave in waves:
            if not isinstance(wave, dict):
                raise ValueError("each factory wave must be a mapping")
            group_name = str(wave.get("group_name") or "").strip()
            if group_name:
                group_names.add(group_name)
            population_id = str(wave.get("population_id") or "").strip()
            if population_id:
                population_ids.add(population_id)
        for group_name in group_names:
            if group_name:
                population_ids.update(
                    project.population_groups.get(group_name, [])
                )
    return population_ids


def _factory_body_collection(project: Project) -> dict[str, dict[str, Any]]:
    """Build static body-number data for pre.py to pickle."""
    from .compute_script import project_rigid_body_index_ranges

    body_ranges, _, _ = project_rigid_body_index_ranges(project)
    body_collection: dict[str, dict[str, Any]] = {
        "factories": {},
        "populations": {},
        "groups": {},
    }

    def body_numbers(population_id: str) -> list[int]:
        body_range = body_ranges.get(population_id)
        if body_range is None:
            return []
        first, count = body_range
        return list(range(first, first + count))

    def group_numbers(group_name: str) -> list[int]:
        numbers: list[int] = []
        for population_id in project.population_groups.get(group_name, []):
            numbers.extend(body_numbers(population_id))
        return numbers

    factories = project.dynamic_vars.get("factories")
    if isinstance(factories, str):
        try:
            factories = ast.literal_eval(factories)
        except (SyntaxError, ValueError) as exc:
            raise ValueError("factories metadata must be a list") from exc
    if isinstance(factories, dict):
        factories = [factories]
    if factories is not None:
        if not isinstance(factories, (list, tuple)):
            raise ValueError("factories metadata must be a list")
        for factory in factories:
            if not isinstance(factory, dict):
                raise ValueError("each factory metadata entry must be a mapping")
            name = str(factory.get("name") or "").strip()
            population_id = str(factory.get("population_id") or "").strip()
            if name and population_id:
                numbers = body_numbers(population_id)
                body_collection["factories"][name] = {
                    "body_numbers": numbers,
                }
                body_collection["populations"][population_id] = numbers
            waves = factory.get("waves", [])
            if not isinstance(waves, (list, tuple)):
                raise ValueError("factory waves must be a list")
            for wave in waves:
                if not isinstance(wave, dict):
                    raise ValueError("each factory wave must be a mapping")
                group_name = str(wave.get("group_name") or "").strip()
                if group_name:
                    body_collection["groups"][group_name] = group_numbers(group_name)
                wave_population_id = str(
                    wave.get("population_id") or ""
                ).strip()
                if wave_population_id:
                    body_collection["populations"][wave_population_id] = (
                        body_numbers(wave_population_id)
                    )

    old_config = project.dynamic_vars.get("factory_injection")
    if isinstance(old_config, str):
        try:
            old_config = ast.literal_eval(old_config)
        except (SyntaxError, ValueError) as exc:
            raise ValueError("factory_injection metadata must be a mapping") from exc
    if old_config is not None:
        if not isinstance(old_config, dict):
            raise ValueError("factory_injection metadata must be a mapping")
        waves = old_config.get("waves", [])
        if not isinstance(waves, (list, tuple)):
            raise ValueError("factory_injection waves must be a list")
        for wave in waves:
            if not isinstance(wave, dict):
                raise ValueError("each factory wave must be a mapping")
            group_name = str(wave.get("group_name") or "").strip()
            if group_name:
                body_collection["groups"][group_name] = group_numbers(group_name)

    return body_collection


def write_factory_body_collection(
    project: Project,
    path: str | Path,
) -> Path:
    """Write body_collection.pkl for command.py without executing pre.py."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    body_collection = _factory_body_collection(project)
    with target.open("wb") as stream:
        pickle.dump(body_collection, stream)
    return target


def emit_pre(project: Project, *, use_loop: bool = False) -> str:
    w: list[str] = []
    def L(s: str = "") -> None:
        w.append(s)

    L('"""')
    L(f"pre.py generated by lmgc90_core — project {project.name!r}")
    L(f"dimension = {project.dimension}    units = {project.units.value}")
    L(f"bodies    = {project.n_bodies}  (AoS {len(project.avatars)} + SoA {sum(len(p) for p in project.populations)})")
    L('"""')
    L("from pylmgc90 import pre")
    L("import importlib.resources")
    L("import numpy as np")
    L("import math")
    L()
    from .numpy_compat import PRE_PY_CROSS_PATCH
    for line in PRE_PY_CROSS_PATCH.strip("\n").splitlines():
        L(line)
    L()
    if any(_is_gmsh_primitive(item) for item in project.avatars):
        for line in _gmsh_primitive_helper().splitlines():
            L(line)
        L()
    L("mats   = pre.materials()")
    L("mods   = pre.models()")
    L("bodies = pre.avatars()")
    L("tacts  = pre.tact_behavs()")
    L("sees   = pre.see_tables()")
    L("posts  = pre.postpro_commands()")
    L()

    L("# --- materials ---")
    for m in project.materials:
        L(_emit_material(m))
        L(f"mats.addMaterial({_material_ref(m.name)})")
    L()
    L("# --- models ---")
    for m in project.models:
        L(_emit_model(m))
        L(f"mods.addModel({_model_ref(m.name)})")
    L()

    L("# --- avatars ---")
    avatar_refs: dict[str, str] = {}
    masonry_extrusions = _masonry_extrusion_batches(project.avatars)
    extrusion_by_avatar = {
        avatar.avatar_id: (batch_id, batch)
        for batch_id, batch in masonry_extrusions.items()
        for avatar in batch
    }
    emitted_extrusions: set[str] = set()
    compact_loops = _compactable_loop_batches(project) if use_loop else {}
    i = 0
    batch_number = 0
    loop_batch_number = 0
    while i < len(project.avatars):
        av = project.avatars[i]
        extrusion = extrusion_by_avatar.get(av.avatar_id)
        if extrusion is not None:
            batch_id, batch = extrusion
            if batch_id not in emitted_extrusions:
                for line in _emit_masonry_extrusion_batch(batch):
                    L(line)
                for index, item in enumerate(batch):
                    avatar_refs[item.avatar_id] = (
                        f"_masonry_extruded_{_ident(batch_id)}[{index}]"
                    )
                emitted_extrusions.add(batch_id)
                L()
            i += 1
            continue
        loop_batch = compact_loops.get(i)
        if loop_batch is not None:
            loop, template, batch = loop_batch
            batch_ref = f"_loop_bodies_{loop_batch_number}"
            for line in _emit_loop_batch(
                loop, template, project.dimension, batch_ref,
            ):
                L(line)
            for index, item in enumerate(batch):
                avatar_refs[item.avatar_id] = f"{batch_ref}[{index}]"
            loop_batch_number += 1
            i += len(batch)
            L()
            continue
        if _is_rigids_from_mesh2d(av):
            L(_emit_rigids_from_mesh2d(av))
            bodies_ref = _mesh_rigids_ref(av)
            L(f"for _body in {bodies_ref}:")
            L("    bodies.addAvatar(_body)")
            avatar_refs[av.avatar_id] = f"{bodies_ref}[0]"
            L()
            i += 1
            continue
        signature = _loop_avatar_signature(av) if use_loop else None
        run_end = i + 1
        if signature is not None:
            while run_end < len(project.avatars):
                if run_end in compact_loops:
                    break
                next_signature = _loop_avatar_signature(project.avatars[run_end])
                if next_signature != signature:
                    break
                run_end += 1

        if signature is not None and run_end - i > 1:
            batch = project.avatars[i:run_end]
            batch_name = f"_avatar_batch_{batch_number}"
            batch_lines = [
                f"# {len(batch)} equivalent avatars",
                f"{batch_name} = []",
            ]
            uses_radius = "_radius" in signature
            if uses_radius:
                batch_lines.append("for _center, _radius in (")
                for item in batch:
                    batch_lines.append(f"    ({item.center!r}, {item.radius!r}),")
            else:
                batch_lines.append("for _center in (")
                for item in batch:
                    batch_lines.append(f"    {item.center!r},")
            batch_lines.append("):")
            batch_lines.extend(
                "    " + line
                for line in (
                    _emit_avatar(
                        av,
                        center_expr="_center",
                        radius_expr="_radius" if uses_radius else None,
                        variable="_body",
                    ),
                    *_emit_contactors(av, body_ref="_body"),
                )
            )
            batch_lines.append(f"    {batch_name}.append(_body)")
            batch_lines.append("    bodies.addAvatar(_body)")

            expanded_lines = []
            for item in batch:
                ref = f"av_{_ident(item.avatar_id)}"
                expanded_lines.append(_emit_avatar(item))
                expanded_lines.extend(_emit_contactors(item))
                expanded_lines.append(f"bodies.addAvatar({ref})")
            if len("\n".join(batch_lines)) < len("\n".join(expanded_lines)):
                batch_number += 1
                for line in batch_lines:
                    L(line)
                for index, item in enumerate(batch):
                    avatar_refs[item.avatar_id] = f"{batch_name}[{index}]"
            else:
                for item in batch:
                    L(_emit_avatar(item))
                    ref = f"av_{_ident(item.avatar_id)}"
                    avatar_refs[item.avatar_id] = ref
                    for line in _emit_contactors(item):
                        L(line)
                    L(f"bodies.addAvatar({ref})")
            L()
            i = run_end
            continue

        L(_emit_avatar(av))
        if _is_exploded_brick(av):
            ref = _exploded_bodies_ref(av)
            avatar_refs[av.avatar_id] = ref
            extra_contactors = _emit_contactors(av, body_ref="_body")
            if extra_contactors:
                L(f"for _body in {ref}:")
                for line in extra_contactors:
                    L(f"    {line}")
            L(f"for _body in {ref}:")
            L("    bodies.addAvatar(_body)")
        else:
            ref = f"av_{_ident(av.avatar_id)}"
            avatar_refs[av.avatar_id] = ref
            for line in _emit_contactors(av):
                L(line)
            L(f"bodies.addAvatar({ref})")
        L()
        i += 1

    population_configs = {
        config.population_id: config
        for config in project.granulo
        if config.population_id is not None
    }
    factory_population_ids = _factory_population_ids(project)
    if project.populations:
        L("# --- particle populations ---")
        for pop in project.populations:
            config = population_configs.get(pop.population_id)
            L(_emit_population(pop, config, compact=use_loop))
            if (
                pop.population_id in factory_population_ids
                and _uses_deposit_script(config, compact=use_loop)
            ):
                ident = _ident(pop.population_id)
                error_message = (
                    f"factory population {pop.population_id!r} deposited only "
                    "{} of {} particles"
                )
                L(f"if _granulo_{ident}_nb_placed != len(_granulo_{ident}_radii):")
                L(
                    f"    raise RuntimeError({error_message!r}.format("
                    f"_granulo_{ident}_nb_placed, "
                    f"len(_granulo_{ident}_radii)))"
                )
            L()

    unlinked_configs = [
        config for config in project.granulo
        if config.population_id not in population_configs
    ]
    for config in unlinked_configs:
        if config.create_avatars:
            raise ValueError(
                f"granulo config {config.generation_id!r} has no particle population"
            )
        L(f"# granulometry distribution {config.generation_id!r}")
        L(_emit_granulo_radii(config))
        L()

    group_names = list(dict.fromkeys((
        *project.avatar_groups,
        *project.population_groups,
    )))
    group_names = [
        name for name in group_names
        if project.avatar_groups.get(name) or project.population_groups.get(name)
    ]
    if group_names:
        L("# --- named groups ---")
        L("group_refs = {}")
        for group_name in group_names:
            L(f"group_refs[{group_name!r}] = []")
            for line in _emit_group_members(project, group_name, avatar_refs):
                L(line)
        L()

    factory_body_collection = _factory_body_collection(project)
    if any(factory_body_collection.values()):
        L("import pickle")
        L(f"body_collection = {factory_body_collection!r}")
        L("with open('body_collection.pkl', 'wb') as _factory_file:")
        L("    pickle.dump(body_collection, _factory_file)")
        L()

    if project.laws:
        L("# --- contact laws ---")
        for law in project.laws:
            L(_emit_law(law))
            L(f"tacts.addBehav({_law_ref(law.name)})")
        L()

    if project.visibility:
        L("# --- see tables ---")
        for i, rule in enumerate(project.visibility):
            L(_emit_see(rule, i))
            L(f"sees.addSeeTable(see_{i})")
        L()

    if project.operations:
        L("# --- boundary conditions ---")
        for op in project.operations:
            L(_emit_dof(project, op, avatar_refs))
        L()

    if project.postpro:
        L("# --- post-processing ---")
        for cmd in project.postpro:
            L(_emit_postpro(project, cmd, avatar_refs))
        L()

    gravity = project_gravity(project)
    L("pre.writeDatbox(")
    L(f"    dim={project.dimension}, mats=mats, mods=mods, tacts=tacts,")
    L("    sees=sees, bodies=bodies, post=posts,")
    if gravity is not None:
        L(f"    gravy={gravity!r},")
    L(")")
    return "\n".join(w) + "\n"


def emit_equivalent(project: Project, obj) -> str:
    if isinstance(obj, Material):
        return _emit_material(obj)
    if isinstance(obj, Model):
        return _emit_model(obj)
    if isinstance(obj, Avatar):
        return _emit_avatar(obj)
    if isinstance(obj, ParticlePopulation):
        return _emit_population(obj)
    if isinstance(obj, ContactLaw):
        return _emit_law(obj)
    if isinstance(obj, VisibilityRule):
        return _emit_see(obj, 0)
    if isinstance(obj, GranuloConfig):
        return _emit_granulo_radii(obj)
    return f"# no pre.* equivalent for {type(obj).__name__}"

def _uses_deposit_script(config, *, compact: bool = False) -> bool:
    """Choose recipe-based output for compact exports or seeded pylmgc deposits."""
    return (
        config is not None
        and config.create_avatars
        and (
            compact
            or (config.backend == "pylmgc" and config.seed is not None)
        )
    )


def _compactable_loop_batches(
    project: Project,
) -> dict[int, tuple[Loop, Avatar, list[Avatar]]]:
    from .generate import loop_positions

    avatar_indices = {
        avatar.avatar_id: index for index, avatar in enumerate(project.avatars)
    }
    avatars_by_id = {avatar.avatar_id: avatar for avatar in project.avatars}
    compact: dict[int, tuple[Loop, Avatar, list[Avatar]]] = {}
    claimed_ids: set[str] = set()

    for loop in project.loops:
        generated_ids = list(loop.generated_ids)
        if (
            not generated_ids
            or len(generated_ids) != loop.count
            or len(set(generated_ids)) != len(generated_ids)
            or any(
                avatar_id not in avatar_indices for avatar_id in generated_ids
            )
            or any(avatar_id in claimed_ids for avatar_id in generated_ids)
        ):
            continue

        indices = [avatar_indices[avatar_id] for avatar_id in generated_ids]
        start = min(indices)
        if indices != list(range(start, start + len(generated_ids))):
            continue

        template = avatars_by_id.get(loop.model_avatar_id)
        batch = [avatars_by_id[avatar_id] for avatar_id in generated_ids]
        if template is None or _loop_avatar_signature(template) is None:
            continue
        try:
            positions = loop_positions(loop, dimension=project.dimension)
        except (ValueError, ZeroDivisionError):
            continue
        if len(positions) != len(batch):
            continue
        if any(
            avatar.center != position
            or _loop_template_signature(avatar)
            != _loop_template_signature(template)
            for avatar, position in zip(batch, positions)
        ):
            continue

        compact_lines = _emit_loop_batch(
            loop, template, project.dimension, "_loop_bodies",
        )
        expanded_lines = []
        for avatar in batch:
            expanded_lines.append(_emit_avatar(avatar))
            expanded_lines.extend(_emit_contactors(avatar))
            expanded_lines.append(
                f"bodies.addAvatar(av_{_ident(avatar.avatar_id)})"
            )
        if len("\n".join(compact_lines)) >= len("\n".join(expanded_lines)):
            continue

        compact[start] = (loop, template, batch)
        claimed_ids.update(generated_ids)
    return compact


def _loop_template_signature(avatar: Avatar) -> dict:
    signature = avatar.to_dict()
    for key in ("avatar_id", "center", "__origin"):
        signature.pop(key, None)
    return signature


def _emit_loop_batch(
    loop: Loop,
    template: Avatar,
    dimension: int,
    bodies_ref: str,
) -> list[str]:
    kind = LOOP_ALIASES.get(loop.loop_type, loop.loop_type)
    count = int(loop.count)
    x, y, z = loop.offset_x, loop.offset_y, loop.offset_z

    if kind == "circle":
        center = (
            f"[{x!r} + {loop.radius!r} * math.cos(2 * math.pi * _i / {count}), "
            f"{y!r} + {loop.radius!r} * math.sin(2 * math.pi * _i / {count})"
        )
    elif kind == "grid":
        center = (
            f"[{x!r} + (_i % _side) * {loop.step!r}, "
            f"{y!r} + (_i // _side) * {loop.step!r}"
        )
    elif kind == "line":
        if loop.invert_axis:
            center = f"[{x!r}, {y!r} + _i * {loop.step!r}"
        else:
            center = f"[{x!r} + _i * {loop.step!r}, {y!r}"
    elif kind == "spiral":
        center = (
            f"[{x!r} + _loop_radius * math.cos(_angle), "
            f"{y!r} + _loop_radius * math.sin(_angle)"
        )
    else:
        raise ValueError(f"unknown loop type {loop.loop_type!r}")

    if dimension == 3:
        center += f", {z!r}"
    center += "]"

    lines = [
        f"# {count} avatars from {kind} loop",
        f"{bodies_ref} = []",
    ]
    if kind == "grid":
        lines.append(f"_side = max(1, int(math.ceil(math.sqrt({count}))))")
    lines.append(f"for _i in range({count}):")
    if kind == "spiral":
        lines.extend((
            f"    _angle = 2 * math.pi * _i / max(1, {count} // 5)",
            f"    _loop_radius = {loop.radius!r} + _i * {loop.spiral_factor!r}",
        ))
    lines.append(f"    _center = {center}")
    lines.append(
        "    " + _emit_avatar(
            template, center_expr="_center", variable="_body",
        )
    )
    lines.extend(
        "    " + line
        for line in _emit_contactors(template, body_ref="_body")
    )
    lines.extend((
        f"    {bodies_ref}.append(_body)",
        "    bodies.addAvatar(_body)",
    ))
    return lines


def _ident(avatar_id: str) -> str:
    """Identifiant Python lisible ; un suffixe de hash n'est ajouté que si
    la valeur a dû être modifiée (évite les collisions)."""
    value = str(avatar_id)
    safe = _IDENT_RE.sub("_", value)
    if not safe or safe[0].isdigit():
        safe = f"id_{safe}"
    if safe != value:
        digest = hashlib.sha1(value.encode("utf-8")).hexdigest()[:8]
        safe = f"{safe}_{digest}"
    return safe


def _material_ref(name: str) -> str:
    return f"mat_{_ident(name)}"


def _model_ref(name: str) -> str:
    return f"mod_{_ident(name)}"


def _law_ref(name: str) -> str:
    return f"law_{_ident(name)}"


@dataclass(frozen=True)
class _GeneratedExpression:
    source: str


def _canonical_gmsh_primitive(geom: Any) -> str | None:
    key = str(geom or "").strip().lower()
    return {
        "disque": "Disque",
        "disk2d": "Disque",
        "sphère": "Sphère",
        "sphere": "Sphère",
        "sphere3d": "Sphère",
        "cylindre": "Cylindre",
        "cylinder3d": "Cylindre",
    }.get(key)


def _is_gmsh_primitive(avatar: Avatar) -> bool:
    return (
        avatar.avatar_type == AvatarType.MESH_DEFORMABLE
        and _canonical_gmsh_primitive(
            (avatar.mesh_params or {}).get("geom")
        ) is not None
    )


def _gmsh_primitive_helper() -> str:
    return '''def _lmgc90_gmsh_primitive(geom, center, params):
    import gmsh
    import os
    import tempfile
    radius = float(params["r"])
    if radius <= 0:
        raise ValueError(f"{geom} mesh requires a positive radius")
    if geom == "Disque":
        dimension = 2
        mesh_size = min(
            radius / max(1, int(params.get("nr", 8))),
            2.0 * math.pi * radius / max(3, int(params.get("ntheta", 24))),
        )
    elif geom == "Cylindre":
        height = float(params["h"])
        if height <= 0:
            raise ValueError("Cylindre mesh requires a positive height")
        dimension = 3
        mesh_size = min(
            radius / max(1, int(params.get("nr", 8))),
            2.0 * math.pi * radius / max(3, int(params.get("ntheta", 24))),
            height / max(1, int(params.get("nz", 4))),
        )
    else:
        dimension = 3
        mesh_size = min(
            radius / max(1, int(params.get("nr", 8))),
            2.0 * math.pi * radius / max(3, int(params.get("ntheta", 24))),
            math.pi * radius / max(3, int(params.get("nphi", 12))),
        )
    with tempfile.TemporaryDirectory(prefix="lmgc90_primitive_mesh_") as folder:
        mesh_path = os.path.join(folder, "primitive.msh")
        gmsh.initialize()
        try:
            gmsh.model.add("lmgc90_primitive")
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setNumber("Mesh.CharacteristicLengthMax", mesh_size)
            gmsh.option.setNumber("Mesh.CharacteristicLengthMin", mesh_size * 0.2)
            if geom == "Disque":
                gmsh.model.occ.addDisk(center[0], center[1], 0.0, radius, radius)
            elif geom == "Cylindre":
                gmsh.model.occ.addCylinder(
                    center[0], center[1], center[2] - height / 2.0,
                    0.0, 0.0, height, radius,
                )
            else:
                z = center[2] if len(center) > 2 else 0.0
                gmsh.model.occ.addSphere(center[0], center[1], z, radius)
            gmsh.model.occ.synchronize()
            gmsh.model.mesh.generate(dimension)
            gmsh.write(mesh_path)
        finally:
            gmsh.finalize()
        return pre.readMesh(mesh_path, dimension)
'''


def _is_rigids_from_mesh2d(av: Avatar) -> bool:
    mesh_params = av.mesh_params or {}
    geom = str(mesh_params.get("geom") or "").lower()
    return (
        geom in ("rigidsfrommesh2d", "rigids_from_mesh2d")
        or mesh_params.get("source") == "rigidsFromMesh2D"
    )


def _mesh_rigids_ref(av: Avatar) -> str:
    return f"_mesh_rigids_{_ident(av.avatar_id)}"


def _population_bodies_ref(population: ParticlePopulation) -> str:
    ident = _ident(population.population_id)
    return f"_population_bodies_{ident}"


def _granulo_ident(identifier: str) -> str:
    return _ident(identifier)


def _emit_granulo_radii(config: GranuloConfig, *, variable: str | None = None) -> str:
    variable = variable or f"_granulo_radii_{_granulo_ident(config.generation_id)}"
    distribution = config.distribution_type or "granulo_Random"
    count = int(config.nb_particles)
    rmin, rmax = float(config.radius_min), float(config.radius_max)
    seed = f", {config.seed!r}"
    params = config.distribution_params or {}

    if distribution == "granulo_ReadFromFile":
        if not config.distribution_file:
            raise ValueError(
                f"granulo config {config.generation_id!r} has no distribution file"
            )
        expression = (
            f"pre.granulo_ReadFromFile({config.distribution_file!r})"
            f"[:{count}]"
        )
    elif distribution in ("granulo_Random", "granulo_Uniform"):
        expression = (
            f"pre.{distribution}({count}, {rmin!r}, {rmax!r}{seed})"
        )
    elif distribution in ("granulo_TwoSizesNumber", "granulo_TwoSizesVolume"):
        probability = float(params.get("p_min", 0.5))
        expression = (
            f"pre.{distribution}({count}, {rmin!r}, {rmax!r}, "
            f"{probability!r}{seed})"
        )
    elif distribution == "granulo_BetaDistribution":
        expression = (
            f"pre.{distribution}({rmin!r}, {rmax!r}, "
            f"{int(params.get('nb_t', 10))}, {float(params.get('vol', 0.0))!r}, "
            f"{float(params.get('a', 0.0))!r}, {float(params.get('b', 0.0))!r}"
            f"{seed})"
        )
    else:
        raise ValueError(
            f"unsupported granulo distribution {distribution!r} "
            f"(config {config.generation_id!r})"
        )

    lines = [f"{variable} = np.asarray({expression}, dtype=float).reshape(-1)"]
    if distribution == "granulo_ReadFromFile":
        lines.extend((
            f"if len({variable}) < {count}:",
            f"    raise ValueError('granulometry file contains fewer than {count} radii')",
        ))
    return "\n".join(lines)


def _emit_granulo_deposit(
    config: GranuloConfig,
    radii_variable: str,
    prefix: str,
) -> tuple[list[str], str, str, str]:
    container = (config.container_type or "Box2D").lower().replace("_", "")
    params = config.container_params or {}

    centers = f"{prefix}_centers"
    radii_out = f"{prefix}_deposited_radii"
    nb_placed = f"{prefix}_nb_placed"
    call_lines: list[str]

    if container in ("box2d", "box", "depositinbox2d"):
        lx = float(params.get("lx", params.get("xmax", 1.0) - params.get("xmin", 0.0)))
        ly = float(params.get("ly", params.get("ymax", 1.0) - params.get("ymin", 0.0)))
        call_lines = [
            f"{nb_placed}, {centers}, {radii_out} = "
            f"pre.depositInBox2D({radii_variable}, {lx!r}, {ly!r})"
        ]
    elif container in ("box3d", "depositinbox3d"):
        lx = float(params.get("lx", 1.0))
        ly = float(params.get("ly", 1.0))
        lz = float(params.get("lz", 1.0))
        call_lines = [
            f"{nb_placed}, {centers}, {radii_out} = "
            f"pre.depositInBox3D({radii_variable}, {lx!r}, {ly!r}, {lz!r})"
        ]
    elif container == "disk2d":
        radius = float(params.get("r", 1.0))
        call_lines = [
            f"{nb_placed}, {centers}, {radii_out} = "
            f"pre.depositInDisk2D({radii_variable}, {radius!r})"
        ]
    elif container == "drum2d":
        radius = float(params.get("r", 1.0))
        call_lines = [
            f"{nb_placed}, {centers}, {radii_out} = "
            f"pre.depositInDrum2D({radii_variable}, {radius!r})"
        ]
    elif container in ("couette2d", "couette"):
        rint, rext = float(params.get("rint", 1.0)), float(params.get("rext", 2.0))
        call_lines = [
            f"{nb_placed}, {centers}, {radii_out} = "
            f"pre.depositInCouette2D({radii_variable}, {rint!r}, {rext!r})"
        ]
    elif container in ("sphere3d", "depositinsphere3d", "sphere"):
        radius = float(params.get("r", params.get("R", 1.0)))
        call_lines = [
            f"{nb_placed}, {centers}, {radii_out} = "
            f"pre.depositInSphere3D("
            f"{radii_variable}, {radius!r}, [0.0, 0.0, 0.0])"
        ]
    elif container in ("cylinder3d", "depositincylinder3d", "cylinder"):
        radius = float(params.get("R", params.get("r", 7.5)))
        height = float(params.get("lz", 10.0))
        call_lines = [
            f"{nb_placed}, {centers}, {radii_out} = "
            f"pre.depositInCylinder3D("
            f"{radii_variable}, {radius!r}, {height!r}, seed={config.seed!r})"
        ]
    else:
        raise ValueError(
            f"unsupported granulo container {config.container_type!r} "
            f"(config {config.generation_id!r})"
        )

    if container in ("box2d", "box", "depositinbox2d"):
        origin = [float(params.get("x0", 0.0)), float(params.get("y0", 0.0))]
    elif container in ("box3d", "depositinbox3d"):
        origin = [
            float(params.get("x0", 0.0)),
            float(params.get("y0", 0.0)),
            float(params.get("z0", 0.0)),
        ]
    elif container == "disk2d":
        origin = [
            float(params.get("x0", 0.0)),
            float(params.get("y0", 0.0)),
        ]
    elif container in ("cylinder3d", "depositincylinder3d", "cylinder"):
        origin = [
            float(params.get("x0", 0.0)),
            float(params.get("y0", 0.0)),
            float(params.get("z0", 0.0)),
        ]
    else:
        origin = []
    if any(origin):
        call_lines.append(
            f"{centers} = np.asarray({centers}, dtype=float) "
            f"+ np.asarray({origin!r}, dtype=float)"
        )

    return call_lines, centers, radii_out, nb_placed


def _kw(d: dict[str, Any]) -> str:
    if not d:
        return ""
    if all(
        isinstance(key, str)
        and key.isidentifier()
        and not keyword.iskeyword(key)
        for key in d
    ):
        return ", ".join(f"{key}={value!r}" for key, value in d.items())
    return f"**{d!r}"


def _emit_material(m: Material) -> str:
    extra = (", " + _kw(m.properties)) if m.properties else ""
    return (
        f"{_material_ref(m.name)} = pre.material(name={m.name!r}, "
        f"materialType={material_type_name(m.material_type)!r}, "
        f"density={m.density}{extra})"
    )


def _emit_model(m: Model) -> str:
    extra = (", " + _kw(m.options)) if m.options else ""
    return (
        f"{_model_ref(m.name)} = pre.model(name={m.name!r}, physics={m.physics!r}, "
        f"element={m.element!r}, dimension={m.dimension}{extra})"
    )


def _loop_avatar_signature(av: Avatar) -> str | None:
    if av.avatar_type in (
        AvatarType.MESH_DEFORMABLE, AvatarType.EMPTY_AVATAR,
    ) or (av.wall_params or {}).get("masonry_extrude"):
        return None
    if any(
        str(contactor.get("shape", "")).upper() == "POLYR"
        for contactor in av.contactors
    ):
        return None
    return "\n".join((
        _emit_avatar(
            av,
            center_expr="_center",
            radius_expr="_radius",
            variable="_body",
        ),
        *_emit_contactors(av, body_ref="_body"),
    ))


def _is_exploded_brick(avatar: Avatar) -> bool:
    return (
        avatar.avatar_type == AvatarType.MESH_DEFORMABLE
        and (avatar.mesh_params or {}).get("source")
        == "explodedDeformableBrick"
    )


def _exploded_bodies_ref(avatar: Avatar) -> str:
    return f"_exploded_bodies_{_ident(avatar.avatar_id)}"


def _is_avatar_list_ref(avatar_ref: str) -> bool:
    return avatar_ref.startswith("_exploded_bodies_")


def _masonry_extrusion_batches(
    avatars: list[Avatar],
) -> dict[str, list[Avatar]]:
    batches: dict[str, list[Avatar]] = {}
    for avatar in avatars:
        params = avatar.wall_params or {}
        if not params.get("masonry_extrude"):
            continue
        batch_id = params.get("masonry_id")
        if not batch_id:
            raise ValueError(
                f"3D masonry avatar {avatar.avatar_id!r} has no batch id"
            )
        batches.setdefault(str(batch_id), []).append(avatar)
    return batches


def _emit_masonry_extrusion_batch(avatars: list[Avatar]) -> list[str]:
    if not avatars:
        return []
    first = avatars[0]
    first_params = first.wall_params or {}
    depth = float(first_params["lz"])
    if any(
        avatar.model_name != first.model_name
        or avatar.material_name != first.material_name
        or float((avatar.wall_params or {}).get("lz", -1.0)) != depth
        for avatar in avatars
    ):
        raise ValueError("one extrudeRigids batch must share model, material, depth")

    batch_id = str(first_params["masonry_id"])
    suffix = _ident(batch_id)
    inputs = f"_masonry_2d_{suffix}"
    output = f"_masonry_extruded_{suffix}"
    model_2d = f"_masonry_model_2d_{suffix}"
    lines = [
        f"{inputs} = pre.avatars()",
        f"{model_2d} = pre.model("
        "name='R2D__', physics='MECAx', element='Rxx2D', dimension=2)",
    ]
    for avatar in avatars:
        params = avatar.wall_params or {}
        ident = _ident(avatar.avatar_id)
        brick = f"_brick2d_{ident}"
        body = f"_body2d_{ident}"
        lines.extend((
            f"{brick} = pre.brick2D("
            f"{params['brick_name']!r}, {float(params['brick_lx'])!r}, "
            f"{float(params['brick_ly'])!r})",
            f"{body} = {brick}.rigidBrick("
            f"center=[{float(avatar.center[0])!r}, "
            f"{float(avatar.center[2])!r}], model={model_2d}, "
            f"material={_material_ref(avatar.material_name)}, "
            f"color={avatar.color!r})",
            f"{inputs}.addAvatar({body})",
        ))
    lines.extend((
        f"{output} = pre.extrudeRigids("
        f"bodies2D={inputs}, depth={depth!r}, "
        f"model3D={_model_ref(first.model_name)})",
    ))
    for index, avatar in enumerate(avatars):
        body_ref = f"{output}[{index}]"
        lines.extend(_emit_contactors(avatar, body_ref=body_ref))
    lines.extend((
        f"for _body in {output}:",
        "    bodies.addAvatar(_body)",
    ))
    return lines


def _emit_avatar(
    av: Avatar,
    *,
    center_expr: str | None = None,
    radius_expr: str | None = None,
    variable: str | None = None,
) -> str:
    ident = _ident(av.avatar_id)
    target = variable or f"av_{ident}"
    mat, mod = _material_ref(av.material_name), _model_ref(av.model_name)
    c = center_expr if center_expr is not None else repr(av.center)
    radius = radius_expr if radius_expr is not None else repr(av.radius)
    color = av.color
    t = av.avatar_type
    if t == AvatarType.RIGID_DISK:
        hollow = ", is_Hollow=True" if av.is_hollow else ""
        return (
            f"{target} = pre.rigidDisk(r={radius}, center={c}, "
            f"model={mod}, material={mat}, color={color!r}{hollow})"
        )
    if t == AvatarType.RIGID_SPHERE:
        return (
            f"{target} = pre.rigidSphere(r={radius}, center={c}, "
            f"model={mod}, material={mat}, color={color!r})"
        )
    if t == AvatarType.RIGID_DISCRETE:
        return (
            f"{target} = pre.rigidDiscreteDisk(r={radius}, center={c}, "
            f"model={mod}, material={mat}, color={color!r})"
        )
    if t == AvatarType.RIGID_JONC:
        ax = av.axis or {}
        return (
            f"{target} = pre.rigidJonc(axe1={ax.get('axe1')!r}, axe2={ax.get('axe2')!r}, "
            f"center={c}, model={mod}, material={mat}, color={color!r})"
        )
    if t == AvatarType.SMOOTH_WALL:
        wp = av.wall_params or {}
        return (
            f"{target} = pre.smoothWall(l={wp.get('l')!r}, h={wp.get('h')!r}, "
            f"center={c}, model={mod}, material={mat}, color={color!r}, "
            f"nb_polyg={wp.get('nb_polyg', 10)!r})"
        )
    if t == AvatarType.ROUGH_WALL:
        wp = av.wall_params or {}
        return (
            f"{target} = pre.roughWall(l={wp.get('l')!r}, r={wp.get('r')!r}, "
            f"center={c}, model={mod}, material={mat}, color={color!r}, "
            f"nb_vertex={wp.get('nb_vertex', 10)!r})"
        )
    if t == AvatarType.ROUGH_WALL_3D:
        wp = av.wall_params or {}
        return (
            f"{target} = pre.roughWall3D(lx={wp.get('lx', 1.0)!r}, ly={wp.get('ly', 1.0)!r}, "
            f"lz={wp.get('lz', 0.1)!r}, center={c}, model={mod}, material={mat}, color={color!r})"
        )
    if t == AvatarType.FINE_WALL:
        wp = av.wall_params or {}
        radius = wp.get("h", 2.0 * wp.get("r", 0.02)) / 2.0
        return (
            f"{target} = pre.fineWall(l={wp.get('l')!r}, r={radius!r}, "
            f"center={c}, model={mod}, material={mat}, color={color!r}, "
            f"nb_vertex={wp.get('nb_vertex', 10)!r})"
        )
    if t == AvatarType.GRANULO_WALL:
        wp = av.wall_params or {}
        max_radius = wp.get("h", 2.0 * wp.get("rmax", 0.03)) / 2.0
        return (
            f"{target} = pre.granuloRoughWall(l={wp.get('l')!r}, "
            f"rmin={wp.get('rmin')!r}, rmax={max_radius!r}, "
            f"center={c}, model={mod}, material={mat}, color={color!r}, "
            f"nb_vertex={wp.get('nb_vertex', 10)!r})"
        )
    if t == AvatarType.GRANULO_ROUGH_WALL_3D:
        wp = av.wall_params or {}
        return (
            f"{target} = pre.granuloRoughWall3D(lx={wp.get('lx', 1.0)!r}, ly={wp.get('ly', 1.0)!r}, "
            f"lz={wp.get('lz', 0.1)!r}, rmin={wp.get('rmin', 0.01)!r}, rmax={wp.get('rmax', 0.02)!r}, "
            f"center={c}, model={mod}, material={mat}, color={color!r})"
        )
    if t == AvatarType.RIGID_CLUSTER:
        return (
            f"{target} = pre.rigidCluster(r={radius}, center={c}, "
            f"model={mod}, material={mat}, color={color!r}, nb_disk={av.nb_vertices!r})"
        )
    if t == AvatarType.RIGID_CYLINDER:
        wp = av.wall_params or {}
        hollow = ", is_Hollow=True" if av.is_hollow else ""
        return (
            f"{target} = pre.rigidCylinder(r={radius}, h={wp.get('h')!r}, "
            f"center={c}, model={mod}, material={mat}, color={color!r}{hollow})"
        )
    if t == AvatarType.RIGID_PLAN:
        ax = av.axis or {}
        return (
            f"{target} = pre.rigidPlan(center={c}, model={mod}, material={mat}, "
            f"color={color!r}, axe1={ax.get('axe1')!r}, axe2={ax.get('axe2')!r}, axe3={ax.get('axe3')!r})"
        )
    if t == AvatarType.RIGID_OVOID:
        kwargs = [f"center={c}", f"model={mod}", f"material={mat}", f"color={color!r}"]
        if radius is not None:
            kwargs.append(f"radius={radius}")
        if av.vertices is not None:
            kwargs.append(f"vertices=np.array({av.vertices!r})")
        return f"{target} = pre.rigidOvoidPolygon({', '.join(kwargs)})"
    if t == AvatarType.RIGID_POLYGON:
        masonry = av.wall_params or {}
        if masonry.get("masonry_native") and not masonry.get("masonry_extrude"):
            brick = f"_brick_{ident}"
            return (
                f"{brick} = pre.brick2D("
                f"{masonry['brick_name']!r}, "
                f"{float(masonry['brick_lx'])!r}, "
                f"{float(masonry['brick_ly'])!r})\n"
                f"{target} = {brick}.rigidBrick("
                f"center={c}, model={mod}, material={mat}, color={color!r})"
            )
        if av.generation_type == "regular":
            return (
                f"{target} = pre.rigidPolygon(model={mod}, material={mat}, center={c}, "
                f"color={color!r}, generation_type='regular', nb_vertices={av.nb_vertices!r}, "
                f"radius={radius})"
            )
        vertices = [
            [float(point[index]) - float(av.center[index]) for index in range(2)]
            for point in av.vertices or []
        ]
        return (
            f"{target} = pre.rigidPolygon(model={mod}, material={mat}, center={c}, "
            f"color={color!r}, generation_type='full', "
            f"vertices=np.array({vertices!r}))"
        )
    if t == AvatarType.RIGID_POLYHEDRON:
        masonry = av.wall_params or {}
        if masonry.get("masonry_native") and not masonry.get("masonry_extrude"):
            brick = f"_brick_{ident}"
            return (
                f"{brick} = pre.brick3D("
                f"{masonry['brick_name']!r}, "
                f"{float(masonry['brick_lx'])!r}, "
                f"{float(masonry['lz'])!r}, "
                f"{float(masonry['brick_ly'])!r})\n"
                f"{target} = {brick}.rigidBrick("
                f"center={c}, model={mod}, material={mat}, color={color!r})"
            )
        if av.generation_type == "regular":
            return (
                f"{target} = pre.rigidPolyhedron(model={mod}, material={mat}, "
                f"center={c}, color={color!r}, generation_type='regular', "
                f"nb_vertices={av.nb_vertices!r}, radius={radius})"
            )
        return (
            f"{target} = pre.rigidPolyhedron(model={mod}, material={mat}, "
            f"center={c}, color={color!r}, generation_type='vertices', "
            f"vertices=np.array({av.vertices}))"
        )
    if t == AvatarType.MESH_DEFORMABLE:
        mp = av.mesh_params or {}
        geom = mp.get("geom")
        source = mp.get("source")
        if source in ("deformableBrick", "explodedDeformableBrick") or (
            str(geom or "").lower()
            in ("deformablebrick", "deformable_brick", "brick")
            or "brick_lx" in mp
        ):
            brick_lx = float(mp.get("brick_lx") or mp.get("lx") or 0.1)
            brick_ly = float(mp.get("brick_ly") or mp.get("ly") or 0.05)
            brick_name = str(mp.get("brick_name", "brique"))
            apabh = mp.get("apabh", mp.get("apab_brick", [0.25, 0.75]))
            apabv = mp.get("apabv", mp.get("apab_brick", [0.25, 0.75]))
            kwargs = [
                f"center={c}",
                f"material={mat}",
                f"model={mod}",
                f"mesh_type={mp.get('mesh_type', 'Q4')!r}",
                f"nb_elem_x={int(mp.get('nb_elem_x', mp.get('nx', 2)))!r}",
                f"nb_elem_y={int(mp.get('nb_elem_y', mp.get('ny', 2)))!r}",
            ]
            if apabh is not None:
                kwargs.append(f"apabh={apabh!r}")
            if apabv is not None:
                kwargs.append(f"apabv={apabv!r}")
            if mp.get("colors") is not None:
                kwargs.append(f"colors={mp['colors']!r}")
            if source == "explodedDeformableBrick":
                kwargs.append(
                    f"color={mp.get('exploded_color', color)!r}"
                )
                target = _exploded_bodies_ref(av)
                method = "explodedDeformableBrick"
            else:
                method = "deformableBrick"
            return (
                f"_brick_{ident} = pre.brick2D({brick_name!r}, "
                f"{brick_lx!r}, {brick_ly!r})\n"
                f"{target} = _brick_{ident}.{method}("
                f"{', '.join(kwargs)})"
            )
        if geom == "Rectangle":
            x0 = mp["cx"] - mp["lx"] / 2.0
            y0 = mp["cy"] - mp["ly"] / 2.0
            return (
                f"mesh_{ident} = pre.buildMesh2D({mp.get('mesh_type', '2T3')!r}, "
                f"{x0!r}, {y0!r}, {mp['lx']!r}, {mp['ly']!r}, "
                f"{mp['nx']!r}, {mp['ny']!r})\n"
                f"av_{ident} = pre.buildMeshedAvatar(mesh=mesh_{ident}, model={mod}, material={mat})"
            )
        if geom == "Boîte (H8)":
            x0 = mp["cx"] - mp["lx"] / 2.0
            y0 = mp["cy"] - mp["ly"] / 2.0
            z0 = mp.get("cz", 0.0) - mp["lz"] / 2.0
            return (
                f"mesh_{ident} = pre.buildMeshH8({x0!r}, {y0!r}, {z0!r}, "
                f"{mp['lx']!r}, {mp['ly']!r}, {mp['lz']!r}, "
                f"{mp['nx']!r}, {mp['ny']!r}, {mp['nz']!r})\n"
                f"av_{ident} = pre.buildMeshedAvatar(mesh=mesh_{ident}, model={mod}, material={mat})"
            )
        primitive_geom = _canonical_gmsh_primitive(geom)
        if primitive_geom is not None:
            return (
                f"mesh_{ident} = _lmgc90_gmsh_primitive("
                f"{primitive_geom!r}, {c}, {mp!r})\n"
                f"{target} = pre.buildMeshedAvatar("
                f"mesh=mesh_{ident}, model={mod}, material={mat})"
            )
        if geom == "Fichier externe":
            filepath = str(mp.get("filepath", ""))
            if filepath.startswith("pkg://"):
                package, separator, resource_name = filepath[6:].partition("/")
                parts = resource_name.split("/")
                if not separator or not package or any(
                    part in ("", ".", "..") for part in parts
                ):
                    raise ValueError(f"invalid package mesh reference: {filepath!r}")
                resource_parts = ", ".join(repr(part) for part in parts)
                mesh_file = f"_mesh_file_{ident}"
                return "\n".join((
                    f"with importlib.resources.as_file(importlib.resources.files({package!r}).joinpath({resource_parts})) as {mesh_file}:",
                    f"    mesh_{ident} = pre.readMesh(str({mesh_file}), {mp.get('dim', 2)!r})",
                    f"av_{ident} = pre.buildMeshedAvatar(mesh=mesh_{ident}, model={mod}, material={mat})",
                ))
            return (
                f"mesh_{ident} = pre.readMesh({filepath!r}, {mp.get('dim', 2)!r})\n"
                f"av_{ident} = pre.buildMeshedAvatar(mesh=mesh_{ident}, model={mod}, material={mat})"
            )
        raise NotImplementedError(
            f"pre.py emission is not implemented for mesh geometry {geom!r} "
            f"(avatar_id={av.avatar_id})"
        )
    if t == AvatarType.EMPTY_AVATAR:
        wp = av.wall_params or {}
        if wp.get("brick_name") and any(
            wp.get(key) is not None for key in ("l", "lx", "h", "ly")
        ):
            lx = wp.get("l") if wp.get("l") is not None else wp.get("lx")
            ly = wp.get("h") if wp.get("h") is not None else wp.get("ly")
            if lx is None or ly is None:
                raise ValueError(
                    f"brick wall_params need l/h or lx/ly "
                    f"(avatar_id={av.avatar_id})"
                )
            brick = f"_brick_{ident}"
            return (
                f"{brick} = pre.brick2D({str(wp['brick_name'])!r}, "
                f"{float(lx)!r}, {float(ly)!r})\n"
                f"{target} = {brick}.rigidBrick("
                f"center={c}, model={mod}, material={mat}, color={color!r})"
            )
        dimension = 3 if len(av.center) >= 3 else 2
        return "\n".join((
            f"{target} = pre.avatar({dimension})",
            f"{target}.addBulk(pre.rigid{dimension}d())",
            f"{target}.addNode(pre.node(coor=np.asarray({c}, dtype=float), number=1))",
            f"{target}.defineGroups()",
            f"{target}.defineModel(model={mod})",
            f"{target}.defineMaterial(material={mat})",
        ))
    raise NotImplementedError(
        f"pre.py emission is not implemented for avatar type {t.value!r} "
        f"(avatar_id={av.avatar_id})"
    )


def _emit_rigids_from_mesh2d(av: Avatar) -> str:
    mesh_params = av.mesh_params or {}
    filepath = str(mesh_params.get("filepath") or mesh_params.get("file") or "")
    if not filepath:
        raise ValueError(
            f"rigidsFromMesh2D requires a mesh filepath (avatar_id={av.avatar_id})"
        )
    dim = int(mesh_params.get("dim", 2))
    ident = _ident(av.avatar_id)
    mesh_ref = f"_mesh_{ident}"
    bodies_ref = _mesh_rigids_ref(av)
    mod = _model_ref(av.model_name)
    mat = _material_ref(av.material_name)

    if filepath.startswith("pkg://"):
        package, separator, resource_name = filepath[6:].partition("/")
        parts = resource_name.split("/")
        if not separator or not package or any(
            part in ("", ".", "..") for part in parts
        ):
            raise ValueError(f"invalid package mesh reference: {filepath!r}")
        resource_parts = ", ".join(repr(part) for part in parts)
        mesh_file = f"_mesh_file_{ident}"
        read_mesh = (
            f"with importlib.resources.as_file("
            f"importlib.resources.files({package!r}).joinpath({resource_parts})"
            f") as {mesh_file}:\n"
            f"    {mesh_ref} = pre.readMesh(str({mesh_file}), {dim})"
        )
    else:
        read_mesh = f"{mesh_ref} = pre.readMesh({filepath!r}, {dim})"

    return "\n".join((
        f"# rigid polygons from surface mesh {filepath!r}",
        read_mesh,
        f"{bodies_ref} = list(pre.rigidsFromMesh2D("
        f"surfacic_mesh={mesh_ref}, model={mod}, material={mat}, "
        f"color={av.color or 'BLEUx'!r}))",
    ))


def _emit_contactors(av: Avatar, *, body_ref: str | None = None) -> list[str]:
    ident = _ident(av.avatar_id)
    body_ref = body_ref or f"av_{ident}"
    lines: list[str] = []
    for index, contactor in enumerate(av.contactors):
        shape = contactor.get("shape")
        if not shape:
            continue
        options = dict(contactor.get("params") or {})
        options.update({
            key: value for key, value in contactor.items()
            if key not in ("shape", "color", "params")
        })
        shape_key = str(shape).upper()
        generation_type = options.pop("generation_type", None)
        shift = options.pop("shift", None)

        if shape_key == "POLYG":
            if generation_type == "regular":
                count = int(options.pop("nb_vertices"))
                radius = float(options.pop("radius"))
                options["vertices"] = [
                    [
                        radius * math.cos(2.0 * math.pi * vertex / count),
                        radius * math.sin(2.0 * math.pi * vertex / count),
                    ]
                    for vertex in range(count)
                ]
                options["nb_vertices"] = count
            elif generation_type == "full":
                options["nb_vertices"] = len(options["vertices"])
            if shift is not None:
                options["vertices"] = [
                    [coordinate + shift[axis] for axis, coordinate in enumerate(vertex)]
                    for vertex in options["vertices"]
                ]

        elif shape_key == "POLYR":
            if generation_type == "regular":
                count = int(options.pop("nb_vertices"))
                radius = float(options.pop("radius"))
                vertices_name = f"_contactor_{ident}_{index}_vertices"
                faces_name = f"_contactor_{ident}_{index}_faces"
                lines.extend((
                    f"{faces_name}, {vertices_name} = pre.buildPolyhedronConnectivity("
                    f"pre.getRegularPolyhedronVertices({count}, {radius!r}))",
                ))
                options["vertices"] = _GeneratedExpression(vertices_name)
                options["connectivity"] = _GeneratedExpression(faces_name)
                options["nb_vertices"] = _GeneratedExpression(
                    f"len({vertices_name})"
                )
                options["nb_faces"] = _GeneratedExpression(f"len({faces_name})")
            elif generation_type == "full":
                options["nb_vertices"] = len(options["vertices"])
                options["nb_faces"] = len(options["connectivity"])
            if shift is not None:
                vertices = options["vertices"]
                if isinstance(vertices, _GeneratedExpression):
                    shifted_name = f"_contactor_{ident}_{index}_shifted_vertices"
                    lines.append(
                        f"{shifted_name} = {vertices.source} + np.array({shift!r})"
                    )
                    options["vertices"] = _GeneratedExpression(shifted_name)
                elif isinstance(vertices, (list, tuple)):
                    options["vertices"] = [
                        [coordinate + shift[axis] for axis, coordinate in enumerate(vertex)]
                        for vertex in vertices
                    ]
                else:
                    raise ValueError("POLYR contactor vertices must be a sequence")

        kwargs = []
        for key, value in options.items():
            value_source = (
                value.source if isinstance(value, _GeneratedExpression)
                else repr(value)
            )
            if key.isidentifier() and not keyword.iskeyword(key):
                kwargs.append(f"{key}={value_source}")
            else:
                kwargs.append(f"**{{{key!r}: {value_source}}}")
        extra = ", " + ", ".join(kwargs) if kwargs else ""
        color = contactor.get("color", av.color)
        shift_arg = f", shift={shift!r}" if shift is not None else ""
        lines.append(
            f"{body_ref}.addContactors(shape={shape!r}, color={color!r}{extra}{shift_arg})"
        )
    rigid_types = RIGID_AVATARS_2D | RIGID_AVATARS_3D | {AvatarType.EMPTY_AVATAR}
    if lines and av.avatar_type in rigid_types:
        lines.append(f"{body_ref}.computeRigidProperties()")
    return lines


def _emit_population(
    pop: ParticlePopulation,
    config: GranuloConfig | None = None,
    *,
    compact: bool = False,
) -> str:
    fn_map = {
        AvatarType.RIGID_DISK: "rigidDisk",
        AvatarType.RIGID_SPHERE: "rigidSphere",
        AvatarType.RIGID_DISCRETE: "rigidDiscreteDisk",
        AvatarType.RIGID_CLUSTER: "rigidCluster",
        AvatarType.RIGID_CYLINDER: "rigidCylinder",
        AvatarType.RIGID_POLYGON: "rigidPolygon",
        AvatarType.RIGID_POLYHEDRON: "rigidPolyhedron",
    }
    fn = fn_map.get(pop.avatar_type)
    if fn is None:
        raise ValueError(
            f"pre.py population emission is not implemented for "
            f"avatar type {pop.avatar_type!r}"
        )
    extra = ""
    if pop.avatar_type == AvatarType.RIGID_CLUSTER:
        extra = f", nb_disk={pop.extra_params.get('nb_disk', 3)!r}"
    if pop.avatar_type == AvatarType.RIGID_CYLINDER:
        extra = f", h={pop.extra_params.get('h', 1.0)!r}"
    if pop.avatar_type in (AvatarType.RIGID_POLYGON, AvatarType.RIGID_POLYHEDRON):
        nb_default = 6 if pop.avatar_type == AvatarType.RIGID_POLYGON else 8
        radius_arg = (
            f"generation_type={pop.extra_params.get('generation_type', 'regular')!r}, "
            f"nb_vertices={int(pop.extra_params.get('nb_vertices', nb_default))}, "
            "radius=float(_r)"
        )
        extra = ""
    else:
        radius_arg = "r=float(_r)"
    ident = _ident(pop.population_id)
    bodies_ref = _population_bodies_ref(pop)
    lines = [
        f"# population {pop.population_id!r}  n={len(pop)}  {pop.avatar_type.value!r}",
    ]

    if _uses_deposit_script(config, compact=compact):

        prefix = f"_granulo_{ident}"
        radii_in = f"{prefix}_radii"
        lines.append(_emit_granulo_radii(config, variable=radii_in))
        deposit_lines, centers_ref, radii_ref, nb_placed_ref = _emit_granulo_deposit(
            config, radii_in, prefix,
        )
        lines.append(
            "# Re-deposited from the granulometry recipe; coordinates may differ "
            "from the saved scene."
        )
        lines.extend(deposit_lines)
        lines.extend((
            f"if {nb_placed_ref} < len({radii_in}):",
            "    print('Warning: granulometry changed; some particles were removed.')",
        ))
    else:
        centers_ref = f"centers_{ident}"
        radii_ref = f"radii_{ident}"
        lines.extend((
            f"{centers_ref} = np.array({pop.centers.tolist()})",
            f"{radii_ref} = np.array({pop.radii.tolist()})",
        ))

    lines.extend((
        f"{bodies_ref} = []",
        f"for _r, _c in zip({radii_ref}, {centers_ref}):",
        f"    _body = pre.{fn}({radius_arg}, center=_c, model={_model_ref(pop.model_name)}, "
        f"material={_material_ref(pop.material_name)}, color={pop.color!r}{extra})",
        f"    bodies.addAvatar(_body)",
        f"    {bodies_ref}.append(_body)",
    ))
    return "\n".join(lines)


def _emit_law(law: ContactLaw) -> str:
    fric = f", fric={law.friction!r}" if law.friction is not None else ""
    extra = (", " + _kw(law.properties)) if law.properties else ""
    return (
        f"{_law_ref(law.name)} = pre.tact_behav(name={law.name!r}, "
        f"law={law.law_type_name!r}{fric}{extra})"
    )


def _emit_see(rule: VisibilityRule, i: int) -> str:
    return (
        f"see_{i} = pre.see_table("
        f"CorpsCandidat={rule.candidate_body!r}, candidat={rule.candidate_contactor!r}, "
        f"colorCandidat={rule.candidate_color!r}, "
        f"CorpsAntagoniste={rule.antagonist_body!r}, antagoniste={rule.antagonist_contactor!r}, "
        f"colorAntagoniste={rule.antagonist_color!r}, "
        f"behav={_law_ref(rule.behavior_name)}, alert={rule.alert!r})"
    )


def _pre_body_refs(
    project: Project,
    member_ids: list[str],
    avatar_refs: dict[str, str],
) -> list[str]:
    from .ids import parse_particle_id

    populations = {pop.population_id: pop for pop in project.populations}
    refs = []
    for member_id in member_ids:
        population = populations.get(member_id)
        if population is not None:
            bodies_ref = _population_bodies_ref(population)
            refs.extend(
                f"{bodies_ref}[{index}]" for index in range(len(population))
            )
        else:
            particle = parse_particle_id(member_id)
            if particle is not None and particle[0] in populations:
                population = populations[particle[0]]
                if not 0 <= particle[1] < len(population):
                    raise ValueError(
                        f"Particle target {member_id!r} is outside its population."
                    )
                refs.append(
                    f"{_population_bodies_ref(population)}[{particle[1]}]"
                )
                continue
            avatar = next(
                (item for item in project.avatars if item.avatar_id == member_id),
                None,
            )
            if avatar is None:
                raise ValueError(
                    f"Post-processing target {member_id!r} is not in the project."
                )
            refs.append(
                avatar_refs.get(member_id, f"av_{_ident(member_id)}")
            )
    return refs


def _body_collection_expr(body_refs: list[str]) -> str:
    members = [
        f"*{body_ref}" if _is_avatar_list_ref(body_ref) else body_ref
        for body_ref in body_refs
    ]
    return f"[{', '.join(members)}]"


def _emit_group_members(
    project: Project,
    group_name: str,
    avatar_refs: dict[str, str],
) -> list[str]:
    from .ids import parse_particle_id

    member_ids = list(project.avatar_groups.get(group_name, []))
    member_ids.extend(
        member_id
        for member_id in project.population_groups.get(group_name, [])
        if member_id not in member_ids
    )
    populations = {
        population.population_id: population
        for population in project.populations
    }
    avatars = {avatar.avatar_id: avatar for avatar in project.avatars}
    batch_sizes: dict[str, int] = {}
    for avatar_ref in avatar_refs.values():
        batch_info = _avatar_batch_info(avatar_ref)
        if batch_info is not None:
            batch_name, batch_index = batch_info
            batch_sizes[batch_name] = max(
                batch_sizes.get(batch_name, 0), batch_index + 1,
            )

    group_ref = f"group_refs[{group_name!r}]"
    lines: list[str] = []
    index = 0
    while index < len(member_ids):
        member_id = member_ids[index]
        population = populations.get(member_id)
        if population is not None:
            lines.append(
                f"{group_ref}.extend({_population_bodies_ref(population)})"
            )
            index += 1
            continue

        particle = parse_particle_id(member_id)
        if particle is not None and particle[0] in populations:
            population = populations[particle[0]]
            if not 0 <= particle[1] < len(population):
                raise ValueError(
                    f"Particle target {member_id!r} is outside its population."
                )
            lines.append(
                f"{group_ref}.append("
                f"{_population_bodies_ref(population)}[{particle[1]}])"
            )
            index += 1
            continue

        avatar = avatars.get(member_id)
        if avatar is None:
            raise ValueError(
                f"Group {group_name!r} references unknown member {member_id!r}."
            )
        if _is_rigids_from_mesh2d(avatar):
            lines.append(
                f"{group_ref}.extend({_mesh_rigids_ref(avatar)})"
            )
            index += 1
        else:
            avatar_ref = avatar_refs.get(
                member_id, f"av_{_ident(member_id)}",
            )
            if _is_avatar_list_ref(avatar_ref):
                lines.append(f"{group_ref}.extend({avatar_ref})")
                index += 1
                continue
            batch_info = _avatar_batch_info(avatar_ref)
            if batch_info is None:
                lines.append(f"{group_ref}.append({avatar_ref})")
                index += 1
                continue

            batch_name, batch_index = batch_info
            batch_indices = [batch_index]
            next_index = index + 1
            while next_index < len(member_ids):
                next_member_id = member_ids[next_index]
                if (
                    next_member_id in populations
                    or parse_particle_id(next_member_id) is not None
                ):
                    break
                next_avatar = avatars.get(next_member_id)
                if next_avatar is None or _is_rigids_from_mesh2d(next_avatar):
                    break
                next_ref = avatar_refs.get(
                    next_member_id, f"av_{_ident(next_member_id)}",
                )
                next_batch_info = _avatar_batch_info(next_ref)
                if next_batch_info is None or next_batch_info[0] != batch_name:
                    break
                batch_indices.append(next_batch_info[1])
                next_index += 1

            if batch_indices == list(range(batch_sizes[batch_name])):
                lines.append(f"{group_ref}.extend({batch_name})")
            elif len(batch_indices) == 1:
                lines.append(
                    f"{group_ref}.append({batch_name}[{batch_indices[0]}])"
                )
            elif batch_indices == list(range(
                batch_indices[0], batch_indices[-1] + 1,
            )):
                lines.append(
                    f"{group_ref}.extend("
                    f"{batch_name}[{batch_indices[0]}:{batch_indices[-1] + 1}])"
                )
            else:
                lines.append(
                    f"{group_ref}.extend("
                    f"{batch_name}[i] for i in {tuple(batch_indices)!r})"
                )
            index = next_index
    return lines


def _avatar_batch_info(avatar_ref: str) -> tuple[str, int] | None:
    if not avatar_ref.startswith(("_avatar_batch_", "_loop_bodies_")):
        return None
    if not avatar_ref.endswith("]"):
        return None
    batch_name, _, index = avatar_ref.rpartition("[")
    try:
        return batch_name, int(index[:-1])
    except ValueError:
        return None


def _group_ref(project: Project, group_name: str) -> str:
    if not (
        project.avatar_groups.get(group_name)
        or project.population_groups.get(group_name)
    ):
        raise ValueError(f"Group target {group_name!r} is empty or missing.")
    return f"group_refs[{group_name!r}]"


def _emit_postpro(
    project: Project,
    cmd,
    avatar_refs: dict[str, str],
) -> str:
    kwargs = [f"name={cmd.name!r}", f"step={cmd.step!r}"]
    target_type = (cmd.target_type or "global").lower()
    target_value = cmd.target_value
    if target_type == "global" or target_value is None:
        pass
    elif cmd.name.upper() == "NEW RIGID SETS" or target_type in (
        "groups", "rigid_sets",
    ):
        group_names = (
            target_value if isinstance(target_value, (list, tuple))
            else [target_value]
        )
        rigid_sets_expr = "[" + ", ".join(
            _group_ref(project, str(group_name))
            for group_name in group_names
        ) + "]"
        kwargs.append(f"rigid_sets={rigid_sets_expr}")
    elif target_type in ("avatar", "group", "rigid_set"):
        if target_type == "group" or (
            target_type == "rigid_set" and isinstance(target_value, str)
            and (
                target_value in project.avatar_groups
                or target_value in project.population_groups
            )
        ):
            rigid_set = _group_ref(project, str(target_value))
            kwargs.append(f"rigid_set={rigid_set}")
        elif isinstance(target_value, (list, tuple)):
            refs = _pre_body_refs(
                project, [str(member_id) for member_id in target_value],
                avatar_refs,
            )
            if not refs:
                raise ValueError(
                    f"Post-processing target {target_value!r} has no bodies."
                )
            kwargs.append(f"rigid_set={_body_collection_expr(refs)}")
        else:
            refs = _pre_body_refs(project, [str(target_value)], avatar_refs)
            if not refs:
                raise ValueError(
                    f"Post-processing target {target_value!r} has no bodies."
                )
            kwargs.append(f"rigid_set={_body_collection_expr(refs)}")
    else:
        raise ValueError(
            f"Unsupported post-processing target type {cmd.target_type!r}."
        )
    return f"posts.addCommand(pre.postpro_command({', '.join(kwargs)}))"


def _emit_dof(
    project: Project,
    op,
    avatar_refs: dict[str, str] | None = None,
) -> str:
    avatar_refs = avatar_refs or {}
    if op.target_type == "avatar":
        target_refs = _pre_body_refs(
            project, [str(op.target_value)], avatar_refs,
        )
    elif op.target_type == "group":
        group_ref = _group_ref(project, str(op.target_value))
        params = _kw({
            key: value
            for key, value in op.parameters.items()
            if key not in STUDIO_ONLY_KEYS
        })
        if (
            not isinstance(op.operation_type, str)
            or not op.operation_type.isidentifier()
            or keyword.iskeyword(op.operation_type)
            or op.operation_type.startswith("_")
        ):
            raise ValueError("Invalid DOF operation type.")
        return (
            f"for _body in {group_ref}:\n"
            f"    _body.{op.operation_type}({params})"
        )
    elif op.target_type == "color":
        color = str(op.target_value)
        target_refs = [
            avatar_refs.get(avatar.avatar_id, f"av_{_ident(avatar.avatar_id)}")
            for avatar in project.avatars
            if avatar.color == color or any(
                contactor.get("color") == color for contactor in avatar.contactors
            )
        ]
        if not target_refs:
            raise ValueError(f"No avatars have contactor color {color!r}.")
    else:
        raise ValueError(f"Unsupported DOF target type {op.target_type!r}.")
    params = _kw({
        key: value
        for key, value in op.parameters.items()
        if key not in STUDIO_ONLY_KEYS
    })
    if (
        not isinstance(op.operation_type, str)
        or not op.operation_type.isidentifier()
        or keyword.iskeyword(op.operation_type)
        or op.operation_type.startswith("_")
    ):
        raise ValueError("Invalid DOF operation type.")
    calls = []
    for target in target_refs:
        if _is_avatar_list_ref(target):
            calls.append(
                f"for _body in {target}:\n"
                f"    _body.{op.operation_type}({params})"
            )
        else:
            calls.append(f"{target}.{op.operation_type}({params})")
    return "\n".join(calls)
