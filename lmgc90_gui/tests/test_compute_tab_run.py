from __future__ import annotations

import os
from pathlib import Path
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QEventLoop, QObject, QThread, QTimer, pyqtSlot
from PyQt6.QtWidgets import QApplication, QMessageBox

from lmgc90_core import pre
from lmgc90_gui import ProjectController
from lmgc90_gui.views.tabs.compute_tab import create_compute_tab
from lmgc90_gui.workers.compute_worker import create_compute_worker


def _create_integration_tab(work, monkeypatch):
    app = QApplication.instance() or QApplication([])
    controller = ProjectController()
    controller.new_project("compute-integration", dimension=2)
    controller.add(pre.material(name="STEEL", materialType="RIGID", density=7800))
    controller.add(pre.model(
        name="rigid", physics="MECAx", element="Rxx2D", dimension=2,
    ))
    controller.add(pre.rigidDisk(
        r=0.1, center=[0.0, 0.0], model="rigid", material="STEEL",
    ))
    controller.prefs.confirm_run = False
    controller.prefs.auto_write_datbox = False
    controller.prefs.python_executable = sys.executable
    monkeypatch.setattr(
        controller, "save_preferences", lambda: work / "preferences.json",
    )
    tab = create_compute_tab()
    tab.bind_controller(controller)
    tab.work_edit.setText(str(work))
    return app, controller, tab


def _wait_for_run_completion(app, tab, timeout_ms=10_000):
    loop = QEventLoop()
    poll = QTimer()
    poll.setInterval(10)
    poll.timeout.connect(lambda: loop.quit() if not tab._run_active else None)
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)
    poll.start()
    timeout.start(timeout_ms)
    loop.exec()
    poll.stop()
    timeout.stop()
    app.processEvents()
    return not tab._run_active


def _install_prepare_stub(tab, work, calls):
    def prepare(*, silent=False):
        calls.append(silent)
        command = work / "command.py"
        command.write_text(f"# fresh {len(calls)}\n", encoding="utf-8")
        tab._last_prepare_paths = {"command": str(command)}
        return True

    tab._prepare = prepare


def test_loading_rigid_project_clears_stale_deformable_compute_options():
    app = QApplication.instance() or QApplication([])
    controller = ProjectController()
    tab = create_compute_tab()
    tab.bind_controller(controller)

    tab._chipy_params.update({
        "deformable": True,
        "use_mecaMAILx": True,
        "use_therMAILx": True,
        "use_RBDY2": True,
        "use_RBDY3": False,
        "use_DKDKx": True,
        "use_SPSPx": False,
    })

    controller.new_project("sphere_stack", dimension=3)

    assert not any(
        key in tab._chipy_params
        for key in (
            "deformable", "use_mecaMAILx", "use_therMAILx",
            "use_RBDY2", "use_RBDY3", "use_DKDKx", "use_SPSPx",
        )
    )

    from lmgc90_core.compute_script import generate_command_script

    script = generate_command_script(controller.project, tab.get_parameters())
    assert "chipy.ReadDatbox(deformable=False)" in script
    assert "chipy.mecaMAILx_ComputeFext()" not in script

    tab.deleteLater()
    app.processEvents()


def test_compute_tab_infers_deformable_read_mode_from_project_mesh():
    app = QApplication.instance() or QApplication([])
    controller = ProjectController()
    controller.new_project("deformable-2d", dimension=2)
    controller.add(pre.material(
        name="ELAS1", materialType="ELAS", density=1000,
        young=1e6, nu=0.25,
    ))
    controller.add(pre.model(
        name="mesh", physics="MECAx", element="T3xxx", dimension=2,
    ))
    controller.add(pre.meshed_rectangle(
        lx=1.0, ly=1.0, nx=2, ny=2, center=[0.0, 0.0],
        model="mesh", material="ELAS1",
    ))

    tab = create_compute_tab()
    tab.bind_controller(controller)

    from lmgc90_core.compute_script import generate_command_script

    script = generate_command_script(controller.project, tab.get_parameters())
    assert "chipy.ReadDatbox(deformable=True)" in script
    assert "deformable" not in tab.get_parameters()
    assert not hasattr(tab, "deformable_check")

    tab.deleteLater()
    app.processEvents()


def test_sphere_stack_infers_3d_routines_without_opening_chipy_dialog():
    app = QApplication.instance() or QApplication([])
    controller = ProjectController()
    tab = create_compute_tab()
    tab.bind_controller(controller)
    tab._chipy_params.update({
        "use_RBDY2": True,
        "use_RBDY3": False,
        "use_DKDKx": True,
        "use_SPSPx": False,
    })

    from lmgc90_core.scenes.demos import sphere_stack
    controller.new_project("sphere_stack", dimension=3)
    controller.apply_scene(sphere_stack)

    from lmgc90_core.compute_script import generate_command_script

    script = generate_command_script(controller.project, tab.get_parameters())
    assert "COMPUTE Fext/Fint - RBDY3" in script
    assert "COMPUTE Fext/Fint - RBDY2" not in script
    assert "chipy.DKDKx_SelectProxTactors()" not in script

    tab.deleteLater()
    app.processEvents()


def test_chipy_auto_detection_unchecks_mailx_for_rigid_project():
    app = QApplication.instance() or QApplication([])
    controller = ProjectController()
    controller.new_project("rigid-2d", dimension=2)
    controller.add(pre.material(name="STEEL", materialType="RIGID", density=7800))
    controller.add(pre.model(
        name="rigid", physics="MECAx", element="Rxx2D", dimension=2,
    ))
    controller.add(pre.rigidDisk(
        r=0.1, center=[0.0, 0.0], model="rigid", material="STEEL",
    ))

    from lmgc90_gui.dialogs.chipy_routines_dialog import ChipyRoutinesDialog

    dialog = ChipyRoutinesDialog(
        current_params={"deformable": True, "use_mecaMAILx": True},
        controller=controller,
    )

    assert not dialog._cb_deformable.isChecked()
    assert not dialog._cb_mecaMAILx.isChecked()
    assert not dialog.get_params()["use_mecaMAILx"]
    assert "disable_log" not in dialog.get_params()

    dialog.deleteLater()
    app.processEvents()


def test_chipy_dialog_updates_routines_without_compute_deformable_checkbox(monkeypatch):
    app = QApplication.instance() or QApplication([])
    controller = ProjectController()
    tab = create_compute_tab()
    tab.bind_controller(controller)
    tab.disable_log_check.setChecked(False)

    class Dialog:
        def __init__(self, **_kwargs):
            pass

        def exec(self):
            return 1

        def get_params(self):
            return {"deformable": False}

    monkeypatch.setattr(
        "lmgc90_gui.dialogs.chipy_routines_dialog.ChipyRoutinesDialog",
        Dialog,
    )
    tab._open_chipy_dialog()

    assert tab._chipy_params["deformable"] is False
    assert not hasattr(tab, "deformable_check")
    assert controller.prefs.chipy_options["disable_log"] is False

    tab.deleteLater()
    app.processEvents()


def test_disable_log_is_saved_from_compute_tab_only(monkeypatch):
    app = QApplication.instance() or QApplication([])
    controller = ProjectController()
    tab = create_compute_tab()
    tab.bind_controller(controller)
    tab.disable_log_check.setChecked(False)
    monkeypatch.setattr(controller, "save_preferences", lambda: None)

    tab._save_to_prefs()

    assert controller.prefs.chipy_options["disable_log"] is False
    assert not hasattr(tab, "deformable_check")

    tab.deleteLater()
    app.processEvents()


def test_run_refuses_to_start_without_datbox(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    controller = ProjectController()
    controller.prefs.confirm_run = False
    work = tmp_path / "run"
    work.mkdir()
    (work / "command.py").write_text("pass\n", encoding="utf-8")
    tab = create_compute_tab()
    tab.bind_controller(controller)
    tab.work_edit.setText(str(work))
    prepare_calls = []
    _install_prepare_stub(tab, work, prepare_calls)

    warnings = []
    journal_warnings = []
    workers = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        lambda *args: warnings.append(args),
    )
    monkeypatch.setattr(
        controller.journal, "warning",
        lambda message: journal_warnings.append(message),
    )
    monkeypatch.setattr(
        "lmgc90_gui.workers.compute_worker.create_compute_worker",
        lambda *args, **kwargs: workers.append((args, kwargs)),
    )

    tab._run()

    assert not workers
    assert len(warnings) == 1
    assert "No DATBOX directory found" in warnings[0][2]
    assert "DATBOX missing" in tab.status_lbl.text()
    assert "DATBOX" in journal_warnings[0]
    assert "WARNING" in tab.log_view.toPlainText()
    assert prepare_calls == [True]

    tab.deleteLater()
    app.processEvents()


def test_run_accepts_existing_datbox_and_starts_worker(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    controller = ProjectController()
    controller.prefs.confirm_run = False
    work = tmp_path / "run"
    work.mkdir()
    (work / "command.py").write_text("pass\n", encoding="utf-8")
    (work / "DATBOX").mkdir()
    evolution_file = work / "DATBOX" / "user.evol"
    evolution_file.write_text("user evolution", encoding="utf-8")
    tab = create_compute_tab()
    tab.bind_controller(controller)
    tab.work_edit.setText(str(work))
    prepare_calls = []
    _install_prepare_stub(tab, work, prepare_calls)

    class Signal:
        def connect(self, callback):
            self.callback = callback

    class Worker:
        def __init__(self):
            self.line_out = Signal()
            self.finished = Signal()
            self.failed = Signal()

    class Runner:
        def __init__(self):
            self.worker = Worker()

        def start(self):
            pass

    started = []
    monkeypatch.setattr(
        "lmgc90_gui.workers.compute_worker.create_compute_worker",
        lambda *args, **kwargs: (
            started.append((args, kwargs, (work / "command.py").read_text(encoding="utf-8")))
            or Runner()
        ),
    )

    tab._run()

    assert len(started) == 1
    assert started[0][0][0] == work
    assert started[0][2] == "# fresh 1\n"
    assert prepare_calls == [True]
    assert tab.status_lbl.text() == "Calculating…"

    tab._run()
    assert len(started) == 1
    assert prepare_calls == [True]

    tab._on_compute_finished(0)
    tab._run()
    assert len(started) == 2
    assert started[1][2] == "# fresh 2\n"
    assert prepare_calls == [True, True]
    assert evolution_file.read_text(encoding="utf-8") == "user evolution"
    tab._on_compute_finished(0)

    tab.deleteLater()
    app.processEvents()


def test_run_does_not_start_when_fresh_prepare_fails(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    controller = ProjectController()
    controller.prefs.confirm_run = False
    work = tmp_path / "run"
    work.mkdir()
    (work / "DATBOX").mkdir()
    tab = create_compute_tab()
    tab.bind_controller(controller)
    tab.work_edit.setText(str(work))
    tab._prepare = lambda *, silent=False: False

    workers = []
    monkeypatch.setattr(
        "lmgc90_gui.workers.compute_worker.create_compute_worker",
        lambda *args, **kwargs: workers.append((args, kwargs)),
    )

    tab._run()

    assert not workers
    assert not tab._run_active

    tab.deleteLater()
    app.processEvents()


def test_run_integrates_real_prepare_qt_worker_and_gui_completion(
    tmp_path, monkeypatch,
):
    work = tmp_path / "run"
    work.mkdir()
    datbox = work / "DATBOX"
    datbox.mkdir()
    evolution_file = datbox / "user.evol"
    evolution_file.write_text("user evolution\n", encoding="utf-8")
    app, controller, tab = _create_integration_tab(work, monkeypatch)

    original_emit = controller.emit_chipy_script
    emitted_commands = []

    def emit_controlled_command(path, **params):
        result = original_emit(path, **params)
        emitted_commands.append(Path(path).read_text(encoding="utf-8"))
        Path(path).write_text(
            "import time\n"
            "from pathlib import Path\n"
            "time.sleep(0.15)\n"
            "print('integration worker ran', flush=True)\n"
            "Path('worker.marker').write_text('ok', encoding='utf-8')\n",
            encoding="utf-8",
        )
        return result

    monkeypatch.setattr(controller, "emit_chipy_script", emit_controlled_command)
    real_factory = create_compute_worker
    runners = []

    class ThreadObserver(QObject):
        def __init__(self):
            super().__init__()
            self.lines = []
            self.callbacks_on_gui_thread = []

        @pyqtSlot(str)
        def record_line(self, line):
            self.lines.append(line)
            self.callbacks_on_gui_thread.append(
                QThread.currentThread() == app.thread()
            )

    observer = ThreadObserver()

    def create_worker(*args, **kwargs):
        runner = real_factory(*args, **kwargs)
        runner.worker.line_out.connect(observer.record_line)
        runners.append(runner)
        return runner

    monkeypatch.setattr(
        "lmgc90_gui.workers.compute_worker.create_compute_worker",
        create_worker,
    )
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: None)

    tab.btn_run.click()

    assert tab._run_active
    assert not tab.btn_run.isEnabled()
    assert tab.btn_stop.isEnabled()
    assert len(runners) == 1
    assert "chipy.Initialize" in emitted_commands[0]
    assert (work / "pre.py").is_file()
    assert "rigidDisk" in (work / "pre.py").read_text(encoding="utf-8")
    assert tab._last_prepare_paths["command"] == str(work / "command.py")
    assert _wait_for_run_completion(app, tab)

    runner = runners[0]
    assert runner.thread.wait(5_000)
    assert tab.status_lbl.text() == "Finished (rc=0)"
    assert not tab._run_active
    assert tab.btn_run.isEnabled()
    assert not tab.btn_stop.isEnabled()
    assert "integration worker ran" in tab.log_view.toPlainText()
    assert observer.lines == ["integration worker ran"]
    assert observer.callbacks_on_gui_thread == [True]
    assert (work / "worker.marker").read_text(encoding="utf-8") == "ok"
    assert evolution_file.read_text(encoding="utf-8") == "user evolution\n"

    tab.deleteLater()
    app.processEvents()


def test_run_integration_prepares_scripts_but_refuses_missing_datbox(
    tmp_path, monkeypatch,
):
    work = tmp_path / "run"
    work.mkdir()
    app, _controller, tab = _create_integration_tab(work, monkeypatch)
    warnings = []
    worker_starts = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        lambda *args: warnings.append(args),
    )
    monkeypatch.setattr(
        "lmgc90_gui.workers.compute_worker.create_compute_worker",
        lambda *args, **kwargs: worker_starts.append((args, kwargs)),
    )

    tab.btn_run.click()

    assert (work / "pre.py").is_file()
    assert (work / "command.py").is_file()
    assert not (work / "DATBOX").exists()
    assert len(warnings) == 1
    assert "No DATBOX directory found" in warnings[0][2]
    assert not worker_starts
    assert not tab._run_active
    assert tab.status_lbl.text() == "DATBOX missing."

    tab.deleteLater()
    app.processEvents()
