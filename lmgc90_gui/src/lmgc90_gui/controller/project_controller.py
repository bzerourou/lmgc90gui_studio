"""ProjectController — thin Qt façade over lmgc90_core.Project + EngineSession.

Rules
-----
* Business mutations go through ``project.add`` / ``project.remove_*`` (undoable).
* Live pylmgc objects live only in ``session`` after ``materialize()``.
* Identity is always avatar_id / population_id — never list index in the public API.
* Views connect to ``state_changed`` and re-read ``controller.project``.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Optional, Union

from lmgc90_core.numpy_compat import patch_numpy_cross
from lmgc90_core import (
    Avatar,
    ContactLaw,
    DOFOperation,
    ForLoop,
    GranuloConfig,
    MasonryConfig,
    Loop,
    Material,
    Model,
    ParticlePopulation,
    PostProCommand,
    Project,
    VisibilityRule,
    pre,
)
from lmgc90_core.errors import LMGC90Error, ValidationError
from lmgc90_engine import EngineSession
from lmgc90_engine.errors import PylmgcNotAvailable

from .signals import Signal, make_qobject_base
from ..utils.app_journal import get_journal
from ..utils.preferences import (
    Preferences, default_recovery_path, load_preferences, save_preferences,
)

_QObject = make_qobject_base()

Entity = Union[
    Material, Model, Avatar, ParticlePopulation, ContactLaw,
    VisibilityRule, DOFOperation, PostProCommand, Loop, GranuloConfig,
]


class ProjectController(_QObject):
    """Central controller used by every tab and dialog."""

    state_changed = Signal()
    project_loaded = Signal()
    error_occurred = Signal(str)  # message for QMessageBox

    def __init__(self, parent=None):
        super().__init__(parent)
        self._project = Project(name="untitled", dimension=2)
        self._session = EngineSession(self._project)
        self._filepath: Optional[Path] = None
        self._batch_depth = 0
        self._is_loading = False
        self._modified = False
        self.prefs: Preferences = load_preferences()
        self.journal = get_journal()
        if self.prefs.journal_to_file and self.prefs.journal_path:
            self.journal.set_file(Path(self.prefs.journal_path))
        self._work_dir: Optional[Path] = None

    # ------------------------------------------------------------------ accessors
    @property
    def project(self) -> Project:
        return self._project

    @property
    def session(self) -> EngineSession:
        return self._session

    def compatibility_catalog_source(self) -> str:
        from lmgc90_engine.schema import compatibility_catalog_source
        return compatibility_catalog_source()

    @property
    def filepath(self) -> Optional[Path]:
        return self._filepath

    @property
    def is_loading(self) -> bool:
        return self._is_loading

    @property
    def modified(self) -> bool:
        return self._modified

    # ------------------------------------------------------------------ batch
    @contextmanager
    def batch(self):
        """Suppress intermediate state_changed; emit once on exit."""
        self._batch_depth += 1
        try:
            yield
        finally:
            self._batch_depth -= 1
            if self._batch_depth == 0 and not self._is_loading:
                self._emit()

    def _emit(self, *, modified: bool = True) -> None:
        if self._batch_depth == 0 and not self._is_loading:
            if modified:
                self._modified = True
            self.state_changed.emit()

    def _notify_error(self, msg: str) -> None:
        try:
            self.journal.error(str(msg))
        except Exception:
            pass
        self.error_occurred.emit(str(msg))

    # ------------------------------------------------------------------ project lifecycle
    def new_project(self, name: str = "untitled", dimension: int = 2) -> None:
        self._project = Project(name=name, dimension=int(dimension))
        self._session = EngineSession(self._project)
        self._filepath = None
        self._modified = False
        self._emit(modified=False)
        self.project_loaded.emit()

    def set_dimension(self, dimension: int) -> None:
        dimension = int(dimension)
        if dimension not in (2, 3):
            raise ValidationError(f"unsupported project dimension {dimension}")
        if dimension == self._project.dimension:
            return
        self._project.dimension = dimension
        self._session.mark_dirty()
        self._emit()

    def apply_scene(self, builder, *, on_conflict: str = "error") -> None:
        """Run a pure core scene builder ``builder(project)`` then notify UI.

        Architecture: scene logic lives in ``lmgc90_core.scenes``; the GUI never
        mutates ``Project`` fields directly — only this entry point.

        Does **not** reset the project or the command history.

        on_conflict (passed to ``Project.add`` / ``group``):
          • ``error`` — fail on duplicate material/model/law names
          • ``skip`` / ``merge`` — reuse existing named entities; merge groups;
            skip duplicate visibility / post-pro (for *Ajouter au projet*)

        Pending ``GranuloConfig`` entries are resolved via ``deposit``.
        """
        if not callable(builder):
            raise TypeError("apply_scene expects a callable(project) -> None")
        prev = self._project._on_conflict
        existing_granulo_ids = {
            config.generation_id for config in self._project.granulo
        }
        self._project._on_conflict = on_conflict
        try:
            builder(self._project)
            pending_configs = []
            seen_generation_ids = set(existing_granulo_ids)
            for cfg in self._project.granulo:
                if (
                    cfg.generation_id in seen_generation_ids
                    or getattr(cfg, "population_id", None)
                ):
                    continue
                seen_generation_ids.add(cfg.generation_id)
                pending_configs.append(cfg)
            pending_ids = {id(config) for config in pending_configs}
            self._project.granulo[:] = [
                config for config in self._project.granulo
                if id(config) not in pending_ids
            ]
            for cfg in pending_configs:
                try:
                    self.deposit(cfg)
                except Exception as dep_exc:
                    # duplicate population / deposit clash → skip when merging
                    if on_conflict in ("skip", "merge"):
                        try:
                            self.journal.warning(f"deposit skipped: {dep_exc}")
                        except Exception:
                            pass
                    else:
                        raise
        finally:
            self._project._on_conflict = prev
        self._session.mark_dirty()
        self._emit()

    def save_project(self, path: Optional[Union[str, Path]] = None) -> Path:
        target = Path(path) if path is not None else self._filepath
        if target is None:
            raise ValidationError("no path given and no previous filepath")
        try:
            out = self._project.save(target)
        except Exception as exc:
            try:
                recovery = self.save_recovery()
            except Exception as recovery_exc:
                raise RuntimeError(
                    f"Project save failed ({exc}); recovery save also failed "
                    f"({recovery_exc})"
                ) from exc
            raise RuntimeError(
                f"Project save failed ({exc}); current project was saved to "
                f"recovery: {recovery}"
            ) from exc
        self._filepath = out
        self._modified = False
        self.state_changed.emit()
        return out

    def save_recovery(self, path: Optional[Union[str, Path]] = None) -> Path:
        """Save the current project to recovery without changing project state."""
        target = Path(path) if path is not None else default_recovery_path()
        return self._project.save(target)

    def load_project(self, path: Union[str, Path]) -> Project:
        self._is_loading = True
        try:
            self._project = Project.load(path)
            self._session = EngineSession(self._project)
            self._filepath = Path(path)
        finally:
            self._is_loading = False
        self._modified = False
        self._emit(modified=False)
        self.project_loaded.emit()
        return self._project

    def load_recovery(self, path: Union[str, Path]) -> Project:
        """Load recovery as an unsaved project, keeping recovery intact."""
        self._is_loading = True
        try:
            self._project = Project.load(path)
            self._session = EngineSession(self._project)
        finally:
            self._is_loading = False
        self._filepath = None
        self._modified = True
        self._emit(modified=True)
        self.project_loaded.emit()
        return self._project

    # ------------------------------------------------------------------ generic add
    def add(self, obj: Entity) -> Any:
        """Validate + journal via Project.add, mark session dirty, emit."""
        try:
            result = self._project.add(obj)
            self._session.mark_dirty()
            self._emit()
            return result
        except (ValidationError, LMGC90Error, TypeError, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    # ------------------------------------------------------------------ materials / models
    def add_material(self, material: Material) -> Material:
        return self.add(material)

    def add_model(self, model: Model) -> Model:
        return self.add(model)


    def update_material(self, name: str, material: Material) -> Material:
        try:
            result = self._project.update_material(name, material)
            self._session.mark_dirty()
            self._emit()
            return result
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def update_model(self, name: str, model: Model) -> Model:
        try:
            result = self._project.update_model(name, model)
            self._session.mark_dirty()
            self._emit()
            return result
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def update_law(self, name: str, law: ContactLaw) -> ContactLaw:
        try:
            result = self._project.update_law(name, law)
            self._session.mark_dirty()
            self._emit()
            return result
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def update_avatar(self, avatar_id: str, avatar: Avatar) -> None:
        try:
            self._project.update_avatar(avatar_id, avatar)
            self._session.mark_dirty()
            self._emit()
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def update_visibility(self, index: int, rule: VisibilityRule) -> None:
        try:
            self._project.update_visibility(index, rule)
            self._session.mark_dirty()
            self._emit()
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def update_dof(self, index: int, op: DOFOperation) -> None:
        try:
            self._project.update_dof(index, op)
            self._session.mark_dirty()
            self._emit()
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def remove_material(self, name: str) -> Material:
        try:
            result = self._project.remove_material(name)
            self._session.mark_dirty()
            self._emit()
            return result
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def remove_model(self, name: str) -> Model:
        try:
            result = self._project.remove_model(name)
            self._session.mark_dirty()
            self._emit()
            return result
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    # ------------------------------------------------------------------ avatars (by id)
    def add_avatar(self, avatar: Avatar) -> Avatar:
        return self.add(avatar)

    def remove_avatar(self, avatar_id: str) -> Avatar:
        try:
            av = self._project.remove_avatar(avatar_id)
            self._session.mark_dirty()
            self._emit()
            return av
        except (ValidationError, LMGC90Error) as exc:
            self._notify_error(str(exc))
            raise

    def get_avatar(self, avatar_id: str) -> Avatar:
        return self._project.avatar(avatar_id)

    def find_avatar_index(self, avatar_id: str) -> int:
        for i, a in enumerate(self._project.avatars):
            if a.avatar_id == avatar_id:
                return i
        return -1

    # ------------------------------------------------------------------ groups
    def group(self, name: str, ids: Iterable[str]) -> None:
        self._project.group(name, ids)
        self._session.mark_dirty()
        self._emit()

    def set_dynamic_var(self, name: str, expression: str) -> None:
        try:
            self._project.set_dynamic_var(name, expression)
            self._session.mark_dirty()
            self._emit()
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def remove_dynamic_var(self, name: str) -> None:
        try:
            self._project.remove_dynamic_var(name)
            self._session.mark_dirty()
            self._emit()
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def remove_group(self, name: str) -> None:
        """Delete a group through the project history."""
        if name not in self._project.avatar_groups and name not in self._project.population_groups:
            return
        try:
            self._project.remove_group(name)
            self._session.mark_dirty()
            self._emit()
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    # ------------------------------------------------------------------ populations / granulo
    def add_population(self, pop: ParticlePopulation) -> ParticlePopulation:
        return self.add(pop)

    def deposit(self, config: GranuloConfig):
        """Deposit particles, or sample radii only if ``create_avatars`` is False."""
        try:
            if not getattr(config, "create_avatars", True):
                pop = self._project.deposit(config)
            elif self.pylmgc_available():
                try:
                    generated = self._session.run_granulo(
                        config, add_to_project=False,
                    )
                except Exception as eng_exc:
                    try:
                        self.journal.warning(
                            f"engine granulo failed ({eng_exc}); using NumpyGranulo"
                        )
                    except Exception:
                        pass
                    pop = self._project.deposit(config)
                else:
                    pop = self._project.add_population(generated, config)
            else:
                pop = self._project.deposit(config)
            self._session.mark_dirty()
            self._emit()
            return pop
        except (ValidationError, LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def run_granulo_pylmgc(self, config: GranuloConfig, **kwargs) -> ParticlePopulation:
        """Deposit via engine (pylmgc if available, else fallback grid)."""
        try:
            generated = self._session.run_granulo(
                config, **{**kwargs, "add_to_project": False},
            )
            pop = self._project.add_population(generated, config)
            self._session.mark_dirty()
            self._emit()
            return pop
        except Exception as exc:
            self._notify_error(str(exc))
            raise

    def remove_population(self, population_id: str) -> None:
        try:
            self._project.remove_population(population_id)
            self._session.mark_dirty()
            self._emit()
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def remove_granulo_config(self, generation_id: str) -> None:
        try:
            self._project.remove_granulo_config(generation_id)
            self._session.mark_dirty()
            self._emit()
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    # ------------------------------------------------------------------ loops
    def apply_loop(self, loop: Loop, template: Optional[Avatar] = None) -> list[Avatar]:
        try:
            generated = self._project.apply_loop(loop, template)
            self._session.mark_dirty()
            self._emit()
            return generated
        except (ValidationError, LMGC90Error) as exc:
            self._notify_error(str(exc))
            raise

    def remove_loop(self, loop_id: str) -> Loop:
        try:
            loop = self._project.remove_loop(loop_id)
            self._session.mark_dirty()
            self._emit()
            return loop
        except (ValidationError, LMGC90Error) as exc:
            self._notify_error(str(exc))
            raise

    def apply_for_loop(self, for_loop: ForLoop, template: Optional[Avatar] = None) -> list[Avatar]:
        try:
            generated = self._project.apply_for_loop(for_loop, template)
            self._session.mark_dirty()
            self._emit()
            return generated
        except (ValidationError, LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def remove_for_loop(self, loop_id: str) -> ForLoop:
        try:
            for_loop = self._project.remove_for_loop(loop_id)
            self._session.mark_dirty()
            self._emit()
            return for_loop
        except (ValidationError, LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def apply_masonry(self, config: MasonryConfig) -> list[Avatar]:
        try:
            generated = self._project.apply_masonry(config)
            self._session.mark_dirty()
            self._emit()
            return generated
        except (ValidationError, LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    # ------------------------------------------------------------------ laws / visibility / DOF / postpro
    def add_law(self, law: ContactLaw) -> ContactLaw:
        return self.add(law)

    def remove_law(self, name: str) -> ContactLaw:
        try:
            result = self._project.remove_law(name)
            self._session.mark_dirty()
            self._emit()
            return result
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def add_visibility(self, rule: VisibilityRule) -> VisibilityRule:
        return self.add(rule)

    def remove_visibility(self, index: int) -> None:
        try:
            self._project.remove_visibility(index)
            self._session.mark_dirty()
            self._emit()
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def add_dof(self, op: DOFOperation) -> DOFOperation:
        return self.add(op)

    def remove_dof(self, index: int) -> None:
        try:
            self._project.remove_dof(index)
            self._session.mark_dirty()
            self._emit()
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    def add_postpro(self, cmd: PostProCommand) -> PostProCommand:
        return self.add(cmd)

    def remove_postpro(self, index: int) -> None:
        try:
            self._project.remove_postpro(index)
            self._session.mark_dirty()
            self._emit()
        except (LMGC90Error, ValueError) as exc:
            self._notify_error(str(exc))
            raise

    # ------------------------------------------------------------------ history
    def undo(self) -> None:
        self._project.undo()
        self._session.mark_dirty()
        self._emit()

    def redo(self) -> None:
        self._project.redo()
        self._session.mark_dirty()
        self._emit()

    # ------------------------------------------------------------------ export / engine
    def emit_pre_script(self, path: Optional[Union[str, Path]] = None) -> str:
        return self._session.emit_pre_script(
            path,
            use_loop=self.prefs.script_use_loop,
        )

    def emit_chipy_script(self, path: Optional[Union[str, Path]] = None, **kw) -> str:
        """Full ``command.py`` via engine → core ``emit_chipy`` (all ChipyRoutines keys)."""
        params = dict(self.prefs.chipy_params())
        params["nb_steps"] = self.prefs.nb_steps
        params.update(kw)
        return self._session.emit_chipy_script(path, **params)

    def write_factory_body_collection(
        self, path: Optional[Union[str, Path]] = None,
    ) -> Path:
        from lmgc90_core import write_factory_body_collection

        target = Path(path) if path is not None else (
            self._work_dir / "body_collection.pkl"
            if self._work_dir is not None
            else Path("body_collection.pkl")
        )
        return Path(write_factory_body_collection(self._project, target))

    def materialize(self, *, force: bool = False):
        """Build live pylmgc objects (needs pylmgc90). Safe for worker thread."""
        try:
            patch_numpy_cross()
        except Exception:
            pass
        return self._session.materialize(force=force)

    def visu_avatars(self, *, force: bool = True) -> None:
        """Materialize pylmgc bodies then ``pre.visuAvatars(bodies)`` (native viewer)."""
        if self.project.n_bodies == 0:
            self.journal.info("visuAvatars skipped: no avatars or particles to display")
            return
        try:
            skipped = self._session.visu_avatars(force=force)
            if skipped:
                self.journal.warning(
                    f"visuAvatars omitted {skipped} avatar(s) without drawable geometry; "
                    "add at least one contactor to make an empty avatar visible"
                )
            else:
                self.journal.info("visuAvatars opened")
        except Exception as exc:
            self._notify_error(str(exc))
            self.journal.exception("visuAvatars failed", exc)
            raise

    def write_datbox(self, path: Union[str, Path]) -> Path:
        try:
            patch_numpy_cross()
        except Exception:
            pass
        return self._session.write_datbox(path)

    def write_cell_dual_datbox(self, base_path: Union[str, Path]) -> dict:
        """Export dual DATBOX_SPRD / DATBOX_STBL when project has cell_phases."""
        try:
            return self._session.write_cell_dual_datbox(
                base_path,
                use_loop=self.prefs.script_use_loop,
            )
        except Exception as exc:
            self._notify_error(str(exc))
            raise


    def export_all(self, directory: Union[str, Path], **kw) -> dict:
        chipy_params = dict(self.prefs.chipy_params())
        dt = kw.pop("dt", chipy_params.pop("dt", self.prefs.dt))
        nb_steps = kw.pop(
            "nb_steps", chipy_params.pop("nb_steps", self.prefs.nb_steps),
        )
        use_loop = kw.pop("use_loop", self.prefs.script_use_loop)
        try_datbox = kw.pop("try_datbox", True)
        chipy_params.update(kw)
        return self._session.export_all(
            directory,
            dt=dt,
            nb_steps=nb_steps,
            use_loop=use_loop,
            try_datbox=try_datbox,
            **chipy_params,
        )

    def pylmgc_available(self) -> bool:
        return self._session.available()

    # ------------------------------------------------------------------ helpers for views
    def summary(self) -> str:
        return self._project.summary()

    def pre(self):
        """Expose lmgc90_core.pre factories for tabs that build entities."""
        return pre


    # ------------------------------------------------------------------ preferences / journal
    def save_preferences(self) -> Path:
        path = save_preferences(self.prefs)
        if self.prefs.journal_to_file and self.prefs.journal_path:
            self.journal.set_file(Path(self.prefs.journal_path))
        else:
            self.journal.set_file(None)
        self.journal.info(f"Preferences saved → {path}")
        return path

    def set_work_dir(self, path: Union[str, Path]) -> Path:
        self._work_dir = Path(path)
        self._work_dir.mkdir(parents=True, exist_ok=True)
        return self._work_dir

    @property
    def work_dir(self) -> Optional[Path]:
        if self._work_dir is not None:
            return self._work_dir
        if self.prefs.work_directory:
            return Path(self.prefs.work_directory)
        return None

    def prepare_run_directory(self, directory: Union[str, Path]) -> dict:
        """Write pre.py + command.py (+ optional DATBOX) into *directory*."""
        out = Path(directory)
        out.mkdir(parents=True, exist_ok=True)
        self._work_dir = out
        params = self.prefs.chipy_params()
        paths: dict = {}
        self.journal.info(f"Preparing run directory {out}")
        try:
            pre_path = out / "pre.py"
            self.emit_pre_script(pre_path)
            paths["pre"] = pre_path
            cmd_path = out / "command.py"
            self.emit_chipy_script(cmd_path, **params)
            paths["command"] = cmd_path
            pkl_path = out / "body_collection.pkl"
            self.write_factory_body_collection(pkl_path)
            paths["factory_body_collection"] = pkl_path
            if self.prefs.auto_write_datbox and self.pylmgc_available():
                self.materialize(force=True)
                paths["datbox"] = self.write_datbox(out / "DATBOX")
                self.journal.info("DATBOX written")
            else:
                self.journal.info("DATBOX skipped (no pylmgc or disabled in prefs)")
        except Exception as exc:
            self.journal.exception("prepare_run_directory failed", exc)
            raise
        return paths

    def __repr__(self) -> str:
        return (
            f"ProjectController(project={self._project.name!r}, "
            f"bodies={self._project.n_bodies}, "
            f"session={self._session!r})"
        )
