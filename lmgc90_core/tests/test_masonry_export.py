import ast

import pytest

from lmgc90_core import MasonryConfig, Project, pre


def _rigid_project(dimension: int) -> Project:
    project = Project(name="masonry", dimension=dimension)
    project.add(pre.material(
        name="brick", materialType="RIGID", density=1800.0,
    ))
    project.add(pre.model(
        name="rigid",
        physics="MECAx",
        element="Rxx2D" if dimension == 2 else "Rxx3D",
        dimension=dimension,
    ))
    return project


def _deformable_project() -> Project:
    project = Project(name="masonry_deformable", dimension=2)
    project.add(pre.material(
        name="stone", materialType="ELAS", density=1800.0,
        elas="standard", young=1.0e10, nu=0.15, anisotropy="isotropic",
    ))
    project.add(pre.model(
        name="M2D_L",
        physics="MECAx",
        element="Q4xxx",
        dimension=2,
        external_model="MatL_",
        kinematic="small",
        material="elas_",
        anisotropy="iso__",
        mass_storage="lump_",
    ))
    return project


def test_masonry_exports_native_rigid_and_extrusion_builders():
    project_2d = _rigid_project(2)
    project_2d.apply_masonry(MasonryConfig(
        n_courses=1, n_columns=1, brick_lx=0.2, brick_ly=0.1,
        brick_name="std", model_name="rigid", material_name="brick",
    ))
    script_2d = project_2d.to_pre_script()
    assert "pre.brick2D('std', 0.2, 0.1)" in script_2d
    assert ".rigidBrick(center=[0.1, 0.05]" in script_2d
    assert "pre.rigidPolygon(" not in script_2d
    ast.parse(script_2d)

    project_3d = _rigid_project(3)
    project_3d.apply_masonry(MasonryConfig(
        n_courses=1, n_columns=1, dimension=3,
        brick_lx=0.2, brick_ly=0.1, brick_lz=0.06,
        brick_name="std", model_name="rigid", material_name="brick",
        origin_y=0.2, origin_z=0.03,
    ))
    script_3d = project_3d.to_pre_script()
    assert "pre.brick3D('std', 0.2, 0.06, 0.1)" in script_3d
    assert ".rigidBrick(center=[0.1, 0.03, 0.25]" in script_3d
    ast.parse(script_3d)

    project_extruded = _rigid_project(3)
    project_extruded.apply_masonry(MasonryConfig(
        n_courses=1, n_columns=1, dimension=3, extrude_3d=True,
        brick_lx=0.2, brick_ly=0.1, brick_lz=0.06,
        brick_name="std", model_name="rigid", material_name="brick",
    ))
    script_extruded = project_extruded.to_pre_script()
    assert ".rigidBrick(center=[0.1, 0.05]" in script_extruded
    assert "pre.extrudeRigids(" in script_extruded
    assert "bodies2D=_masonry_2d_" in script_extruded
    ast.parse(script_extruded)


@pytest.mark.parametrize(
    ("construction", "builder"),
    [
        ("deformable", ".deformableBrick("),
        ("exploded", ".explodedDeformableBrick("),
    ],
)
def test_masonry_exports_deformable_brick_builders(construction, builder):
    project = _deformable_project()
    project.apply_masonry(MasonryConfig(
        n_courses=1, n_columns=1, brick_lx=0.2, brick_ly=0.1,
        brick_name="std", model_name="M2D_L", material_name="stone",
        construction=construction, group_name="wall",
    ))

    script = project.to_pre_script()
    assert "pre.brick2D('std', 0.2, 0.1)" in script
    assert builder in script
    assert "colors=['HORIx', 'VERTx', 'HORIx', 'VERTx']" in script
    if construction == "exploded":
        assert "_exploded_bodies_" in script
        assert "group_refs['wall'].extend(_exploded_bodies_" in script
    else:
        assert "apabh=[0.25, 0.75]" in script
    ast.parse(script)
