"""FactoryWizard — create a particle factory with the current core architecture."""
from __future__ import annotations

import ast
import copy
from typing import Any

from PyQt6.QtWidgets import QDialog

from lmgc90_core import (
    GranuloConfig, Material, MaterialType, Model, Project, generate_command_script,
    emit_pre, pre,
)
from ..utils.safe_eval import (
    validate_gui_identifier,
    validate_literal_dict,
)


def _parse_factories(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, str):
        try:
            value = ast.literal_eval(value)
        except (SyntaxError, ValueError) as exc:
            raise ValueError("factories metadata is invalid") from exc
    if value is None:
        return []
    if isinstance(value, dict):
        return [value]
    if not isinstance(value, (list, tuple)):
        raise ValueError("factories metadata must be a list")
    if not all(isinstance(item, dict) for item in value):
        raise ValueError("each factory metadata entry must be a mapping")
    return [dict(item) for item in value]


def _build_waves(
    particle_count: int,
    *,
    batch_size: int,
    start_step: int,
    interval_steps: int,
) -> list[dict[str, int]]:
    waves = []
    for index, body_start in enumerate(range(0, particle_count, batch_size)):
        body_count = min(batch_size, particle_count - body_start)
        waves.append({
            "start_step": start_step + index * interval_steps,
            "body_start": body_start,
            "body_count": body_count,
        })
    return waves


def _new_button(text: str):
    from PyQt6.QtWidgets import QPushButton

    return QPushButton(text)


class MaterialDialog(QDialog):
    def __init__(self, parent=None):
        from PyQt6.QtWidgets import (
            QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
            QFormLayout, QLineEdit, QMessageBox, QVBoxLayout,
        )

        super().__init__(parent)
        self.setWindowTitle("New material")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit("factory")
        self.name.setMaxLength(5)
        self.density = QDoubleSpinBox()
        self.density.setRange(0.001, 1e8)
        self.density.setDecimals(4)
        self.density.setValue(2500.0)
        self.material_type = QComboBox()
        self.material_type.addItems([item.value for item in MaterialType])
        self.material_type.setCurrentText(MaterialType.RIGID.value)
        self.properties = QLineEdit("{}")
        form.addRow("Name", self.name)
        form.addRow("Density", self.density)
        form.addRow("Type", self.material_type)
        form.addRow("Properties dict", self.properties)
        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._material = None

    def _accept(self):
        from PyQt6.QtWidgets import QMessageBox

        try:
            properties = validate_literal_dict(
                self.properties.text(), field_name="Properties",
            )
            name = validate_gui_identifier(
                self.name.text(),
                field_name="Material name",
                max_length=5,
                allow_digit_start=True,
            )
            self._material = Material(
                name=name,
                material_type=MaterialType(self.material_type.currentText()),
                density=self.density.value(),
                properties=properties,
            )
        except Exception as exc:
            QMessageBox.warning(self, "Material", str(exc))
            return
        self.accept()

    def result(self) -> Material:
        if self._material is None:
            raise RuntimeError("No material was created.")
        return self._material


class ModelDialog(QDialog):
    def __init__(self, parent=None, dimension=2):
        from PyQt6.QtWidgets import (
            QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit,
            QMessageBox, QVBoxLayout,
        )

        super().__init__(parent)
        self.setWindowTitle("New model")
        self._dimension = dimension
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit("rigid")
        self.physics = QComboBox()
        self.physics.addItems(["MECAx", "THERx", "POROx", "THMx"])
        self.element = QComboBox()
        self.element.addItems(["Rxx2D", "Rxx3D"])
        self.element.setCurrentText("Rxx2D" if dimension == 2 else "Rxx3D")
        self.options = QLineEdit("{}")
        form.addRow("Name", self.name)
        form.addRow("Physics", self.physics)
        form.addRow("Element", self.element)
        form.addRow("Options dict", self.options)
        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._model = None

    def _accept(self):
        from PyQt6.QtWidgets import QMessageBox

        try:
            options = validate_literal_dict(
                self.options.text(), field_name="Options",
            )
            name = validate_gui_identifier(
                self.name.text(),
                field_name="Model name",
                max_length=5,
                allow_digit_start=True,
            )
            element = self.element.currentText()
            expected_dimension = 2 if element == "Rxx2D" else 3
            if expected_dimension != self._dimension:
                raise ValueError(
                    f"Element {element} does not match project dimension "
                    f"{self._dimension}D."
                )
            self._model = Model(
                name=name,
                physics=self.physics.currentText(),
                element=element,
                dimension=self._dimension,
                options=options,
            )
        except Exception as exc:
            QMessageBox.warning(self, "Model", str(exc))
            return
        self.accept()

    def result(self) -> Model:
        if self._model is None:
            raise RuntimeError("No model was created.")
        return self._model


def create_factory_wizard(controller, parent=None):
    from PyQt6.QtCore import pyqtSignal
    from PyQt6.QtWidgets import (
        QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
        QHBoxLayout, QLabel, QLineEdit, QMessageBox, QRadioButton, QSpinBox,
        QTabWidget, QTextEdit, QVBoxLayout, QWidget, QWizard, QWizardPage,
    )

    class IntroPage(QWizardPage):
        def __init__(self):
            super().__init__()
            self.setTitle("Assistant pour la factory de particules")
            self.setSubTitle("génération de particules dans une zone en vagues successives")
            layout = QVBoxLayout(self)
            layout.addWidget(QLabel(
                "<p>📋 Étapes :</p>"
                "<ol>"
                "<li>✅Dimension (2D recommandé)</li>"
                "<li>✅Construction rigide,            3 déformable ou éclatée</li>"
                "<li>✅Matériau et modèle compatibles avec la brique</li>"
                "<li>✅Dimensions de brique</li>"
                "<li>✅Appareil + joint + groupe</li>"
                "<li>✅Transformations (translate / copies)</li>"
                "<li>✅Résumé et génération</li>"
                "</ol>"
            ))
            self.name = QLineEdit("factory1")
            self.name.setMaxLength(32)
            layout.addWidget(QLabel("Factory name:"))
            layout.addWidget(self.name)
            self.dim_2d = QRadioButton("2D — rigidDisk")
            self.dim_3d = QRadioButton("3D — rigidSphere")
            self.dim_2d.setChecked(True)
            layout.addWidget(self.dim_2d)
            layout.addWidget(self.dim_3d)
            layout.addStretch()

        def dimension(self) -> int:
            return 2 if self.dim_2d.isChecked() else 3

    class ZonePage(QWizardPage):
        def __init__(self):
            super().__init__()
            self.setTitle("1 · Zone")
            self.setSubTitle("Box for particle deposition")
            layout = QVBoxLayout(self)
            self.deposition = QComboBox()
            layout.addWidget(QLabel("Type de dépôt:"))
            layout.addWidget(self.deposition)
            form = QFormLayout()
            self.cx = QDoubleSpinBox()
            self.cy = QDoubleSpinBox()
            self.cz = QDoubleSpinBox()
            self.lx = QDoubleSpinBox()
            self.ly = QDoubleSpinBox()
            self.lz = QDoubleSpinBox()
            for widget in (self.cx, self.cy, self.cz):
                widget.setRange(-1e6, 1e6)
                widget.setDecimals(4)
            for widget in (self.lx, self.ly, self.lz):
                widget.setRange(0.001, 1e6)
                widget.setDecimals(4)
                widget.setValue(1.0)
            self.cz.setValue(1.0)
            form.addRow("Center X", self.cx)
            form.addRow("Center Y", self.cy)
            form.addRow("Center Z", self.cz)
            self._lx_label = QLabel("Width X")
            self._ly_label = QLabel("Width Y")
            self._lz_label = QLabel("Height Z")
            form.addRow(self._lx_label, self.lx)
            form.addRow(self._ly_label, self.ly)
            form.addRow(self._lz_label, self.lz)
            layout.addLayout(form)
            self.z_label = QLabel("Center Z / Height Z")
            layout.addWidget(self.z_label)
            layout.addStretch()

        def initializePage(self):
            is_3d = self.wizard().page(0).dimension() == 3
            self.cz.setVisible(is_3d)
            self.lz.setVisible(is_3d)
            self.z_label.setVisible(is_3d)
            self.deposition.clear()
            if is_3d:
                self.deposition.addItem("Box3D", "Box3D")
                self.deposition.addItem("Cylinder3D", "Cylinder3D")
            else:
                self.deposition.addItem("Box2D", "Box2D")
                self.deposition.addItem("Disk2D", "Disk2D")
            self.deposition.currentIndexChanged.connect(self._update_labels)
            self._update_labels()

        def selected_deposition(self) -> str:
            index = self.deposition.currentIndex()
            data = self.deposition.itemData(index)
            text = self.deposition.itemText(index)
            if data in ("Box2D", "Box3D", "Disk2D", "Cylinder3D"):
                return str(data)
            if text in ("Box2D", "Box3D", "Disk2D", "Cylinder3D"):
                return text
            dim = self.wizard().page(0).dimension()
            return "Box3D" if dim == 3 else "Box2D"

        def _update_labels(self):
            kind = self.selected_deposition()
            is_disk = kind == "Disk2D"
            is_cylinder = kind == "Cylinder3D"
            is_box = kind in ("Box2D", "Box3D")
            self._lx_label.setText(
                "Radius" if is_disk or is_cylinder else "Width X"
            )
            self._ly_label.setText("Width Y" if is_box else "")
            self.ly.setVisible(is_box)
            self._ly_label.setVisible(is_box)
            self._lz_label.setText("Height Z" if is_cylinder else "Height Z")
            self.lz.setVisible(kind == "Box3D" or is_cylinder)
            self._lz_label.setVisible(kind == "Box3D" or is_cylinder)
            self.cz.setVisible(kind == "Box3D" or is_cylinder)
            self.z_label.setVisible(kind == "Box3D" or is_cylinder)

        def params(self) -> tuple[int, dict[str, float]]:
            dim = self.wizard().page(0).dimension()
            kind = self.selected_deposition()
            if kind == "Disk2D":
                return dim, {
                    "r": self.lx.value(),
                    "x0": self.cx.value(),
                    "y0": self.cy.value(),
                }
            if kind == "Cylinder3D":
                return dim, {
                    "R": self.lx.value(),
                    "lz": self.lz.value(),
                    "x0": self.cx.value(),
                    "y0": self.cy.value(),
                    "z0": self.cz.value() - self.lz.value() / 2.0,
                }
            if kind == "Box2D":
                return dim, {
                    "lx": self.lx.value(),
                    "ly": self.ly.value(),
                    "x0": self.cx.value() - self.lx.value() / 2.0,
                    "y0": self.cy.value() - self.ly.value() / 2.0,
                }
            return dim, {
                "lx": self.lx.value(),
                "ly": self.ly.value(),
                "lz": self.lz.value(),
                "x0": self.cx.value() - self.lx.value() / 2.0,
                "y0": self.cy.value() - self.ly.value() / 2.0,
                "z0": self.cz.value() - self.lz.value() / 2.0,
            }

    class ParticlePage(QWizardPage):
        def __init__(self):
            super().__init__()
            self.setTitle("3 · Particles")
            self.setSubTitle("Count, radii, material, model, color and seed")
            layout = QVBoxLayout(self)
            form = QFormLayout()
            self.nb = QSpinBox()
            self.nb.setRange(1, 1000000)
            self.nb.setValue(100)
            self.r_min = QDoubleSpinBox()
            self.r_max = QDoubleSpinBox()
            for widget in (self.r_min, self.r_max):
                widget.setRange(1e-6, 1e3)
                widget.setDecimals(6)
            self.r_min.setValue(0.05)
            self.r_max.setValue(0.05)
            self.seed = QSpinBox()
            self.seed.setRange(0, 2147483647)
            self.seed.setValue(42)
            self.material = QComboBox()
            self.model = QComboBox()
            self.color = QComboBox()
            self.color.addItems([
                "BLUEx", "REDxx", "VERTx", "JAUNx", "GRAYx", "ORANx",
                "CYANx", "MAGEx", "VIOLx", "ROSEx", "BROWx", "GOLDx",
            ])
            form.addRow("Count", self.nb)
            form.addRow("Minimum radius", self.r_min)
            form.addRow("Maximum radius", self.r_max)
            form.addRow("Seed", self.seed)
            material_row = QHBoxLayout()
            material_row.addWidget(self.material, 1)
            self.material_new_btn = _new_button("New material…")
            material_row.addWidget(self.material_new_btn)
            form.addRow("Material", material_row)
            model_row = QHBoxLayout()
            model_row.addWidget(self.model, 1)
            self.model_new_btn = _new_button("New model…")
            model_row.addWidget(self.model_new_btn)
            form.addRow("Model", model_row)
            form.addRow("Color", self.color)
            layout.addLayout(form)
            layout.addWidget(QLabel(
                "If no material/model exists, the factory automatically creates "
                "a compatible rigid material named “factory” and a model named "
                "“rigid”."
            ))
            layout.addStretch()
            self.material_new_btn.clicked.connect(self._create_material)
            self.model_new_btn.clicked.connect(self._create_model)

        def initializePage(self):
            self.material.clear()
            self.model.clear()
            project = controller.project
            for item in project.materials:
                self.material.addItem(item.name)
            for item in project.models:
                if item.dimension == self.wizard().page(0).dimension():
                    self.model.addItem(item.name)

        def _create_material(self):
            dialog = MaterialDialog(self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            material = dialog.result()
            controller.add_material(material)
            self.material.addItem(material.name)
            self.material.setCurrentText(material.name)

        def _create_model(self):
            dialog = ModelDialog(self, self.wizard().page(0).dimension())
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            model = dialog.result()
            controller.add_model(model)
            self.model.addItem(model.name)
            self.model.setCurrentText(model.name)

    class SchedulePage(QWizardPage):
        def __init__(self):
            super().__init__()
            self.setTitle("4 · Planification")
            self.setSubTitle("Vagues d'apparition des particules")
            layout = QVBoxLayout(self)
            form = QFormLayout()
            self.batch = QSpinBox()
            self.batch.setRange(1, 1000000)
            self.batch.setValue(10)
            self.start = QSpinBox()
            self.start.setRange(1, 10000000)
            self.start.setValue(1)
            self.interval = QSpinBox()
            self.interval.setRange(1, 10000000)
            self.interval.setValue(50)
            form.addRow("Particles per wave", self.batch)
            form.addRow("First step", self.start)
            form.addRow("Interval between waves", self.interval)
            layout.addLayout(form)
            self.preview = QLabel()
            self.preview.setWordWrap(True)
            layout.addWidget(self.preview)
            layout.addStretch()
            self.batch.valueChanged.connect(self._update)
            self.start.valueChanged.connect(self._update)
            self.interval.valueChanged.connect(self._update)

        def initializePage(self):
            self._update()

        def _update(self):
            nb = self.wizard().page(2).nb.value()
            batch = self.batch.value()
            count = (nb + batch - 1) // batch
            last = self.start.value() + (count - 1) * self.interval.value()
            self.preview.setText(
                f"{count} wave(s) of at most {batch} particles.\n"
                f"First appearance: step {self.start.value()}.\n"
                f"Last appearance: step {last}."
            )

    class SummaryPage(QWizardPage):
        def __init__(self):
            super().__init__()
            self.setTitle("5 · Résumé")
            self.setSubTitle("Revue avant la création de la factory")
            layout = QVBoxLayout(self)
            layout.setContentsMargins(12, 10, 12, 10)
            layout.setSpacing(8)
            title = QLabel("Factory preview")
            title.setStyleSheet(
                "font-size: 14pt; font-weight: bold; color: #1f4f91;"
            )
            layout.addWidget(title)
            self.label = QLabel()
            self.label.setWordWrap(True)
            self.label.setStyleSheet(
                "background: #f4f7fb; border: 1px solid #cbd7e6; "
                "border-radius: 6px; padding: 10px 12px; "
                "color: #243447; font-size: 9pt;"
            )
            layout.addWidget(self.label)
            self.preview_warning = QLabel()
            self.preview_warning.setWordWrap(True)
            self.preview_warning.setStyleSheet(
                "color: #8a4b00; background: #fff3d6; "
                "border: 1px solid #e0b44d; border-radius: 4px; "
                "padding: 5px 8px;"
            )
            self.preview_warning.hide()
            layout.addWidget(self.preview_warning)
            self.tabs = QTabWidget()
            self.pre_edit = QTextEdit()
            self.command_edit = QTextEdit()
            self.pre_edit.setReadOnly(True)
            self.command_edit.setReadOnly(True)
            code_style = (
                "QTextEdit { background: #17202a; color: #e8edf2; "
                "font-family: Consolas, 'Courier New', monospace; "
                "font-size: 9pt; border: 1px solid #2f4050; "
                "border-radius: 4px; padding: 8px; }"
            )
            self.pre_edit.setStyleSheet(code_style)
            self.command_edit.setStyleSheet(code_style)
            self.pre_edit.setMinimumHeight(260)
            self.command_edit.setMinimumHeight(260)
            self.tabs.addTab(self.pre_edit, "pre.py")
            self.tabs.addTab(self.command_edit, "command.py")
            layout.addWidget(self.tabs, 1)

        def initializePage(self):
            intro = self.wizard().page(0)
            zone = self.wizard().page(1)
            particles = self.wizard().page(2)
            schedule = self.wizard().page(3)
            dim, params = zone.params()
            count = (
                particles.nb.value() + schedule.batch.value() - 1
            ) // schedule.batch.value()
            self.label.setText(
                "<table cellspacing='5'>"
                f"<tr><td><b>Factory</b></td><td>{intro.name.text().strip() or 'factory1'}</td>"
                f"<td><b>Dimension</b></td><td>{dim}D</td></tr>"
                f"<tr><td><b>Particles</b></td><td>{particles.nb.value()}</td>"
                f"<td><b>Radius</b></td><td>[{particles.r_min.value()}, "
                f"{particles.r_max.value()}]</td></tr>"
                f"<tr><td><b>Deposition</b></td><td>{zone.selected_deposition()}</td>"
                f"<td><b>Material</b></td><td>"
                f"{particles.material.currentText() or 'automatic'}</td></tr>"
                f"<tr><td><b>Model</b></td><td>"
                f"{particles.model.currentText() or 'automatic'}</td>"
                f"<td><b>Waves</b></td><td>{count}</td></tr>"
                f"<tr><td><b>First step</b></td><td>{schedule.start.value()}</td>"
                f"<td><b>Interval</b></td><td>{schedule.interval.value()}</td></tr>"
                f"<tr><td><b>Zone</b></td><td colspan='3'>{params}</td></tr>"
                "</table>"
            )
            self._preview()

        def _preview(self):
            self.preview_warning.setText("")
            self.preview_warning.hide()
            try:
                config, factory = self.wizard()._preview_config()
                temp = Project(name=config.group_name or "factory_preview")
                temp.dimension = config.dimension
                material = next(
                    (
                        item for item in controller.project.materials
                        if item.name == config.material_name
                    ),
                    None,
                )
                model = next(
                    (
                        item for item in controller.project.models
                        if item.name == config.model_name
                    ),
                    None,
                )
                if material is None:
                    material = pre.material(
                        name="factory", materialType="RIGID", density=2500.0,
                    )
                if model is None:
                    model = pre.model(
                        name="rigid",
                        physics="MECAx",
                        element="Rxx2D" if config.dimension == 2 else "Rxx3D",
                        dimension=config.dimension,
                    )
                temp.add(copy.deepcopy(material))
                temp.add(copy.deepcopy(model))
                population = None
                population_added = False
                if controller.pylmgc_available():
                    try:
                        from lmgc90_engine.granulo import deposit_population

                        population = deposit_population(config)
                    except Exception as exc:
                        population = temp.deposit(config)
                        population_added = True
                        self.preview_warning.setText(
                            "pylmgc90 preview failed; Numpy fallback used: "
                            f"{exc}"
                        )
                        self.preview_warning.show()
                else:
                    population = temp.deposit(config)
                    population_added = True
                if population is None:
                    raise RuntimeError("Preview population was not created.")
                if not population_added:
                    temp.add_population(population, config)
                factory["population_id"] = config.population_id
                factory["waves"] = _build_waves(
                    len(population),
                    batch_size=self.wizard().page(3).batch.value(),
                    start_step=self.wizard().page(3).start.value(),
                    interval_steps=self.wizard().page(3).interval.value(),
                )
                temp.dynamic_vars["factories"] = [factory]
                self.pre_edit.setPlainText(emit_pre(temp, use_loop=True))
                self.command_edit.setPlainText(generate_command_script(
                    temp,
                    {
                        "use_mecaMAILx": False,
                        "use_therMAILx": False,
                        "use_poroMAILx": False,
                    },
                ))
            except Exception as exc:
                message = f"Preview generation failed:\n{exc}"
                self.preview_warning.setText(message)
                self.preview_warning.show()
                self.pre_edit.setPlainText(message)
                self.command_edit.setPlainText(message)

    class FactoryWizard(QWizard):
        factory_created = pyqtSignal(object)

        def __init__(self):
            super().__init__(parent)
            self.setWindowTitle("Assistant pour la factory de particules")
            self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
            self.resize(760, 620)
            self.addPage(IntroPage())
            self.addPage(ZonePage())
            self.addPage(ParticlePage())
            self.addPage(SchedulePage())
            self.addPage(SummaryPage())
            self.setButtonText(QWizard.WizardButton.BackButton, "Back")
            self.setButtonText(QWizard.WizardButton.NextButton, "Next")
            self.setButtonText(QWizard.WizardButton.CancelButton, "Cancel")
            self.setButtonText(QWizard.WizardButton.FinishButton, "Create factory")
            self.setButtonLayout([
                QWizard.WizardButton.Stretch,
                QWizard.WizardButton.BackButton,
                QWizard.WizardButton.NextButton,
                QWizard.WizardButton.CancelButton,
                QWizard.WizardButton.FinishButton,
            ])

        def accept(self):
            try:
                self._create()
            except Exception as exc:
                QMessageBox.critical(self, "Factory", str(exc))
                return
            super().accept()

        def _create(self):
            intro = self.page(0)
            zone = self.page(1)
            particles = self.page(2)
            schedule = self.page(3)
            name = validate_gui_identifier(
                intro.name.text() or "factory1",
                field_name="Factory name",
                max_length=32,
            )
            existing = _parse_factories(
                controller.project.dynamic_vars.get("factories")
            )
            if any(item.get("name") == name for item in existing):
                raise ValueError(f"A factory named {name!r} already exists.")
            dim, params = zone.params()
            kind = zone.selected_deposition()
            if particles.r_min.value() > particles.r_max.value():
                raise ValueError("Minimum radius must be less than or equal to maximum radius.")
            if particles.nb.value() < 1:
                raise ValueError("The particle count must be greater than zero.")

            material_name = particles.material.currentText()
            model_name = particles.model.currentText()
            if not material_name:
                material = pre.material(
                    name="factory", materialType="RIGID", density=2500.0,
                )
                controller.add_material(material)
                material_name = material.name
            if not model_name:
                element = "Rxx2D" if dim == 2 else "Rxx3D"
                model = pre.model(
                    name="rigid", physics="MECAx", element=element,
                    dimension=dim,
                )
                controller.add_model(model)
                model_name = model.name

            config = GranuloConfig(
                nb_particles=particles.nb.value(),
                radius_min=particles.r_min.value(),
                radius_max=particles.r_max.value(),
                container_type=kind,
                container_params=params,
                material_name=material_name,
                model_name=model_name,
                avatar_type="rigidDisk" if dim == 2 else "rigidSphere",
                color=particles.color.currentText(),
                group_name=f"{name}_factory",
                seed=particles.seed.value(),
                dimension=dim,
                backend="pylmgc",
            )
            population = controller.deposit(config)
            if population is None:
                raise RuntimeError("The factory population was not created.")

            waves = _build_waves(
                len(population),
                batch_size=schedule.batch.value(),
                start_step=schedule.start.value(),
                interval_steps=schedule.interval.value(),
            )
            factory = {
                "name": name,
                "enabled": True,
                "population_id": population.population_id,
                "waves": waves,
            }
            try:
                controller.set_dynamic_var(
                    "factories", repr([*existing, factory]),
                )
            except Exception:
                controller.remove_population(population.population_id)
                raise
            self.factory_created.emit(factory)

        def _preview_config(self):
            intro = self.page(0)
            zone = self.page(1)
            particles = self.page(2)
            schedule = self.page(3)
            name = validate_gui_identifier(
                intro.name.text() or "factory1",
                field_name="Factory name",
                max_length=32,
            )
            dim, params = zone.params()
            kind = zone.selected_deposition()
            material_name = particles.material.currentText() or "factory"
            model_name = particles.model.currentText() or "rigid"
            config = GranuloConfig(
                nb_particles=particles.nb.value(),
                radius_min=particles.r_min.value(),
                radius_max=particles.r_max.value(),
                container_type=kind,
                container_params=params,
                material_name=material_name,
                model_name=model_name,
                avatar_type="rigidDisk" if dim == 2 else "rigidSphere",
                color=particles.color.currentText(),
                group_name=f"{name}_factory",
                seed=particles.seed.value(),
                dimension=dim,
                backend="pylmgc",
            )
            factory = {
                "name": name,
                "enabled": True,
                "population_id": "",
                "waves": [],
            }
            return config, factory

    wizard = FactoryWizard()
    return wizard
