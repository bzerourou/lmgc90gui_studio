"""FactoryTab — open FactoryWizard and list configured factories."""
from __future__ import annotations

import ast
from typing import Any

from .base_tab import BaseTab


def _parse_factories(value: Any) -> list[dict]:
    if isinstance(value, str):
        value = ast.literal_eval(value)
    if value is None:
        return []
    if isinstance(value, dict):
        return [value]
    if not isinstance(value, (list, tuple)):
        return []
    return [item for item in value if isinstance(item, dict)]


def create_factory_tab(parent=None):
    from PyQt6.QtWidgets import (
        QLabel, QListWidget, QMessageBox, QPushButton, QHBoxLayout,
        QVBoxLayout, QWidget,
    )

    class FactoryTab(QWidget, BaseTab):
        def __init__(self, parent=None):
            super().__init__(parent)
            layout = QVBoxLayout(self)
            layout.addWidget(QLabel(
                "<b>Factories</b><br/>"
                "Create a granulo population, hide it at the start, then "
                "reveal waves of bodies at selected calculation steps."
            ))
            self.list_widget = QListWidget()
            layout.addWidget(self.list_widget)
            row = QHBoxLayout()
            self.new_btn = QPushButton("New factory…")
            self.del_btn = QPushButton("Delete")
            row.addWidget(self.new_btn, 1)
            row.addWidget(self.del_btn, 1)
            layout.addLayout(row)
            self.detail = QLabel("No factory.")
            self.detail.setWordWrap(True)
            layout.addWidget(self.detail)
            layout.addStretch()
            self.new_btn.clicked.connect(self._open_wizard)
            self.del_btn.clicked.connect(self._delete)
            self.list_widget.currentRowChanged.connect(self._select)

        def bind_controller(self, controller) -> None:
            super().bind_controller(controller)
            self.refresh()

        def on_state_changed(self) -> None:
            self.refresh()

        def refresh(self) -> None:
            self.list_widget.clear()
            if self.controller is None:
                return
            factories = _parse_factories(
                self.controller.project.dynamic_vars.get("factories")
            )
            for factory in factories:
                status = "active" if factory.get("enabled", True) else "disabled"
                self.list_widget.addItem(
                    f"{factory.get('name', 'factory')} — {status} — "
                    f"{len(factory.get('waves', []))} wave(s)"
                )
            if factories:
                self.list_widget.setCurrentRow(0)
            else:
                self.detail.setText("No factory.")

        def _open_wizard(self) -> None:
            if self.controller is None:
                return
            try:
                from ...dialogs.factory_wizard import create_factory_wizard
                create_factory_wizard(self.controller, self).exec()
            except Exception as exc:
                QMessageBox.critical(self, "FactoryWizard", str(exc))
                self.controller.journal.exception("open FactoryWizard", exc)

        def _select(self, row: int) -> None:
            if self.controller is None or row < 0:
                return
            factories = _parse_factories(
                self.controller.project.dynamic_vars.get("factories")
            )
            if row >= len(factories):
                return
            factory = factories[row]
            waves = factory.get("waves", [])
            self.detail.setText(
                f"<b>{factory.get('name', 'factory')}</b><br>"
                f"Population: {factory.get('population_id', '?')}<br>"
                f"Waves: {len(waves)}<br>"
                f"First wave: step "
                f"{waves[0].get('start_step', '?') if waves else '?'}"
            )

        def _delete(self) -> None:
            if self.controller is None:
                return
            row = self.list_widget.currentRow()
            factories = _parse_factories(
                self.controller.project.dynamic_vars.get("factories")
            )
            if row < 0 or row >= len(factories):
                QMessageBox.information(self, "Factory", "Select a factory.")
                return
            factory = factories[row]
            name = factory.get("name", "factory")
            reply = QMessageBox.question(
                self, "Delete factory",
                f"Delete factory {name!r} and its population?",
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            population_id = factory.get("population_id")
            if population_id:
                self.controller.remove_population(population_id)
            factories.pop(row)
            self.controller.set_dynamic_var("factories", repr(factories))
            self.refresh()

    return FactoryTab(parent)
