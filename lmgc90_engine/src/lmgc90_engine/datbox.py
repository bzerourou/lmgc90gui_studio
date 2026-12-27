"""Write a real DATBOX from a MaterializedScene (or fall back to script emission)."""
from __future__ import annotations

import inspect
from pathlib import Path
import subprocess
import sys
from typing import Optional, Union

from lmgc90_core.numpy_compat import patch_numpy_cross
from lmgc90_core.pre_script import emit_pre, project_gravity
from lmgc90_core.project import Project

from .errors import DatboxError, PylmgcNotAvailable
from .materialize import MaterializedScene


def write_datbox(
    scene: MaterializedScene,
    path: Union[str, Path],
    *,
    dimension: Optional[int] = None,
    project: Optional[Project] = None,
) -> Path:
    """Call pre.writeDatbox on the live containers.

    Applies NumPy 2 / 2D ``np.cross`` compatibility patch before writing.
    """
    try:
        from pylmgc90 import pre
    except ImportError as exc:
        raise PylmgcNotAvailable(
            "pylmgc90 is required for live DATBOX. "
            "Use export_pre_script() or emit_pre_script() instead."
        ) from exc

    patch_numpy_cross()

    out = Path(path)
    out.mkdir(parents=True, exist_ok=True)
    dim = int(dimension if dimension is not None else scene.dimension)

    try:
        parameters = inspect.signature(pre.writeDatbox).parameters
        if "datbox_path" in parameters:
            write_options = dict(
                dim=dim,
                mats=scene.materials_container,
                mods=scene.models_container,
                tacts=scene.tacts_container,
                sees=scene.sees_container,
                bodies=scene.bodies_container,
                post=scene.posts_container,
                datbox_path=str(out),
            )
            if project is not None and "gravy" in parameters:
                gravity = project_gravity(project)
                if gravity is not None:
                    write_options["gravy"] = gravity
            pre.writeDatbox(**write_options)
        else:
            if project is None:
                raise DatboxError(
                    "this pylmgc90 version does not support datbox_path; "
                    "a Project is required for safe subprocess export"
                )
            
            import shutil
            import tempfile
            with tempfile.TemporaryDirectory(prefix="lmgc90_datbox_") as tmp:
                subprocess.run(
                    [sys.executable, "-c", emit_pre(project)],
                    cwd=tmp, check=True, text=True, capture_output=True,
                )
                produced = Path(tmp) / "DATBOX"
                if not produced.is_dir():
                    raise DatboxError("pre.py did not produce a DATBOX directory")
                if out.exists():
                    shutil.rmtree(out)
                shutil.copytree(produced, out)
    except DatboxError:
        raise
    except Exception as exc:
        raise DatboxError(f"writeDatbox failed: {exc}") from exc

    return out


def export_pre_script(
    project: Project,
    path: Union[str, Path],
    *,
    use_loop: bool = False,
) -> Path:
    """Always available: write the auditable pre.py from core (no pylmgc needed)."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(emit_pre(project, use_loop=use_loop), encoding="utf-8")
    return out


def _parse_cell_phases(project: Project) -> dict:
    """Parse ``project.dynamic_vars['cell_phases']`` (dict or repr-string)."""
    raw = (project.dynamic_vars or {}).get("cell_phases")
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        import ast as _ast
        try:
            val = _ast.literal_eval(raw)
            return val if isinstance(val, dict) else {}
        except Exception:
            return {}
    return {}


def write_cell_dual_datbox(
    scene: MaterializedScene,
    project: Project,
    base_path: Union[str, Path],
    *,
    use_loop: bool = False,
) -> dict[str, Path]:
    """Write DATBOX_SPRD and DATBOX_STBL under *base_path* (cell adhesion).

    Both folders receive the current materialized scene (geometry + DOF as built).
    Phase stiffness tables and timing are written to ``PHASES.json`` for the
    solver / chipy scripts. Full law re-materialization per phase can be added
    later without changing this layout.
    """
    import json

    base = Path(base_path)
    base.mkdir(parents=True, exist_ok=True)
    phases = _parse_cell_phases(project)
    sprd_name = (phases.get("sprd") or {}).get("path", "DATBOX_SPRD")
    stbl_name = (phases.get("stbl") or {}).get("path", "DATBOX_STBL")
    if isinstance(sprd_name, str) and "/" not in sprd_name:
        sprd_path = base / sprd_name
    else:
        sprd_path = base / "DATBOX_SPRD"
    if isinstance(stbl_name, str) and "/" not in stbl_name:
        stbl_path = base / stbl_name
    else:
        stbl_path = base / "DATBOX_STBL"

    dim = int(getattr(project, "dimension", scene.dimension) or scene.dimension)
    p1 = write_datbox(scene, sprd_path, dimension=dim, project=project)
    p2 = write_datbox(scene, stbl_path, dimension=dim, project=project)

    meta_path = base / "PHASES.json"
    meta = {
        "wave": 5,
        "phases": phases,
        "datbox_sprd": str(p1),
        "datbox_stbl": str(p2),
        "note": (
            "Geometry/DOF written to both DATBOX; stiff_pen/pstr_pen in phases "
            "are for command.py / recalibration of tact_behav before each run."
        ),
    }
    meta_path.write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    # also emit pre scripts for audit
    export_pre_script(project, base / "pre_cell.py", use_loop=use_loop)
    return {"DATBOX_SPRD": p1, "DATBOX_STBL": p2, "PHASES": meta_path}


def _maybe_write_evolution_files(project: Project, out: Path) -> None:
    """Create the configured simple velocity evolution file if it is absent."""
    import ast

    raw = (project.dynamic_vars or {}).get("vx_evolution")
    meta = None
    if isinstance(raw, dict):
        meta = raw
    elif isinstance(raw, str):
        try:
            meta = ast.literal_eval(raw)
        except Exception:
            return
    if not isinstance(meta, dict):
        return
    filename = meta.get("file")
    if not filename or not all(key in meta for key in ("v_max", "t_rest", "t_ramp")):
        return

    path = out / str(filename)
    if path.exists():
        return

    v_max = float(meta["v_max"])
    t_rest = float(meta["t_rest"])
    t_ramp = float(meta["t_ramp"])
    lines = [
        f"{0.0:.6g}  {0.0:.6g}",
        f"{t_rest:.6g}  {0.0:.6g}",
        f"{t_ramp:.6g}  {v_max:.6g}",
        f"{10.0:.6g}  {v_max:.6g}",
    ]
    text = "\n".join(lines) + "\n"
    try:
        with path.open("x", encoding="utf-8") as evolution_file:
            evolution_file.write(text)
    except FileExistsError:
        pass
