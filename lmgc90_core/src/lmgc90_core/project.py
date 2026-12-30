"""Project — the unit of work a researcher imports.

No Qt. No pylmgc90 objects. Mutations go through CommandHistory so Ctrl+Z
is a library feature, not a GUI feature.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional, Union

from .commands import (
    AddAvatar, AddAvatarBatch, AddDOF, AddForLoop, AddGranuloConfig, AddLaw,
    AddLoop, AddMaterial, AddModel, AddPopulation, AddPostPro, AddSeeTable,
    CommandHistory, CompositeCommand, RemoveAvatar, RemoveDOF, RemoveForLoop,
    RemoveGranuloConfig, RemoveLaw, RemoveLoop, RemoveMaterial, RemoveModel,
    RemovePopulation,
    RemovePostPro, RemoveSeeTable, RemoveGroup, SetDynamicVar, SetGroup,
    UpdateAvatar, UpdateDOF, UpdateLaw, UpdateMaterial, UpdateModel,
    UpdateSeeTable,
)
from .entities import (
    Avatar, ContactLaw, DOFOperation, ForLoop, GranuloConfig, Loop, Material, Model,
    PostProCommand, VisibilityRule,
)
from .errors import HistoryError, UnknownReferenceError, ValidationError
from .dynamic_vars import DYNAMIC_VAR_RESERVED_NAMES
from .generate import NumpyGranulo, expand_for_loop, expand_loop, sample_radii
from .masonry import MasonryConfig, expand_masonry
from .naming import lmgc5
from .population import ParticlePopulation
from .types import UnitSystem
from .validate import (
    validate_avatar, validate_contact_law, validate_material, validate_model,
    validate_visibility,
)
from .ids import parse_particle_id

Entity = Union[
    Material, Model, Avatar, ParticlePopulation, ContactLaw,
    VisibilityRule, DOFOperation, PostProCommand, Loop, ForLoop, GranuloConfig,
]


@dataclass
class Project:
    """Project state; private collection mutators are the command layer's API.

    ``_insert_*``, ``_replace_*``, and ``_drop_*`` are internal mutation
    methods used by ``commands.py``. Application code should use public
    ``Project`` operations so mutations remain undoable.
    """

    name: str = "untitled"
    dimension: int = 2
    units: UnitSystem = UnitSystem.SI
    materials: list[Material] = field(default_factory=list)
    models: list[Model] = field(default_factory=list)
    avatars: list[Avatar] = field(default_factory=list)
    populations: list[ParticlePopulation] = field(default_factory=list)
    laws: list[ContactLaw] = field(default_factory=list)
    visibility: list[VisibilityRule] = field(default_factory=list)
    operations: list[DOFOperation] = field(default_factory=list)
    postpro: list[PostProCommand] = field(default_factory=list)
    loops: list[Loop] = field(default_factory=list)
    for_loops: list[ForLoop] = field(default_factory=list)
    granulo: list[GranuloConfig] = field(default_factory=list)
    avatar_groups: dict[str, list[str]] = field(default_factory=dict)
    population_groups: dict[str, list[str]] = field(default_factory=dict)
    dynamic_vars: dict[str, Any] = field(default_factory=dict)
    load_warnings: list[str] = field(default_factory=list)
    history: CommandHistory = field(default_factory=CommandHistory, repr=False)
    record: bool = True
    _command_batch: list[Any] | None = field(default=None, repr=False)
    _on_conflict: Optional[str] = field(default=None, repr=False, compare=False)

    # ------------------------------------------------------------------ API

    def _conflict_mode(self, on_conflict: Optional[str] = None) -> str:
        """error | skip | merge — see apply_scene(on_conflict=...)."""
        mode = on_conflict or self._on_conflict or "error"
        if mode not in ("error", "skip", "merge"):
            return "error"
        return mode

    def _find_material(self, name: str) -> Optional[Material]:
        name = lmgc5(name)
        for m in self.materials:
            if m.name == name:
                return m
        return None

    def _find_model(self, name: str) -> Optional[Model]:
        name = lmgc5(name)
        for m in self.models:
            if m.name == name:
                return m
        return None

    def _find_law(self, name: str) -> Optional[ContactLaw]:
        name = lmgc5(name)
        for law in self.laws:
            if law.name == name:
                return law
        return None

    def _material_references(self, name: str) -> list[str]:
        references = [f"avatar {item.avatar_id[:8]}" for item in self.avatars if item.material_name == name]
        references.extend(
            f"population {item.population_id[:8]}"
            for item in self.populations if item.material_name == name
        )
        references.extend(
            "granulo config" for item in self.granulo if item.material_name == name
        )
        references.extend(
            f"ForLoop {item.loop_id[:8]}"
            for item in self.for_loops
            if item.template_name == name
            and (item.target_kind or "").lower().strip() in ("material", "materials")
        )
        return references

    def _model_references(self, name: str) -> list[str]:
        references = [f"avatar {item.avatar_id[:8]}" for item in self.avatars if item.model_name == name]
        references.extend(
            f"population {item.population_id[:8]}"
            for item in self.populations if item.model_name == name
        )
        references.extend(
            "granulo config" for item in self.granulo if item.model_name == name
        )
        references.extend(
            f"ForLoop {item.loop_id[:8]}"
            for item in self.for_loops
            if item.template_name == name
            and (item.target_kind or "").lower().strip() in ("model", "models")
        )
        return references

    def _law_references(self, name: str) -> list[str]:
        references = [
            f"visibility rule {index}"
            for index, item in enumerate(self.visibility)
            if item.behavior_name == name
        ]
        references.extend(
            f"ForLoop {item.loop_id[:8]}"
            for item in self.for_loops
            if item.template_name == name
            and (item.target_kind or "").lower().strip() in (
                "law", "laws", "contact", "contact_law", "contact_laws",
            )
        )
        return references

    def _avatar_references(self, avatar_id: str) -> list[str]:
        references = [
            f"loop {item.loop_id[:8]}"
            for item in self.loops
            if item.model_avatar_id == avatar_id
        ]
        references.extend(
            f"ForLoop {item.loop_id[:8]}"
            for item in self.for_loops
            if item.model_avatar_id == avatar_id
            and (item.target_kind or "avatar").lower().strip()
            in ("avatar", "avatars")
        )
        return references

    @staticmethod
    def _ensure_unreferenced(kind: str, name: str, references: list[str]) -> None:
        if references:
            raise ValidationError(
                f"cannot remove {kind} {name!r}; referenced by {', '.join(references)}"
            )

    @classmethod
    def _check_rename(
        cls, kind: str, old_name: str, new_name: str, references: list[str],
    ) -> None:
        if old_name != new_name and references:
            raise ValidationError(
                f"cannot rename {kind} {old_name!r}; referenced by {', '.join(references)}"
            )

    @staticmethod
    def _check_name_available(collection, old_name: str, new_name: str, kind: str) -> None:
        if old_name != new_name and any(item.name == new_name for item in collection):
            raise ValidationError(f"{kind} {new_name!r} already exists")

    def add(self, obj: Entity, *, on_conflict: Optional[str] = None):
        """Validate, apply, journal. Returns the entity (or existing on skip).

        on_conflict:
          • ``error`` (default) — raise ValidationError on name clash
          • ``skip`` — return existing material/model/law; skip duplicate see/postpro
          • ``merge`` — like skip for named entities; groups union ids
        """
        mode = self._conflict_mode(on_conflict)

        if isinstance(obj, Material):
            self._normalize_entity_names(obj)
            validate_material(obj)
            existing = self._find_material(obj.name)
            if existing is not None:
                if mode in ("skip", "merge"):
                    return existing
                raise ValidationError(f"material {obj.name!r} already exists")
            return self._run(AddMaterial(obj), obj)

        if isinstance(obj, Model):
            self._normalize_entity_names(obj)
            validate_model(obj)
            if obj.dimension != self.dimension:
                raise ValidationError(
                    f"model {obj.name!r} is {obj.dimension}D, project is {self.dimension}D"
                )
            existing = self._find_model(obj.name)
            if existing is not None:
                if mode in ("skip", "merge"):
                    return existing
                raise ValidationError(f"model {obj.name!r} already exists")
            return self._run(AddModel(obj), obj)

        if isinstance(obj, Avatar):
            self._check_avatar(obj)
            return self._run(AddAvatar(obj), obj)

        if isinstance(obj, ParticlePopulation):
            return self.add_population(obj)

        if isinstance(obj, ContactLaw):
            self._normalize_entity_names(obj)
            validate_contact_law(obj)
            existing = self._find_law(obj.name)
            if existing is not None:
                if mode in ("skip", "merge"):
                    return existing
                raise ValidationError(f"law {obj.name!r} already exists")
            return self._run(AddLaw(obj), obj)

        if isinstance(obj, VisibilityRule):
            self._normalize_entity_names(obj)
            validate_visibility(obj, {l.name for l in self.laws})
            if mode in ("skip", "merge"):
                for v in self.visibility:
                    if (
                        v.candidate_body == obj.candidate_body
                        and v.candidate_contactor == obj.candidate_contactor
                        and v.candidate_color == obj.candidate_color
                        and v.antagonist_body == obj.antagonist_body
                        and v.antagonist_contactor == obj.antagonist_contactor
                        and v.antagonist_color == obj.antagonist_color
                        and v.behavior_name == obj.behavior_name
                    ):
                        return v
            cmd = AddSeeTable(obj)
            self._run(cmd, obj)
            return obj

        if isinstance(obj, DOFOperation):
            self._check_dof(obj)
            cmd = AddDOF(obj)
            self._run(cmd, obj)
            return obj

        if isinstance(obj, PostProCommand):
            if mode in ("skip", "merge"):
                for p in self.postpro:
                    if p.name == obj.name and p.step == obj.step:
                        return p
            cmd = AddPostPro(obj)
            self._run(cmd, obj)
            return obj

        if isinstance(obj, Loop):
            return self.apply_loop(obj)
        if isinstance(obj, ForLoop):
            return self.apply_for_loop(obj)
        if isinstance(obj, GranuloConfig):
            return self.deposit(obj)
        raise TypeError(f"cannot add {type(obj).__name__}")

    def group(self, name: str, ids: Iterable[str]) -> None:
        """Register or merge an avatar group (merge when on_conflict=skip|merge)."""
        id_list = list(ids)
        mode = self._conflict_mode()
        if mode in ("skip", "merge") and name in self.avatar_groups:
            prev = list(self.avatar_groups.get(name, []))
            merged = list(dict.fromkeys(prev + id_list))
            self._run(SetGroup(name, merged))
        else:
            self._run(SetGroup(name, id_list))

    def remove_group(self, name: str) -> None:
        if name not in self.avatar_groups and name not in self.population_groups:
            return
        refs = [
            r for r in self._target_references(set(), {name})
        ]
        self._ensure_unreferenced("group", name, refs)
        self._run(RemoveGroup(name))

    def remove_avatar(self, avatar_id: str) -> Avatar:
        av = self.avatar(avatar_id)
        self._ensure_unreferenced(
            "avatar", avatar_id, self._avatar_references(avatar_id),
        )
        # les DOF sont nettoyés par RemoveAvatar ; le post-pro, non
        self._ensure_unreferenced(
            "avatar", avatar_id,
            self._target_references(
                {avatar_id}, self._emptied_groups(avatar_id), include_dof=False,
            ),
        )
        self._run(RemoveAvatar(av))
        return av

    def update_avatar(self, avatar_id: str, new: Avatar) -> Avatar:
        old = self.avatar(avatar_id)
        new.avatar_id = avatar_id
        self._normalize_entity_names(new)
        self.material(new.material_name)
        model = self.model(new.model_name)
        validate_avatar(new, model)
        return self._run(UpdateAvatar(old, new), new)

    def add_population(
        self, population: ParticlePopulation, config: GranuloConfig | None = None,
    ) -> ParticlePopulation:
        self._normalize_entity_names(population)
        if config is not None:
            self._normalize_entity_names(config)
        self._check_population(population)
        return self._run(AddPopulation(population, config), population)

    def remove_population(self, population_id: str) -> ParticlePopulation:
        population = self.population(population_id)
        self._ensure_unreferenced(
            "population", population_id,
            self._target_references(
                {population_id}, self._emptied_groups(population_id),
            ),
        )
        self._run(RemovePopulation(population_id, population=population))
        return population

    def remove_granulo_config(self, generation_id: str) -> GranuloConfig:
        config = next(
            (
                item for item in self.granulo
                if item.generation_id == generation_id
            ),
            None,
        )
        if config is None:
            raise UnknownReferenceError(f"granulo config {generation_id!r}")
        return self._run(
            RemoveGranuloConfig(generation_id, config=config), config,
        )

    def update_material(self, name: str, new: Material) -> Material:
        name = lmgc5(name)
        self._normalize_entity_names(new)
        old = self._find_material(name)
        if old is None:
            raise UnknownReferenceError(f"material {name!r}")
        validate_material(new)
        self._check_rename("material", name, new.name, self._material_references(name))
        self._check_name_available(self.materials, name, new.name, "material")
        return self._run(UpdateMaterial(old, new), new)

    def remove_material(self, name: str) -> Material:
        name = lmgc5(name)
        material = self._find_material(name)
        if material is None:
            raise UnknownReferenceError(f"material {name!r}")
        self._ensure_unreferenced("material", name, self._material_references(name))
        self._run(RemoveMaterial(material), material)
        return material

    def update_model(self, name: str, new: Model) -> Model:
        name = lmgc5(name)
        self._normalize_entity_names(new)
        old = self._find_model(name)
        if old is None:
            raise UnknownReferenceError(f"model {name!r}")
        validate_model(new)
        if new.dimension != self.dimension:
            raise ValidationError(
                f"model {new.name!r} is {new.dimension}D, project is {self.dimension}D"
            )
        self._check_rename("model", name, new.name, self._model_references(name))
        self._check_name_available(self.models, name, new.name, "model")
        return self._run(UpdateModel(old, new), new)

    def remove_model(self, name: str) -> Model:
        name = lmgc5(name)
        model = self._find_model(name)
        if model is None:
            raise UnknownReferenceError(f"model {name!r}")
        self._ensure_unreferenced("model", name, self._model_references(name))
        self._run(RemoveModel(model), model)
        return model

    def update_law(self, name: str, new: ContactLaw) -> ContactLaw:
        name = lmgc5(name)
        self._normalize_entity_names(new)
        old = self._find_law(name)
        if old is None:
            raise UnknownReferenceError(f"law {name!r}")
        validate_contact_law(new)
        self._check_rename("law", name, new.name, self._law_references(name))
        self._check_name_available(self.laws, name, new.name, "law")
        return self._run(UpdateLaw(old, new), new)

    def update_visibility(self, index: int, new: VisibilityRule) -> VisibilityRule:
        if not 0 <= index < len(self.visibility):
            raise ValidationError(f"visibility rule index {index} out of range")
        self._normalize_entity_names(new)
        validate_visibility(new, {law.name for law in self.laws})
        old = self.visibility[index]
        return self._run(UpdateSeeTable(index, old, new), new)

    def remove_visibility(self, index: int) -> VisibilityRule:
        if not 0 <= index < len(self.visibility):
            raise ValidationError(f"visibility rule index {index} out of range")
        rule = self.visibility[index]
        self._run(RemoveSeeTable(rule, index))
        return rule

    def update_dof(self, index: int, new: DOFOperation) -> DOFOperation:
        if not 0 <= index < len(self.operations):
            raise ValidationError(f"DOF operation index {index} out of range")
        self._check_dof(new)
        old = self.operations[index]
        return self._run(UpdateDOF(index, old, new), new)

    def remove_dof(self, index: int) -> DOFOperation:
        if not 0 <= index < len(self.operations):
            raise ValidationError(f"DOF operation index {index} out of range")
        operation = self.operations[index]
        self._run(RemoveDOF(operation, index))
        return operation

    def remove_postpro(self, index: int) -> PostProCommand:
        if not 0 <= index < len(self.postpro):
            raise ValidationError(f"post-processing command index {index} out of range")
        command = self.postpro[index]
        self._run(RemovePostPro(command, index))
        return command

    def set_dynamic_var(self, name: str, value: Any) -> None:
        if not name:
            raise ValidationError("dynamic variable name cannot be empty")
        if not name.isidentifier():
            raise ValidationError(
                f"dynamic variable name {name!r} must be a Python identifier"
            )
        if name in DYNAMIC_VAR_RESERVED_NAMES:
            raise ValidationError(
                f"dynamic variable name {name!r} is reserved"
            )
        self._run(SetDynamicVar(name, value))

    def remove_dynamic_var(self, name: str) -> Any:
        if name not in self.dynamic_vars:
            raise UnknownReferenceError(f"dynamic variable {name!r}")
        value = self.dynamic_vars[name]
        self._run(SetDynamicVar(name, remove=True))
        return value

    def remove_law(self, name: str) -> ContactLaw:
        name = lmgc5(name)
        law = self._find_law(name)
        if law is None:
            raise UnknownReferenceError(f"law {name!r}")
        self._ensure_unreferenced("law", name, self._law_references(name))
        self._run(RemoveLaw(law), law)
        return law

    def deposit(self, config: GranuloConfig) -> ParticlePopulation | None:
        """Place particles (SoA) or sample radii only if ``create_avatars`` is False."""
        self._normalize_entity_names(config)
        if not getattr(config, "create_avatars", True):
            try:
                radii = sample_radii(config)
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            config.radii = [float(x) for x in radii]
            config.population_id = None
            self._run(AddGranuloConfig(config), config)
            return None
        result = NumpyGranulo().deposit(config)
        return self.add_population(result.population, config)


    def apply_loop(self, loop: Loop, template: Optional[Avatar] = None) -> list[Avatar]:
        tmpl = template or self.avatar(loop.model_avatar_id)
        generated = expand_loop(loop, tmpl, dimension=self.dimension)
        for av in generated:
            self._check_avatar(av)
        self._run(AddLoop(loop, generated))
        return generated

    def remove_loop(self, loop_id: str) -> Loop:
        loop = next((item for item in self.loops if item.loop_id == loop_id), None)
        if loop is None:
            raise UnknownReferenceError(f"loop {loop_id!r}")
        generated_ids = set(loop.generated_ids)
        generated = [
            avatar for avatar in self.avatars
            if avatar.avatar_id in generated_ids
        ]
        self._run(RemoveLoop(loop, generated))
        return loop

    def apply_for_loop(self, for_loop: ForLoop, template: Optional[Avatar] = None):
        self._normalize_entity_names(for_loop)
        if self._command_batch is not None:
            raise HistoryError("nested ForLoop transactions are not supported")
        commands: list[Any] = []
        self._command_batch = commands
        try:
            generated = self._apply_for_loop(for_loop, template)
        except Exception:
            for command in reversed(commands):
                command.revert(self)
            raise
        finally:
            self._command_batch = None
        if self.record and commands:
            self.history.record_applied(CompositeCommand(commands))
        return generated

    def _apply_for_loop(self, for_loop: ForLoop, template: Optional[Avatar] = None):
        """Expand ForLoop for avatar | material | model | dof | visibility | granulo | granulo_dist."""
        from .generate import (
            expand_for_loop, for_loop_values, _lmgc5_name, _safe_arith,
            _safe_condition,
        )
        from .entities import Material, Model, DOFOperation, VisibilityRule, GranuloConfig
        import math

        kind = (getattr(for_loop, "target_kind", None) or "avatar").lower().strip()
        exprs = dict(getattr(for_loop, "expressions", None) or {})
        var = for_loop.var_name or "i"
        generated_ids: list[str] = []
        out: list = []

        def env(i_val: float) -> dict:
            return {
                var: float(i_val), "i": float(i_val), "n": float(i_val),
                "pi": math.pi, "e": math.e,
                "sin": math.sin, "cos": math.cos, "tan": math.tan,
                "sqrt": math.sqrt, "abs": abs, "min": min, "max": max,
            }

        values = for_loop_values(for_loop)
        if for_loop.condition and kind not in ("avatar", "avatars"):
            values = [
                value for value in values
                if _safe_condition(for_loop.condition, env(value))
            ]

        def eval_num(expr: str | None, default: float, i_val: float) -> float:
            if not expr:
                return float(default)
            return float(_safe_arith(str(expr), env(i_val)))

        def eval_name(expr: str | None, default: str, i_val: float) -> str:
            if not expr:
                return _lmgc5_name(default, i_val)
            try:
                val = _safe_arith(str(expr), env(i_val))
                return _lmgc5_name(default[:2] if default else "x", val)
            except Exception:
                return _lmgc5_name(str(expr), i_val)

        if kind in ("avatar", "avatars"):
            tmpl = template or self.avatar(for_loop.model_avatar_id)
            generated = expand_for_loop(for_loop, tmpl, dimension=self.dimension)
            for av in generated:
                self.add(av)
                generated_ids.append(av.avatar_id)
            out = generated
            if for_loop.group_name and generated_ids:
                existing = self.avatar_groups.get(for_loop.group_name, [])
                self.group(
                    for_loop.group_name,
                    list(dict.fromkeys([*existing, *generated_ids])),
                )

        elif kind in ("material", "materials"):
            base = next((m for m in self.materials if m.name == for_loop.template_name), None)
            if base is None and self.materials:
                base = self.materials[0]
            if base is None:
                raise ValidationError("ForLoop material: aucun matériau modèle")
            dens_expr = exprs.get("density") or exprs.get("rho")
            name_expr = exprs.get("name")
            for i_val in values:
                dens = eval_num(dens_expr, float(getattr(base, "density", 1000.0) or 1000.0), i_val)
                name = eval_name(name_expr, base.name, i_val)
                if any(m.name == name for m in self.materials):
                    name = _lmgc5_name(base.name[:2], i_val)
                mat = Material(
                    name=name,
                    material_type=base.material_type,
                    density=float(dens),
                    properties=dict(getattr(base, "properties", None) or {}),
                )
                self.add(mat)
                generated_ids.append(name)
                out.append(mat)

        elif kind in ("model", "models"):
            base = next((m for m in self.models if m.name == for_loop.template_name), None)
            if base is None and self.models:
                base = self.models[0]
            if base is None:
                raise ValidationError("ForLoop model: aucun modèle template")
            name_expr = exprs.get("name")
            for i_val in values:
                name = eval_name(name_expr, base.name, i_val)
                if any(m.name == name for m in self.models):
                    name = _lmgc5_name(base.name[:2], i_val)
                mod = Model(
                    name=name,
                    physics=base.physics,
                    element=base.element,
                    dimension=int(base.dimension),
                    options=dict(getattr(base, "options", None) or {}),
                )
                self.add(mod)
                generated_ids.append(name)
                out.append(mod)

        elif kind in ("law", "laws", "contact", "contact_law", "contact_laws"):
            base = next((law for law in self.laws if law.name == for_loop.template_name), None)
            if base is None and self.laws:
                base = self.laws[0]
            if base is None:
                raise ValidationError("ForLoop law: aucune loi modèle")
            existing_names = {law.name for law in self.laws}
            name_expr = exprs.get("name")
            for i_val in values:
                name = eval_name(name_expr, base.name, i_val)
                if name in existing_names:
                    for offset in range(1000):
                        candidate = _lmgc5_name(
                            base.name[:2], int(round(i_val)) + offset,
                        )
                        if candidate not in existing_names:
                            name = candidate
                            break
                    else:
                        raise ValidationError(
                            "ForLoop law: impossible de générer un nom unique"
                        )
                properties = dict(base.properties or {})
                friction = base.friction
                friction_expr = exprs.get("friction") or exprs.get("fric")
                if friction_expr:
                    base_friction = base.friction
                    if base_friction is None and "fric" in properties:
                        base_friction = float(properties["fric"])
                    friction_value = eval_num(
                        friction_expr,
                        float(base_friction if base_friction is not None else 0.0),
                        i_val,
                    )
                    friction = friction_value
                    if "fric" in properties:
                        properties["fric"] = friction_value
                for property_name, expression in exprs.items():
                    if property_name not in properties:
                        continue
                    try:
                        default = float(properties[property_name])
                    except (TypeError, ValueError) as exc:
                        raise ValidationError(
                            f"ForLoop law: propriété {property_name!r} non numérique"
                        ) from exc
                    properties[property_name] = eval_num(expression, default, i_val)
                law = ContactLaw(
                    name=name,
                    law_type=base.law_type,
                    friction=friction,
                    properties=properties,
                )
                self.add(law)
                existing_names.add(name)
                generated_ids.append(name)
                out.append(law)

        elif kind in ("dof", "dofs"):
            idx = int(getattr(for_loop, "template_index", -1))
            if 0 <= idx < len(self.operations):
                base = self.operations[idx]
            elif self.operations:
                base = self.operations[0]
            else:
                raise ValidationError("ForLoop DOF: aucune opération template")
            for i_val in values:
                params = dict(base.parameters or {})
                for pk, pexpr in exprs.items():
                    if pk in ("name", "target_value"):
                        continue
                    try:
                        params[pk] = eval_num(str(pexpr), float(params.get(pk, 0) or 0), i_val)
                    except Exception:
                        params[pk] = pexpr
                tv = base.target_value
                if exprs.get("target_value"):
                    tv = eval_name(exprs.get("target_value"), str(tv), i_val)
                op = DOFOperation(
                    operation_type=base.operation_type,
                    target_type=base.target_type,
                    target_value=tv,
                    parameters=params,
                )
                self.add(op)
                generated_ids.append(op.operation_id)
                out.append(op)

        elif kind in ("visibility", "see", "see_table"):
            idx = int(getattr(for_loop, "template_index", -1))
            if 0 <= idx < len(self.visibility):
                base = self.visibility[idx]
            elif self.visibility:
                base = self.visibility[0]
            else:
                raise ValidationError("ForLoop visibility: aucune see-table template")
            for i_val in values:
                alert = eval_num(exprs.get("alert"), float(getattr(base, "alert", 0.1) or 0.1), i_val)
                cc = base.candidate_color
                ac = base.antagonist_color
                if exprs.get("candidate_color"):
                    cc = eval_name(exprs["candidate_color"], cc, i_val)
                if exprs.get("antagonist_color"):
                    ac = eval_name(exprs["antagonist_color"], ac, i_val)
                rule = VisibilityRule(
                    candidate_body=base.candidate_body,
                    candidate_contactor=base.candidate_contactor,
                    candidate_color=cc,
                    antagonist_body=base.antagonist_body,
                    antagonist_contactor=base.antagonist_contactor,
                    antagonist_color=ac,
                    behavior_name=base.behavior_name,
                    alert=float(alert),
                )
                self.add(rule)
                generated_ids.append(rule.visibility_id)
                out.append(rule)

        elif kind in ("granulo", "granulo_dist", "distribution"):
            base = self.granulo[0] if self.granulo else None
            create_av = kind == "granulo"
            for i_val in values:
                nb = int(eval_num(
                    exprs.get("nb_particles") or exprs.get("n"),
                    float(base.nb_particles if base else 50),
                    i_val,
                ))
                rmin = eval_num(
                    exprs.get("radius_min") or exprs.get("rmin"),
                    float(base.radius_min if base else 0.01),
                    i_val,
                )
                rmax = eval_num(
                    exprs.get("radius_max") or exprs.get("rmax"),
                    float(base.radius_max if base else 0.02),
                    i_val,
                )
                mat_name = (
                    base.material_name if base
                    else (self.materials[0].name if self.materials else "PLEXx")
                )
                mod_name = (
                    base.model_name if base
                    else (self.models[0].name if self.models else "rigid")
                )
                cfg = GranuloConfig(
                    nb_particles=max(1, nb),
                    radius_min=rmin,
                    radius_max=max(rmin * 1.01, rmax),
                    container_type=(base.container_type if base else ("Box2D" if self.dimension == 2 else "Box3D")),
                    container_params=dict(base.container_params) if base else (
                        {"lx": 1.0, "ly": 1.0} if self.dimension == 2
                        else {"lx": 1.0, "ly": 1.0, "lz": 1.0}
                    ),
                    material_name=mat_name,
                    model_name=mod_name,
                    avatar_type=(base.avatar_type if base else ("rigidDisk" if self.dimension == 2 else "rigidSphere")),
                    color=(base.color if base else "BLUEx"),
                    group_name=for_loop.group_name,
                    seed=int(round(i_val)),
                    dimension=self.dimension,
                    create_avatars=create_av,
                )
                pop = self.deposit(cfg)
                if pop is not None:
                    generated_ids.append(pop.population_id)
                    out.append(pop)
                else:
                    generated_ids.append(cfg.generation_id)
                    out.append(cfg)
        else:
            raise ValidationError(f"ForLoop target_kind inconnu: {kind!r}")

        for_loop.generated_ids = list(generated_ids)
        for_loop._generated_items = list(out)
        self._run(AddForLoop(for_loop), for_loop)
        return out

    def remove_for_loop(self, loop_id: str) -> ForLoop:
        for_loop = next(
            (item for item in self.for_loops if item.loop_id == loop_id), None
        )
        if for_loop is None:
            raise UnknownReferenceError(f"ForLoop {loop_id!r}")
        self._run(RemoveForLoop(for_loop))
        return for_loop


    def apply_masonry(self, config: MasonryConfig) -> list[Avatar]:
        if int(config.dimension) != int(self.dimension):
            raise ValidationError(
                f"masonry is configured for {config.dimension}D, "
                f"but the project is {self.dimension}D"
            )
        self._normalize_entity_names(config)
        generated = expand_masonry(config)
        for av in generated:
            self._check_avatar(av)
        self._run(AddAvatarBatch(generated, config.group_name), generated)
        return generated


    def undo(self):
        return self.history.undo(self)

    def redo(self):
        return self.history.redo(self)

    def journal(self) -> list[dict[str, Any]]:
        return self.history.journal()

    # ---------------------------------------------------------------- lookup
    def material(self, name: str) -> Material:
        name = lmgc5(name)
        for m in self.materials:
            if m.name == name:
                return m
        raise UnknownReferenceError(f"material {name!r}")

    def model(self, name: str) -> Model:
        name = lmgc5(name)
        for m in self.models:
            if m.name == name:
                return m
        raise UnknownReferenceError(f"model {name!r}")

    def avatar(self, avatar_id: str) -> Avatar:
        for a in self.avatars:
            if a.avatar_id == avatar_id:
                return a
        raise UnknownReferenceError(f"avatar {avatar_id!r}")

    def population(self, population_id: str) -> ParticlePopulation:
        for p in self.populations:
            if p.population_id == population_id:
                return p
        raise UnknownReferenceError(f"population {population_id!r}")

    def avatars_in(self, group_name: str) -> list[Avatar]:
        ids = self.avatar_groups.get(group_name, [])
        found = []
        for aid in ids:
            try:
                found.append(self.avatar(aid))
            except UnknownReferenceError:
                continue
        return found

    @property
    def n_bodies(self) -> int:
        return len(self.avatars) + sum(len(p) for p in self.populations)

    def summary(self) -> str:
        lines = [
            f"Project {self.name!r}  {self.dimension}D  {self.units.value}",
            f"  materials : {', '.join(m.name for m in self.materials) or '—'}",
            f"  models    : {', '.join(m.name for m in self.models) or '—'}",
            f"  avatars   : {len(self.avatars)} (AoS, individually editable)",
            f"  populations: {len(self.populations)} "
            f"({sum(len(p) for p in self.populations)} particles SoA)",
            f"  laws      : {', '.join(l.name for l in self.laws) or '—'}",
            f"  see tables: {len(self.visibility)}",
            f"  DOF       : {len(self.operations)}",
            f"  postpro   : {len(self.postpro)}",
            f"  bodies    : {self.n_bodies}  |  undo stack : {len(self.history)}",
        ]
        return "\n".join(lines)

    # ---------------------------------------------------------------- I/O
    def save(self, path) -> Path:
        from .io import save_project
        return save_project(self, Path(path))

    @classmethod
    def load(cls, path) -> Project:
        from .io import load_project
        return load_project(Path(path))

    def to_pre_script(self, *, use_loop: bool = False) -> str:
        from .pre_script import emit_pre
        return emit_pre(self, use_loop=use_loop)

    def to_chipy_script(self, **params) -> str:
        from .chipy_script import emit_chipy
        return emit_chipy(self, **params)

    def equivalent(self, obj: Entity) -> str:
        from .pre_script import emit_equivalent
        return emit_equivalent(self, obj)

    def sbatch(self, **slurm) -> str:
        from .pipeline import render_sbatch
        return render_sbatch(self, **slurm)

    # ---------------------------------------------------------- internals
    @staticmethod
    def _normalize_entity_names(
        obj: Entity | ParticlePopulation | GranuloConfig | MasonryConfig,
    ) -> None:
        """Store LMGC90 identifiers in their canonical five-character form."""
        if isinstance(obj, (Material, Model, ContactLaw)):
            obj.name = lmgc5(obj.name)
        elif isinstance(obj, Avatar):
            obj.material_name = lmgc5(obj.material_name)
            obj.model_name = lmgc5(obj.model_name)
            obj.color = lmgc5(obj.color)
        elif isinstance(obj, ParticlePopulation):
            obj.material_name = lmgc5(obj.material_name)
            obj.model_name = lmgc5(obj.model_name)
            obj.color = lmgc5(obj.color)
        elif isinstance(obj, VisibilityRule):
            obj.behavior_name = lmgc5(obj.behavior_name)
            obj.candidate_color = lmgc5(obj.candidate_color)
            obj.antagonist_color = lmgc5(obj.antagonist_color)
        elif isinstance(obj, GranuloConfig):
            obj.material_name = lmgc5(obj.material_name)
            obj.model_name = lmgc5(obj.model_name)
            obj.color = lmgc5(obj.color)
        elif isinstance(obj, MasonryConfig):
            obj.material_name = lmgc5(obj.material_name)
            obj.model_name = lmgc5(obj.model_name)
            obj.color = lmgc5(obj.color)
        elif isinstance(obj, ForLoop):
            kind = (obj.target_kind or "avatar").lower().strip()
            if kind in (
                "material", "materials", "model", "models", "law", "laws",
                "contact", "contact_law", "contact_laws",
            ):
                obj.template_name = lmgc5(obj.template_name)

    def _run(self, cmd, result=None):
        if self._command_batch is not None:
            cmd.apply(self)
            self._command_batch.append(cmd)
            return result if result is not None else cmd
        if self.record:
            self.history.do(cmd, self)
        else:
            cmd.apply(self)
        return result if result is not None else cmd

    def _check_avatar(self, avatar: Avatar) -> None:
        self._normalize_entity_names(avatar)
        if any(a.avatar_id == avatar.avatar_id for a in self.avatars):
            raise ValidationError(f"avatar id {avatar.avatar_id!r} already present")
        model = self.model(avatar.model_name)
        self.material(avatar.material_name)
        validate_avatar(avatar, model)

    def _check_population(self, pop: ParticlePopulation) -> None:
        if any(p.population_id == pop.population_id for p in self.populations):
            raise ValidationError(f"population {pop.population_id!r} already present")
        if pop.dimension != self.dimension:
            raise ValidationError("population dimension ≠ project dimension")
        self.model(pop.model_name)
        self.material(pop.material_name)

    def _check_dof(self, op: DOFOperation) -> None:
        if op.target_type == "avatar":
            target = str(op.target_value)
            from .ids import parse_particle_id
            particle = parse_particle_id(target)
            if particle is not None:
                population = next(
                    (
                        item for item in self.populations
                        if item.population_id == particle[0]
                    ),
                    None,
                )
                if population is None or not 0 <= particle[1] < len(population):
                    raise UnknownReferenceError(f"avatar {target!r}")
            else:
                self.avatar(target)
        elif op.target_type == "group":
            if (
                op.target_value not in self.avatar_groups
                and op.target_value not in self.population_groups
            ):
                raise UnknownReferenceError(f"group {op.target_value!r}")

    def _insert_material(self, m: Material) -> None:
        self.materials.append(m)

    def _replace_material(self, name: str, material: Material) -> None:
        for index, current in enumerate(self.materials):
            if current.name == name:
                self.materials[index] = material
                return
        raise UnknownReferenceError(f"material {name!r}")

    def _drop_material(self, name: str) -> None:
        self.materials[:] = [m for m in self.materials if m.name != name]

    def _insert_model(self, m: Model) -> None:
        self.models.append(m)

    def _replace_model(self, name: str, model: Model) -> None:
        for index, current in enumerate(self.models):
            if current.name == name:
                self.models[index] = model
                return
        raise UnknownReferenceError(f"model {name!r}")

    def _drop_model(self, name: str) -> None:
        self.models[:] = [m for m in self.models if m.name != name]

    def _insert_avatar(self, a: Avatar) -> None:
        self.avatars.append(a)

    def _replace_avatar(self, avatar_id: str, avatar: Avatar) -> None:
        for index, current in enumerate(self.avatars):
            if current.avatar_id == avatar_id:
                self.avatars[index] = avatar
                return
        raise UnknownReferenceError(f"avatar {avatar_id!r}")

    def _drop_avatar(self, avatar_id: str) -> dict[str, list[str]]:
        snapshot = {k: list(v) for k, v in self.avatar_groups.items() if avatar_id in v}
        self.avatars[:] = [a for a in self.avatars if a.avatar_id != avatar_id]
        for name, ids in list(self.avatar_groups.items()):
            self.avatar_groups[name] = [i for i in ids if i != avatar_id]
            if not self.avatar_groups[name]:
                del self.avatar_groups[name]
        self.operations[:] = [
            op for op in self.operations
            if not (op.target_type == "avatar" and op.target_value == avatar_id)
        ]
        return snapshot

    def _insert_population(self, pop: ParticlePopulation, config: GranuloConfig | None) -> None:
        self.populations.append(pop)
        if config is not None:
            config.population_id = pop.population_id
            existing_config = next(
                (
                    item for item in self.granulo
                    if item.generation_id == config.generation_id
                ),
                None,
            )
            if existing_config is None:
                self.granulo.append(config)
            else:
                existing_config.population_id = pop.population_id
        if pop.group_name:
            self.population_groups.setdefault(pop.group_name, []).append(pop.population_id)
            self.avatar_groups.setdefault(pop.group_name, []).append(pop.population_id)

    def _drop_population(self, population_id: str) -> None:
        self.populations[:] = [p for p in self.populations if p.population_id != population_id]
        self.granulo[:] = [g for g in self.granulo if g.population_id != population_id]
        for name, ids in list(self.population_groups.items()):
            self.population_groups[name] = [i for i in ids if i != population_id]
            if not self.population_groups[name]:
                del self.population_groups[name]
        for name, ids in list(self.avatar_groups.items()):
            if population_id in ids:
                self.avatar_groups[name] = [i for i in ids if i != population_id]
                if not self.avatar_groups[name]:
                    del self.avatar_groups[name]

    def _insert_law(self, law: ContactLaw) -> None:
        self.laws.append(law)

    def _replace_law(self, name: str, law: ContactLaw) -> None:
        for index, current in enumerate(self.laws):
            if current.name == name:
                self.laws[index] = law
                return
        raise UnknownReferenceError(f"law {name!r}")

    def _drop_law(self, name: str) -> None:
        self.laws[:] = [l for l in self.laws if l.name != name]

    def _insert_see(self, rule: VisibilityRule) -> int:
        self.visibility.append(rule)
        return len(self.visibility) - 1

    def _drop_see(self, index: int) -> None:
        if 0 <= index < len(self.visibility):
            self.visibility.pop(index)

    def _replace_see(self, index: int, rule: VisibilityRule) -> None:
        if 0 <= index < len(self.visibility):
            self.visibility[index] = rule
            return
        raise ValidationError(f"visibility rule index {index} out of range")

    def _insert_dof(self, op: DOFOperation) -> int:
        self.operations.append(op)
        return len(self.operations) - 1

    def _replace_dof(self, index: int, operation: DOFOperation) -> None:
        if 0 <= index < len(self.operations):
            self.operations[index] = operation
            return
        raise ValidationError(f"DOF operation index {index} out of range")

    def _drop_dof(self, index: int) -> None:
        if 0 <= index < len(self.operations):
            self.operations.pop(index)

    def _insert_postpro(self, cmd: PostProCommand) -> int:
        self.postpro.append(cmd)
        return len(self.postpro) - 1

    def _drop_postpro(self, index: int) -> None:
        if 0 <= index < len(self.postpro):
            self.postpro.pop(index)

    def _insert_loop(self, loop: Loop) -> None:
        self.loops.append(loop)

    def _drop_loop(self, loop_id: str) -> None:
        self.loops[:] = [lp for lp in self.loops if lp.loop_id != loop_id]

    
    def _target_references(
        self, member_ids: set[str], group_names: set[str] = frozenset(),
        *, include_dof: bool = True,
    ) -> list[str]:
        def hits(value) -> bool:
            if value is None:
                return False
            value = str(value)
            particle = parse_particle_id(value)
            return (
                value in member_ids or value in group_names
                or (particle is not None and particle[0] in member_ids)
            )

        refs = []
        for i, cmd in enumerate(self.postpro):
            values = (
                cmd.target_value if isinstance(cmd.target_value, (list, tuple))
                else [cmd.target_value]
            )
            if any(hits(v) for v in values):
                refs.append(f"post-processing command {i} ({cmd.name})")
        if include_dof:
            for i, op in enumerate(self.operations):
                if op.target_type in ("avatar", "group") and hits(op.target_value):
                    refs.append(f"DOF operation {i} ({op.operation_type})")
        return refs

    def _emptied_groups(self, member_id: str) -> set[str]:
        return {
            name for name, ids in self.avatar_groups.items()
            if ids and set(ids) <= {member_id}
        }
