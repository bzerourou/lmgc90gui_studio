"""Lecture des sorties DISPLAY/*.pvd de chipy — PyVista pur, sans pylmgc90."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List

import numpy as np
import pyvista as pv


class DisplaySeries:
    """Un ou plusieurs .pvd (rigides, MAILx...) indexés sur la même frise temporelle.

    L'axe de référence est le .pvd qui a le plus de pas ; les autres sont lus
    au temps le plus proche.
    """

    def __init__(self, display_dir: Path | str):
        d = Path(display_dir)
        files = sorted(d.glob("*.pvd"))
        if not files:
            raise FileNotFoundError(f"Aucun .pvd dans {d}")
        self.readers: Dict[str, pv.PVDReader] = {}
        self.times: Dict[str, np.ndarray] = {}
        for f in files:
            r = pv.PVDReader(str(f))
            t = np.asarray(r.time_values, dtype=float)
            if t.size:
                self.readers[f.stem] = r
                self.times[f.stem] = t
        if not self.readers:
            raise ValueError(f"{d} : .pvd vides (calcul pas encore écrit ?)")
        self.ref = max(self.times, key=lambda k: len(self.times[k]))
        self.directory = d

    @property
    def names(self) -> List[str]:
        return list(self.readers)

    def __len__(self) -> int:
        return len(self.times[self.ref])

    def time(self, i: int) -> float:
        return float(self.times[self.ref][i])

    def frame(self, i: int) -> Dict[str, pv.DataSet]:
        """{nom_pvd: dataset} pour le pas i de l'axe de référence."""
        t = self.time(i)
        out: Dict[str, pv.DataSet] = {}
        for name, r in self.readers.items():
            j = int(np.argmin(np.abs(self.times[name] - t)))
            r.set_active_time_point(j)
            ds = r.read()
            if ds is not None:
                ds = ds.copy(deep=True)
                self._apply_deformable_displacements(ds)
                if isinstance(ds, pv.MultiBlock):
                    ds = ds.combine() if ds.n_blocks else None
            if ds is not None and ds.n_points:
                out[name] = ds
        return out

    @classmethod
    def _apply_deformable_displacements(cls, dataset) -> None:
        if isinstance(dataset, pv.MultiBlock):
            for i in range(dataset.n_blocks):
                block = dataset[i]
                if block is not None:
                    cls._apply_deformable_displacements(block)
            return

        point_data = dataset.point_data
        if "Disp" not in point_data or not any(
            field in point_data for field in ("E", "S")
        ):
            return

        displacement = np.asarray(point_data["Disp"], dtype=float)
        points = np.asarray(dataset.points)
        if (
            displacement.ndim != 2
            or displacement.shape[0] != points.shape[0]
            or displacement.shape[1] not in (2, 3)
        ):
            raise ValueError(
                "MAILx displacement field must have 2 or 3 values per point"
            )
        if not np.isfinite(displacement).all():
            raise ValueError("MAILx displacement field contains non-finite values")

        warped_points = points.copy()
        warped_points[:, :displacement.shape[1]] += displacement
        dataset.points = warped_points

    def reload(self) -> int:
        """Relit les .pvd (calcul en cours). Renvoie le nouveau nombre de pas."""
        fresh = DisplaySeries(self.directory)
        self.__dict__.update(fresh.__dict__)
        return len(self)