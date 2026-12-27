import pytest

from lmgc90_core import Project, generate_command_script, pre
from lmgc90_core.compute_script import ComputeScriptGenerator


def _generate(dim: int, *, write_out_dof: bool) -> str:
    project = Project(name="advanced_output", dimension=dim)
    params = {
        "use_RBDY2": dim == 2,
        "use_RBDY3": dim == 3,
        "advanced_write_out_dof": write_out_dof,
    }
    return ComputeScriptGenerator(project).generate_string(params)


def test_write_out_dof_is_not_generated_when_disabled():
    for dim in (2, 3):
        script = _generate(dim, write_out_dof=False)
        assert "chipy.WriteOut(freq_write)" in script
        assert "chipy.RBDY2_WriteOutDof(freq_write)" not in script
        assert "chipy.RBDY3_WriteOutDof(freq_write)" not in script


def test_write_out_dof_is_generated_only_for_the_active_rigid_body_dimension():
    script_2d = _generate(2, write_out_dof=True)
    assert "chipy.RBDY2_WriteOutDof(freq_write)" in script_2d
    assert "chipy.RBDY3_WriteOutDof(freq_write)" not in script_2d

    script_3d = _generate(3, write_out_dof=True)
    assert "chipy.RBDY3_WriteOutDof(freq_write)" in script_3d
    assert "chipy.RBDY2_WriteOutDof(freq_write)" not in script_3d


def test_advanced_routine_options_are_emitted_when_enabled():
    project = Project(name="advanced_options", dimension=3)
    params = {
        "deformable": True,
        "physics": "THMx",
        "use_RBDY3": True,
        "use_mecaMAILx": True,
        "use_therMAILx": True,
        "use_poroMAILx": True,
        "advanced_assemble_mechanical": True,
        "advanced_assemble_thermal": True,
        "advanced_assemble_poro": True,
        "advanced_assemble_multi": True,
        "advanced_fd_select_prox": True,
        "advanced_compute_rnod": True,
        "advanced_fatal_damping": True,
        "advanced_smooth_force": True,
        "advanced_display_out_dof": True,
        "advanced_display_out_rnod": True,
        "advanced_display_out_vloc_rloc": True,
        "advanced_display_prox_tactors": True,
        "advanced_hdf5": True,
        "advanced_hdf5_filename": "results.h5",
        "advanced_write_out_dof": True,
        "advanced_write_out_gpv": True,
        "advanced_write_out_mp_values": True,
        "advanced_write_out_rnod": True,
        "advanced_write_out_vloc_rloc": True,
        "advanced_write_last": True,
        "advanced_write_last_dof": True,
        "advanced_write_last_gpv": True,
        "advanced_write_last_mp_values": True,
        "advanced_write_last_rnod": True,
        "advanced_write_last_vloc_rloc": True,
        "advanced_add_dof2": True,
        "advanced_write_bodies": True,
        "advanced_write_behaviours": True,
        "advanced_write_driven_dof": True,
        "advanced_write_mp_behaviours": True,
        "advanced_add_registers_to_display": True,
        "advanced_circular_selection": True,
        "advanced_circular_selection_args": "1.0, 2.0, 3.0",
        "advanced_set_contact_radius": True,
        "advanced_set_contact_radius_args": "0.02",
        "advanced_set_domain_boundary": True,
        "advanced_set_domain_boundary_args": "Xmin=-1.0, Xmax=1.0",
        "advanced_set_number_interaction": True,
        "advanced_set_number_interaction_args": "4",
        "advanced_set_periodic_condition": True,
        "advanced_set_periodic_condition_args": "xperiod=1.0",
    }
    script = ComputeScriptGenerator(project).generate_string(params)

    expected_calls = (
        "chipy.AssembleMechanicalLHS()",
        "chipy.AssembleMechanicalRHS()",
        "chipy.AssembleThermalLHS()",
        "chipy.AssembleThermalRHS()",
        "chipy.AssemblePoroLHS()",
        "chipy.AssemblePoroRHS()",
        "chipy.AssembleMultiLHS()",
        "chipy.AssembleMultiRHS()",
        "chipy.FdSelectProxTactors()",
        "chipy.ComputeRnod()",
        "chipy.RBDY3_FatalDamping()",
        "chipy.SmoothForceComputation()",
        "chipy.DisplayProxTactors()",
        "chipy.DisplayOutDof()",
        "chipy.DisplayOutRnod()",
        "chipy.DisplayOutVlocRloc()",
        "chipy.InitHDF5('results.h5')",
        "chipy.WriteHDF5()",
        "chipy.RBDY3_WriteOutDof(freq_write)",
        "chipy.WriteOutGPV(freq_write)",
        "chipy.WriteOutMpValues(freq_write)",
        "chipy.WriteOutRnod(freq_write)",
        "chipy.WriteOutVlocRloc(freq_write)",
        "chipy.WriteLast()",
        "chipy.WriteLastDof()",
        "chipy.WriteLastGPV()",
        "chipy.WriteLastMpValues()",
        "chipy.WriteLastRnod()",
        "chipy.WriteLastVlocRloc()",
        "chipy.AddDof2InBodies()",
        "chipy.WriteBodies()",
        "chipy.WriteBehaviours()",
        "chipy.WriteDrivenDof()",
        "chipy.WriteMpBehaviours()",
        "chipy.addRegistersToDisplay()",
        "chipy.CircularSelection(1.0, 2.0, 3.0)",
        "chipy.SetContactRadius(0.02)",
        "chipy.SetDomainBoundary(Xmin=-1.0, Xmax=1.0)",
        "chipy.SetNumberInteractionByContact(4)",
        "chipy.SetPeriodicCondition(xperiod=1.0)",
    )
    for call in expected_calls:
        assert call in script
    assert script.count("chipy.AssembleMechanicalLHS()") == 2
    assert script.count("chipy.AssembleMechanicalRHS()") == 1
    assert script.count("chipy.UpdateStep()") == 1
    assert script.count("chipy.ComputeDof()") == 1
    assert "chipy.mecaMAILx_UpdateStep()" not in script
    assert "chipy.mecaMAILx_UpdateDof()" not in script
    assert "chipy.mecaMAILx_UpdateBulk()" not in script
    assert "chipy.therMAILx_UpdateThermDof()" not in script
    assert "chipy.therMAILx_UpdateThermBulk()" not in script
    assert "chipy.poroMAILx_UpdateDof()" not in script
    assert "chipy.poroMAILx_UpdateBulk()" not in script
    assert "chipy.therMAILx_UpdateStep()" not in script
    assert "chipy.poroMAILx_UpdateStep()" not in script


@pytest.mark.parametrize(
    "generate",
    [
        lambda project: generate_command_script(project),
        lambda project: ComputeScriptGenerator(project).generate_string({}),
    ],
)
def test_direct_compute_script_generation_enables_fem_for_inferred_mesh(generate):
    project = Project(name="inferred_fem", dimension=2)
    project.add(pre.material(
        name="ELAS1", materialType="ELAS", density=1000,
        young=1e6, nu=0.25,
    ))
    project.add(pre.model(
        name="mesh", physics="MECAx", element="T3xxx", dimension=2,
    ))
    project.add(pre.meshed_rectangle(
        lx=1.0, ly=1.0, nx=2, ny=2, center=[0.0, 0.0],
        model="mesh", material="ELAS1",
    ))

    script = generate(project)

    assert "chipy.ReadDatbox(deformable=True)" in script
    assert "chipy.ComputeMass()" in script
    assert "chipy.ComputeFext()" in script
    assert "chipy.ComputeBulk()" in script
    assert "chipy.ComputeFreeVelocity()" in script
    assert "chipy.AssembleMechanicalLHS()" in script
    assert "chipy.AssembleMechanicalRHS()" in script
    assert script.count("chipy.AssembleMechanicalLHS()") == 1
    assert script.count("chipy.AssembleMechanicalRHS()") == 1
    mass = script.index("chipy.ComputeMass()")
    initial_bulk = script.index("chipy.ComputeBulk()")
    initial_lhs = script.index("chipy.AssembleMechanicalLHS()")
    loop_bulk = script.index("chipy.ComputeBulk()", initial_bulk + 1)
    loop_rhs = script.index("chipy.AssembleMechanicalRHS()")
    free_velocity = script.index("chipy.ComputeFreeVelocity()")
    assert mass < initial_bulk < initial_lhs < loop_bulk < loop_rhs < free_velocity
    assert "chipy.mecaMAILx_ComputeMass()" not in script
    assert "chipy.mecaMAILx_ComputeFext()" not in script
    assert "chipy.mecaMAILx_ComputeBulk()" not in script
    assert "chipy.mecaMAILx_ComputeFreeVelocity()" not in script
    assert "chipy.mecaMAILx_ComputeDof()" not in script
    assert script.count("chipy.WriteDisplayFiles(freq_display)") == 1


def test_mailx_visualization_uses_supported_generic_write_display():
    project = Project(name="mailx_visualization", dimension=2)
    script = ComputeScriptGenerator(project).generate_string({
        "use_RBDY2": False,
        "use_mecaMAILx": True,
        "use_therMAILx": True,
        "use_poroMAILx": True,
        "visu_mecaMAILx": True,
        "visu_therMAILx": True,
        "visu_poroMAILx": True,
        "display_in_loop": True,
    })

    assert "chipy.WriteDisplayFiles(freq_display)" in script
    assert script.count("chipy.WriteDisplayFiles(freq_display)") == 1
    assert "chipy.mecaMAILx_WriteDisplayFiles" not in script
    assert "chipy.therMAILx_WriteDisplayFiles" not in script
    assert "chipy.poroMAILx_WriteDisplayFiles" not in script


def test_mailx_visualization_outside_loop_uses_supported_generic_write_display():
    project = Project(name="mailx_visualization_after", dimension=2)
    script = ComputeScriptGenerator(project).generate_string({
        "use_RBDY2": False,
        "use_mecaMAILx": True,
        "visu_mecaMAILx": True,
        "display_in_loop": False,
    })

    assert "chipy.WriteDisplayFiles(1)" in script
    assert script.count("chipy.WriteDisplayFiles(1)") == 1
    assert "chipy.mecaMAILx_WriteDisplayFiles" not in script
    assert "chipy.RBDY2_WriteDisplayFiles" not in script


def test_advanced_calls_are_absent_by_default():
    script = _generate(3, write_out_dof=False)
    for call in (
        "chipy.FdSelectProxTactors()",
        "chipy.ComputeRnod()",
        "chipy.RBDY3_FatalDamping()",
        "chipy.SmoothForceComputation()",
        "chipy.DisplayProxTactors()",
        "chipy.WriteOutGPV(freq_write)",
        "chipy.WriteLast()",
        "chipy.InitHDF5(",
        "chipy.CircularSelection(",
        "chipy.SetContactRadius(",
        "chipy.addRegistersToDisplay()",
    ):
        assert call not in script


def test_prox_tactors_are_selected_once_per_step_with_fallback_or_detector():
    project = Project(name="prox_selection", dimension=3)
    base_params = {
        "use_RBDY2": False,
        "use_RBDY3": True,
        "use_DKDKx": False,
        "use_SPSPx": False,
        "use_SPPLx": False,
    }

    fallback_script = ComputeScriptGenerator(project).generate_string(base_params)
    assert fallback_script.count("chipy.SelectProxTactors()") == 1

    detector_script = ComputeScriptGenerator(project).generate_string({
        **base_params,
        "use_SPSPx": True,
    })
    assert detector_script.count("chipy.SelectProxTactors()") == 0
    assert detector_script.count("chipy.SPSPx_SelectProxTactors()") == 1


def test_select_prox_macro_overrides_individual_detectors():
    project = Project(name="prox_macro", dimension=3)
    script = ComputeScriptGenerator(project).generate_string({
        "use_RBDY2": False,
        "use_RBDY3": True,
        "use_SelectProx_macro": True,
        "use_SPSPx": True,
        "use_PRPRx": True,
    })

    assert script.count("chipy.SelectProxTactors()") == 1
    assert "chipy.SPSPx_SelectProxTactors()" not in script
    assert "chipy.PRPRx_SelectProxTactors()" not in script


def test_fd_select_prox_overrides_individual_detectors():
    project = Project(name="fd_prox", dimension=3)
    script = ComputeScriptGenerator(project).generate_string({
        "use_RBDY2": False,
        "use_RBDY3": True,
        "advanced_fd_select_prox": True,
        "use_SPSPx": True,
    })

    assert script.count("chipy.FdSelectProxTactors()") == 1
    assert "chipy.SPSPx_SelectProxTactors()" not in script


def test_inspection_rejects_argument_count_mismatch_from_snapshot():
    project = Project(name="inspection_arity", dimension=2)

    with pytest.raises(
        ValueError,
        match=r"CircularSelection requires 3 to 3 positional arguments.*supplies 1",
    ):
        ComputeScriptGenerator(project).generate_string({
            "insp2d_entries": [{
                "func": "CircularSelection",
                "ids": "1",
                "group": "",
                "step_mode": "all",
            }],
        })


@pytest.mark.parametrize("step_mode", ["all", "before", "after"])
def test_get_body_vector_inspection_rejected_when_generator_omits_vector_arg(
    step_mode,
):
    project = Project(name="get_body_vector_arity", dimension=2)

    with pytest.raises(
        ValueError,
        match=r"RBDY2_GetBodyVector requires 2 positional arguments.*supplies 1",
    ):
        ComputeScriptGenerator(project).generate_string({
            "insp2d_entries": [{
                "func": "RBDY2_GetBodyVector",
                "ids": "1",
                "group": "",
                "step_mode": step_mode,
            }],
        })
