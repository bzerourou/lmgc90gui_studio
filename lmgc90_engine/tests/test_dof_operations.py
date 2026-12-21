from types import SimpleNamespace

from lmgc90_core import AvatarType, DOFOperation, ParticlePopulation, Project, pre
from lmgc90_engine.materialize import _apply_dof


class CapturingBody:
    def __init__(self):
        self.calls = []

    def imposeInitValue(self, **kwargs):
        self.calls.append(("imposeInitValue", kwargs))

    def imposeDrivenDof(self, **kwargs):
        self.calls.append(("imposeDrivenDof", kwargs))

    def rotate(self, **kwargs):
        self.calls.append(("rotate", kwargs))


def test_materialized_dof_keeps_lmgc_parameters_and_filters_color():
    project = Project(name="dof_color", dimension=2)
    project.add(pre.material(name="STEEL", materialType="RIGID", density=7800))
    project.add(pre.model(name="rigid", physics="MECAx", element="Rxx2D", dimension=2))
    red = project.add(pre.rigidDisk(
        r=0.1, center=[0.0, 0.0], model="rigid", material="STEEL", color="REDxx"
    ))
    blue = project.add(pre.rigidDisk(
        r=0.1, center=[1.0, 0.0], model="rigid", material="STEEL", color="BLUEx"
    ))
    red_body = CapturingBody()
    blue_body = CapturingBody()
    scene = SimpleNamespace(body_by_avatar_id={
        red.avatar_id: red_body,
        blue.avatar_id: blue_body,
    })

    _apply_dof(
        project,
        scene,
        DOFOperation(
            "imposeInitValue", "color", "REDxx",
            {"group": "all", "component": 1, "value": 0.25},
        ),
    )

    assert red_body.calls == [
        ("imposeInitValue", {"group": "all", "component": 1, "value": 0.25})
    ]
    assert blue_body.calls == []

    driven = {
        "group": "down",
        "component": [1],
        "description": "evolution",
        "evolutionFile": "vertical_velocity.dat",
        "dofty": "vlocy",
    }
    _apply_dof(
        project,
        scene,
        DOFOperation("imposeDrivenDof", "avatar", red.avatar_id, driven),
    )
    _apply_dof(
        project,
        scene,
        DOFOperation(
            "rotate", "avatar", blue.avatar_id,
            {"description": "Euler", "phi": 0.1, "theta": 0.2, "psi": 0.3},
        ),
    )
    assert red_body.calls[-1] == ("imposeDrivenDof", driven)
    assert blue_body.calls == [
        ("rotate", {"description": "Euler", "phi": 0.1, "theta": 0.2, "psi": 0.3})
    ]


def test_materialized_color_dof_targets_all_expanded_avatar_bodies():
    avatar = SimpleNamespace(
        avatar_id="mesh_avatar",
        color="REDxx",
        contactors=[],
    )
    first_body = CapturingBody()
    second_body = CapturingBody()
    project = SimpleNamespace(avatars=[avatar])
    scene = SimpleNamespace(
        body_by_avatar_id={"mesh_avatar": first_body},
        extra_bodies_by_avatar_id={
            "mesh_avatar": [first_body, second_body],
        },
    )

    _apply_dof(
        project,
        scene,
        DOFOperation(
            "imposeInitValue", "color", "REDxx",
            {"component": 1, "value": 0.25},
        ),
    )

    expected = [("imposeInitValue", {"component": 1, "value": 0.25})]
    assert first_body.calls == expected
    assert second_body.calls == expected


def test_materialized_dof_resolves_particle_avatar_target():
    population = ParticlePopulation.create(
        avatar_type=AvatarType.RIGID_DISK,
        material_name="STEEL",
        model_name="rigid",
        centers=[[0.0, 0.0], [1.0, 0.0]],
        radii=[0.1, 0.1],
        population_id="pop_dof_test",
    )
    bodies = [CapturingBody(), CapturingBody()]
    project = Project(name="dof_particle", dimension=2)
    scene = SimpleNamespace(
        body_by_avatar_id={},
        bodies_by_population_id={population.population_id: bodies},
    )
    operation = DOFOperation(
        "imposeInitValue", "avatar", population.particle_avatar_id(1),
        {"component": 1, "value": 0.25},
    )

    _apply_dof(project, scene, operation)

    assert bodies[0].calls == []
    assert bodies[1].calls == [
        ("imposeInitValue", {"component": 1, "value": 0.25}),
    ]


def test_materialized_group_dof_expands_population_members():
    project = Project(name="dof_population_group", dimension=2)
    project.add(pre.material(name="STEEL", materialType="RIGID", density=7800))
    project.add(pre.model(
        name="rigid", physics="MECAx", element="Rxx2D", dimension=2,
    ))
    population = ParticlePopulation.create(
        avatar_type=AvatarType.RIGID_DISK,
        material_name="STEEL",
        model_name="rigid",
        centers=[[0.0, 0.0], [1.0, 0.0]],
        radii=[0.1, 0.1],
        population_id="pop_group_test",
        group_name="particles",
    )
    project.add(population)
    bodies = [CapturingBody(), CapturingBody()]
    scene = SimpleNamespace(
        body_by_avatar_id={},
        bodies_by_population_id={population.population_id: bodies},
    )

    _apply_dof(
        project,
        scene,
        DOFOperation(
            "imposeInitValue", "group", "particles",
            {"component": 1, "value": 0.25},
        ),
    )

    expected = [("imposeInitValue", {"component": 1, "value": 0.25})]
    assert [body.calls for body in bodies] == [expected, expected]
