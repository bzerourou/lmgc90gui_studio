"""Dynamic variables — SafeEvaluator + project context."""
from __future__ import annotations

import pytest

from lmgc90_core import Project, ValidationError, pre
from lmgc90_core.dynamic_vars import DYNAMIC_VAR_RESERVED_NAMES
from lmgc90_gui import ProjectController
from lmgc90_gui.utils.eval_context import build_eval_context, resolve_dynamic_vars
from lmgc90_gui.utils.safe_eval import safe_eval
from lmgc90_gui.views.tabs.base_tab import BaseTab


def test_resolve_chain_and_avatar_access():
    ctrl = ProjectController()
    ctrl.new_project("dv", 2)
    ctrl.add(pre.material(name="STEEL", materialType="RIGID", density=7800))
    ctrl.add(pre.model(name="rigid", physics="MECAx", element="Rxx2D", dimension=2))
    ctrl.add(pre.rigidDisk(r=0.1, center=[1.5, 2.0], model="rigid", material="STEEL", color="BLUEx"))
    ctrl.set_dynamic_var("thickness", "0.05")
    ctrl.set_dynamic_var("radius", "thickness * 3")
    ctrl.set_dynamic_var("x0", "avatar[0].x")
    resolved = resolve_dynamic_vars(ctrl.project)
    assert resolved["thickness"] == 0.05
    assert abs(resolved["radius"] - 0.15) < 1e-12
    assert abs(resolved["x0"] - 1.5) < 1e-12
    ctx = build_eval_context(ctrl.project)
    assert abs(safe_eval("avatar[0].y + thickness", ctx) - 2.05) < 1e-12
    assert abs(safe_eval("material['STEEL'].density", ctx) - 7800) < 1e-9
    assert safe_eval("len(avatar)", ctx) == 1
    assert safe_eval("avatars_by_color('BLUEx')[0].radius", ctx) == 0.1


def test_dynamic_vars_roundtrip_preserves_exact_types(tmp_path):
    import numpy as np

    project = Project(name="typed_dynamic_vars", dimension=2)
    project.dynamic_vars = {
        "tuple_value": (1, 2.5),
        "complex_value": 1 + 2j,
        "bytes_value": b"\x00\xff",
        "set_value": {"a", "b"},
        "array_value": np.array([[1, 2], [3, 4]], dtype=np.int16),
        "factory_metadata": {
            "waves": [{"start_step": 1, "body_start": 0, "body_count": 10}],
        },
    }
    object_array = np.empty((2,), dtype=object)
    object_array[:] = ["text", (1, 2)]
    project.dynamic_vars["object_array_value"] = object_array
    path = tmp_path / "typed_dynamic_vars.lmgc90"
    project.save(path)
    loaded = Project.load(path)

    assert loaded.dynamic_vars["tuple_value"] == (1, 2.5)
    assert loaded.dynamic_vars["complex_value"] == 1 + 2j
    assert loaded.dynamic_vars["bytes_value"] == b"\x00\xff"
    assert loaded.dynamic_vars["set_value"] == {"a", "b"}
    np.testing.assert_array_equal(
        loaded.dynamic_vars["array_value"],
        np.array([[1, 2], [3, 4]], dtype=np.int16),
    )
    loaded_object_array = loaded.dynamic_vars["object_array_value"]
    assert loaded_object_array.dtype.hasobject
    assert loaded_object_array[0] == "text"
    assert loaded_object_array[1] == (1, 2)
    assert loaded.dynamic_vars["factory_metadata"] == {
        "waves": [{"start_step": 1, "body_start": 0, "body_count": 10}],
    }


def test_dynamic_var_history_roundtrip_restores_previous_typed_value(tmp_path):
    project = Project(name="typed_dynamic_history", dimension=2)
    project.set_dynamic_var("x", "old")
    project.set_dynamic_var("x", (1, 2.5))
    path = tmp_path / "typed_dynamic_history.lmgc90"
    project.save(path)
    loaded = Project.load(path)

    assert loaded.dynamic_vars["x"] == (1, 2.5)
    loaded.undo()
    assert loaded.dynamic_vars["x"] == "old"


def test_tab_numeric_fields_evaluate_dynamic_variables():
    ctrl = ProjectController()
    ctrl.new_project("numeric-expressions", 2)
    ctrl.set_dynamic_var("spacing", "0.25")
    ctrl.set_dynamic_var("count", "spacing * 20")

    tab = BaseTab()
    tab.controller = ctrl

    assert tab.eval_float("2 * spacing", field_name="radius") == 0.5
    assert tab.eval_int("count", field_name="particles") == 5


def test_persistence_roundtrip(tmp_path):
    ctrl = ProjectController()
    ctrl.new_project("dv2", 2)
    ctrl.set_dynamic_var("a", "1.0")
    ctrl.set_dynamic_var("b", "a * 2")
    path = tmp_path / "p.lmgc90"
    ctrl.save_project(path)
    ctrl2 = ProjectController()
    ctrl2.load_project(path)
    assert "a" in ctrl2.project.dynamic_vars
    r = resolve_dynamic_vars(ctrl2.project)
    assert r["b"] == 2.0


@pytest.mark.parametrize(
    "name",
    [
        "e", "pi", "min", "max", "avatar", "group", "material", "model",
    ],
)
def test_project_rejects_reserved_dynamic_variable_names(name):
    with pytest.raises(ValidationError, match="is reserved"):
        Project().set_dynamic_var(name, "1")


def test_dynamic_variable_reserved_names_cover_evaluator_and_context():
    from lmgc90_gui.utils.eval_context import _base_names
    from lmgc90_gui.utils.safe_eval import (
        _ALLOWED_CONTEXT_FUNCS,
        _ALLOWED_FUNCS,
    )

    assert DYNAMIC_VAR_RESERVED_NAMES == (
        set(_base_names(Project()))
        | set(_ALLOWED_CONTEXT_FUNCS)
        | set(_ALLOWED_FUNCS)
    )
