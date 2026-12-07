"""
geo_level_new_project_dialog.py
"New Project / פרויקט חדש" dialog.

Collects everything a new project needs before any measurement file is
loaded:

    ┌ Project / פרויקט ─────────────────────────────────────┐
    │ Project name:   [__________]  (max 20 characters)      │
    │ Folder name:    K6177_02_12_2026_9_25  (preview)       │
    │ Save in:        [________________________] [Browse…]  │
    ├ Survey period / תקופת מדידה ──────────────────────────┤
    │ Start date:     [02/12/2026 ▾]                         │
    │ End date:       [02/12/2026 ▾]                         │
    ├ Configuration / קונפיגורציה ──────────────────────────┤
    │ CLASS:          [H3 ▾]   H3 -- +/-10 mm*sqrt(km) ...   │
    │ METHOD:         [BFFB ▾]                               │
    └────────────────────────────────────────────────────────┘
                                     [ Create ]  [ Cancel ]

values() returns {"title", "project_name", "parent_dir", "survey_start",
"survey_end", "leveling_class", "method", "when"}.  The project name is
"<title>_DD_MM_YYYY_H_MM", fixed at the moment the dialog was opened.
"""

import os
from datetime import datetime

from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox, QLineEdit,
    QPushButton, QLabel, QComboBox, QDateEdit, QFileDialog, QDialogButtonBox,
    QMessageBox,
)
from qgis.PyQt.QtCore import Qt, QDate

from core_logic.project_naming import MAX_USER_NAME, make_project_name, sanitize_name
from geo_level_plan import CLASSES, METHODS, validate_survey_dates

DATE_FMT = "dd/MM/yyyy"


class GeoLevelNewProjectDialog(QDialog):

    def __init__(self, parent=None, parent_dir="", leveling_class="H3", method="BFFB",
                 class_descriptions=None):
        super().__init__(parent)
        self.setWindowTitle("New Project / פרויקט חדש")
        self.setMinimumWidth(560)
        self._when = datetime.now()
        self._descs = dict(class_descriptions or {})
        self._build_ui(parent_dir, leveling_class, method)
        self._update_preview()

    # ------------------------------------------------------------------ UI
    def _build_ui(self, parent_dir, leveling_class, method):
        root = QVBoxLayout(self)

        grp = QGroupBox("Project / פרויקט")
        form = QFormLayout(grp)
        form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        self.edit_name = QLineEdit()
        self.edit_name.setMaxLength(MAX_USER_NAME)
        self.edit_name.setPlaceholderText(f"עד {MAX_USER_NAME} תווים / up to "
                                          f"{MAX_USER_NAME} characters")
        self.edit_name.textChanged.connect(self._update_preview)
        form.addRow("Project name / שם הפרויקט:", self.edit_name)
        self.lbl_folder = QLabel()
        self.lbl_folder.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_folder.setStyleSheet("color: #555;")
        form.addRow("Folder name / שם התיקייה:", self.lbl_folder)
        row = QHBoxLayout()
        self.edit_dir = QLineEdit(parent_dir or os.path.expanduser("~"))
        btn = QPushButton("Browse… / עיון")
        btn.clicked.connect(self._browse)
        row.addWidget(self.edit_dir, 1)
        row.addWidget(btn)
        form.addRow("Save in / נתיב לשמירה:", row)
        root.addWidget(grp)

        grp = QGroupBox("Survey period / תקופת מדידה")
        form = QFormLayout(grp)
        today = QDate.currentDate()
        self.date_start = QDateEdit(today)
        self.date_end = QDateEdit(today)
        for w in (self.date_start, self.date_end):
            w.setCalendarPopup(True)
            w.setDisplayFormat(DATE_FMT)
        # Keep end >= start while the user picks dates
        self.date_start.dateChanged.connect(
            lambda d: self.date_end.setDate(d) if self.date_end.date() < d else None)
        form.addRow("Start date / תאריך תחילת מדידה:", self.date_start)
        form.addRow("End date / תאריך סוף מדידה:", self.date_end)
        root.addWidget(grp)

        grp = QGroupBox("Configuration / קונפיגורציה")
        form = QFormLayout(grp)
        self.combo_class = QComboBox()
        self.combo_class.addItems(list(CLASSES))
        self.combo_class.setCurrentText(leveling_class if leveling_class in CLASSES else "H3")
        self.lbl_class = QLabel()
        self.lbl_class.setStyleSheet("color: #555;")
        self.combo_class.currentTextChanged.connect(
            lambda c: self.lbl_class.setText(self._descs.get(c, "")))
        self.lbl_class.setText(self._descs.get(self.combo_class.currentText(), ""))
        crow = QHBoxLayout()
        crow.addWidget(self.combo_class)
        crow.addWidget(self.lbl_class, 1)
        form.addRow("CLASS:", crow)
        self.combo_method = QComboBox()
        self.combo_method.addItems(list(METHODS))
        self.combo_method.setCurrentText(method if method in METHODS else "BFFB")
        form.addRow("METHOD:", self.combo_method)
        root.addWidget(grp)

        info = QLabel("ייווצר GeoPackage אחד לפרויקט, עם שכבות תכנון ריקות (נקודות וקווים) לעריכה.\n"
                      "One project GeoPackage is created, with empty planning point and line layers.")
        info.setStyleSheet("color: #555;")
        root.addWidget(info)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Create / צור")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)

    # ------------------------------------------------------------- helpers
    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Save the project in / תיקיית שמירה",
                                             self.edit_dir.text() or os.path.expanduser("~"))
        if d:
            self.edit_dir.setText(d)

    def project_name(self) -> str:
        return make_project_name(self.edit_name.text(), self._when, max_len=MAX_USER_NAME)

    def _update_preview(self):
        self.lbl_folder.setText(self.project_name() if sanitize_name(
            self.edit_name.text(), MAX_USER_NAME) else "—")

    @staticmethod
    def _iso(qdate) -> str:
        return qdate.toString("yyyy-MM-dd")

    def _accept(self):
        problems = []
        if not sanitize_name(self.edit_name.text(), MAX_USER_NAME):
            problems.append("יש להזין שם פרויקט / enter a project name")
        parent = self.edit_dir.text().strip()
        if not parent or not os.path.isdir(parent):
            problems.append("תיקיית השמירה לא קיימת / the save folder does not exist")
        else:
            target = os.path.join(parent, self.project_name())
            if os.path.exists(target):
                problems.append(f"התיקייה כבר קיימת / folder already exists:\n{target}")
        msg = validate_survey_dates(self._iso(self.date_start.date()),
                                    self._iso(self.date_end.date()))
        if msg:
            problems.append(msg)
        if problems:
            QMessageBox.warning(self, "New Project / פרויקט חדש", "\n".join(problems))
            return
        self.accept()

    def values(self) -> dict:
        return {
            "title": sanitize_name(self.edit_name.text(), MAX_USER_NAME),
            "project_name": self.project_name(),
            "parent_dir": os.path.abspath(self.edit_dir.text().strip()),
            "survey_start": self._iso(self.date_start.date()),
            "survey_end": self._iso(self.date_end.date()),
            "leveling_class": self.combo_class.currentText(),
            "method": self.combo_method.currentText(),
            "when": self._when,
        }
