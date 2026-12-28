"""MasonryWizard — port of legacy masonery_wizard.py onto core + ProjectController.

Pages: Intro → Dimension → Material → Model → Brick dims → Layout → Transform → Summary.
Generation uses MasonryConfig / expand_masonry (rigidPolygon), no _pylmgc_* containers.
"""
from __future__ import annotations

from typing import Optional

from lmgc90_core import MasonryConfig, Material, MaterialType, Model, ValidationError, lmgc5, pre


_PATTERN_INFO = {
    "Standard": "Décalage ½ brique sur les rangs impairs (appareil courant).",
    "Running Bond": "Décalage progressif d'un tiers de brique par rang.",
    "Stack Bond": "Joints parfaitement alignés (colonnes verticales).",
    "Flemish Bond": "Alternance panneresse (lx) / boutisse (lx/2).",
    "Paneresse simple (pylmgc90)":
        "Mur simple épaisseur — disposition paneresse/boutisse/chant (3D uniquement, comme pre.paneresse_simple).",
    "Paneresse double (pylmgc90)":
        "Mur double épaisseur (deux feuilles) — 3D uniquement, comme pre.paneresse_double.",
}

_PANERESSE_PATTERNS = frozenset({
    "Paneresse simple (pylmgc90)",
    "Paneresse double (pylmgc90)",
})



def create_masonry_wizard(controller, parent=None):
    from PyQt6.QtGui import QStandardItem, QStandardItemModel
    from PyQt6.QtWidgets import (
        QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox,
        QHBoxLayout, QLabel, QLineEdit, QMessageBox, QRadioButton, QSpinBox,
        QScrollArea, QTextEdit, QVBoxLayout, QWidget, QWizard, QWizardPage,
    )

    class MasonryIntroPage(QWizardPage):
        def __init__(self):
            super().__init__()
            self.setTitle("0 · Introduction")
            self.setSubTitle("Génération de murs en briques (rigidPolygon)")
            lay = QVBoxLayout(self)
            lay.addWidget(QLabel(
                "<p>Flux aligné sur <b>masonery_wizard.py</b> :</p>"
                "<ol>"
                "<li>✅Dimension (2D recommandé)</li>"
                "<li>✅Construction rigide, déformable ou éclatée</li>"
                "<li>✅Matériau et modèle compatibles avec la brique</li>"
                "<li>✅Dimensions de brique</li>"
                "<li>✅Appareil + joint + groupe</li>"
                "<li>✅Transformations (translate / copies)</li>"
                "<li>✅Résumé et génération</li>"
                "</ol>"
                "<p>Appareils : Standard, Running, Stack, Flemish, <b>Paneresse simple / double</b> (3D).</p>"
                "<p>Les briques rigides utilisent <code>brick2D/brick3D.rigidBrick</code> "
                "ou <code>extrudeRigids</code>. Les briques déformables et éclatées "
                "sont émises par les constructeurs pylmgc90 correspondants.</p>"
            ))
            lay.addStretch()

    class MasonryDimensionPage(QWizardPage):
        def __init__(self):
            super().__init__()
            self.setTitle("1 · Dimension")
            self.setSubTitle("Choisissez 2D (Rxx2D) ou 3D (Rxx3D / paneresse)")
            lay = QVBoxLayout(self)
            self.dim_2d = QRadioButton("2D (plan)")
            self.dim_3d = QRadioButton("3D (Rxx3D / RBDY3 — mur XZ, profondeur Y)")
            self.dim_2d.setChecked(True)
            self._initialized = False
            lay.addWidget(self.dim_2d)
            lay.addWidget(self.dim_3d)
            self.construction = QComboBox()
            lay.addWidget(QLabel("Construction des briques :"))
            lay.addWidget(self.construction)
            self.mesh_type = QComboBox()
            self.mesh_type.addItems(["Q4", "Q8", "2T3", "4T3"])
            self.mesh_type_label = QLabel("Type de maillage (déformable) :")
            lay.addWidget(self.mesh_type_label)
            lay.addWidget(self.mesh_type)
            self.hint = QLabel("")
            lay.addWidget(self.hint)
            lay.addStretch()
            self.dim_2d.toggled.connect(self._update_construction)
            self.dim_3d.toggled.connect(self._update_construction)
            self.construction.currentIndexChanged.connect(
                self._update_mesh_visibility
            )
            self._update_construction()

        def initializePage(self):
            d = self.wizard().controller.project.dimension
            if not self._initialized:
                (self.dim_3d if d == 3 else self.dim_2d).setChecked(True)
                self._initialized = True
            self.hint.setText(
                f"Dimension projet : {d}D — le mur 3D est placé dans le plan XZ, "
                "avec la profondeur suivant Y."
            )

        def dimension(self) -> int:
            return 2 if self.dim_2d.isChecked() else 3

        def mode(self) -> str:
            return str(self.construction.currentData())

        def construction_options(self) -> tuple[str, bool]:
            mode = self.mode()
            return ("rigid" if mode == "extrude" else mode, mode == "extrude")

        def _update_construction(self, *_args):
            previous = self.mode() if self.construction.count() else None
            self.construction.blockSignals(True)
            self.construction.clear()
            if self.dimension() == 2:
                options = (
                    ("Rigide — brick2D.rigidBrick", "rigid"),
                    ("Déformable — brick2D.deformableBrick", "deformable"),
                    ("Déformable éclatée — explodedDeformableBrick", "exploded"),
                )
            else:
                options = (
                    ("Rigide — brick3D.rigidBrick", "rigid"),
                    ("Rigide extrudée — extrudeRigids", "extrude"),
                )
            for label, value in options:
                self.construction.addItem(label, value)
            index = self.construction.findData(previous)
            self.construction.setCurrentIndex(max(0, index))
            self.construction.blockSignals(False)
            self._update_mesh_visibility()

        def _update_mesh_visibility(self, *_args):
            self.mesh_type.setVisible(
                self.dimension() == 2
                and self.mode() in ("deformable", "exploded")
            )
            self.mesh_type_label.setVisible(self.mesh_type.isVisible())

    class MasonryMaterialPage(QWizardPage):
        def __init__(self):
            super().__init__()
            self.setTitle("2 · Matériau")
            self.setSubTitle("Matériau adapté à la construction choisie")
            lay = QVBoxLayout(self)
            self.create_mat = QCheckBox("Créer un nouveau matériau")
            self.create_mat.setChecked(True)
            lay.addWidget(self.create_mat)
            self.existing = QComboBox()
            lay.addWidget(QLabel("Ou matériau existant :"))
            lay.addWidget(self.existing)
            form = QFormLayout()
            self.mat_name = QLineEdit("brick")
            self.mat_name.setMaxLength(5)
            self.density = QDoubleSpinBox()
            self.density.setRange(1, 1e5)
            self.density.setValue(1800.0)
            self.young = QDoubleSpinBox()
            self.young.setRange(1.0, 1e15)
            self.young.setDecimals(2)
            self.young.setValue(1.0e10)
            self.poisson = QDoubleSpinBox()
            self.poisson.setRange(-0.99, 0.499)
            self.poisson.setDecimals(3)
            self.poisson.setValue(0.15)
            self.young_label = QLabel("Module d'Young")
            self.poisson_label = QLabel("Coefficient de Poisson")
            form.addRow("Nom", self.mat_name)
            form.addRow("Densité", self.density)
            form.addRow(self.young_label, self.young)
            form.addRow(self.poisson_label, self.poisson)
            lay.addLayout(form)
            self._deformable = False
            self._initialized = False
            self.create_mat.toggled.connect(self._toggle)
            self._toggle(True)

        def initializePage(self):
            deformable = self.wizard().page(
                MasonryWizard.PAGE_DIMENSION
            ).mode() in ("deformable", "exploded")
            self._deformable = deformable
            wanted_type = MaterialType.ELAS if deformable else MaterialType.RIGID
            mats = [
                m.name for m in self.wizard().controller.project.materials
                if getattr(m.material_type, "value", m.material_type)
                == wanted_type.value
            ]
            self.existing.clear()
            self.existing.addItems(mats or [f"(Aucun {wanted_type.value})"])
            if not self._initialized:
                self.mat_name.setText("stone" if deformable else "brick")
                self._initialized = True
            self.young.setVisible(deformable)
            self.poisson.setVisible(deformable)
            self.young_label.setVisible(deformable)
            self.poisson_label.setVisible(deformable)
            self.create_mat.setText(
                "Créer un nouveau matériau ELAS"
                if deformable else "Créer un nouveau matériau RIGID"
            )
            self._toggle(self.create_mat.isChecked())

        def _toggle(self, on: bool):
            self.mat_name.setEnabled(on)
            self.density.setEnabled(on)
            self.existing.setEnabled(not on)
            self.young.setEnabled(on and self._deformable)
            self.poisson.setEnabled(on and self._deformable)
            self.young_label.setEnabled(on and self._deformable)
            self.poisson_label.setEnabled(on and self._deformable)

        def material_name(self) -> str:
            if self.create_mat.isChecked():
                return self.mat_name.text().strip()
            return self.existing.currentText().strip()

        def material_type(self) -> MaterialType:
            return (
                MaterialType.ELAS
                if self.wizard().page(MasonryWizard.PAGE_DIMENSION).mode()
                in ("deformable", "exploded")
                else MaterialType.RIGID
            )

        def material_properties(self) -> dict:
            if self.material_type() == MaterialType.ELAS:
                return {
                    "elas": "standard",
                    "young": self.young.value(),
                    "nu": self.poisson.value(),
                    "anisotropy": "isotropic",
                }
            return {}

    class MasonryModelPage(QWizardPage):
        def __init__(self):
            super().__init__()
            self.setTitle("3 · Modèle")
            self.setSubTitle(
                "Rigidité : Rxx2D/Rxx3D · FEM : Q4xxx/Q8xxx/T3xxx"
            )
            lay = QVBoxLayout(self)
            self.create_mod = QCheckBox("Créer un nouveau modèle")
            self.create_mod.setChecked(True)
            self._initialized = False
            lay.addWidget(self.create_mod)
            self.existing = QComboBox()
            lay.addWidget(QLabel("Ou modèle existant :"))
            lay.addWidget(self.existing)
            form = QFormLayout()
            self.mod_name = QLineEdit("rigid")
            self.mod_name.setMaxLength(5)
            form.addRow("Nom", self.mod_name)
            lay.addLayout(form)
            self.create_mod.toggled.connect(lambda on: (
                self.mod_name.setEnabled(on), self.existing.setEnabled(not on)
            ))

        def initializePage(self):
            dim_p = self.wizard().page(MasonryWizard.PAGE_DIMENSION)
            dim = dim_p.dimension()
            if dim_p.mode() in ("deformable", "exploded"):
                el = {
                    "Q4": "Q4xxx", "Q8": "Q8xxx",
                    "2T3": "T3xxx", "4T3": "T3xxx",
                }[dim_p.mesh_type.currentText()]
            else:
                el = "Rxx2D" if dim == 2 else "Rxx3D"
            mods = [
                m.name for m in self.wizard().controller.project.models
                if int(m.dimension) == dim and m.element == el
            ]
            self.existing.clear()
            self.existing.addItems(mods or [f"(Aucun modèle {el})"])
            if self.create_mod.isChecked() and not self._initialized:
                if el.startswith(("Q", "T")):
                    self.mod_name.setText("M2D_L")
                else:
                    self.mod_name.setText("rigid" if dim == 2 else "rig3D")
                self._initialized = True
            self.mod_name.setToolTip(f"Élément forcé : {el}")

        def element(self) -> str:
            dim_p = self.wizard().page(MasonryWizard.PAGE_DIMENSION)
            if dim_p.mode() in ("deformable", "exploded"):
                return {
                    "Q4": "Q4xxx", "Q8": "Q8xxx",
                    "2T3": "T3xxx", "4T3": "T3xxx",
                }[dim_p.mesh_type.currentText()]
            return "Rxx2D" if dim_p.dimension() == 2 else "Rxx3D"

        def model_name(self) -> str:
            if self.create_mod.isChecked():
                return self.mod_name.text().strip()
            return self.existing.currentText().strip()

    class BrickDimensionsPage(QWizardPage):
        def __init__(self):
            super().__init__()
            self.setTitle("4 · Dimensions de la brique")
            self.setSubTitle("lx longueur · ly hauteur · lz profondeur (3D)")
            form = QFormLayout(self)
            self.brick_name = QLineEdit("stdxx")
            self.brick_name.setMaxLength(5)
            self.brick_name.setPlaceholderText("5 car. LMGC90")
            self.lx = QDoubleSpinBox(); self.ly = QDoubleSpinBox(); self.lz = QDoubleSpinBox()
            self.lx.setRange(1e-4, 10); self.lx.setDecimals(4); self.lx.setValue(0.20)
            self.ly.setRange(1e-4, 10); self.ly.setDecimals(4); self.ly.setValue(0.065)
            self.lz.setRange(1e-4, 10); self.lz.setDecimals(4); self.lz.setValue(0.10)
            self.nb_elem_x = QSpinBox(); self.nb_elem_y = QSpinBox()
            self.nb_elem_x.setRange(1, 200); self.nb_elem_y.setRange(1, 200)
            self.nb_elem_x.setValue(4); self.nb_elem_y.setValue(2)
            self.nb_elem_x_label = QLabel("Éléments en X (déformable)")
            self.nb_elem_y_label = QLabel("Éléments en Y (déformable)")
            form.addRow("Nom brique", self.brick_name)
            form.addRow("lx (longueur)", self.lx)
            form.addRow("ly (hauteur)", self.ly)
            form.addRow("lz (profondeur 3D)", self.lz)
            form.addRow(self.nb_elem_x_label, self.nb_elem_x)
            form.addRow(self.nb_elem_y_label, self.nb_elem_y)
            form.addRow(QLabel("Brique française courante : 0,20 × 0,065 m"))

        def initializePage(self):
            deformable = self.wizard().page(
                MasonryWizard.PAGE_DIMENSION
            ).mode() in ("deformable", "exploded")
            for widget in (
                self.nb_elem_x, self.nb_elem_y,
                self.nb_elem_x_label, self.nb_elem_y_label,
            ):
                widget.setVisible(deformable)

    class LayoutPage(QWizardPage):
        def __init__(self):
            super().__init__()
            self.setTitle("5 · Appareil et disposition")
            self.setSubTitle("Pattern, courses, joints, offsets, options paneresse")

            outer = QVBoxLayout(self)
            outer.setContentsMargins(0, 0, 0, 0)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            from PyQt6.QtCore import Qt as _Qt
            scroll.setHorizontalScrollBarPolicy(_Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            scroll.setVerticalScrollBarPolicy(_Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            body = QWidget()
            lay = QVBoxLayout(body)
            lay.setContentsMargins(8, 8, 8, 8)

            form = QFormLayout()
            self.pattern = QComboBox()
            self.pattern_model = QStandardItemModel(self.pattern)
            for pattern in _PATTERN_INFO:
                self.pattern_model.appendRow(QStandardItem(pattern))
            self.pattern.setModel(self.pattern_model)
            self.pattern_info = QLabel(_PATTERN_INFO["Standard"])
            self.pattern_info.setWordWrap(True)
            self.pattern_info.setStyleSheet("padding:4px;")
            self.rows = QSpinBox(); self.rows.setRange(1, 500); self.rows.setValue(8)
            self.cols = QSpinBox(); self.cols.setRange(1, 500); self.cols.setValue(5)
            self.joint = QDoubleSpinBox(); self.joint.setRange(0, 0.5); self.joint.setDecimals(4)
            self.joint.setValue(0.010)
            self.ox = QDoubleSpinBox(); self.oy = QDoubleSpinBox(); self.oz = QDoubleSpinBox()
            for s in (self.ox, self.oy, self.oz):
                s.setRange(-1e4, 1e4); s.setDecimals(4)
            self.oy_label = QLabel("Offset Y")
            self.oz_label = QLabel("Offset Z")
            self.color = QLineEdit("REEDx")
            self.color.setMaxLength(5)
            self.color.setPlaceholderText("5 car. LMGC90")
            self.store_group = QCheckBox("Enregistrer le groupe")
            self.store_group.setChecked(True)
            self.group_name = QLineEdit("mur_briques")
            self.group_name.setPlaceholderText("nom libre, ex. mur_briques")
            self.fill_ends = QCheckBox("Demi-briques aux extrémités (Standard)")
            self.add_law = QCheckBox(
                "Ajouter IQS_CLB et les tables de visibilité adaptées"
            )
            self.add_law.setChecked(True)
            self.law_name = QLineEdit("IQSxx")
            self.law_name.setMaxLength(5)
            self.fric = QDoubleSpinBox(); self.fric.setRange(0, 2); self.fric.setValue(0.6)
            self.fric.setDecimals(3)
            for label, w in (
                ("Appareil", self.pattern),
                ("Courses (rows)", self.rows),
                ("Colonnes", self.cols),
                ("Joint (m)", self.joint),
                ("Offset X", self.ox),
                (self.oy_label, self.oy),
                (self.oz_label, self.oz),
                ("Couleur", self.color),
                ("Nom de groupe", self.group_name),
                ("Loi", self.law_name),
                ("Friction", self.fric),
            ):
                form.addRow(label, w)
            lay.addLayout(form)
            lay.addWidget(self.pattern_info)
            lay.addWidget(self.fill_ends)
            lay.addWidget(self.store_group)
            lay.addWidget(self.add_law)

            self.pan_group = QGroupBox(
                "Options paneresse (3D uniquement)"
            )
            pan_form = QFormLayout(self.pan_group)
            self.disposition = QComboBox()
            self.disposition.addItems(["paneresse", "boutisse", "chant"])
            self.first_brick = QComboBox()
            self.first_brick.addItems(["full", "half"])
            self.pan_size_mode = QComboBox()
            self.pan_size_mode.addItems([
                "Par nombre de briques (colonnes)",
                "Par longueur totale",
            ])
            self.pan_length = QDoubleSpinBox()
            self.pan_length.setRange(1e-4, 1e6)
            self.pan_length.setDecimals(6)
            self.pan_length.setValue(1.0)
            self.pan_no_half = QCheckBox("Sans demi-briques (buildRigidWallWithoutHalfBricks)")
            pan_form.addRow("Disposition", self.disposition)
            pan_form.addRow("Première brique", self.first_brick)
            pan_form.addRow("1re rangée", self.pan_size_mode)
            pan_form.addRow("Longueur totale (m)", self.pan_length)
            pan_form.addRow("", self.pan_no_half)
            self.pan_group.setVisible(False)
            lay.addWidget(self.pan_group)
            lay.addStretch()

            scroll.setWidget(body)
            outer.addWidget(scroll)

            self.pattern.currentTextChanged.connect(self._on_pattern_changed)
            self._on_pattern_changed(self.pattern.currentText())


        def _on_pattern_changed(self, text: str) -> None:
            self.pattern_info.setText(_PATTERN_INFO.get(text, ""))
            is_pan = text in _PANERESSE_PATTERNS
            self.pan_group.setVisible(is_pan)
            self.fill_ends.setEnabled(not is_pan)

        def initializePage(self) -> None:
            try:
                dim = self.wizard().page(MasonryWizard.PAGE_DIMENSION).dimension()
            except Exception:
                dim = 2
            self._project_dim = dim
            if dim == 3:
                self.oy_label.setText("Offset hauteur (Z)")
                self.oz_label.setText("Offset profondeur (Y)")
            else:
                self.oy_label.setText("Offset Y")
                self.oz_label.setText("Offset Z")
            self._set_patterns_for_dimension(dim)

        def _set_patterns_for_dimension(self, dimension: int) -> None:
            for index, pattern in enumerate(_PATTERN_INFO):
                if pattern in _PANERESSE_PATTERNS:
                    item = self.pattern_model.item(index)
                    if item is not None:
                        item.setEnabled(dimension == 3)

            if (
                dimension == 2
                and self.pattern.currentText() in _PANERESSE_PATTERNS
            ):
                self.pattern.setCurrentText("Standard")
            else:
                self._on_pattern_changed(self.pattern.currentText())


    class TransformPage(QWizardPage):
        def __init__(self):
            super().__init__()
            self.setTitle("6 · Transformations")
            self.setSubTitle("Appliquées après placement des briques")
            lay = QVBoxLayout(self)
            self.translate = QCheckBox("Translation globale")
            self.tx = QDoubleSpinBox(); self.ty = QDoubleSpinBox(); self.tz = QDoubleSpinBox()
            for s in (self.tx, self.ty, self.tz):
                s.setRange(-1e4, 1e4); s.setDecimals(4)
            tf = QFormLayout()
            tf.addRow(self.translate)
            tf.addRow("tx", self.tx); tf.addRow("ty", self.ty); tf.addRow("tz", self.tz)
            lay.addLayout(tf)

            self.copy = QCheckBox("Copies additionnelles")
            self.n_copies = QSpinBox(); self.n_copies.setRange(0, 50); self.n_copies.setValue(0)
            self.cdx = QDoubleSpinBox(); self.cdy = QDoubleSpinBox(); self.cdz = QDoubleSpinBox()
            for s in (self.cdx, self.cdy, self.cdz):
                s.setRange(-1e4, 1e4); s.setDecimals(4)
            cf = QFormLayout()
            cf.addRow(self.copy)
            cf.addRow("Nombre de copies", self.n_copies)
            cf.addRow("dx", self.cdx); cf.addRow("dy", self.cdy); cf.addRow("dz", self.cdz)
            lay.addLayout(cf)
            lay.addWidget(QLabel(
                "Note : la rotation pure n'est pas appliquée côté core dans cette version "
                "(métadonnée conservée dans le journal)."
            ))
            lay.addStretch()

    class MasonrySummaryPage(QWizardPage):
        def __init__(self):
            super().__init__()
            self.setTitle("7 · Résumé et génération")
            self.setSubTitle("Vérifiez les paramètres puis cliquez sur Générer")
            lay = QVBoxLayout(self)
            self.text = QTextEdit()
            self.text.setReadOnly(True)
            lay.addWidget(self.text)

        def initializePage(self):
            w = self.wizard()
            dim_p = w.page(MasonryWizard.PAGE_DIMENSION)
            mat_p = w.page(MasonryWizard.PAGE_MATERIAL)
            mod_p = w.page(MasonryWizard.PAGE_MODEL)
            br_p = w.page(MasonryWizard.PAGE_BRICK_DIM)
            lay_p = w.page(MasonryWizard.PAGE_LAYOUT)
            tf_p = w.page(MasonryWizard.PAGE_TRANSFORM)
            lines = [
                f"Dimension UI / projet : {dim_p.dimension()}D",
                f"Construction : {dim_p.construction.currentText()}",
                f"Matériau : {mat_p.material_name()}",
                f"Modèle : {mod_p.model_name()}",
                f"Brique : {br_p.brick_name.text()}  "
                f"lx={br_p.lx.value()} ly={br_p.ly.value()} lz={br_p.lz.value()}",
                f"Appareil : {lay_p.pattern.currentText()}  "
                f"{lay_p.rows.value()}×{lay_p.cols.value()}  joint={lay_p.joint.value()}",
                f"Origine : ({lay_p.ox.value()}, {lay_p.oy.value()})",
                f"Groupe : {lay_p.group_name.text() if lay_p.store_group.isChecked() else '(aucun)'}",
                f"Loi IQS : {'oui' if lay_p.add_law.isChecked() else 'non'}",
            ]
            if tf_p.translate.isChecked():
                lines.append(f"Translation : ({tf_p.tx.value()}, {tf_p.ty.value()})")
            if tf_p.copy.isChecked() and tf_p.n_copies.value() > 0:
                lines.append(
                    f"Copies : {tf_p.n_copies.value()}  "
                    f"Δ=({tf_p.cdx.value()}, {tf_p.cdy.value()})"
                )
            self.text.setPlainText("\n".join(lines))

    class MasonryWizard(QWizard):
        PAGE_INTRO = 0
        PAGE_DIMENSION = 1
        PAGE_MATERIAL = 2
        PAGE_MODEL = 3
        PAGE_BRICK_DIM = 4
        PAGE_LAYOUT = 5
        PAGE_TRANSFORM = 6
        PAGE_SUMMARY = 7

        def __init__(self, controller, parent=None):
            super().__init__(parent)
            self.controller = controller
            self.setWindowTitle("Assistant de Maçonnerie")
            self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
            self.resize(820, 640)
            self.setMinimumSize(640, 480)
            self.addPage(MasonryIntroPage())
            self.addPage(MasonryDimensionPage())
            self.addPage(MasonryMaterialPage())
            self.addPage(MasonryModelPage())
            self.addPage(BrickDimensionsPage())
            self.addPage(LayoutPage())
            self.addPage(TransformPage())
            self.addPage(MasonrySummaryPage())
            self.setButtonText(QWizard.WizardButton.NextButton, "Suivant")
            self.setButtonText(QWizard.WizardButton.BackButton, "Retour")
            self.setButtonText(QWizard.WizardButton.FinishButton, "Générer")
            self.setButtonText(QWizard.WizardButton.CancelButton, "Annuler")

        def accept(self):
            try:
                n = self._generate()
                QMessageBox.information(
                    self, "Succès", f"Structure maçonnée générée : {n} brique(s)."
                )
                super().accept()
            except Exception as exc:
                self.controller.journal.exception("MasonryWizard failed", exc)
                QMessageBox.critical(self, "Erreur", str(exc))

        def _generate(self) -> int:
            dim_p = self.page(self.PAGE_DIMENSION)
            mat_p = self.page(self.PAGE_MATERIAL)
            mod_p = self.page(self.PAGE_MODEL)
            br_p = self.page(self.PAGE_BRICK_DIM)
            lay_p = self.page(self.PAGE_LAYOUT)
            tf_p = self.page(self.PAGE_TRANSFORM)
            ctrl = self.controller
            dim = dim_p.dimension()
            mode = dim_p.mode()
            construction, extrude_3d = dim_p.construction_options()

            mat_name = lmgc5(
                mat_p.material_name(),
                "stone" if mode in ("deformable", "exploded") else "brick",
            )
            mod_name = lmgc5(mod_p.model_name(), "rigid" if int(dim_p.dimension()) == 2 else "rig3D")
            if not mat_name or mat_name.startswith("("):
                raise ValidationError("Matériau invalide (nom 5 caractères LMGC90)")
            if not mod_name or mod_name.startswith("("):
                raise ValidationError("Modèle invalide (nom 5 caractères LMGC90)")

            pattern_label = lay_p.pattern.currentText()
            bond_map = {
                "Standard": "standard",
                "Running Bond": "running",
                "Stack Bond": "stack",
                "Flemish Bond": "flemish",
                "Paneresse simple (pylmgc90)": "paneresse_simple",
                "Paneresse double (pylmgc90)": "paneresse_double",
            }
            bond = bond_map.get(pattern_label, "standard")
            dim = int(dim_p.dimension())

            if not ctrl.project.avatars:
                ctrl.project.dimension = dim
            elif int(ctrl.project.dimension) != dim:
                raise ValidationError(
                    f"Le projet est en {ctrl.project.dimension}D ; "
                    f"l'assistant est réglé en {dim}D."
                )
            if bond in ("paneresse_simple", "paneresse_double"):
                if dim != 3 or int(ctrl.project.dimension) != 3:
                    raise ValidationError(
                        "Paneresse simple / double : 3D uniquement "
                        "(cochez 3D dans l'assistant et un projet 3D)."
                    )

            translate = None
            if tf_p.translate.isChecked():
                translate = (tf_p.tx.value(), tf_p.ty.value(), tf_p.tz.value())
            copy_offset = None
            n_copies = 0
            if tf_p.copy.isChecked() and tf_p.n_copies.value() > 0:
                copy_offset = (tf_p.cdx.value(), tf_p.cdy.value(), tf_p.cdz.value())
                n_copies = tf_p.n_copies.value()

            cfg = MasonryConfig(
                n_courses=lay_p.rows.value(),
                n_columns=lay_p.cols.value(),
                brick_lx=br_p.lx.value(),
                brick_ly=br_p.ly.value(),
                brick_lz=br_p.lz.value(),
                joint=lay_p.joint.value(),
                bond=bond,
                origin_x=lay_p.ox.value(),
                origin_y=lay_p.oy.value(),
                origin_z=lay_p.oz.value(),
                material_name=mat_name,
                model_name=mod_name,
                color=lmgc5(lay_p.color.text(), "REEDx"),
                group_name=(
                    lay_p.group_name.text().strip() or "mur_briques"
                    if lay_p.store_group.isChecked() else None
                ),
                brick_name=lmgc5(br_p.brick_name.text(), "stdxx"),
                fill_ends=lay_p.fill_ends.isChecked(),
                disposition=lay_p.disposition.currentText(),
                first_brick_type=lay_p.first_brick.currentText(),
                pan_use_length=(lay_p.pan_size_mode.currentIndex() == 1),
                pan_length=float(lay_p.pan_length.value()),
                pan_no_half=lay_p.pan_no_half.isChecked(),
                dimension=dim,
                translate=translate,
                copy_offset=copy_offset,
                n_copies=n_copies,
                construction=construction,
                extrude_3d=extrude_3d,
                mesh_type=dim_p.mesh_type.currentText(),
                nb_elem_x=br_p.nb_elem_x.value(),
                nb_elem_y=br_p.nb_elem_y.value(),
            )

            with ctrl.batch():
                existing_material = next(
                    (m for m in ctrl.project.materials if m.name == mat_name),
                    None,
                )
                wanted_material_type = mat_p.material_type()
                if (
                    existing_material is not None
                    and getattr(
                        existing_material.material_type, "value",
                        existing_material.material_type,
                    ) != wanted_material_type.value
                ):
                    raise ValidationError(
                        f"Le matériau {mat_name!r} existe avec un type incompatible."
                    )
                if mat_p.create_mat.isChecked() and existing_material is None:
                    ctrl.add_material(Material(
                        name=mat_name,
                        material_type=wanted_material_type,
                        density=mat_p.density.value(),
                        properties=mat_p.material_properties(),
                    ))
                if mod_p.create_mod.isChecked():
                    el = mod_p.element()
                    existing = next(
                        (m for m in ctrl.project.models if m.name == mod_name),
                        None,
                    )
                    if existing is None:
                        options = {}
                        if el not in ("Rxx2D", "Rxx3D"):
                            options = {
                                "external_model": "MatL_",
                                "kinematic": "small",
                                "material": "elas_",
                                "anisotropy": "iso__",
                                "mass_storage": "lump_",
                            }
                        ctrl.add_model(Model(
                            name=mod_name,
                            physics="MECAx",
                            element=el,
                            dimension=dim,
                            options=options,
                        ))
                    elif int(existing.dimension) != dim or existing.element != el:
                        raise ValidationError(
                            f"Le modèle {mod_name!r} existe avec un élément "
                            f"incompatible (attendu {el})."
                        )

                bricks = ctrl.apply_masonry(cfg)

                if lay_p.add_law.isChecked():
                    law_name = lmgc5(lay_p.law_name.text(), "IQSxx")
                    existing_law = next(
                        (law for law in ctrl.project.laws if law.name == law_name),
                        None,
                    )
                    if existing_law is None:
                        ctrl.add_law(pre.tact_behav(
                            name=law_name, law="IQS_CLB", fric=lay_p.fric.value(),
                        ))
                    elif existing_law.law_type_name != "IQS_CLB":
                        raise ValidationError(
                            f"La loi {law_name!r} existe avec un type différent d'IQS_CLB."
                        )
                    if mode in ("deformable", "exploded"):
                        contact_pairs = (
                            ("CLxxx", "HORIx", "ALpxx", "HORIx"),
                            ("CLxxx", "VERTx", "ALpxx", "VERTx"),
                        )
                        contact_body = "MAILx"
                    else:
                        color = lmgc5(lay_p.color.text(), "REEDx")
                        body = "RBDY3" if dim == 3 else "RBDY2"
                        shape = "POLYR" if dim == 3 else "POLYG"
                        contact_pairs = ((shape, color, shape, color),)
                        contact_body = body
                    for cand_shape, cand_color, ant_shape, ant_color in contact_pairs:
                        exists = any(
                            rule.candidate_body == contact_body
                            and rule.candidate_contactor == cand_shape
                            and rule.candidate_color == cand_color
                            and rule.antagonist_body == contact_body
                            and rule.antagonist_contactor == ant_shape
                            and rule.antagonist_color == ant_color
                            and rule.behavior_name == law_name
                            for rule in ctrl.project.visibility
                        )
                        if not exists:
                            ctrl.add_visibility(pre.see_table(
                                CorpsCandidat=contact_body,
                                candidat=cand_shape, colorCandidat=cand_color,
                                CorpsAntagoniste=contact_body,
                                antagoniste=ant_shape, colorAntagoniste=ant_color,
                                behav=law_name, alert=0.02,
                            ))

            ctrl.journal.info(
                f"MasonryWizard: {bond} {len(bricks)} bricks group={cfg.group_name}"
            )
            return len(bricks)

    return MasonryWizard(controller, parent)
