"""Granulo deposit via pylmgc90.pre when available — engine layer only.

Official pylmgc90 API (2025)::

    nb_laid, coors, radii = pre.depositInBox2D(radii, lx, ly)

Falls back to a dense grid if ``depositIn*`` is missing (should not happen
when pylmgc90 is installed correctly).
"""
from __future__ import annotations

from typing import Any, Optional

import numpy as np

from lmgc90_core.entities import GranuloConfig
from lmgc90_core.population import ParticlePopulation
from lmgc90_core.types import AvatarOrigin, AvatarType

from .errors import MaterializationError, PylmgcNotAvailable


def deposit_population(
    config: GranuloConfig,
    *,
    material_name: Optional[str] = None,
    model_name: Optional[str] = None,
    color: Optional[str] = None,
    avatar_type: Optional[AvatarType] = None,
) -> ParticlePopulation:
    """Run a pylmgc deposit and return a core ParticlePopulation (SoA)."""
    try:
        from pylmgc90 import pre  # type: ignore
    except ImportError as exc:
        raise PylmgcNotAvailable(
            "pylmgc90 is required for engine granulo deposit"
        ) from exc

    centers, radii = _call_deposit(pre, config)
    centers_a = np.asarray(centers, dtype=np.float64)
    radii_a = np.asarray(radii, dtype=np.float64)
    if centers_a.ndim == 1:
        dim = 3 if config.dimension == 3 else 2
        centers_a = centers_a.reshape(-1, dim)
    container = (config.container_type or "").lower().replace("_", "")
    if container in ("box2d", "box", "depositinbox2d"):
        centers_a = centers_a + np.asarray([
            float(config.container_params.get("x0", 0.0)),
            float(config.container_params.get("y0", 0.0)),
        ])
    elif container in ("box3d", "depositinbox3d"):
        centers_a = centers_a + np.asarray([
            float(config.container_params.get("x0", 0.0)),
            float(config.container_params.get("y0", 0.0)),
            float(config.container_params.get("z0", 0.0)),
        ])
    elif container == "disk2d":
        centers_a = centers_a + np.asarray([
            float(config.container_params.get("x0", 0.0)),
            float(config.container_params.get("y0", 0.0)),
        ])
    elif container in ("cylinder3d", "depositincylinder3d", "cylinder"):
        centers_a = centers_a + np.asarray([
            float(config.container_params.get("x0", 0.0)),
            float(config.container_params.get("y0", 0.0)),
            float(config.container_params.get("z0", 0.0)),
        ])
    atype = avatar_type or AvatarType(config.avatar_type)
    pop = ParticlePopulation.create(
        avatar_type=atype,
        material_name=material_name or config.material_name,
        model_name=model_name or config.model_name,
        centers=centers_a,
        radii=radii_a,
        color=color or config.color,
        origin=AvatarOrigin.GRANULO,
        group_name=config.group_name,
        population_id=config.population_id,
    )
    config.population_id = pop.population_id
    config.backend = "pylmgc"
    return pop


def _safe_copy(arr, dtype=np.float64) -> np.ndarray:
    if arr is None:
        return np.array([], dtype=dtype)
    return np.array(arr, dtype=dtype, copy=True, order="C")


def _normalize_coords(coor, nb: int, dim: int) -> np.ndarray:
    coor = _safe_copy(coor)
    if coor.size == 0:
        return np.zeros((0, dim), dtype=np.float64)
    if coor.ndim == 1:
        if coor.size % dim != 0:
            raise MaterializationError(
                f"coords size {coor.size} not multiple of dim={dim}"
            )
        coor = coor.reshape(-1, dim)
    elif coor.ndim == 2:
        if coor.shape[1] != dim and coor.shape[0] == dim:
            coor = coor.T
    else:
        raise MaterializationError(f"unexpected coords shape {coor.shape}")
    if nb is not None and nb >= 0:
        coor = coor[:nb]
    return np.ascontiguousarray(coor, dtype=np.float64)


def _call_deposit(pre, config: GranuloConfig) -> tuple[np.ndarray, np.ndarray]:
    n = int(config.nb_particles)
    rmin = float(config.radius_min)
    rmax = float(config.radius_max)
    seed = config.seed
    distribution = getattr(config, "distribution_type", "granulo_Random") or "granulo_Random"
    distribution_params = dict(getattr(config, "distribution_params", None) or {})
    if distribution == "granulo_ReadFromFile":
        filename = getattr(config, "distribution_file", None)
        if not filename:
            raise MaterializationError(
                "distribution_file is required for granulo_ReadFromFile"
            )
        fn = getattr(pre, distribution, None)
        if fn is None:
            raise MaterializationError(f"pylmgc90.pre has no {distribution}")
        radii_in = _safe_copy(fn(filename))
        if radii_in.size < n:
            raise MaterializationError(
                f"granulometry file contains {radii_in.size} radii, but {n} are required"
            )
        radii_in = radii_in[:n]
    else:
        if (
            distribution != "granulo_BetaDistribution"
            and (rmin <= 0 or rmax < rmin)
        ):
            raise MaterializationError("invalid radius range")
        fn = getattr(pre, distribution, None)
        if fn is None:
            raise MaterializationError(f"pylmgc90.pre has no {distribution}")
        if distribution == "granulo_BetaDistribution":
            nb_t = int(distribution_params.get("nb_t", 10))
            volume = float(distribution_params.get("vol", 0.0))
            alpha = float(distribution_params.get("a", 0.0))
            beta = float(distribution_params.get("b", 0.0))
            if nb_t <= 0 or volume <= 0 or alpha <= 0 or beta <= 0:
                raise MaterializationError(
                    "Beta distribution requires nb_t, vol, a and b > 0"
                )
            radii_in = _safe_copy(
                fn(rmin, rmax, nb_t, volume, alpha, beta, seed=seed)
            )
        elif distribution in ("granulo_TwoSizesNumber", "granulo_TwoSizesVolume"):
            p_min = float(distribution_params.get("p_min", 0.5))
            if not 0.0 <= p_min <= 1.0:
                raise MaterializationError("p_min must be between 0 and 1")
            radii_in = _safe_copy(fn(n, rmin, rmax, p_min, seed=seed))
        else:
            radii_in = _safe_copy(fn(n, rmin, rmax, seed=seed))
    if not np.isfinite(radii_in).all() or (radii_in <= 0).any():
        raise MaterializationError("radius distribution must contain finite positive values")

    ctype = (config.container_type or "Box2D").lower().replace("_", "")
    p = dict(config.container_params or {})
    dim = int(config.dimension or 2)

    try:
        if ctype in ("box2d", "box", "depositinbox2d"):
            fn = getattr(pre, "depositInBox2D", None)
            if fn is None:
                raise MaterializationError("pylmgc90.pre has no depositInBox2D")
            lx = float(p.get("lx", p.get("xmax", 1.0) - p.get("xmin", 0.0)))
            ly = float(p.get("ly", p.get("ymax", 1.0) - p.get("ymin", 0.0)))
            result = fn(radii_in, lx, ly)
            return _parse_result(result, radii_in, dim=2)

        if ctype in ("box3d", "depositinbox3d"):
            fn = getattr(pre, "depositInBox3D", None)
            if fn is None:
                raise MaterializationError("pylmgc90.pre has no depositInBox3D")
            lx = float(p.get("lx", 1.0))
            ly = float(p.get("ly", 1.0))
            lz = float(p.get("lz", 1.0))
            try:
                result = fn(radii_in, lx, ly, lz)
            except TypeError:
                result = fn(radii_in, [0.0, 0.0, 0.0], [lx, ly, lz])
            return _parse_result(result, radii_in, dim=3)

        if ctype == "disk2d":
            fn = getattr(pre, "depositInDisk2D", None) or getattr(pre, "depositInDrum2D", None)
            if fn is None:
                raise MaterializationError(f"no deposit for {config.container_type}")
            r = float(p.get("r", 1.0))
            try:
                result = fn(radii_in, r)
            except TypeError:
                result = fn(radii_in, r=r)
            return _parse_result(result, radii_in, dim=2)

        if ctype == "drum2d":
            fn = getattr(pre, "depositInDrum2D", None) or getattr(pre, "depositInDisk2D", None)
            if fn is None:
                raise MaterializationError(f"no deposit for {config.container_type}")
            r = float(p.get("r", 1.0))
            try:
                result = fn(radii_in, r)
            except TypeError:
                result = fn(radii_in, radius=r)
            return _parse_result(result, radii_in, dim=2)

        if ctype in ("couette2d", "couette"):
            # Try common pylmgc names; fall back to core NumpyGranulo via caller if missing
            fn = (
                getattr(pre, "depositInCouette2D", None)
                or getattr(pre, "depositIn2DCouette", None)
                or getattr(pre, "depositInCouette", None)
            )
            if fn is None:
                raise MaterializationError(
                    "pylmgc90.pre has no depositInCouette2D "
                    "(use core NumpyGranulo fallback)"
                )
            rint = float(p.get("rint", 1.0))
            rext = float(p.get("rext", 2.0))
            try:
                result = fn(radii_in, rint, rext)
            except TypeError:
                try:
                    result = fn(radii_in, r_int=rint, r_ext=rext)
                except TypeError:
                    result = fn(radii_in, [rint, rext])
            return _parse_result(result, radii_in, dim=2)


        if ctype in ("sphere3d", "depositinsphere3d", "sphere"):
            fn = getattr(pre, "depositInSphere3D", None)
            if fn is None:
                raise MaterializationError("pylmgc90.pre has no depositInSphere3D")
            R = float(p.get("r", p.get("R", 1.0)))
            try:
                result = fn(radii_in, R, [0.0, 0.0, 0.0])
            except TypeError:
                try:
                    result = fn(radii_in, R)
                except TypeError:
                    result = fn(radii_in, radius=R)
            return _parse_result(result, radii_in, dim=3)

        if ctype in ("cylinder3d", "depositincylinder3d", "cylinder"):
            fn = getattr(pre, "depositInCylinder3D", None)
            if fn is None:
                raise MaterializationError("pylmgc90.pre has no depositInCylinder3D")
            R = float(p.get("R", p.get("r", 7.5)))
            lz = float(p.get("lz", 10.0))
            try:
                result = fn(radii_in, R, lz, seed=seed)
            except TypeError:
                try:
                    result = fn(radii_in, R, lz)
                except TypeError:
                    result = fn(radii_in, radius=R, height=lz)
            return _parse_result(result, radii_in, dim=3)

        raise MaterializationError(
            f"unknown granulo container_type: {config.container_type!r}"
        )
    except MaterializationError:
        raise
    except Exception as exc:
        raise MaterializationError(
            f"deposit failed ({config.container_type}): {exc}"
        ) from exc


def _parse_result(result: Any, radii_in: np.ndarray, *, dim: int) -> tuple[np.ndarray, np.ndarray]:
    if result is None:
        raise MaterializationError("deposit returned None")
    if not isinstance(result, (tuple, list)):
        raise MaterializationError(f"unexpected deposit return type {type(result)}")
    if len(result) == 3:
        nb_laid, coors, radii_out = result
        nb = int(nb_laid)
        centers = _normalize_coords(coors, nb, dim)
        radii = _safe_copy(radii_out)[: len(centers)]
        if radii.size != len(centers):
            radii = _safe_copy(radii_in)[: len(centers)]
        return centers, radii
    if len(result) == 2:
        coors, radii_out = result
        centers = _normalize_coords(coors, -1, dim)
        radii = _safe_copy(radii_out)[: len(centers)]
        return centers, radii
    raise MaterializationError(f"deposit returned {len(result)} values, expected 2 or 3")
