"""User preferences (JSON under ~/.lmgc90_gui/preferences.json).

Aligned with legacy LMGC90_GUI preferences (paths, autosave, recent files,
performance) plus Studio computation / environment settings.
"""
from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from lmgc90_core import CHIPY_DEFAULTS


@dataclass
class Preferences:
    # --- computation (chipy defaults) ---
    dt: float = CHIPY_DEFAULTS["dt"]
    nb_steps: int = CHIPY_DEFAULTS["nb_steps"]
    theta: float = CHIPY_DEFAULTS["theta"]
    tol: float = CHIPY_DEFAULTS["tol"]
    relax: float = CHIPY_DEFAULTS["relax"]
    gs_it1: int = CHIPY_DEFAULTS["gs_it1"]
    gs_it2: int = CHIPY_DEFAULTS["gs_it2"]
    norm: str = CHIPY_DEFAULTS["norm"]
    auto_detect_contactors: bool = False
    freq_write: int = CHIPY_DEFAULTS["freq_write"]
    freq_display: int = CHIPY_DEFAULTS["freq_display"]
    solver_type: str = CHIPY_DEFAULTS["solver_type"]
    chipy_options: dict[str, Any] = field(default_factory=dict)

    # --- environment ---
    python_executable: str = sys.executable
    work_directory: str = ""
    projects_directory: str = ""  # default Open/Save path (legacy "Paths")
    auto_write_datbox: bool = True
    journal_to_file: bool = False
    journal_path: str = ""
    default_dimension: int = 2
    confirm_run: bool = True

    # --- units (legacy; metadata for UI / docs) ---
    units: str = "SI"  # SI | CGS

    # --- autosave (legacy) ---
    auto_save: bool = True
    auto_save_interval_min: int = 10
    auto_save_on_quit: bool = True

    # --- recent projects (legacy) ---
    recent_max: int = 10
    recent_projects: list = field(default_factory=list)

    # --- performance / tree (legacy) ---
    show_avatars_in_tree: bool = True
    show_granulo_individually: bool = False  # hide AoS granulo clones in tree
    create_pylmgc_on_generate: bool = True
    max_tree_avatars: int = 2000  # soft limit when listing

    # --- scripts / viewer ---
    script_use_loop: bool = True  # compact loops and granulo recipes in pre.py
    auto_refresh_viewer: bool = False
    viewer_show_dof_default: bool = False
    viewer_show_laws_default: bool = False

    # --- UI language hint ---
    language: str = "fr"  # fr | en

    def chipy_params(self) -> dict[str, Any]:
        params = {
            "dt": self.dt,
            "nb_steps": self.nb_steps,
            "theta": self.theta,
            "tol": self.tol,
            "relax": self.relax,
            "gs_it1": self.gs_it1,
            "gs_it2": self.gs_it2,
            "norm": self.norm,
            "freq_write": self.freq_write,
            "freq_display": self.freq_display,
            "solver_type": self.solver_type,
        }
        params.update({
            key: value
            for key, value in (self.chipy_options or {}).items()
            if key != "deformable"
        })
        params["use_SelectProx_macro"] = not self.auto_detect_contactors
        return params

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Preferences:
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore
        cleaned = {k: v for k, v in data.items() if k in known}
        # ensure list type
        if "recent_projects" in cleaned and not isinstance(cleaned["recent_projects"], list):
            cleaned["recent_projects"] = list(cleaned["recent_projects"] or [])
        options = cleaned.get("chipy_options", {})
        if not isinstance(options, dict):
            options = {}
        cleaned["chipy_options"] = {
            key: value for key, value in options.items() if key != "deformable"
        }
        if "disable_log" in data and "disable_log" not in cleaned["chipy_options"]:
            cleaned["chipy_options"]["disable_log"] = bool(data["disable_log"])
        return cls(**cleaned)

    def remember_project(self, path: str | Path) -> None:
        """Push *path* to the front of recent_projects (dedup, capped)."""
        p = str(Path(path).resolve())
        rec = [x for x in (self.recent_projects or []) if x != p]
        rec.insert(0, p)
        self.recent_projects = rec[: max(0, int(self.recent_max))]


def default_prefs_path() -> Path:
    return Path.home() / ".lmgc90_gui" / "preferences.json"


def default_recovery_path() -> Path:
    return default_prefs_path().parent / "recovery" / "current.lmgc90"


def load_preferences(path: Optional[Path] = None) -> Preferences:
    p = path or default_prefs_path()
    if not p.is_file():
        return Preferences()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return Preferences.from_dict(data)
    except Exception:
        return Preferences()


def save_preferences(prefs: Preferences, path: Optional[Path] = None) -> Path:
    p = path or default_prefs_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(prefs.to_dict(), indent=2), encoding="utf-8")
    return p
