from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtWidgets import QApplication, QMessageBox

from lmgc90_gui import ProjectController
from lmgc90_gui.views.tabs.compute_tab import create_compute_tab


def _install_prepare_stub(tab, work, calls):
    def prepare(*, silent=False):
        calls.append(silent)
        command = work / "command.py"
        command.write_text(f"# fresh {len(calls)}\n", encoding="utf-8")
        tab._last_prepare_paths = {"command": str(command)}
        return True

    tab._prepare = prepare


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
