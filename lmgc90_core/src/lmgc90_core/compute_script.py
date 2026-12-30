# ============================================================================
# compute_script.py — lmgc90_core
# ============================================================================
"""Full chipy ``command.py`` generator (no Qt, no engine).

Pure function of ``Project`` + parameter dict (Compute / ChipyRoutines options).
GUI and engine call this via ``emit_chipy`` / ``generate_command_script``.
"""
from __future__ import annotations

import ast
import keyword
import warnings
from io import StringIO
from pathlib import Path
from typing import Any, Dict, Optional, Protocol

from .chipy_rules import (
    DETECTORS_2D,
    DETECTORS_3D,
    detector_for_pair,
    inspection_statement,
    select_detectors,
    store_init_lines,
    stop_criterion_lines,
    takes_no_id,
)
from .entities import Avatar
from .ids import parse_particle_id
from .lmgc_dicts import CAPABILITY_SNAPSHOT
from .project import Project
from .types import AvatarType, RIGID_AVATARS_2D, RIGID_AVATARS_3D


_CHIPY_REQUIRED_POSITIONAL_ARITY = {
    # These wrapped Fortran calls have (*args) in the snapshot; their signatures
    # are documented by the Chipy routines UI but cannot be introspected there.
    "RBDY2_GetBodyVector": 2,
    "RBDY3_GetBodyVector": 2,
    "CircularSelection": (3, 3),
}


def _rigids_from_mesh2d_count(avatar: Avatar) -> int:
    """Count the Gmsh 2D elements expanded to rigid bodies by pylmgc90."""
    import importlib.resources

    mesh_params = avatar.mesh_params or {}
    filepath = str(mesh_params.get("filepath") or mesh_params.get("file") or "")
    if not filepath:
        raise ValueError("mesh filepath is missing")

    if filepath.startswith("pkg://"):
        package, separator, resource_name = filepath[6:].partition("/")
        if not separator or not package or any(
            part in ("", ".", "..") for part in resource_name.split("/")
        ):
            raise ValueError(f"invalid package mesh path {filepath!r}")
        source = importlib.resources.files(package).joinpath(*resource_name.split("/"))
        if not source.is_file():
            raise FileNotFoundError(f"package mesh resource not found: {filepath}")
        with importlib.resources.as_file(source) as path:
            return _gmsh_rigid_surface_count(
                path, mesh_size=mesh_params.get("mesh_size")
            )
    else:
        path = Path(filepath).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"mesh file not found: {path}")
        return _gmsh_rigid_surface_count(
            path, mesh_size=mesh_params.get("mesh_size")
        )


def _gmsh_rigid_surface_count(path: Path, *, mesh_size: Any = None) -> int:
    """Use Gmsh's element dimensions and CAD meshing path, not type-ID tables."""
    try:
        import gmsh  # type: ignore
    except ImportError as exc:
        raise ValueError(
            "Gmsh is required to count rigidsFromMesh2D elements accurately"
        ) from exc

    suffix = path.suffix.lower()
    cad_suffixes = (".brep", ".brp", ".step", ".stp", ".iges", ".igs", ".geo")
    if suffix != ".msh" and suffix not in cad_suffixes:
        raise ValueError(
            f"unsupported rigidsFromMesh2D mesh format {suffix!r}; "
            "expected .msh or a Gmsh-supported CAD file"
        )

    initialized = False
    try:
        gmsh.initialize()
        initialized = True
        if suffix in cad_suffixes:
            mesh_path = path.with_suffix(".msh")
            regenerate = (
                not mesh_path.is_file()
                or mesh_path.stat().st_mtime < path.stat().st_mtime
            )
            if regenerate:
                gmsh.model.add("lmgc90_studio")
                try:
                    gmsh.model.occ.importShapes(str(path))
                    gmsh.model.occ.synchronize()
                except Exception:
                    gmsh.open(str(path))
                if mesh_size is not None and float(mesh_size) > 0:
                    gmsh.option.setNumber(
                        "Mesh.CharacteristicLengthMax", float(mesh_size)
                    )
                    gmsh.option.setNumber(
                        "Mesh.CharacteristicLengthMin", float(mesh_size) * 0.2
                    )
                gmsh.model.mesh.generate(2)
            else:
                gmsh.open(str(mesh_path))
        else:
            gmsh.open(str(path))

        _, element_tags, _ = gmsh.model.mesh.getElements(2)
        return sum(len(tags) for tags in element_tags)
    except Exception as exc:
        raise ValueError(
            f"Gmsh could not count 2D elements in {path}: {exc}"
        ) from exc
    finally:
        if initialized:
            gmsh.finalize()


def project_rigid_body_index_ranges(
    project: Project,
) -> tuple[
    dict[str, tuple[int, int]],
    set[str],
    dict[str, OSError | UnicodeError | ValueError],
]:
    """Map avatar/population IDs to 1-based RBDY index ranges in PRE order."""
    rigid_types = (
        RIGID_AVATARS_2D if project.dimension == 2 else RIGID_AVATARS_3D
    )
    body_ranges: dict[str, tuple[int, int]] = {}
    non_rigid_members: set[str] = set()
    mesh_count_errors: dict[str, OSError | UnicodeError | ValueError] = {}
    next_body_index = 1
    index_is_known = True

    for avatar in project.avatars:
        mesh_params = avatar.mesh_params or {}
        is_mesh_rigid_factory = (
            str(mesh_params.get("geom", "")).lower()
            in ("rigidsfrommesh2d", "rigids_from_mesh2d")
            or mesh_params.get("source") == "rigidsFromMesh2D"
        )
        if is_mesh_rigid_factory:
            try:
                body_count = _rigids_from_mesh2d_count(avatar)
            except (OSError, UnicodeError, ValueError) as exc:
                index_is_known = False
                non_rigid_members.add(avatar.avatar_id)
                mesh_count_errors[avatar.avatar_id] = exc
                continue
        elif (
            avatar.avatar_type in rigid_types
            or avatar.avatar_type == AvatarType.EMPTY_AVATAR
        ):
            body_count = 1
        else:
            non_rigid_members.add(avatar.avatar_id)
            continue

        if index_is_known:
            body_ranges[avatar.avatar_id] = (
                next_body_index, body_count,
            )
            next_body_index += body_count

    for population in project.populations:
        if (
            population.dimension != project.dimension
            or population.avatar_type not in rigid_types
        ):
            non_rigid_members.add(population.population_id)
            continue
        if index_is_known:
            body_ranges[population.population_id] = (
                next_body_index, len(population),
            )
            next_body_index += len(population)

    return body_ranges, non_rigid_members, mesh_count_errors


def _factory_metadata(project: Project) -> list[dict[str, Any]]:
    """Return normalized factory metadata for command.py pickle scheduling."""
    metadata: list[dict[str, Any]] = []
    factories = (project.dynamic_vars or {}).get("factories")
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
            if not name:
                raise ValueError("each factory requires a name")
            waves = factory.get("waves", [])
            if not isinstance(waves, (list, tuple)):
                raise ValueError("factory waves must be a list")
            metadata.append({
                "name": name,
                "enabled": factory.get("enabled", True) is not False,
                "population_id": str(factory.get("population_id") or "").strip(),
                "waves": [dict(wave) for wave in waves if isinstance(wave, dict)],
            })

    old_config = (project.dynamic_vars or {}).get("factory_injection")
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
        metadata.append({
            "name": "factory_injection",
            "enabled": True,
            "population_id": "",
            "waves": [dict(wave) for wave in waves if isinstance(wave, dict)],
        })
    return metadata


class _JournalLike(Protocol):
    def warning(self, msg: str) -> None: ...


class ComputeScriptGenerator:
    """Genere le script command.py pour chipy."""

    _DEFAULTS: Dict[str, Any] = {
        'mhyp': 1, 'deformable': False, 'physics': 'MECAx',
        'Rloc_tol': 5e-2,
        'use_RBDY2': True,  'use_RBDY3': False,
        'use_CLJCx': False, 'use_DKALp': False, 'use_DKDKL': False,
        'use_DKDKx': False, 'use_DKJCx': False, 'use_DKKDx': False,
        'use_DKPLx': False, 'use_P2P2L': False, 'use_PLALp': False,
        'use_PLJCx': False, 'use_PTPT2': False,
        'use_CDCDx': False, 'use_CDPLx': False, 'use_CSASp': False,
        'use_CSPRx': False, 'use_PRASp': False, 'use_PRPLx': False,
        'use_PTPT3': False, 'use_SPDCx': False, 'use_SPPRx': False,
        'use_PLPLx': False, 'use_CLALp': False,
        'use_SPSPx': False, 'use_SPCDx': False,  'use_SPPLx': False,
        'use_PRPRx': False,
        'use_DKMECAx': False, 'use_ALpMECAx': False, 'use_SPMECAx': False,
        'use_PT2Dx': False, 'use_PT3Dx': False, 'use_bulk_behav': False,
        'use_SelectProx_macro': True,
        'use_mecaMAILx': False, 'use_therMAILx': False, 'use_poroMAILx': False,
        'use_multiMAILx': False,
        'visu_RBDY2': True,  'visu_RBDY3': False,
        'visu_mecaMAILx': False, 'visu_therMAILx': False, 'visu_poroMAILx': False,
        'visu_mecaMAIL': False, 'visu_therMAIL': False, 'visu_poroMAIL': False,
        'display_in_loop': True,
        'extract_Rnod': False, 'extract_Vloc': False, 'extract_Rloc': False,
        'extract_energy': False, 'extract_KE': False,
        'extract_fields': False, 'extract_internal': False,
        'vis_entries': [],
        'gbv2_entries': [],
        'gbv3_entries': [],
        'insp2d_entries': [],
        'insp3d_entries': [],
        'inspi_entries':  [],
        'set_entries': [],
        'use_restart': False, 'restart_step': 0,
        'use_stop_crit': False, 'stop_crit_type': 'vel_max',
        'stop_crit_val': 1e-6, 'stop_crit_freq': 10,
        'advanced_assemble_mechanical': False,
        'advanced_assemble_thermal': False,
        'advanced_assemble_poro': False,
        'advanced_assemble_multi': False,
        'advanced_fd_select_prox': False,
        'advanced_compute_rnod': False,
        'advanced_fatal_damping': False,
        'advanced_smooth_force': False,
        'advanced_display_out_dof': False,
        'advanced_display_out_rnod': False,
        'advanced_display_out_vloc_rloc': False,
        'advanced_display_prox_tactors': False,
        'advanced_hdf5': False,
        'advanced_write_out_dof': False,
        'advanced_write_out_gpv': False,
        'advanced_write_out_mp_values': False,
        'advanced_write_out_rnod': False,
        'advanced_write_out_vloc_rloc': False,
        'advanced_write_last': False,
        'advanced_write_last_dof': False,
        'advanced_write_last_gpv': False,
        'advanced_write_last_mp_values': False,
        'advanced_write_last_rnod': False,
        'advanced_write_last_vloc_rloc': False,
        'advanced_add_dof2': False,
        'advanced_write_bodies': False,
        'advanced_write_behaviours': False,
        'advanced_write_driven_dof': False,
        'advanced_write_mp_behaviours': False,
        'advanced_add_registers_to_display': False,
        'advanced_circular_selection': False,
        'advanced_set_contact_radius': False,
        'advanced_set_domain_boundary': False,
        'advanced_set_number_interaction': False,
        'advanced_set_periodic_condition': False,
        'advanced_hdf5_filename': 'command.h5',
        'advanced_circular_selection_args': '0.0, 0.0, 1.0',
        'advanced_set_contact_radius_args': '',
        'advanced_set_domain_boundary_args': '',
        'advanced_set_number_interaction_args': '',
        'advanced_set_periodic_condition_args': '',
        'use_multi_step': False, 'multi_step_nb': 3,
        'multi_step_sizes': '1e-3, 1e-4, 1e-5',
        'dt': 1e-3, 'nb_steps': 1000, 'theta': 0.5,
        'tol': 1.666e-4, 'relax': 1.0, 'norm': 'Quad ',
        'gs_it1': 50, 'gs_it2': 1000,
        'solver_type': 'Stored_Delassus_Loops         ',
        'freq_write': 50, 'freq_display': 50,
        'disable_log': True,
    }

    _NO_ID_FUNCS = frozenset({
        'RBDY2_GetNbRBDY2', 'RBDY3_GetNbRBDY3',
        'RBDY2_KineticEnergy',
        'DISKx_GetNbDISKx', 'JONCx_GetNbJONCx',
        'POLYR_GetNbPOLYR', 'xKSID_GetNbxKSID',
        'SPHER_GetNbSPHER', 'POLYH_GetNbPOLYH',
        'CYLND_GetNbCYLND', 'PLANE_GetNbPLANE',
        'PT2Dx_GetNbPT2Dx', 'PT3Dx_GetNbPT3Dx',
        'DKDKx_GetNbDKDKx', 'DKJCx_GetNbDKJCx',
        'DKKDx_GetNbDKKDx', 'PLPLx_GetNbPLPLx',
        'CLALp_GetNbCLALp',
        'SPSPx_GetNbSPSPx', 'SPCDx_GetNbSPCDx',
        'SPPLx_GetNbSPPLx', 'CDCDx_GetNbCDCDx',
        'CDPLx_GetNbCDPLx', 'PRPRx_GetNbPRPRx',
    })

    def __init__(
        self,
        project: Project,
        *,
        journal: Optional[_JournalLike] = None,
    ):
        if project is None:
            raise TypeError("ComputeScriptGenerator requires a Project")
        self.project = project
        self.journal = journal

    def _warn(self, message: str) -> None:
        if self.journal is not None:
            self.journal.warning(message)
        else:
            warnings.warn(message, UserWarning, stacklevel=2)

    # =========================================================================
    # API publique
    # =========================================================================

    def generate(self, output_path: Path, params: Dict[str, Any]) -> None:
        """Ecrit command.py dans output_path."""
        output_path.write_text(self.generate_string(params), encoding='utf-8')

    def generate_string(self, params: Dict[str, Any]) -> str:
        """Retourne le script complet sous forme de chaine."""
        inferred_routines = infer_chipy_contact_routines(self.project)
        p   = {**self._DEFAULTS, **inferred_routines, **params}
        if params.get('use_SelectProx_macro') is None:
            explicit_detector_enabled = any(
                bool(params.get(f'use_{name}'))
                for name in (*DETECTORS_2D, *DETECTORS_3D)
            )
            p['use_SelectProx_macro'] = not (
                explicit_detector_enabled
                or bool(params.get('advanced_fd_select_prox'))
            )
        if (
            p.get('use_mecaMAILx')
            or p.get('use_therMAILx')
            or p.get('use_poroMAILx')
            or p.get('use_multiMAILx')
        ):
            p['deformable'] = True
        buf = StringIO()
        w   = buf.write

        self._unresolved_group_refs = {}

        # ── Particle factory waves ────────────────────────────────────────────
        _factory_metadata_data = _factory_metadata(self.project)
        _factory_active = bool(_factory_metadata_data)


        dim        = int(getattr(self.project, "dimension", 2) or 2)
        deformable = p['deformable']
        mhyp       = int(p.get('mhyp', 1) or 1)
        if dim == 3 :
            mhyp = 0  # 3D only 

        use_RBDY2   = p['use_RBDY2']   and dim == 2
        use_RBDY3   = p['use_RBDY3']   and dim == 3
        use_mecaMAILx = p['use_mecaMAILx'] and deformable
        use_therMAILx = p['use_therMAILx'] and deformable
        use_poroMAILx = p['use_poroMAILx'] and deformable
        use_multiMAILx = p['use_multiMAILx'] and deformable
        any_FEM     = (
            use_mecaMAILx or use_therMAILx or use_poroMAILx or use_multiMAILx
        )

        visibility = getattr(self.project, 'visibility', None) or ()
        detector_flags = {
            f'use_{name}' for name in (*DETECTORS_2D, *DETECTORS_3D)
        }
        detector_params = params
        if not any(key in params for key in detector_flags):
            detector_params = inferred_routines
            if (
                not visibility
                and dim == 2
                and not any(inferred_routines.get(f'use_{name}') for name in DETECTORS_2D)
            ):
                detector_params = {'use_DKDKx': True}
        all_tacts = select_detectors(
            dim, detector_params, visibility, inferred=inferred_routines,
        )
        use_prox_fallback = (
            not all_tacts
            and not p.get('use_SelectProx_macro')
            and not p.get('advanced_fd_select_prox')
        )
        if use_prox_fallback:
            warnings.warn(
                f"No contact detector is selected or inferred for this {dim}D project; "
                "the generated script will fall back to chipy.SelectProxTactors().",
                UserWarning,
                stacklevel=2,
            )

        use_multi   = p.get('use_multi_step', False)
        use_restart = p.get('use_restart', False)
        use_stop    = p.get('use_stop_crit', False)

        # Prefixe RBDY selon la dimension du projet (utilise pour les factories)
        _rbdy_prefix = 'RBDY2' if dim == 2 else 'RBDY3'

        # ── 1. En-tete ────────────────────────────────────────────────────────
        w('# -*- coding: utf-8 -*-\n')
        w('# Script de calcul genere automatiquement par LMGC90_GUI\n')
        w(f'# Projet    : {getattr(self.project, "name", "?")!r}\n')
        w(f'# Dimension : {dim}D\n')
        if _factory_active:
            w('#\n')
            w('# Particle factory waves : bodies activated at scheduled steps\n')
        w('\n')
        w('from pylmgc90 import chipy\n')
        if use_stop:
            w('import numpy as np\n')
        w('\n')

        # ── 2. Initialisation ─────────────────────────────────────────────────
        w('chipy.Initialize()\n')
        w('chipy.checkDirectories()\n')
        w('\n')

        # ── 3. Parametres ─────────────────────────────────────────────────────
        w('# ── Parametres generaux ──────────────────────────────────────\n')
        w(f'dim    = {dim}\n')
        w(f'mhyp   = {mhyp}\n')
        w('\n')
        w(f'dt          = {p["dt"]!r}\n')
        w(f'nb_steps    = {p["nb_steps"]}\n')
        w(f'theta       = {p["theta"]!r}\n')
        w('\n')
        w(f'Rloc_tol    = {p["Rloc_tol"]!r}\n')
        w('\n')
        w(f'tol         = {p["tol"]!r}\n')
        w(f'relax       = {p["relax"]!r}\n')
        w(f'norm        = {p["norm"]!r}\n')
        w(f'gs_it1      = {p["gs_it1"]}\n')
        w(f'gs_it2      = {p["gs_it2"]}\n')
        w(f'solver_type = {p["solver_type"]!r}\n')
        w('\n')
        w(f'freq_write   = {p["freq_write"]}\n')
        w(f'freq_display = {p["freq_display"]}\n')
        w('\n')

        if use_multi:
            sizes_str = p.get('multi_step_sizes', '1e-3')
            nb_phases  = p.get('multi_step_nb', 3)
            w('# Multi-pas : sequence de pas de temps\n')
            w(f'dt_sequence      = [{sizes_str}]\n')
            w(f'steps_per_phase  = nb_steps // {nb_phases}\n')
            w('\n')

        if use_stop:
            w("# Critere d'arret\n")
            w(f'stop_tol  = {p["stop_crit_val"]!r}\n')
            w(f'stop_freq = {p["stop_crit_freq"]}\n')
            w('\n')

        # ── 4. Configuration chipy ────────────────────────────────────────────
        w('# ── Configuration ───────────────────────────────────────────\n')
        w('chipy.SetDimension(dim, mhyp)\n')
        w("chipy.utilities_logMes('INIT TIME STEPPING')\n")
        w('chipy.TimeEvolution_SetTimeStep(dt)\n')
        w('chipy.Integrator_InitTheta(theta)\n')
        w('\n')
        w(f'chipy.ReadDatbox(deformable={deformable})\n')
        w('\n')

        if p.get('advanced_circular_selection'):
            w('chipy.CircularSelection({})\n'.format(
                p['advanced_circular_selection_args']
            ))
        for _option, _function, _args in (
            ('advanced_set_contact_radius', 'SetContactRadius',
             'advanced_set_contact_radius_args'),
            ('advanced_set_domain_boundary', 'SetDomainBoundary',
             'advanced_set_domain_boundary_args'),
            ('advanced_set_number_interaction', 'SetNumberInteractionByContact',
             'advanced_set_number_interaction_args'),
            ('advanced_set_periodic_condition', 'SetPeriodicCondition',
             'advanced_set_periodic_condition_args'),
        ):
            if p.get(_option):
                w('chipy.{}({})\n'.format(_function, p[_args]))
        if any(p.get(key) for key in (
            'advanced_circular_selection',
            'advanced_set_contact_radius',
            'advanced_set_domain_boundary',
            'advanced_set_number_interaction',
            'advanced_set_periodic_condition',
        )):
            w('\n')

        if p.get('disable_log'):
            w('chipy.utilities_DisableLogMes()\n')
            w('\n')

        # ── 5. Restart (avant ouverture des sorties) ──────────────────────────
        # chipy.SetStep n'existe pas. Restart officiel :
        #   ReadIni(record=N) + OpenDisplayFiles(restart=N+1)
        _rs = int(p.get('restart_step', 0) or 0)
        if use_restart and _rs:
            w('# ── Restart ─────────────────────────────────────────────\n')
            w(f'chipy.ReadIni(record={_rs})\n')
            w('\n')

        # ── 6. Ouverture fichiers sortie ──────────────────────────────────────
        w("chipy.utilities_logMes('DISPLAY & WRITE')\n")
        if p.get('advanced_add_registers_to_display'):
            w('chipy.addRegistersToDisplay()\n')
        if use_restart and _rs:
            w(f'chipy.OpenDisplayFiles(restart={_rs + 1})\n')
        else:
            w('chipy.OpenDisplayFiles()\n')
        w('chipy.OpenPostproFiles()\n')
        if p.get('advanced_hdf5'):
            w('chipy.InitHDF5({!r})\n'.format(p['advanced_hdf5_filename']))
        w('\n')

        # ── 6. Masse ──────────────────────────────────────────────────────────
        w("chipy.utilities_logMes('COMPUTE MASS')\n")
        w('chipy.ComputeMass()\n')
        if use_mecaMAILx:
            w('chipy.ComputeBulk()\n')
            w('chipy.AssembleMechanicalLHS()\n')
        if use_therMAILx:
            w('chipy.therMAILx_ComputeMass()\n')
        w('\n')

        # ── Helpers locaux ────────────────────────────────────────────────────

        def _resolve_group_ids(grp_name: str):
            """
            Resolve group members to 1-based rigid-body indices in PRE order.
            MAILx avatars do not occupy RBDY2/RBDY3 indices.
            """
            if not grp_name or self.project is None:
                return []
            groups = getattr(self.project, "avatar_groups", None) or {}
            member_ids = list(groups.get(grp_name, []))
            population_groups = getattr(self.project, "population_groups", None) or {}
            member_ids.extend(
                population_id
                for population_id in population_groups.get(grp_name, [])
                if population_id not in member_ids
            )
            if not member_ids:
                return []

            body_ranges, non_rigid_members, mesh_count_errors = (
                project_rigid_body_index_ranges(self.project)
            )
            for avatar_id, exc in mesh_count_errors.items():
                self._warn(
                    f"Groupe '{grp_name}' : impossible de compter les corps "
                    f"de l'avatar mesh {avatar_id[:8]} ({exc}); "
                    "les indices suivants ne seront pas résolus."
                )

            result = []
            missing = []
            for aid in member_ids:
                if aid in body_ranges:
                    first, count = body_ranges[aid]
                    result.extend(str(index) for index in range(first, first + count))
                else:
                    particle = parse_particle_id(aid)
                    population = (
                        body_ranges.get(particle[0])
                        if particle is not None else None
                    )
                    if population is not None and particle is not None:
                        first, count = population
                        if 0 <= particle[1] < count:
                            result.append(str(first + particle[1]))
                            continue
                    if aid not in non_rigid_members:
                        missing.append(aid)
            ignored = [aid for aid in member_ids if aid in non_rigid_members]
            if ignored:
                msg = (
                    f"Groupe '{grp_name}' : {len(ignored)} membre(s) "
                    "non RBDY ignoré(s) pour cette action."
                )
                self._warn(msg)
            if missing:
                msg = (
                    f"Groupe '{grp_name}' : {len(missing)} identifiant(s) introuvable(s) — "
                    f"ignoré(s) (résolu={len(member_ids) - len(missing) - len(ignored)}/"
                    f"{len(member_ids)} membres, {len(result)} corps). "
                    f"IDs: {', '.join(m[:8] + '…' for m in missing[:10])}"
                )
                self._warn(msg)
                self._unresolved_group_refs = getattr(self, '_unresolved_group_refs', {})
                self._unresolved_group_refs[grp_name] = list(missing)
            return result

        def _normalize_mode(entry: dict) -> str:
            """
            Normalise step_mode vers une des 5 valeurs :
              "before" | "all" | "every_n" | "at_k" | "after"

            Compat ascendante :
              - step_mode absent + in_loop=False  → "after"
              - step_mode absent + freq > 1       → "every_n"
              - step_mode absent / vide           → "before"  (ancien comportement vis)
              - sinon                             → valeur brute
            """
            mode = entry.get('step_mode', None)
            if mode is None or mode == '':
                if 'step_mode' not in entry:
                    if not entry.get('in_loop', True):
                        return 'after'
                    if entry.get('freq', 1) > 1:
                        return 'every_n'
                # Ancien cas vis (step_mode vide) ou défaut prudent
                return 'before'
            return mode

        def _timing_guard(entry: dict):
            """
            Retourne (ligne_if, indentation_corps) pour les modes dans la boucle.
            - every_n : if k % N == 0
            - at_k    : if k == k_val
            - all     : pas de garde (appel à chaque pas)
            - before / after : ne devraient pas arriver ici
            """
            mode = _normalize_mode(entry)
            val = int(entry.get('step_val', entry.get('freq', 1)))
            if mode == 'every_n' and val > 1:
                return ind + 'if k % {} == 0:\n'.format(val), ind + '    '
            if mode == 'at_k':
                return ind + 'if k == {}:\n'.format(val), ind + '    '
            return '', ind

        def _is_no_id_func(entry: dict) -> bool:
            return takes_no_id(entry, self._NO_ID_FUNCS)

        def _inspection_statement(entry: dict) -> str:
            func = entry.get("func", "")
            actual_arity = 0 if _is_no_id_func(entry) else 1
            chipy_api = CAPABILITY_SNAPSHOT.get("apis", {}).get("chipy", {})
            metadata = chipy_api.get(func, {})
            expected_arity = _CHIPY_REQUIRED_POSITIONAL_ARITY.get(func)
            parameters = metadata.get("parameters")
            if expected_arity is None and isinstance(parameters, list):
                positional = [
                    parameter for parameter in parameters
                    if parameter.get("kind") in (
                        "POSITIONAL_ONLY", "POSITIONAL_OR_KEYWORD",
                    )
                ]
                if not any(
                    parameter.get("kind") == "VAR_POSITIONAL"
                    for parameter in parameters
                ):
                    required_arity = sum(
                        bool(parameter.get("required")) for parameter in positional
                    )
                    maximum_arity = metadata.get("arity")
                    if isinstance(maximum_arity, int):
                        if actual_arity < required_arity or actual_arity > maximum_arity:
                            raise ValueError(
                                f"inspection routine {func} requires "
                                f"{required_arity} to {maximum_arity} positional "
                                f"arguments, but the generated call supplies "
                                f"{actual_arity}"
                            )
                    return inspection_statement(entry, self._NO_ID_FUNCS)

            if expected_arity is None:
                expected_arity = metadata.get("arity")
            if isinstance(expected_arity, tuple) and len(expected_arity) == 2:
                minimum_arity, maximum_arity = expected_arity
                if actual_arity < minimum_arity or actual_arity > maximum_arity:
                    raise ValueError(
                        f"inspection routine {func} requires "
                        f"{minimum_arity} to {maximum_arity} positional "
                        f"arguments, but the generated call supplies "
                        f"{actual_arity}"
                    )
                return inspection_statement(entry, self._NO_ID_FUNCS)
            if isinstance(expected_arity, int) and actual_arity != expected_arity:
                raise ValueError(
                    f"inspection routine {func} requires {expected_arity} "
                    f"positional arguments, but the generated call supplies "
                    f"{actual_arity}"
                )
            return inspection_statement(entry, self._NO_ID_FUNCS)

        def _write_vis_before(entry: dict) -> None:
            action   = entry.get('action', 'visible')
            edim     = entry.get('dim', '2D')
            ids_str  = entry.get('ids', '').strip()
            grp_name = entry.get('group', '').strip()
            id_list  = (
                [t.strip() for t in ids_str.split(',') if t.strip().isdigit()]
                if ids_str else _resolve_group_ids(grp_name)
            )
            suffix = '_SetVisible' if action == 'visible' else '_SetInvisible'
            func   = ('RBDY2' if edim == '2D' else 'RBDY3') + suffix
            for av_id in id_list:
                w('chipy.{}({})\n'.format(func, av_id))

        def _emit_vis_entry(entry: dict, in_loop_context: bool = False) -> None:
            action   = entry.get('action', 'visible')
            edim     = entry.get('dim', '2D')
            ids_str  = entry.get('ids', '').strip()
            grp_name = entry.get('group', '').strip()
            if ids_str:
                id_list = [t.strip() for t in ids_str.split(',') if t.strip().isdigit()]
            elif grp_name:
                id_list = _resolve_group_ids(grp_name)
            else:
                return
            suffix = '_SetVisible' if action == 'visible' else '_SetInvisible'
            func   = ('RBDY2' if edim == '2D' else 'RBDY3') + suffix
            if in_loop_context:
                guard, xi = _timing_guard(entry)
                if guard:
                    w(guard)
                    for av_id in id_list:
                        w(xi + 'chipy.{}({})\n'.format(func, av_id))
                else:
                    for av_id in id_list:
                        w(ind + 'chipy.{}({})\n'.format(func, av_id))
            else:
                for av_id in id_list:
                    w('chipy.{}({})\n'.format(func, av_id))

        def _emit_gbv(entry: dict, func_name: str) -> None:
            vec     = entry.get('vec', 'Coor_')
            ids_str = entry.get('ids', '').strip()
            grp     = entry.get('group', '').strip()
            id_list = (
                [t.strip() for t in ids_str.split(',') if t.strip().isdigit()]
                if ids_str else _resolve_group_ids(grp)
            )
            if not id_list:
                return
            ids_repr = '[{}]'.format(', '.join(id_list))
            guard, xi = _timing_guard(entry)
            if guard:
                w(guard)
                w(xi + 'for _id in {}:\n'.format(ids_repr))
                w(xi + "    chipy.{}('{}', _id)\n".format(func_name, vec))
            else:
                w(xi + 'for _id in {}:\n'.format(ids_repr))
                w(xi + "    chipy.{}('{}', _id)\n".format(func_name, vec))
            w('\n')

        def _emit_insp(entry: dict) -> None:
            func    = entry.get('func', '')
            ids_str = entry.get('ids', '').strip()
            grp     = entry.get('group', '').strip()
            if not func:
                return
            no_id = _is_no_id_func(entry)
            guard, extra_ind = _timing_guard(entry)
            if no_id:
                line = _inspection_statement(entry)
                if guard:
                    w(guard)
                    w(extra_ind + line + '\n')
                else:
                    w(ind + line + '\n')
            else:
                id_list = (
                    [t.strip() for t in ids_str.split(',') if t.strip().isdigit()]
                    if ids_str else _resolve_group_ids(grp)
                )
                if not id_list:
                    return
                ids_repr = '[{}]'.format(', '.join(id_list))
                if guard:
                    w(guard)
                    w(extra_ind + 'for _id in {}:\n'.format(ids_repr))
                    w(extra_ind + '    ' + _inspection_statement(entry) + '\n')
                else:
                    w(ind + 'for _id in {}:\n'.format(ids_repr))
                    w(ind + '    ' + _inspection_statement(entry) + '\n')
            w('\n')

        def _is_in_loop(e: dict) -> bool:
            """True si l'entrée doit être émise à l'intérieur de la boucle for k."""
            return _normalize_mode(e) in ('all', 'every_n', 'at_k')

        def _is_before(e: dict) -> bool:
            """True si l'entrée doit être émise une seule fois avant la boucle."""
            return _normalize_mode(e) == 'before'

        def _is_after(e: dict) -> bool:
            """True si l'entrée doit être émise une seule fois après la boucle."""
            return _normalize_mode(e) == 'after'

        def _emit_set_entry(entry: dict, in_loop_context: bool = False) -> None:
            func = entry.get('func', '')
            args = entry.get('args', '').strip()
            if (
                not func
                or not func.isidentifier()
                or keyword.iskeyword(func)
                or 'Set' not in func
            ):
                raise ValueError('invalid chipy function name')
            try:
                ast.parse('chipy.{}({})'.format(func, args), mode='eval')
            except SyntaxError as exc:
                raise ValueError('invalid Python arguments') from exc

            mode = entry.get('step_mode') or 'all'
            if mode not in ('before', 'all', 'every_n', 'at_k', 'after'):
                raise ValueError('invalid step mode')
            try:
                step_val = int(entry.get('step_val', entry.get('freq', 1)))
            except (TypeError, ValueError) as exc:
                raise ValueError('invalid step value') from exc
            if (mode == 'every_n' and step_val < 1) or (
                mode == 'at_k' and step_val < 0
            ):
                raise ValueError('invalid step value')

            group = entry.get('group', '').strip()
            id_list = _resolve_group_ids(group) if group else []
            if group and not id_list:
                return

            if in_loop_context:
                guard, call_ind = _timing_guard({
                    'step_mode': mode,
                    'step_val': step_val,
                })
                if guard:
                    w(guard)
            else:
                call_ind = ''

            if id_list:
                w(call_ind + 'for _id in [{}]:\n'.format(', '.join(id_list)))
                w(call_ind + '    chipy.{}({})\n'.format(func, args))
            else:
                w(call_ind + 'chipy.{}({})\n'.format(func, args))
            w('\n')

        # ── 6b. Visibilite des avatars avant la boucle ────────────────────────
        # "before" (ou ancien step_mode vide) → une seule fois avant for k
        # "all" / "every_n" / "at_k"          → dans la boucle
        # "after"                            → après la boucle
        _vis_before  = [e for e in p.get('vis_entries', []) if _is_before(e)]
        _vis_in_loop = [e for e in p.get('vis_entries', []) if _is_in_loop(e)]
        _vis_after   = [e for e in p.get('vis_entries', []) if _is_after(e)]

        for _ve in _vis_before:
            _write_vis_before(_ve)
        if _vis_before:
            w('\n')

        # ── 6c. Particle factory waves ────────────────────────────────────────
        if _factory_active:
            w('# --- Particle factory wave schedule from body_collection.pkl ---\n')
            w("import pickle\n")
            w("with open('body_collection.pkl', 'rb') as _factory_file:\n")
            w("    body_collection = pickle.load(_factory_file)\n")
            w(f"_factory_metadata = {_factory_metadata_data!r}\n")
            w("_factory_schedule = {}\n")
            w("_factory_body_numbers = []\n")
            w("for _factory in _factory_metadata:\n")
            w("    if not _factory.get('enabled', True):\n")
            w("        continue\n")
            w("    _factory_name = _factory['name']\n")
            w("    _factory_population_id = _factory.get('population_id', '')\n")
            w("    _factory_nums = body_collection.get('factories', {}).get(\n")
            w("        _factory_name, {}).get('body_numbers', [])\n")
            w("    if not _factory_nums and _factory_population_id:\n")
            w("        _factory_nums = body_collection.get('populations', {}).get(\n")
            w("            _factory_population_id, [])\n")
            w("    for _wave in _factory.get('waves', []):\n")
            w("        _group_name = str(_wave.get('group_name') or '').strip()\n")
            w("        if _group_name:\n")
            w("            _wave_nums = body_collection.get('groups', {}).get(\n")
            w("                _group_name, [])\n")
            w("        else:\n")
            w("            _wave_population_id = str(\n")
            w("                _wave.get('population_id') or '').strip()\n")
            w("            if _wave_population_id:\n")
            w("                _wave_nums = body_collection.get('populations', {}).get(\n")
            w("                    _wave_population_id, [])\n")
            w("            else:\n")
            w("                _wave_nums = _factory_nums\n")
            w("            _body_start = int(_wave.get('body_start', 0))\n")
            w("            _body_count = int(_wave.get('body_count', len(_wave_nums)))\n")
            w("            _wave_nums = _wave_nums[_body_start:_body_start + _body_count]\n")
            w("        _step = int(_wave['start_step'])\n")
            w("        _factory_schedule.setdefault(_step, []).extend(_wave_nums)\n")
            w("        _factory_body_numbers.extend(_wave_nums)\n")
            w("_factory_body_numbers = sorted(set(_factory_body_numbers))\n")
            w("for _bnum in _factory_body_numbers:\n")
            w(f"    chipy.{_rbdy_prefix}_SetInvisible(_bnum)\n")
            w("_factory_step = 0\n")
            w('\n')

        # ── 7. Restart déjà géré après ReadDatbox (plus de SetStep) ───────────

        # ── 7b. GBV / Inspection avant la boucle (step_mode="before") ─────────
        # Émis après un éventuel restart pour lire l'état initial chargé.
        _all_inspection_entries = (
            p.get('insp2d_entries', [])
            + p.get('insp3d_entries', [])
            + p.get('inspi_entries', [])
        )
        for line in store_init_lines(_all_inspection_entries, self._NO_ID_FUNCS):
            w(line + '\n')
        if _all_inspection_entries:
            w('\n')

        def _emit_insp_outside(entry: dict) -> None:
            """Émet un appel d'inspection hors boucle (before ou after)."""
            func    = entry.get('func', '')
            ids_str = entry.get('ids', '').strip()
            grp     = entry.get('group', '').strip()
            if not func:
                return
            if _is_no_id_func(entry):
                w(_inspection_statement(entry) + '\n')
            else:
                id_list = (
                    [t.strip() for t in ids_str.split(',') if t.strip().isdigit()]
                    if ids_str else _resolve_group_ids(grp)
                )
                if id_list:
                    w('for _id in [{}]:\n'.format(', '.join(id_list)))
                    w('    ' + _inspection_statement(entry) + '\n')
            w('\n')

        for _gbv_key_b, _gbv_func_b, _gbv_flag_b in [
            ('gbv2_entries', 'RBDY2_GetBodyVector', use_RBDY2),
            ('gbv3_entries', 'RBDY3_GetBodyVector', use_RBDY3),
        ]:
            if not _gbv_flag_b:
                continue
            _before_entries = [e for e in p.get(_gbv_key_b, []) if _is_before(e)]
            if _before_entries:
                w('# ── {} avant boucle ──────\n'.format(_gbv_func_b))
                for _eb in _before_entries:
                    _vb  = _eb.get('vec', 'Coor_')
                    _sb  = _eb.get('ids', '').strip()
                    _gb  = _eb.get('group', '').strip()
                    _ilb = (
                        [t.strip() for t in _sb.split(',') if t.strip().isdigit()]
                        if _sb else _resolve_group_ids(_gb)
                    )
                    if _ilb:
                        w('for _id in [{}]:\n'.format(', '.join(_ilb)))
                        w("    chipy.{}('{}', _id)\n".format(_gbv_func_b, _vb))
                        w('\n')

        _all_insp_before = (
            [e for e in p.get('insp2d_entries', []) if _is_before(e)]
            + [e for e in p.get('insp3d_entries', []) if _is_before(e)]
            + [e for e in p.get('inspi_entries',  []) if _is_before(e)]
        )
        if _all_insp_before:
            w('# ── Inspection avant boucle ──────\n')
            for _ebi in _all_insp_before:
                _emit_insp_outside(_ebi)

        _set_before = [
            entry for entry in p.get('set_entries', [])
            if (entry.get('step_mode') or 'all') == 'before'
        ]
        if _set_before:
            w('# ── Actions SET avant boucle ──────\n')
            for entry in _set_before:
                _emit_set_entry(entry)

        # ── 8. Boucle(s) de calcul ────────────────────────────────────────────
        if use_multi:
            w('# ── Boucle multi-pas ────────────────────────────────────\n')
            if use_stop:
                w('_stop_criterion_reached = False\n')
            w('for _phase, _dt in enumerate(dt_sequence):\n')
            w('    chipy.TimeEvolution_SetTimeStep(_dt)\n')
            w("    chipy.utilities_logMes(f'PHASE {_phase + 1} / {len(dt_sequence)} - dt = {_dt}')\n")
            w('    for k in range(steps_per_phase):\n')
            ind = '        '
        else:
            w('# ── Boucle de calcul ─────────────────────────────────────\n')
            w('for k in range(nb_steps):\n')
            ind = '    '

        def L(line: str) -> None:
            w(ind + line + '\n')

        _set_in_loop = [
            entry for entry in p.get('set_entries', [])
            if (entry.get('step_mode') or 'all') not in ('before', 'after')
        ]
        for entry in _set_in_loop:
            _emit_set_entry(entry, in_loop_context=True)

        L("chipy.utilities_logMes('INCREMENT STEP')")
        L('chipy.IncrementStep()')
        if _factory_active:
            L('_factory_step += 1')
        if p.get('advanced_fatal_damping'):
            if use_RBDY2:
                L('chipy.RBDY2_FatalDamping()')
            if use_RBDY3:
                L('chipy.RBDY3_FatalDamping()')
        w('\n')

        # ── 8a. Activation des vagues de factory dans la boucle ───────────────
        if _factory_active:
            L('# ── Particle Factory : activation des vagues planifiees ───')
            L('if _factory_step in _factory_schedule:')
            w(ind + '    for _bnum in _factory_schedule[_factory_step]:\n')
            w(ind + f'        chipy.{_rbdy_prefix}_SetVisible(_bnum)\n')
            w('\n')

        # Macros dispatch to the active rigid and MAILx body families. Calling
        # per-family routines as well would evaluate the same state twice.
        if use_RBDY2 or use_RBDY3 or any_FEM:
            if use_RBDY2:
                body_family = 'RBDY2'
            elif use_RBDY3:
                body_family = 'RBDY3'
            else:
                body_family = 'MAILx'
            L(f"chipy.utilities_logMes('COMPUTE Fext/Fint - {body_family}')")
            L('chipy.ComputeFext()')
            L('chipy.ComputeBulk()')
            if use_mecaMAILx:
                if p.get('advanced_assemble_mechanical'):
                    L('chipy.AssembleMechanicalLHS()')
                L('chipy.AssembleMechanicalRHS()')
            if use_poroMAILx and p.get('advanced_assemble_poro'):
                L('chipy.AssemblePoroLHS()')
                L('chipy.AssemblePoroRHS()')
            if (
                p.get('advanced_assemble_multi')
                and deformable
                and p.get('physics') == 'THMx'
            ):
                L('chipy.AssembleMultiLHS()')
                L('chipy.AssembleMultiRHS()')
            L(f"chipy.utilities_logMes('COMPUTE Free Velocity - {body_family}')")
            L('chipy.ComputeFreeVelocity()')
        w('\n')

        # Thermal routines use dedicated flux/free-velocity calls in addition
        # to the general mechanical macros.
        if use_therMAILx:
            L("chipy.utilities_logMes('therMAILx - flux + FreeVelocity')")
            L('chipy.therMAILx_ComputeFext()')
            L('chipy.therMAILx_ComputeBulk()')
            if p.get('advanced_assemble_thermal'):
                L('chipy.AssembleThermalLHS()')
                L('chipy.AssembleThermalRHS()')
            L('chipy.therMAILx_ComputeFreeVelocity()')
        if any_FEM:
            w('\n')

        # c. Detection de contact
        # si use_SelectProx_macro est activé autres sont désactivés
        L("chipy.utilities_logMes('SELECT PROX TACTORS')")
        if p.get('use_SelectProx_macro') or use_prox_fallback:
            L('chipy.SelectProxTactors()')
            if use_prox_fallback:
                L('# WARNING: no individual contact detector selected or inferred; using the global macro')
        elif p.get('advanced_fd_select_prox'):
            L('chipy.FdSelectProxTactors()')
        elif all_tacts:
            for t in all_tacts:
                L(f'chipy.{t}_SelectProxTactors()')
        w('\n')

        # d. Resolution
        L("chipy.utilities_logMes('RESOLUTION')")
        L('chipy.RecupRloc(Rloc_tol)')
        L('chipy.ExSolver(solver_type, norm, tol, relax, gs_it1, gs_it2)')
        L('chipy.UpdateTactBehav()')
        if p.get('advanced_smooth_force'):
            L('chipy.SmoothForceComputation()')
        L('chipy.StockRloc()')
        w('\n')

        # e. Comportement volumique
        # f. ComputeDof + UpdateStep
        L("chipy.utilities_logMes('COMPUTE DOF')")
        L('chipy.ComputeDof()')
        if use_therMAILx:
            L('chipy.therMAILx_ComputeDof()')
        w('\n')
        L("chipy.utilities_logMes('UPDATE DOF')")
        L('chipy.UpdateStep()')
        if p.get('advanced_compute_rnod'):
            L('chipy.ComputeRnod()')
        w('\n')

        # g. Extraction
        if p.get('extract_energy'):
            L('chipy.ComputeEnergy()')
            L('chipy.WriteEnergy()')
        if p.get('extract_KE') and use_RBDY2:
            L('chipy.RBDY2_KineticEnergy()')
        if p.get('extract_Rnod'):
            L('chipy.inter_handler_Rnod()')
        if p.get('extract_Vloc'):
            L('chipy.inter_handler_Vloc()')
        if p.get('extract_Rloc'):
            L('chipy.inter_handler_Rloc()')
        if p.get('extract_fields') and use_mecaMAILx:
            L('chipy.mecaMAILx_WriteBodies(freq_write)')
        if p.get('extract_internal') and use_mecaMAILx:
            L('chipy.mecaMAILx_WriteInternalVariables(freq_write)')
        if any(p.get(k) for k in (
            'extract_energy', 'extract_KE', 'extract_Rnod',
            'extract_Vloc',   'extract_Rloc',
            'extract_fields', 'extract_internal',
        )):
            w('\n')

        # ── GetBodyVector RBDY2 / RBDY3 dans la boucle ───────────────────────
        # Modes "all" / "every_n" / "at_k" uniquement (pas before ni after)
        for _gbv_key, _gbv_func, _gbv_flag in [
            ('gbv2_entries', 'RBDY2_GetBodyVector', use_RBDY2),
            ('gbv3_entries', 'RBDY3_GetBodyVector', use_RBDY3),
        ]:
            if not _gbv_flag:
                continue
            _in_entries = [e for e in p.get(_gbv_key, []) if _is_in_loop(e)]
            if _in_entries:
                L("chipy.utilities_logMes('{} extraction')".format(_gbv_func))
                for _e in _in_entries:
                    _emit_gbv(_e, _gbv_func)

        # ── Visibilite dans la boucle ─────────────────────────────────────────
        for _ve_loop in _vis_in_loop:
            _emit_vis_entry(_ve_loop, in_loop_context=True)

        # ── Inspection contacteurs / interactions (dans la boucle) ────────────
        _all_insp_in = (
            [e for e in p.get('insp2d_entries', []) if _is_in_loop(e)]
            + [e for e in p.get('insp3d_entries', []) if _is_in_loop(e)]
            + [e for e in p.get('inspi_entries',  []) if _is_in_loop(e)]
        )
        if _all_insp_in:
            L("chipy.utilities_logMes('INSPECTION')")
            for _ei in _all_insp_in:
                _emit_insp(_ei)

        # h. Critere d'arret
        if use_stop:
            L("# Critere d'arret")
            L('if k % stop_freq == 0:')
            stop_type = p.get('stop_crit_type', 'vel_max')
            for line in stop_criterion_lines(stop_type, dim):
                w(ind + '    ' + line + '\n')
            w(ind + '    if _crit < stop_tol:\n')
            w(ind + "        chipy.utilities_logMes(\n")
            w(ind + "            f'Critere atteint a k={k} : {_crit:.4e} < {stop_tol:.2e}')\n")
            if use_multi:
                w(ind + '        _stop_criterion_reached = True\n')
            w(ind + '        break\n')
            w('\n')

        # i. Ecriture resultats
        L("chipy.utilities_logMes('WRITE OUT')")
        L('chipy.WriteOut(freq_write)')
        if p.get('advanced_hdf5'):
            L('chipy.WriteHDF5()')
        if p.get('advanced_write_out_dof') and use_RBDY2:
            L('chipy.RBDY2_WriteOutDof(freq_write)')
        if p.get('advanced_write_out_dof') and use_RBDY3:
            L('chipy.RBDY3_WriteOutDof(freq_write)')
        for _key, _function in (
            ('advanced_write_out_gpv', 'WriteOutGPV'),
            ('advanced_write_out_mp_values', 'WriteOutMpValues'),
            ('advanced_write_out_rnod', 'WriteOutRnod'),
            ('advanced_write_out_vloc_rloc', 'WriteOutVlocRloc'),
        ):
            if p.get(_key):
                L('chipy.{}(freq_write)'.format(_function))
        for _key, _function in (
            ('advanced_display_prox_tactors', 'DisplayProxTactors'),
            ('advanced_display_out_dof', 'DisplayOutDof'),
            ('advanced_display_out_rnod', 'DisplayOutRnod'),
            ('advanced_display_out_vloc_rloc', 'DisplayOutVlocRloc'),
        ):
            if p.get(_key):
                L('chipy.{}()'.format(_function))
        w('\n')

        # Visualisation dans la boucle
        if p.get('display_in_loop', True):
            L("chipy.utilities_logMes('VISU & POSTPRO')")
            L('chipy.WriteDisplayFiles(freq_display)')
            L('chipy.WritePostproFiles()')
            w('\n')

        if use_multi and use_stop:
            w('    if _stop_criterion_reached:\n')
            w('        break\n\n')

        _set_after = [
            entry for entry in p.get('set_entries', [])
            if (entry.get('step_mode') or 'all') == 'after'
        ]
        if _set_after:
            w('# ── Actions SET après boucle ──────\n')
            for entry in _set_after:
                _emit_set_entry(entry)

        # ── GetBodyVector après boucle (step_mode="after") ───────────────────
        for _gbv_key2, _gbv_func2, _gbv_flag2 in [
            ('gbv2_entries', 'RBDY2_GetBodyVector', use_RBDY2),
            ('gbv3_entries', 'RBDY3_GetBodyVector', use_RBDY3),
        ]:
            if not _gbv_flag2:
                continue
            _out_entries = [e for e in p.get(_gbv_key2, []) if _is_after(e)]
            if _out_entries:
                w('# ── {} apres boucle ──────\n'.format(_gbv_func2))
                for _e2 in _out_entries:
                    _v2  = _e2.get('vec', 'Coor_')
                    _s2  = _e2.get('ids', '').strip()
                    _g2  = _e2.get('group', '').strip()
                    _il2 = (
                        [t.strip() for t in _s2.split(',') if t.strip().isdigit()]
                        if _s2 else _resolve_group_ids(_g2)
                    )
                    if _il2:
                        w('for _id in [{}]:\n'.format(', '.join(_il2)))
                        w("    chipy.{}('{}', _id)\n".format(_gbv_func2, _v2))
                        w('\n')

        # ── Inspection après boucle (step_mode="after") ──────────────────────
        _all_insp_out = (
            [e for e in p.get('insp2d_entries', []) if _is_after(e)]
            + [e for e in p.get('insp3d_entries', []) if _is_after(e)]
            + [e for e in p.get('inspi_entries',  []) if _is_after(e)]
        )
        if _all_insp_out:
            w('# ── Inspection apres boucle ──────\n')
            for _eo in _all_insp_out:
                _emit_insp_outside(_eo)

        for _key, _function in (
            ('advanced_write_last', 'WriteLast'),
            ('advanced_write_last_dof', 'WriteLastDof'),
            ('advanced_write_last_gpv', 'WriteLastGPV'),
            ('advanced_write_last_mp_values', 'WriteLastMpValues'),
            ('advanced_write_last_rnod', 'WriteLastRnod'),
            ('advanced_write_last_vloc_rloc', 'WriteLastVlocRloc'),
        ):
            if p.get(_key):
                w('chipy.{}()\n'.format(_function))
        if p.get('advanced_write_bodies'):
            if p.get('advanced_add_dof2'):
                w('chipy.AddDof2InBodies()\n')
            w('chipy.WriteBodies()\n')
        for _key, _function in (
            ('advanced_write_behaviours', 'WriteBehaviours'),
            ('advanced_write_driven_dof', 'WriteDrivenDof'),
            ('advanced_write_mp_behaviours', 'WriteMpBehaviours'),
        ):
            if p.get(_key):
                w('chipy.{}()\n'.format(_function))
        if any(p.get(key) for key in (
            'advanced_write_last', 'advanced_write_last_dof',
            'advanced_write_last_gpv', 'advanced_write_last_mp_values',
            'advanced_write_last_rnod', 'advanced_write_last_vloc_rloc',
            'advanced_write_bodies', 'advanced_write_behaviours',
            'advanced_write_driven_dof', 'advanced_write_mp_behaviours',
        )):
            w('\n')

        # ── Visibilite apres boucle (step_mode="after") ───────────────────────
        if _vis_after:
            w('# ── Visibilite apres boucle ──────\n')
            for _ve_after in _vis_after:
                _emit_vis_entry(_ve_after, in_loop_context=False)
            w('\n')

        # ── 9. Visualisation hors-boucle ──────────────────────────────────────
        if not p.get('display_in_loop', True):
            w('# ── Visualisation finale (hors boucle) ──────────────────\n')
            if any((
                (p.get('visu_RBDY2') and use_RBDY2),
                (p.get('visu_RBDY3') and use_RBDY3),
                (p.get('visu_mecaMAILx') and use_mecaMAILx),
                (p.get('visu_therMAILx') and use_therMAILx),
                (p.get('visu_poroMAILx') and use_poroMAILx),
            )):
                w('chipy.WriteDisplayFiles(1)\n')
            w('chipy.WritePostproFiles()\n')
            w('\n')

        #-----Avertissement - références de groupes non résolues (avatars introuvables) -----
        if getattr(self, '_unresolved_group_refs', None):
            w('\n')
            w('# ' + '=' * 68 + '\n')
            w('# ⚠️  ATTENTION — références de groupe incomplètes\n')
            w('# Certains avatar_id référencés par un groupe étaient introuvables\n')
            w('# au moment de la génération de ce script (avatar supprimé après\n')
            w('# coup sans nettoyage du groupe, ou factory non générée).\n')
            w('# Les extractions/visibilités listées ci-dessous sont donc\n')
            w('# potentiellement INCOMPLÈTES par rapport à ce que vous attendez :\n')
            for grp_name, missing_ids in self._unresolved_group_refs.items():
                w(f"#   - groupe '{grp_name}' : {len(missing_ids)} avatar(s) manquant(s)\n")
            w('# Consultez les avertissements émis pendant la génération pour le détail,\n')
            w('# puis nettoyez les groupes concernés et régénérez ce script.\n')
            w('# ' + '=' * 68 + '\n')

        # ── 10. Finalisation ──────────────────────────────────────────────────
        w('chipy.CloseDisplayFiles()\n')
        w('chipy.ClosePostproFiles()\n')
        w('chipy.Finalize()\n')
        w('\n')
        w("print('CALCUL TERMINE')\n")

        return buf.getvalue()


# ---------------------------------------------------------------------------

_DET2D_OFFICIAL = tuple(DETECTORS_2D)
_DET3D_OFFICIAL = tuple(DETECTORS_3D)

# AvatarType.value -> default contactor tag(s)
_AVATAR_CONTACTORS_2D = {
    "rigidDisk": ("DISKx",),
    "rigidDiscreteDisk": ("DISKx",),
    "rigidCluster": ("DISKx",),
    "rigidJonc": ("JONCx",),
    "rigidPolygon": ("POLYG",),
    "rigidOvoidPolygon": ("POLYG",),
    "roughWall": ("JONCx",),
    "fineWall": ("JONCx",),
    "smoothWall": ("JONCx",),
    "granuloRoughWall": ("JONCx",),
    "emptyAvatar": (),
    "mesh": ("ALpxx", "CLxxx"),
}
_AVATAR_CONTACTORS_3D = {
    "rigidSphere": ("SPHER",),
    "rigidPlan": ("PLANx",),
    "rigidCylinder": ("CYLND",),
    "rigidPolyhedron": ("POLYR",),
    "roughWall3D": ("PLANx",),
    "granuloRoughWall3D": ("PLANx",),
    "emptyAvatar": (),
    "mesh": ("ASpxx", "CSxxx"),
}

_TAGS = {"DISKx", "JONCx", "POLYG", "PT2Dx", "PT2DL", "xKSID", "DISKL", 
         "SPHER", "PLANx", "CYLND", "POLYR", "PT3Dx", "DNLYC",
         "ALpxx", "CLxxx", "ASpxx", "CSxxx", "CSpxx"}
_TAG_BY_FOLD= {t.casefold(): t for t in _TAGS}
_TAG_BY_FOLD['cspxx'] = 'CSxxx'  # normalize common typo


# Shared defaults for script, preference, and routine-dialog clients.
CHIPY_DEFAULTS = ComputeScriptGenerator._DEFAULTS


def infer_chipy_contact_routines(project) -> Dict[str, bool]:
    """Infer ``use_<Detector>`` flags from a Project (avatars, see-tables, laws).

    Returns a dict with keys ``use_XXX`` for every official detector plus
    a few FEM / body flags. Missing keys mean False.
    """
    dim = int(getattr(project, "dimension", 2) or 2)
    flags: Dict[str, bool] = {}
    for name in _DET2D_OFFICIAL + _DET3D_OFFICIAL:
        flags[f"use_{name}"] = False

    av_map = _AVATAR_CONTACTORS_3D if dim == 3 else _AVATAR_CONTACTORS_2D

    # Contactors present in the scene
    present: set[str] = set()

    for av in getattr(project, "avatars", []) or []:
        at = getattr(getattr(av, "avatar_type", None), "value", None) or str(
            getattr(av, "avatar_type", "")
        )
        for c in av_map.get(at, ()):
            present.add(c)
        # explicit contactors on empty/mesh avatars
        for cont in getattr(av, "contactors", None) or []:
            raw = str(cont.get("shape", cont.get("type", ""))).casefold()
            tag = _TAG_BY_FOLD.get(raw)
            if tag:
                present.add(tag)

    for pop in getattr(project, "populations", []) or []:
        at = getattr(getattr(pop, "avatar_type", None), "value", None) or ""
        for c in av_map.get(at, ()):
            present.add(c)

    # See-tables / visibility rules
    for rule in getattr(project, "visibility", None) or []:
        a = str(getattr(rule, "candidate_contactor", "") or "").strip()
        b = str(getattr(rule, "antagonist_contactor", "") or "").strip()
        if not a or not b:
            continue
        present.add(a)
        present.add(b)
        det = detector_for_pair(a, b, dim)
        if det:
            flags[f"use_{det}"] = True

    # Infer pairs from co-present contactors (when no explicit see-table)
    present_list = sorted(present)
    for i, a in enumerate(present_list):
        for b in present_list[i:]:
            det = detector_for_pair(a, b, dim)
            if det:
                flags[f"use_{det}"] = True

    # Point-point laws
    pt_laws = {
        "ELASTIC_WIRE", "BRITTLE_ELASTIC_WIRE", "ELASTIC_ROD", "VOIGT_ROD",
    }
    for law in getattr(project, "laws", None) or getattr(project, "contact_laws", None) or []:
        lt = getattr(getattr(law, "law_type", None), "value", None) or getattr(law, "law", "")
        if str(lt) in pt_laws:
            flags["use_PTPT2" if dim == 2 else "use_PTPT3"] = True

    # Bodies / FEM
    flags["use_RBDY2"] = dim == 2
    flags["use_RBDY3"] = dim == 3
    has_mesh = any(
        getattr(getattr(av, "avatar_type", None), "value", "") == "mesh"
        for av in (getattr(project, "avatars", None) or [])
    )
    flags["use_mecaMAILx"] = has_mesh
    flags["use_therMAILx"] = False
    flags["use_poroMAILx"] = False
    flags["use_multiMAILx"] = False

    # Sensible defaults if nothing inferred but rigid disks present
    if dim == 2 and not any(flags.get(f"use_{d}") for d in _DET2D_OFFICIAL):
        if "DISKx" in present:
            flags["use_DKDKx"] = True
        if "JONCx" in present and "DISKx" in present:
            flags["use_DKJCx"] = True
    if dim == 3 and not any(flags.get(f"use_{d}") for d in _DET3D_OFFICIAL):
        if "SPHER" in present:
            flags["use_SPSPx"] = True
        if "PLANx" in present and "SPHER" in present:
            flags["use_SPPLx"] = True

    return flags

def default_routines(project: Project) -> Dict[str, Any]:
    """Return project-derived routines with the global detector macro enabled."""
    dim = int(getattr(project, "dimension", 2) or 2)
    flags = infer_chipy_contact_routines(project)
    for name in (*DETECTORS_2D, *DETECTORS_3D):
        flags[f"use_{name}"] = bool(CHIPY_DEFAULTS.get(f"use_{name}", False))
    flags["use_SelectProx_macro"] = bool(
        CHIPY_DEFAULTS["use_SelectProx_macro"]
    )
    flags["use_RBDY2"] = dim == 2
    flags["use_RBDY3"] = dim == 3
    flags['deformable'] = bool(flags.get('use_mecaMAILx'))
    return flags

def generate_command_script(
    project: Project,
    params: Optional[Dict[str, Any]] = None,
    *,
    journal: Optional[_JournalLike] = None,
) -> str:
    """Public API: full ``command.py`` text from *project* + *params*."""
    gen = ComputeScriptGenerator(project, journal=journal)
    return gen.generate_string(params or {})


def write_command_script(
    project: Project,
    path: Path | str,
    params: Optional[Dict[str, Any]] = None,
    *,
    journal: Optional[_JournalLike] = None,
) -> Path:
    path = Path(path)
    path.write_text(generate_command_script(project, params, journal=journal), encoding="utf-8")
    return path
