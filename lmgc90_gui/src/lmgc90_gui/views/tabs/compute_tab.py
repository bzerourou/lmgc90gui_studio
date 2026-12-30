"""ComputeTab — configuration + pilotage du calcul chipy.

Paramètres temporels / solveur / I/O, détection auto depuis le modèle
(dimension, déformables, résumés lois/visibilité), préparation DATBOX + run.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from lmgc90_core import CHIPY_DEFAULTS

from .base_tab import BaseTab


_DEFORMABLE_ROUTINE_KEYS = (
    "deformable",
    "use_mecaMAILx",
    "use_therMAILx",
    "use_poroMAILx",
    "use_multiMAILx",
)


def _project_routine_keys() -> tuple[str, ...]:
    from lmgc90_core.chipy_rules import DETECTORS_2D, DETECTORS_3D

    return (
        "use_RBDY2",
        "use_RBDY3",
        *_DEFORMABLE_ROUTINE_KEYS,
        "use_DKMECAx",
        "use_ALpMECAx",
        "use_SPMECAx",
        "use_PT2Dx",
        "use_PT3Dx",
        *(f"use_{name}" for name in (*DETECTORS_2D, *DETECTORS_3D)),
    )


def create_compute_tab(parent=None):
    from PyQt6.QtCore import Qt, pyqtSlot
    from PyQt6.QtWidgets import (
        QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox,
        QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
        QScrollArea, QTextEdit, QVBoxLayout, QWidget,
    )

    class ComputeTab(QWidget, BaseTab):
        def __init__(self, parent=None):
            super().__init__(parent)
            self._runner = None
            self._log_dialog = None
            self._last_prepare_paths = {}
            self._run_active = False

            root = QVBoxLayout(self)
            root.setContentsMargins(4, 4, 4, 4)

            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            body = QWidget()
            layout = QVBoxLayout(body)

            layout.addWidget(QLabel("<h2>⚙️ Compute configuration</h2>"))

            # ── Model summary ─────────────────────────────────────────
            self.model_lbl = QLabel("Model : —")
            self.model_lbl.setWordWrap(True)
            self.model_lbl.setStyleSheet(
                "background:#1a2332;color:#cde;padding:8px;border-radius:6px;"
            )
            layout.addWidget(self.model_lbl)

            # ── Time ──────────────────────────────────────────────────
            time_g = QGroupBox("⏱️ Time / integration")
            tf = QFormLayout(time_g)
            self.dt_input = QLineEdit(str(CHIPY_DEFAULTS["dt"]))
            self.nb_steps_input = QLineEdit(str(CHIPY_DEFAULTS["nb_steps"]))
            self.theta_input = QLineEdit(str(CHIPY_DEFAULTS["theta"]))
            tf.addRow("Time step (dt)", self.dt_input)
            tf.addRow("Number of iterations", self.nb_steps_input)
            tf.addRow("Integration parameter", self.theta_input)
            layout.addWidget(time_g)

            # ── Solver ────────────────────────────────────────────────
            sol_g = QGroupBox("🔧 Contact solver")
            sf = QFormLayout(sol_g)
            self.tol_input = QLineEdit(str(CHIPY_DEFAULTS["tol"]))
            self.relax_input = QLineEdit(str(CHIPY_DEFAULTS["relax"]))
            self.norm_combo = QComboBox()
            self.norm_combo.addItems(["Quad ", "QM   ", "Maxm "])
            self.norm_combo.setCurrentText(str(CHIPY_DEFAULTS["norm"]))
            self.gs_it1_input = QLineEdit(str(CHIPY_DEFAULTS["gs_it1"]))
            self.gs_it2_input = QLineEdit(str(CHIPY_DEFAULTS["gs_it2"]))
            self.solver_combo = QComboBox()
            self.solver_combo.addItems([
                "Stored_Delassus_Loops         ",
                "Exchange_Local_Global         ",
                "Conjugate_Gradient            ",
            ])
            self.solver_combo.setCurrentText(str(CHIPY_DEFAULTS["solver_type"]))
            sf.addRow("Tolerance", self.tol_input)
            sf.addRow("Relaxation", self.relax_input)
            sf.addRow("Norm", self.norm_combo)
            sf.addRow("GS1 iterations", self.gs_it1_input)
            sf.addRow("GS2 iterations", self.gs_it2_input)
            sf.addRow("Solver type", self.solver_combo)
            layout.addWidget(sol_g)

            # ── I/O ───────────────────────────────────────────────────
            io_g = QGroupBox("💾 Outputs")
            iof = QFormLayout(io_g)
            self.freq_write_input = QLineEdit(str(CHIPY_DEFAULTS["freq_write"]))
            self.freq_display_input = QLineEdit(str(CHIPY_DEFAULTS["freq_display"]))
            for field in (
                self.dt_input, self.nb_steps_input, self.theta_input, self.tol_input,
                self.relax_input, self.gs_it1_input, self.gs_it2_input,
                self.freq_write_input, self.freq_display_input,
            ):
                field.setPlaceholderText("nombre ou expression")
                self.mark_expr_field(field)
            iof.addRow(QLabel(
                "The numeric fields accept project variables and expressions."
            ))
            self.disable_log_check = QCheckBox("Disable chipy log messages")
            self.disable_log_check.setChecked(bool(CHIPY_DEFAULTS["disable_log"]))
            iof.addRow("Frequency WriteOut", self.freq_write_input)
            iof.addRow("Frequency Display", self.freq_display_input)
            iof.addRow(self.disable_log_check)
            layout.addWidget(io_g)

            # ── Chipy routines (legacy dialog) ─────────────────────────
            chipy_g = QGroupBox("🔧 Chipy routines (model, contactors, extraction, control)")
            chipy_l = QHBoxLayout(chipy_g)
            self._chipy_params: dict = {}
            self.btn_chipy = QPushButton("Chipy routines config…")
            self.btn_chipy.setToolTip(
                "Open the multi-tab dialog: Model, Routines, Extraction, Control, Inspectors."
            )
            self.btn_chipy.clicked.connect(self._open_chipy_dialog)
            self._chipy_summary = QLabel("<i>default — click to configure</i>")
            self._chipy_summary.setWordWrap(True)
            chipy_l.addWidget(self.btn_chipy)
            chipy_l.addWidget(self._chipy_summary, stretch=1)
            layout.addWidget(chipy_g)

            # ── Work dir ──────────────────────────────────────────────
            work_g = QGroupBox("📁 Work directory")
            wl = QHBoxLayout(work_g)
            self.work_edit = QLineEdit()
            self.work_edit.setPlaceholderText("Directory containing DATBOX / command.py")
            btn_browse = QPushButton("Browse…")
            btn_browse.clicked.connect(self._browse_work)
            wl.addWidget(self.work_edit, stretch=1)
            wl.addWidget(btn_browse)
            layout.addWidget(work_g)

            # ── Actions ───────────────────────────────────────────────
            act = QHBoxLayout()
            self.btn_from_prefs = QPushButton("📥 Load preferences")
            self.btn_to_prefs = QPushButton("💾 Save → preferences")
            self.btn_prepare = QPushButton("📦 Prepare DATBOX / scripts")
            self.btn_run = QPushButton("▶️ Run calculation (F5)")
            self.btn_stop = QPushButton("⏹️ Stop")
            self.btn_stop.setEnabled(False)
            for b, slot in (
                (self.btn_from_prefs, self._load_from_prefs),
                (self.btn_to_prefs, self._save_to_prefs),
                (self.btn_prepare, lambda: self._prepare()),
                (self.btn_run, self._run),
                (self.btn_stop, self._stop),
            ):
                b.clicked.connect(slot)
                act.addWidget(b)
            layout.addLayout(act)

            self.status_lbl = QLabel("Ready.")
            self.status_lbl.setStyleSheet("color:#8cf;")
            layout.addWidget(self.status_lbl)

            self.log_view = QTextEdit()
            self.log_view.setReadOnly(True)
            self.log_view.setMinimumHeight(160)
            self.log_view.setPlaceholderText("Calculation log…")
            layout.addWidget(self.log_view, stretch=1)

            scroll.setWidget(body)
            root.addWidget(scroll)

        # ------------------------------------------------------------------ model-driven defaults
        def on_state_changed(self) -> None:
            self._refresh_model_summary()

        def _refresh_model_summary(self) -> None:
            if self.controller is None:
                self.model_lbl.setText("Model : (no project)")
                return
            p = self.controller.project
            dim = int(p.dimension)
            n_av = len(p.avatars)
            n_pop = sum(len(x) for x in p.populations)
            n_law = len(p.laws)
            n_see = len(p.visibility)
            n_dof = len(p.operations)
            types = {}
            has_mesh = False
            from lmgc90_core.types import AvatarType
            for av in p.avatars:
                t = av.avatar_type.value
                types[t] = types.get(t, 0) + 1
                if av.avatar_type == AvatarType.MESH_DEFORMABLE:
                    has_mesh = True
            rbdy = "RBDY2" if dim == 2 else "RBDY3"
            type_s = ", ".join(f"{k}×{v}" for k, v in sorted(types.items())[:8])
            self.model_lbl.setText(
                f"<b>Project</b> {p.name!r} — <b>{dim}D</b> — bodies {rbdy}<br>"
                f"Avatars AoS: {n_av} — Populations SoA: {n_pop} particles<br>"
                f"Contact laws: {n_law} — See tables: {n_see} — DOF ops: {n_dof}<br>"
                f"Types: {type_s or '—'}<br>"
                f"Deformable detected: {'yes' if has_mesh else 'no'}"
            )
            # work dir from prefs
            if self.controller.prefs.work_directory and not self.work_edit.text().strip():
                self.work_edit.setText(self.controller.prefs.work_directory)

        def bind_controller(self, controller) -> None:
            super().bind_controller(controller)
            controller.project_loaded.connect(self._on_project_loaded)
            self._load_from_prefs()
            self._sync_deformable_options()
            self._refresh_model_summary()

        def _sync_deformable_options(self) -> None:
            if self.controller is None:
                return
            for key in _project_routine_keys():
                self._chipy_params.pop(key, None)
            self._update_chipy_summary()

        def _on_project_loaded(self) -> None:
            self._sync_deformable_options()
            self._refresh_model_summary()

        # ------------------------------------------------------------------ params I/O
        def get_parameters(self) -> dict[str, Any]:
            dim = 2
            if self.controller is not None:
                dim = int(self.controller.project.dimension)
            defaults = CHIPY_DEFAULTS
            base = {
                "dt": self.eval_float(self.dt_input.text(), defaults["dt"], "dt"),
                "nb_steps": self.eval_int(
                    self.nb_steps_input.text(), defaults["nb_steps"], "nb_steps"
                ),
                "theta": self.eval_float(self.theta_input.text(), defaults["theta"], "theta"),
                "tol": self.eval_float(self.tol_input.text(), defaults["tol"], "tol"),
                "relax": self.eval_float(self.relax_input.text(), defaults["relax"], "relax"),
                "norm": self.norm_combo.currentText(),
                "gs_it1": self.eval_int(
                    self.gs_it1_input.text(), defaults["gs_it1"], "gs_it1"
                ),
                "gs_it2": self.eval_int(
                    self.gs_it2_input.text(), defaults["gs_it2"], "gs_it2"
                ),
                "solver_type": self.solver_combo.currentText(),
                "freq_write": self.eval_int(
                    self.freq_write_input.text(), defaults["freq_write"], "freq_write"
                ),
                "freq_display": self.eval_int(
                    self.freq_display_input.text(), defaults["freq_display"], "freq_display"
                ),
                "disable_log": self.disable_log_check.isChecked(),
                "dimension": dim,
            }
            # overlay full chipy routines dialog params
            base.update(getattr(self, "_chipy_params", {}) or {})
            # form fields win for the classic solver/time keys
            base.update({
                "dt": self.eval_float(self.dt_input.text(), defaults["dt"], "dt"),
                "nb_steps": self.eval_int(
                    self.nb_steps_input.text(), defaults["nb_steps"], "nb_steps"
                ),
                "theta": self.eval_float(self.theta_input.text(), defaults["theta"], "theta"),
                "tol": self.eval_float(self.tol_input.text(), defaults["tol"], "tol"),
                "relax": self.eval_float(self.relax_input.text(), defaults["relax"], "relax"),
                "norm": self.norm_combo.currentText(),
                "gs_it1": self.eval_int(
                    self.gs_it1_input.text(), defaults["gs_it1"], "gs_it1"
                ),
                "gs_it2": self.eval_int(
                    self.gs_it2_input.text(), defaults["gs_it2"], "gs_it2"
                ),
                "solver_type": self.solver_combo.currentText(),
                "freq_write": self.eval_int(
                    self.freq_write_input.text(), defaults["freq_write"], "freq_write"
                ),
                "freq_display": self.eval_int(
                    self.freq_display_input.text(), defaults["freq_display"], "freq_display"
                ),
                "disable_log": self.disable_log_check.isChecked(),
                "dimension": dim,
            })
            return base

        def _apply_params_to_form(self, d: dict[str, Any]) -> None:
            def _s(key, widget, cast=str):
                if key in d and d[key] is not None:
                    widget.setText(str(d[key]))

            _s("dt", self.dt_input)
            _s("nb_steps", self.nb_steps_input)
            _s("theta", self.theta_input)
            _s("tol", self.tol_input)
            _s("relax", self.relax_input)
            _s("gs_it1", self.gs_it1_input)
            _s("gs_it2", self.gs_it2_input)
            _s("freq_write", self.freq_write_input)
            _s("freq_display", self.freq_display_input)
            if "norm" in d:
                i = self.norm_combo.findText(str(d["norm"]))
                if i >= 0:
                    self.norm_combo.setCurrentIndex(i)
            if "solver_type" in d:
                i = self.solver_combo.findText(str(d["solver_type"]))
                if i < 0:
                    # try strip match
                    for j in range(self.solver_combo.count()):
                        if self.solver_combo.itemText(j).strip() == str(d["solver_type"]).strip():
                            i = j
                            break
                if i >= 0:
                    self.solver_combo.setCurrentIndex(i)
            if "disable_log" in d:
                self.disable_log_check.setChecked(bool(d["disable_log"]))

        def _load_from_prefs(self) -> None:
            if self.controller is None:
                return
            pr = self.controller.prefs
            self._chipy_params = dict(pr.chipy_options or {})
            self._apply_params_to_form(pr.chipy_params())
            self._update_chipy_summary()
            if pr.work_directory:
                self.work_edit.setText(pr.work_directory)
            self.status_lbl.setText("Parameters loaded from preferences.")

        def _save_to_prefs(self) -> None:
            if self.controller is None:
                return
            try:
                p = self.get_parameters()
            except Exception as e:
                QMessageBox.warning(self, "Compute", f"Invalid parameters : {e}")
                return
            pr = self.controller.prefs
            pr.dt = p["dt"]
            pr.nb_steps = p["nb_steps"]
            pr.theta = p["theta"]
            pr.tol = p["tol"]
            pr.relax = p["relax"]
            pr.gs_it1 = p["gs_it1"]
            pr.gs_it2 = p["gs_it2"]
            pr.freq_write = p["freq_write"]
            pr.freq_display = p["freq_display"]
            pr.solver_type = p["solver_type"]
            if hasattr(pr, "norm"):
                pr.norm = p["norm"]
            _compute_keys = {
                "dt", "nb_steps", "theta", "tol", "relax", "norm",
                "gs_it1", "gs_it2", "solver_type", "freq_write",
                "freq_display", "dimension",
            }
            pr.chipy_options = {
                key: value for key, value in p.items()
                if key not in _compute_keys and key != "deformable"
            }
            pr.work_directory = self.work_edit.text().strip()
            try:
                self.controller.save_preferences()
                self.status_lbl.setText("Preferences saved.")
            except Exception as e:
                QMessageBox.warning(self, "Compute", str(e))

        def _browse_work(self) -> None:
            start = self.work_edit.text().strip() or str(Path.cwd())
            path = QFileDialog.getExistingDirectory(self, "Calculation Directory", start)
            if path:
                self.work_edit.setText(path)

        def _work_dir(self) -> Optional[Path]:
            text = self.work_edit.text().strip()
            if text:
                return Path(text)
            path = QFileDialog.getExistingDirectory(
                self, "Choose Calculation Directory", str(Path.cwd())
            )
            if not path:
                return None
            self.work_edit.setText(path)
            return Path(path)

        # ------------------------------------------------------------------ prepare / run
        def _prepare(self, silent: bool = False) -> bool:
            if self.controller is None:
                return False
            work = self._work_dir()
            if work is None:
                return False
            try:
                params = self.get_parameters()
            except Exception as e:
                message = f"Invalid parameters : {e}"
                self.status_lbl.setText("Failed to prepare.")
                self.log_view.append(message)
                self.controller.journal.warning(message)
                if not silent:
                    QMessageBox.warning(self, "Compute", message)
                return False
            # push into prefs so prepare_run_directory / workers see them
            self._save_to_prefs()
            self.status_lbl.setText("Preparing…")
            self.log_view.append(f"→ prepare {work}")
            try:
                # write scripts with explicit chipy params
                work.mkdir(parents=True, exist_ok=True)
                pre_path = work / "pre.py"
                self.controller.emit_pre_script(pre_path)
                cmd_path = work / "command.py"
                self.controller.emit_chipy_script(cmd_path, **params)
                paths = {"pre": str(pre_path), "command": str(cmd_path)}
                pkl_path = work / "body_collection.pkl"
                self.controller.write_factory_body_collection(pkl_path)
                paths["factory_body_collection"] = str(pkl_path)
                if self.controller.prefs.auto_write_datbox and self.controller.pylmgc_available():
                    self.controller.materialize(force=True)
                    db = self.controller.write_datbox(work / "DATBOX")
                    paths["datbox"] = str(db)
                self._last_prepare_paths = paths
                self.log_view.append("Written:\n  " + "\n  ".join(f"{k}: {v}" for k, v in paths.items()))
                self.status_lbl.setText("Scripts / DATBOX ready.")
                if not silent:
                    QMessageBox.information(
                        self, "Prepare",
                        "Written:\n" + "\n".join(f"  {k}: {v}" for k, v in paths.items()),
                    )
                return True
            except Exception as exc:
                self.controller.journal.exception("compute prepare", exc)
                self.status_lbl.setText("Failed to prepare.")
                message = f"Preparation failed:\n{exc}"
                self.log_view.append(f"ERROR: {message}")
                self.controller.journal.error(message)
                if not silent:
                    QMessageBox.critical(self, "Prepare", message)
                return False

        def _run(self) -> None:
            if self.controller is None or self._run_active:
                return
            self._run_active = True
            work = self._work_dir()
            if work is None:
                self._run_active = False
                return
            if not self._prepare(silent=True):
                self._run_active = False
                return
            command_path = work / "command.py"
            prepared_command = self._last_prepare_paths.get("command")
            if (
                not prepared_command
                or Path(prepared_command).resolve() != command_path.resolve()
                or not command_path.is_file()
            ):
                message = f"Fresh command.py was not prepared in {work}"
                self.controller.journal.error(message)
                self.log_view.append(f"ERROR: {message}")
                self.status_lbl.setText("Failed to prepare.")
                QMessageBox.critical(self, "Prepare", message)
                self._run_active = False
                return

            datbox = work / "DATBOX"
            if not datbox.is_dir():
                message = (
                    f"No DATBOX directory found in\n{work}\n\n"
                    "Prepare the DATBOX before running the calculation."
                )
                self.controller.journal.warning(message.replace("\n", " "))
                self.log_view.append(f"WARNING: {message}")
                self.status_lbl.setText("DATBOX missing.")
                QMessageBox.warning(self, "Compute", message)
                self._run_active = False
                return

            if self.controller.prefs.confirm_run:
                r = QMessageBox.question(
                    self, "Run Calculation",
                    f"Run in :\n{work}\n\n"
                    f"{self.controller.prefs.python_executable} command.py",
                )
                if r != QMessageBox.StandardButton.Yes:
                    self._run_active = False
                    return

            from ...workers.compute_worker import create_compute_worker

            self.log_view.clear()
            self.log_view.append(f"▶ {self.controller.prefs.python_executable} command.py")
            self.log_view.append(f"  cwd = {work}")
            self.btn_run.setEnabled(False)
            self.btn_stop.setEnabled(True)
            self.status_lbl.setText("Calculating…")

            runner = create_compute_worker(
                work,
                python_executable=self.controller.prefs.python_executable,
            )
            self._runner = runner

            runner.worker.line_out.connect(self._on_compute_line)
            runner.worker.finished.connect(self._on_compute_finished)
            runner.worker.failed.connect(self._on_compute_failed)
            try:
                runner.start()
            except Exception as exc:
                self._run_active = False
                self.btn_run.setEnabled(True)
                self.btn_stop.setEnabled(False)
                self.status_lbl.setText("Failed")
                self.controller.journal.exception("compute start", exc)
                QMessageBox.critical(self, "Compute", str(exc))
                return
            self.controller.journal.info(f"Starting computation in {work}")

        @pyqtSlot(str)
        def _on_compute_line(self, line: str) -> None:
            self.log_view.append(line)
            self.controller.journal.info(line)

        @pyqtSlot(int)
        def _on_compute_finished(self, rc: int) -> None:
            self._run_active = False
            self.btn_run.setEnabled(True)
            self.btn_stop.setEnabled(False)
            self.status_lbl.setText(f"Finished (rc={rc})")
            self.log_view.append(f"— finished rc={rc}")
            self.controller.journal.info(f"Computation finished rc={rc}")

        @pyqtSlot(str)
        def _on_compute_failed(self, msg: str) -> None:
            self._run_active = False
            self.btn_run.setEnabled(True)
            self.btn_stop.setEnabled(False)
            self.status_lbl.setText("Failed")
            self.log_view.append(f"ERROR: {msg}")
            self.controller.journal.error(msg)
            QMessageBox.critical(self, "Compute", msg)

        def _stop(self) -> None:
            if self._runner is not None:
                try:
                    self._runner.worker.stop()
                except Exception:
                    pass
            self.status_lbl.setText("Stop requested…")
            self.btn_stop.setEnabled(False)

        def _open_chipy_dialog(self) -> None:
            from ...dialogs.chipy_routines_dialog import ChipyRoutinesDialog
            current_params = dict(self._chipy_params or {})
            if self.controller is not None:
                current_params.update(self.controller.prefs.chipy_params())
                for key in _project_routine_keys():
                    current_params.pop(key, None)
            dlg = ChipyRoutinesDialog(
                current_params=current_params,
                controller=self.controller,
                parent=self,
            )
            if dlg.exec():
                self._chipy_params = dlg.get_params()
                if self.controller is not None:
                    self.controller.prefs.chipy_options = {
                        **{
                            key: value
                            for key, value in self._chipy_params.items()
                            if key != "deformable"
                        },
                        "disable_log": self.disable_log_check.isChecked(),
                    }
                self._update_chipy_summary()

        def _update_chipy_summary(self) -> None:
            p = self._chipy_params or {}
            parts = []
            if p.get("deformable"):
                parts.append(f"Déformable ({p.get('physics', 'MECAx')})")
            mhyp = p.get("mhyp", 1)
            parts.append(f"mhyp={mhyp}")
            tacts = [t for t in (
                "DKDKx", "DKJCx", "DKKDx", "PLPLx", "CLALp", "ALpALp",
                "SPSPx", "SPCDx", "SPPLx", "CDCDx", "CDPLx", "PRPRx",
                "DKMECAx", "ALpMECAx", "SPMECAx", "PT2Dx", "PT3Dx", "NODES",
            ) if p.get(f"use_{t}")]
            if tacts:
                parts.append("Détecteurs: " + ", ".join(tacts[:5]) + ("…" if len(tacts) > 5 else ""))
            bodies = []
            if p.get("use_RBDY2"):
                bodies.append("RBDY2")
            if p.get("use_RBDY3"):
                bodies.append("RBDY3")
            if bodies:
                parts.append("Corps: " + "+".join(bodies))
            extras = []
            if p.get("use_restart"):
                extras.append("restart")
            if p.get("use_stop_crit"):
                extras.append("stop criterion")
            if p.get("use_multi_step"):
                extras.append("multi-step")
            if extras:
                parts.append(", ".join(extras))
            self._chipy_summary.setText(
                "<b>Routines chipy :</b> " + ("  |  ".join(parts) if parts else "default values")
            )

        def run_computation(self) -> None:
            """Public API for F5 / menu."""
            self._run()

        def prepare_scripts(self) -> None:
            self._prepare()

    return ComputeTab(parent)
