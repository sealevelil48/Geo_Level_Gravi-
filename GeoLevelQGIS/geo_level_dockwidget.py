"""
geo_level_dockwidget.py
QGIS Dock Widget for Geo Level Gravi — 4-tab layout matching app.py.

Left panel  : file list + Add Files + Toggle Dir/Use + class selector
Right panel : QTabWidget
    Tab 0  Line Details   — setup table for selected line
    Tab 1  Validation     — all-lines table (File/Start/End/Setups/Dist/dH/Status/Details)
                            + Toggle Direction / Toggle Use / Refresh buttons
    Tab 2  Analysis       — read-only QTextEdit for loop/double-run output
    Tab 3  Log            — read-only QTextEdit for general log messages
"""

import os
from qgis.PyQt.QtWidgets import (
    QDockWidget, QWidget, QHBoxLayout, QVBoxLayout,
    QListWidget, QTabWidget, QTableWidget, QTableWidgetItem,
    QPushButton, QLabel, QTextEdit, QSplitter, QHeaderView,
    QAbstractItemView, QGroupBox, QComboBox, QFileDialog,
    QMessageBox, QMenu, QAction, QLineEdit
)
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFont


# Files the plugin can load (drag-and-drop and "+ Add Files")
SUPPORTED_EXTENSIONS = (".dat", ".raw", ".gsi", ".fa0", ".fa1", ".rez")


def collect_measurement_files(paths, max_files: int = 5000):
    """Supported measurement files among *paths*: files are kept when their
    extension is supported, folders are searched recursively.  Sorted, no
    duplicates; at most *max_files*."""
    import os
    out, seen = [], set()

    def _add(fp):
        key = os.path.normcase(os.path.abspath(fp))
        if key not in seen and fp.lower().endswith(SUPPORTED_EXTENSIONS):
            seen.add(key)
            out.append(fp)

    for p in paths or []:
        if not p:
            continue
        if os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                dirs.sort()
                for f in sorted(files):
                    _add(os.path.join(root, f))
                    if len(out) >= max_files:
                        return out
        elif os.path.isfile(p):
            _add(p)
        if len(out) >= max_files:
            break
    return out


class _DropListWidget(QListWidget):
    """'Leveling Lines' list that accepts measurement files / folders dropped
    from Windows Explorer and emits them as one batch."""

    files_dropped = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DropOnly)
        self.setToolTip("Drag measurement files (.DAT .RAW .GSI .FA0 .FA1 .rez) or "
                        "folders here, or a project (.gpkg) to open it")

    @staticmethod
    def _local_paths(event):
        md = event.mimeData()
        if md is None or not md.hasUrls():
            return []
        return [u.toLocalFile() for u in md.urls() if u.isLocalFile()]

    def dragEnterEvent(self, event):
        if self._local_paths(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._local_paths(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        paths = self._local_paths(event)
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        self.files_dropped.emit(paths)


DEFAULT_CLASS = "H3"
DEFAULT_METHOD = "BFFB"
MEASURE_METHODS = ("BF", "BFFB", "BBFF")

CLASS_DESCRIPTIONS = {
    "H1": "H1 -- +/-3 mm*sqrt(km)  |  BFFB  |  sight <= 30 m",
    "H2": "H2 -- +/-5 mm*sqrt(km)  |  BFFB  |  sight <= 40 m",
    "H3": "H3 -- +/-10 mm*sqrt(km) |  BFFB  |  sight <= 50 m  (default)",
    "H4": "H4 -- +/-20 mm*sqrt(km) |  BF    |  sight <= 80 m",
    "H5": "H5 -- +/-30 mm*sqrt(km) |  BF    |  sight <= 100 m",
    "H6": "H6 -- +/-60 mm*sqrt(km) |  BF    |  sight <= 100 m",
}

VAL_COLS = ["File", "Start", "End", "Setups", "Distance (m)", "dH (m)", "Status", "Details"]

# Amber colour used for Manager Override rows
AMBER_COLOR = QColor("#FF8F00")          # text
AMBER_BG    = QColor(255, 191, 0)        # row background (amber/orange per spec)


class GeoLevelDockWidget(QDockWidget):
    """Main dock widget."""

    line_selected         = pyqtSignal(int)
    # "Select on map" button: True = the map click-to-select tool is active
    map_pick_toggled      = pyqtSignal(bool)
    adjust_line_requested = pyqtSignal(int)
    lsa_requested         = pyqtSignal()
    files_added           = pyqtSignal(list, str, str)
    double_runs_requested = pyqtSignal()
    loops_requested       = pyqtSignal()
    override_changed      = pyqtSignal(str, str)  # (filename, new_status_value)
    # Point Settings: list of point IDs to edit ([] = every point in the project)
    edit_points_requested = pyqtSignal(list)
    # A line object was edited in place (e.g. direction toggled) -> autosave
    line_modified         = pyqtSignal(int)
    # project precision class chosen in the dock ("H1".."H6")
    project_class_changed = pyqtSignal(str)
    # project measure method chosen in the dock ("BF" | "BFFB" | "BBFF")
    project_method_changed = pyqtSignal(str)
    # a project file (.glp / .gpkg) was dropped on the list
    project_open_requested = pyqtSignal(str)
    # every dock log() entry (level, source, text) - the project .log file
    log_written = pyqtSignal(str, str, str)

    def __init__(self, parent=None):
        super().__init__("Geo Level Gravi", parent)
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.setMinimumWidth(760)

        self._lines       = []
        self._val_results = []
        self._current_idx = -1

        self._build_ui()

    # ------------------------------------------------------------------ #
    # UI construction
    # ------------------------------------------------------------------ #

    def _build_ui(self):
        root = QWidget()
        self.setWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(4, 4, 4, 4)

        splitter = QSplitter(Qt.Horizontal)
        layout.addWidget(splitter)
        splitter.addWidget(self._build_left_panel())
        splitter.addWidget(self._build_right_panel())
        splitter.setSizes([220, 540])

    # ── Left panel ──────────────────────────────────────────────────── #

    def _build_left_panel(self):
        panel = QWidget()
        vbox = QVBoxLayout(panel)
        vbox.setContentsMargins(0, 0, 0, 0)

        lbl = QLabel("Leveling Lines")
        lbl.setStyleSheet("font-weight: bold;")
        vbox.addWidget(lbl)

        # Filter the files by a point name ("6191" -> every line that starts,
        # ends or passes through a point whose name begins with 6191)
        self.line_filter = QLineEdit()
        self.line_filter.setPlaceholderText("🔍 Search point / חיפוש נקודה")
        self.line_filter.setClearButtonEnabled(True)
        self.line_filter.setToolTip(
            "Show only the lines in which a point whose name starts with this text "
            "appears (start, end or a setup point). Also matches the file name.")
        self.line_filter.textChanged.connect(self._apply_line_filter)
        vbox.addWidget(self.line_filter)
        self.lbl_filter = QLabel("")
        self.lbl_filter.setStyleSheet("color: #666; font-size: 8pt;")
        self.lbl_filter.setVisible(False)
        vbox.addWidget(self.lbl_filter)

        self.line_list = _DropListWidget()
        self.line_list.files_dropped.connect(self._on_files_dropped)
        self.line_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.line_list.currentRowChanged.connect(self._on_line_selected)
        self.line_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.line_list.customContextMenuRequested.connect(self._on_line_list_context_menu)
        vbox.addWidget(self.line_list)

        btn_add = QPushButton("+ Add Files")
        btn_add.clicked.connect(self._on_add_files)
        vbox.addWidget(btn_add)

        toggle_row = QHBoxLayout()
        self.btn_toggle_dir = QPushButton("Toggle Dir")
        self.btn_toggle_dir.setToolTip("Reverse direction of selected line")
        self.btn_toggle_dir.setEnabled(False)
        self.btn_toggle_dir.clicked.connect(self._on_toggle_dir)
        toggle_row.addWidget(self.btn_toggle_dir)

        self.btn_toggle_use = QPushButton("Toggle Use")
        self.btn_toggle_use.setToolTip("Include / exclude selected line from adjustment")
        self.btn_toggle_use.setEnabled(False)
        self.btn_toggle_use.clicked.connect(self._on_toggle_use)
        toggle_row.addWidget(self.btn_toggle_use)
        vbox.addLayout(toggle_row)

        self.btn_map_pick = QPushButton("🖱 Select on Map / בחירה במפה")
        self.btn_map_pick.setCheckable(True)
        self.btn_map_pick.setToolTip(
            "Click a leveling line on the map to select it here. Dragging still "
            "pans the map. Turn off to go back to the previous map tool.")
        self.btn_map_pick.toggled.connect(self.map_pick_toggled.emit)
        vbox.addWidget(self.btn_map_pick)

        grp = QGroupBox("Precision Class")
        gvbox = QVBoxLayout(grp)
        gvbox.setSpacing(4)

        # ONE class and ONE method for the whole project (defaults H3 / BFFB)
        crow = QHBoxLayout()
        lbl_cls = QLabel("Class:")
        lbl_cls.setFixedWidth(52)
        crow.addWidget(lbl_cls)
        self.class_combo = QComboBox()
        self.class_combo.addItems(["H1", "H2", "H3", "H4", "H5", "H6"])
        self.class_combo.setCurrentText(DEFAULT_CLASS)
        self.class_combo.setToolTip("Precision class of the project - applies to every "
                                    "line. Changing it re-validates all lines and saves "
                                    "to the project GeoPackage.")
        crow.addWidget(self.class_combo, 1)
        gvbox.addLayout(crow)
        mrow = QHBoxLayout()
        lbl_m = QLabel("Method:")
        lbl_m.setFixedWidth(52)
        mrow.addWidget(lbl_m)
        self.method_combo = QComboBox()
        self.method_combo.addItems(list(MEASURE_METHODS))
        self.method_combo.setCurrentText(DEFAULT_METHOD)
        self.method_combo.setToolTip("Measure method of the project - applies to every "
                                     "line (H1-H3 require BFFB). Changing it re-validates "
                                     "all lines and saves to the project GeoPackage.")
        mrow.addWidget(self.method_combo, 1)
        gvbox.addLayout(mrow)
        self.class_lbl = QLabel(CLASS_DESCRIPTIONS[DEFAULT_CLASS])
        self.class_lbl.setWordWrap(True)
        self.class_lbl.setStyleSheet("color: #555;")
        gvbox.addWidget(self.class_lbl)
        self.class_combo.currentTextChanged.connect(
            lambda c: self.class_lbl.setText(CLASS_DESCRIPTIONS.get(c, ""))
        )
        # a user change re-validates the project (the plugin listens)
        self.class_combo.currentTextChanged.connect(self.project_class_changed.emit)
        self.method_combo.currentTextChanged.connect(self.project_method_changed.emit)
        vbox.addWidget(grp)

        return panel

    # ── Right panel ─────────────────────────────────────────────────── #

    def _build_right_panel(self):
        panel = QWidget()
        vbox = QVBoxLayout(panel)
        vbox.setContentsMargins(0, 0, 0, 0)

        self.tabs = QTabWidget()
        vbox.addWidget(self.tabs)

        self.tabs.addTab(self._build_details_tab(),    "Line Details")
        self.tabs.addTab(self._build_validation_tab(), "Validation")
        self.tabs.addTab(self._build_analysis_tab(),   "Analysis")
        self.tabs.addTab(self._build_log_tab(),        "Log")

        return panel

    # ── Tab 0: Line Details ─────────────────────────────────────────── #

    def _build_details_tab(self):
        w = QWidget()
        vbox = QVBoxLayout(w)

        self.line_info_lbl = QLabel("No line selected")
        self.line_info_lbl.setStyleSheet("font-weight: bold; padding: 2px;")
        vbox.addWidget(self.line_info_lbl)


        self.setup_table = QTableWidget(0, 6)
        self.setup_table.setHorizontalHeaderLabels(
            ["#", "From", "To", "Backsight (m)", "Foresight (m)", "Distance (m)"]
        )
        self.setup_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.setup_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setup_table.setAlternatingRowColors(True)
        vbox.addWidget(self.setup_table)

        btn_row = QHBoxLayout()
        self.btn_adjust_line = QPushButton("Adjust This Line")
        self.btn_adjust_line.setEnabled(False)
        self.btn_adjust_line.clicked.connect(self._on_adjust_line)
        btn_row.addWidget(self.btn_adjust_line)

        self.btn_edit_points = QPushButton("Edit Points… / הגדרות נקודה")
        self.btn_edit_points.setToolTip(
            "Point Settings: re-select the database benchmark for any point "
            "without reloading the measurement files"
        )
        self.btn_edit_points.setEnabled(False)
        self.btn_edit_points.clicked.connect(lambda: self.edit_points_requested.emit([]))
        btn_row.addWidget(self.btn_edit_points)
        vbox.addLayout(btn_row)

        return w

    # ── Tab 1: Validation ───────────────────────────────────────────── #

    def _build_validation_tab(self):
        w = QWidget()
        vbox = QVBoxLayout(w)

        # Toolbar buttons
        btn_row = QHBoxLayout()
        btn_tog_dir = QPushButton("Toggle Direction")
        btn_tog_dir.clicked.connect(self._on_toggle_dir)
        btn_row.addWidget(btn_tog_dir)

        btn_tog_use = QPushButton("Toggle Use")
        btn_tog_use.clicked.connect(self._on_toggle_use)
        btn_row.addWidget(btn_tog_use)

        btn_refresh = QPushButton("Refresh")
        btn_refresh.clicked.connect(self._refresh_val_table)
        btn_row.addWidget(btn_refresh)

        btn_export_xl = QPushButton("Export to Excel")
        btn_export_xl.setToolTip("Export validation table to .xlsx")
        btn_export_xl.clicked.connect(self._export_validation_to_excel)
        btn_row.addWidget(btn_export_xl)

        btn_row.addStretch()
        vbox.addLayout(btn_row)

        # All-lines validation table
        self.val_table = QTableWidget(0, len(VAL_COLS))
        self.val_table.setHorizontalHeaderLabels(VAL_COLS)
        self.val_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.val_table.horizontalHeader().setStretchLastSection(True)
        self.val_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.val_table.setAlternatingRowColors(True)
        self.val_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.val_table.itemSelectionChanged.connect(self._on_val_table_selection_changed)
        self.val_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.val_table.customContextMenuRequested.connect(self._on_val_table_context_menu)
        vbox.addWidget(self.val_table)

        # Per-line detail text
        self.val_detail_text = QTextEdit()
        self.val_detail_text.setReadOnly(True)
        self.val_detail_text.setMaximumHeight(100)
        self.val_detail_text.setFont(QFont("Courier New", 8))
        self.val_detail_text.setPlaceholderText("Select a row to see validation details...")
        vbox.addWidget(self.val_detail_text)

        return w

    # ── Tab 2: Analysis ─────────────────────────────────────────────── #

    def _build_analysis_tab(self):
        w = QWidget()
        vbox = QVBoxLayout(w)

        # Action buttons row
        btn_row = QHBoxLayout()
        btn_dr = QPushButton("Detect Double-Runs")
        btn_dr.clicked.connect(self.double_runs_requested.emit)
        btn_row.addWidget(btn_dr)

        btn_loops = QPushButton("Find Loops")
        btn_loops.clicked.connect(self.loops_requested.emit)
        btn_row.addWidget(btn_loops)

        btn_lsa = QPushButton("Network Adjustment (LSA)")
        btn_lsa.clicked.connect(self.lsa_requested.emit)
        btn_row.addWidget(btn_lsa)

        vbox.addLayout(btn_row)

        # Results sub-tabs
        self.analysis_tabs = QTabWidget()
        vbox.addWidget(self.analysis_tabs)

        # Sub-tab: Double-Runs
        dr_widget = QWidget()
        dr_vbox = QVBoxLayout(dr_widget)
        self.double_run_table = QTableWidget(0, 9)
        self.double_run_table.setHorizontalHeaderLabels([
            "Pair", "Forward File", "Return File",
            "Mean dH (m)", "Misclosure (mm)", "Tolerance (mm)", "Status", "Reason",
            "DB Check (mm)"
        ])
        self.double_run_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.double_run_table.horizontalHeader().setStretchLastSection(True)
        self.double_run_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.double_run_table.setAlternatingRowColors(True)
        dr_vbox.addWidget(self.double_run_table)
        self.analysis_tabs.addTab(dr_widget, "Double-Runs")

        # Sub-tab: Loops
        loop_widget = QWidget()
        loop_vbox = QVBoxLayout(loop_widget)
        self.loop_table = QTableWidget(0, 7)
        self.loop_table.setHorizontalHeaderLabels([
            "Loop ID", "Path", "Distance (m)",
            "Misclosure (mm)", "Tolerance (mm)", "Status", "DB Check (mm)"
        ])
        self.loop_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.loop_table.horizontalHeader().setStretchLastSection(True)
        self.loop_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.loop_table.setAlternatingRowColors(True)
        loop_vbox.addWidget(self.loop_table)
        self.analysis_tabs.addTab(loop_widget, "Loops")

        return w

    # ── Tab 3: Log ──────────────────────────────────────────────────── #

    def _build_log_tab(self):
        w = QWidget()
        vbox = QVBoxLayout(w)
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setFont(QFont("Courier New", 9))
        self.log_text.setPlaceholderText(
            "All plugin messages appear here in real time: processing steps, "
            "warnings, errors, timings and QGIS log messages of this plugin.")
        self.log_text.document().setMaximumBlockCount(50000)
        vbox.addWidget(self.log_text)

        row = QHBoxLayout()
        btn_export = QPushButton("Export Log...")
        btn_export.setToolTip("Save the complete log to a .log / .txt file (UTF-8)")
        btn_export.clicked.connect(self._on_export_log)
        row.addWidget(btn_export)
        btn_clear = QPushButton("Clear Log")
        btn_clear.clicked.connect(self.log_text.clear)
        row.addWidget(btn_clear)
        row.addStretch()
        vbox.addLayout(row)
        self.btn_export_log = btn_export
        return w

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def load_lines(self, lines, val_results):
        """Populate left list and validation table."""
        self._lines       = lines
        self._val_results = val_results

        # Left list
        self.line_list.clear()
        for i, line in enumerate(lines):
            self.line_list.addItem(self._line_label(line))
            self.line_list.item(i).setForeground(self._list_item_color(i))

        if lines:
            self.line_list.setCurrentRow(0)
        self.btn_edit_points.setEnabled(bool(lines))

        self._refresh_val_table()
        self._apply_line_filter()

    def populate_line_details(self, line):
        """Fill the Line Details tab for a given LevelingLine."""
        dist_str = "{:.2f}".format(line.total_distance)
        dh_str   = "{:.4f}".format(line.total_height_diff)
        self.line_info_lbl.setText(
            "Line: " + (line.start_point or "?") + " -> " + (line.end_point or "?")
            + "  |  Dist: " + dist_str + " m  |  dH: " + dh_str + " m"
        )
        self._populate_setup_table(line)

    def set_project_settings(self, cls=None, method=None):
        """Show the project's class / method without emitting a change
        (project load, New Project)."""
        for combo, val in ((self.class_combo, cls), (self.method_combo, method)):
            if val and combo.findText(val) >= 0:
                combo.blockSignals(True)
                combo.setCurrentText(val)
                combo.blockSignals(False)
        self.class_lbl.setText(CLASS_DESCRIPTIONS.get(self.class_combo.currentText(), ""))

    def get_selected_method(self):
        return self.method_combo.currentText()

    def update_validation_tab(self, line):
        """Sync validation detail text when a line is selected."""
        for i, ln in enumerate(self._lines):
            if ln is line and i < len(self._val_results):
                _, vr = self._val_results[i]
                self._show_val_detail(vr)
                return

    def show_analysis_result(self, text):
        """Append text to the Log tab (analysis text output)."""
        self.log_text.append(text)
        self.log_written.emit("INFO", "analysis", str(text))
        self.tabs.setCurrentIndex(3)  # Log tab

    def show_adjustment_result(self, text):
        """Append text to the Log tab (backward-compat alias)."""
        self.log_text.append(text)
        self.log_written.emit("INFO", "adjustment", str(text))
        self.tabs.setCurrentIndex(3)

    _LOG_COLORS = {"WARNING": "#E65100", "ERROR": "#C62828",
                   "CRITICAL": "#C62828", "TIMING": "#1565C0"}

    def log(self, text, level="INFO", source="plugin"):
        """Append a timestamped message to the Log tab."""
        self.append_log_entry(level, source, text)
        self.log_written.emit(str(level), str(source), str(text))

    def append_log_entry(self, level, source, message):
        """Slot for the plugin LogHub: one formatted, colour-coded entry."""
        import html
        from geo_level_log import format_entry
        line = format_entry(str(level).upper(), source, message)
        color = self._LOG_COLORS.get(str(level).upper())
        body = html.escape(line).replace("\n", "<br>").replace("  ", "&nbsp;&nbsp;")
        if color:
            body = f'<span style="color:{color}">{body}</span>'
        self.log_text.append(f'<span style="white-space:pre">{body}</span>')

    def _on_export_log(self):
        """Save the whole Log tab to a .log / .txt file."""
        import datetime as _dt
        from geo_level_log import write_log_file
        text = self.log_text.toPlainText()
        if not text.strip():
            QMessageBox.information(self, "Geo Level Gravi", "The log is empty.")
            return
        name = getattr(self, "project_name", "") or "GeoLevel"
        default = f"{name}_log_{_dt.datetime.now():%d_%m_%Y_%H_%M}.log"
        start_dir = getattr(self, "export_dir", "") or ""
        path, flt = QFileDialog.getSaveFileName(
            self, "Export Log", os.path.join(start_dir, default),
            "Log files (*.log);;Text files (*.txt);;All files (*)")
        if not path:
            return
        if "*.txt" in (flt or "") and not os.path.splitext(path)[1]:
            path += ".txt"
        try:
            written = write_log_file(path, text, getattr(self, "project_name", ""))
        except OSError as e:
            QMessageBox.warning(self, "Export Log", f"Could not write the log file:\n{e}")
            return
        self.log(f"Log exported to {written}")

    def get_selected_class(self):
        return self.class_combo.currentText()

    def get_current_index(self):
        return self.line_list.currentRow()

    # ------------------------------------------------------------------ #
    # Point-name filter of the Leveling Lines list
    # ------------------------------------------------------------------ #

    @staticmethod
    def _norm_pid(text) -> str:
        """'6191/ב' / '6191 B' -> '6191ב' / '6191B' (separators dropped)."""
        import re
        return re.sub(r"[\s/\-_.]", "", str(text or "")).upper()

    @classmethod
    def line_matches(cls, line, query: str) -> bool:
        """True when *line* holds a point whose name starts with *query*
        (separators ignored: '6191' finds 6191/ב, 6191B, 6191/MPI), or the
        file name contains it."""
        q = cls._norm_pid(query)
        if not q:
            return True
        names = [line.start_point, line.end_point]
        for st in getattr(line, "setups", []) or []:
            names.append(getattr(st, "from_point", None))
            names.append(getattr(st, "to_point", None))
        for n in names:
            if n and cls._norm_pid(n).startswith(q):
                return True
        return q in cls._norm_pid(os.path.basename(getattr(line, "filename", "") or ""))

    def _apply_line_filter(self, *_args) -> None:
        """Hide the list rows that do not match the search box (rows stay
        in place, so row index == line index everywhere)."""
        query = self.line_filter.text().strip() if hasattr(self, "line_filter") else ""
        shown = 0
        for i, line in enumerate(self._lines):
            item = self.line_list.item(i)
            if item is None:
                continue
            ok = self.line_matches(line, query)
            item.setHidden(not ok)
            shown += int(ok)
        if query:
            self.lbl_filter.setText(f"{shown} of {len(self._lines)} lines contain '{query}'")
            self.lbl_filter.setVisible(True)
            cur = self.line_list.currentRow()
            if (cur < 0 or self.line_list.item(cur) is None
                    or self.line_list.item(cur).isHidden()):
                first = next((i for i in range(self.line_list.count())
                              if not self.line_list.item(i).isHidden()), -1)
                if first >= 0:
                    self.line_list.setCurrentRow(first)
        else:
            self.lbl_filter.setVisible(False)

    def select_row(self, idx: int) -> None:
        """Highlight line *idx* in the list (and its details / validation)
        WITHOUT emitting line_selected - used when the map selected it."""
        if not (0 <= idx < len(self._lines)):
            return
        item = self.line_list.item(idx)
        if item is not None and item.isHidden():
            # selected on the map but filtered out: clear the filter
            self.line_filter.blockSignals(True)
            self.line_filter.clear()
            self.line_filter.blockSignals(False)
            self._apply_line_filter()
        self.line_list.blockSignals(True)
        self.line_list.setCurrentRow(idx)
        self.line_list.blockSignals(False)
        if item is not None:
            self.line_list.scrollToItem(item, QAbstractItemView.PositionAtCenter)
        self._current_idx = idx
        line = self._lines[idx]
        self.populate_line_details(line)
        if idx < len(self._val_results):
            _, vr = self._val_results[idx]
            self._show_val_detail(vr)
        self.btn_adjust_line.setEnabled(True)
        self.btn_toggle_dir.setEnabled(True)
        self.btn_toggle_use.setEnabled(True)
        self.val_table.blockSignals(True)
        self.val_table.selectRow(idx)
        self.val_table.blockSignals(False)

    def select_line_by_filename(self, filename):
        for i, line in enumerate(self._lines):
            if (os.path.basename(line.filename) == os.path.basename(filename)
                    or line.filename == filename):
                self.line_list.blockSignals(True)
                self.line_list.setCurrentRow(i)
                self.line_list.blockSignals(False)
                self._current_idx = i
                self.populate_line_details(line)
                self.tabs.setCurrentIndex(0)
                return

    # ------------------------------------------------------------------ #
    # Private helpers
    # ------------------------------------------------------------------ #

    def _refresh_val_table(self):
        """Rebuild the Validation tab table from current lines + results."""
        self.val_table.setRowCount(0)
        for i, line in enumerate(self._lines):
            row = self.val_table.rowCount()
            self.val_table.insertRow(row)

            used             = getattr(line, "is_used", True)
            override         = getattr(line, "manager_override", False)
            is_valid         = True
            details          = ""
            if i < len(self._val_results):
                _, vr = self._val_results[i]
                is_valid = vr.is_valid
                errs = list(vr.errors) + list(vr.warnings)
                details = errs[0] if errs else ("OK" if is_valid else "See errors")

            if not used:
                status_str = "EXCLUDED"
            elif override and not is_valid:
                status_str = "Valid by Manager"
            else:
                status_str = "VALID" if is_valid else "INVALID"

            dist_str = "{:.1f}".format(line.total_distance)
            dh_str   = "{:.4f}".format(line.total_height_diff)

            values = [
                os.path.basename(line.filename),
                line.start_point or "",
                line.end_point   or "",
                str(len(line.setups)),
                dist_str,
                dh_str,
                status_str,
                details,
            ]
            for col, val in enumerate(values):
                item = QTableWidgetItem(val)
                item.setTextAlignment(Qt.AlignCenter)
                if not used:
                    item.setForeground(QColor("#888888"))
                elif override and not is_valid:
                    item.setBackground(AMBER_BG)
                    if col == 6:
                        item.setForeground(AMBER_COLOR)
                        item.setFont(QFont("", -1, QFont.Bold))
                elif is_valid:
                    if col == 6:
                        item.setForeground(QColor("#2e7d32"))
                else:
                    if col == 6:
                        item.setForeground(QColor("#c62828"))
                self.val_table.setItem(row, col, item)

    def _show_val_detail(self, vr):
        lines_out = []
        for err in vr.errors:
            lines_out.append("ERROR: " + err)
        for warn in vr.warnings:
            lines_out.append("WARN:  " + warn)
        self.val_detail_text.setPlainText(
            "\n".join(lines_out) if lines_out else "No issues found."
        )

    def _populate_setup_table(self, line):
        self.setup_table.setRowCount(len(line.setups))
        for row, s in enumerate(line.setups):
            dist = (s.distance_back or 0) + (s.distance_fore or 0)
            bs = "{:.5f}".format(s.backsight_reading) if s.backsight_reading is not None else "--"
            fs = "{:.5f}".format(s.foresight_reading) if s.foresight_reading is not None else "--"
            for col, val in enumerate([
                str(s.setup_number), s.from_point, s.to_point,
                bs, fs, "{:.2f}".format(dist)
            ]):
                item = QTableWidgetItem(val)
                item.setTextAlignment(Qt.AlignCenter)
                self.setup_table.setItem(row, col, item)

    # ------------------------------------------------------------------ #
    # Slots
    # ------------------------------------------------------------------ #

    def _on_line_selected(self, idx):
        if idx < 0 or idx >= len(self._lines):
            return
        self._current_idx = idx
        line = self._lines[idx]
        self.populate_line_details(line)
        if idx < len(self._val_results):
            _, vr = self._val_results[idx]
            self._show_val_detail(vr)
        self.btn_adjust_line.setEnabled(True)
        self.btn_toggle_dir.setEnabled(True)
        self.btn_toggle_use.setEnabled(True)
        # Sync val table selection
        self.val_table.blockSignals(True)
        self.val_table.selectRow(idx)
        self.val_table.blockSignals(False)
        self.line_selected.emit(idx)

    def _on_val_table_selection_changed(self):
        row = self.val_table.currentRow()
        if row < 0 or row >= len(self._lines):
            return
        self.line_list.blockSignals(True)
        self.line_list.setCurrentRow(row)
        self.line_list.blockSignals(False)
        self._current_idx = row
        self.populate_line_details(self._lines[row])
        if row < len(self._val_results):
            _, vr = self._val_results[row]
            self._show_val_detail(vr)

    def _on_line_list_context_menu(self, pos):
        """Right-click on a line → Point Settings for its two endpoints."""
        item = self.line_list.itemAt(pos)
        if item is None:
            return
        idx = self.line_list.row(item)
        if idx < 0 or idx >= len(self._lines):
            return
        line = self._lines[idx]
        pts = [p for p in (line.start_point, line.end_point) if p]
        menu = QMenu(self)
        act_ends = QAction(
            "Edit endpoints… ({})".format(" / ".join(pts) or "?"), menu
        )
        act_ends.setEnabled(bool(pts))
        act_ends.triggered.connect(
            lambda _=False, p=list(dict.fromkeys(pts)): self.edit_points_requested.emit(p)
        )
        menu.addAction(act_ends)
        act_all = QAction("Point Settings — all points…", menu)
        act_all.triggered.connect(lambda _=False: self.edit_points_requested.emit([]))
        menu.addAction(act_all)
        menu.exec_(self.line_list.viewport().mapToGlobal(pos))

    def _on_add_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "Select Measurement Files", "",
            "Geodetic Files (*.DAT *.dat *.RAW *.raw *.GSI *.gsi *.rez *.REZ *.FA0 *.fa0 *.FA1 *.fa1);;All Files (*)"
        )
        if files:
            # output folder: the open project's folder, or - for a new
            # project - the plugin asks where to create the project folder
            self.files_added.emit(files, self.class_combo.currentText(), "")

    def _on_files_dropped(self, paths):
        """Dropped files / folders: same pipeline as "+ Add Files" (parse,
        Point Verification, layers, GeoPackage).  The output folder is the
        project's current one; the plugin asks only when there is none."""
        projects = [p for p in paths if os.path.isfile(p)
                    and os.path.splitext(p)[1].lower() in (".glp", ".gpkg")]
        if projects:
            self.log(f"Dropped project file: {os.path.basename(projects[0])}")
            self.project_open_requested.emit(projects[0])
            return
        files = collect_measurement_files(paths)
        if not files:
            QMessageBox.information(
                self, "Geo Level Gravi",
                "No supported measurement files were dropped.\n"
                "Supported: .DAT .RAW .GSI .FA0 .FA1 .rez (or folders containing them),\n"
                "or a project file (.gpkg) to open it.")
            return
        self.log(f"Dropped {len(files)} file(s): "
                 + ", ".join(os.path.basename(f) for f in files[:8])
                 + (" ..." if len(files) > 8 else ""))
        self.files_added.emit(files, self.class_combo.currentText(), "")

    def _on_adjust_line(self):
        if self._current_idx >= 0:
            self.adjust_line_requested.emit(self._current_idx)

    def _on_toggle_dir(self):
        idx = self._current_idx
        if idx < 0 or idx >= len(self._lines):
            return
        line = self._lines[idx]
        try:
            line.toggle_direction()
        except AttributeError:
            line.start_point, line.end_point = line.end_point, line.start_point
            line.total_height_diff = -line.total_height_diff
        list_item = self.line_list.item(idx)
        if list_item:
            list_item.setText(self._line_label(line))
        self.populate_line_details(line)
        self._refresh_val_table()
        self.log("Toggled direction: " + line.filename)
        self.line_modified.emit(idx)

    # ------------------------------------------------------------------ #
    # Helpers — label text and list-item colour
    # ------------------------------------------------------------------ #

    @staticmethod
    def _line_label(line) -> str:
        """Return the left-panel list label for a line, including state suffix."""
        used     = getattr(line, "is_used", True)
        override = getattr(line, "manager_override", False)
        if not used:
            suffix = " [EXCL]"
        elif override:
            suffix = " [MGR]"
        else:
            suffix = ""
        return (line.start_point or "?") + " -> " + (line.end_point or "?") \
               + "  [" + line.filename + "]" + suffix

    def _list_item_color(self, idx) -> QColor:
        """Return the correct list-item foreground colour for a line."""
        if idx >= len(self._lines):
            return QColor("#2e7d32")
        line     = self._lines[idx]
        used     = getattr(line, "is_used", True)
        override = getattr(line, "manager_override", False)
        if not used:
            return QColor("#888888")
        if override:
            return AMBER_COLOR
        # colour by validation result
        if idx < len(self._val_results):
            _, vr = self._val_results[idx]
            return QColor("#2e7d32") if vr.is_valid else QColor("#c62828")
        return QColor("#2e7d32")

    # ------------------------------------------------------------------ #

    def _on_toggle_use(self):
        """
        3-way state cycle:
          NORMAL (is_used=True,  manager_override=False)
            → EXCLUDED (is_used=False, manager_override=False)
            → OVERRIDE (is_used=True,  manager_override=True)
            → NORMAL  …

        The cycle always moves forward regardless of which tab triggered
        the action — _current_idx is kept in sync by both selection handlers.
        """
        idx = self._current_idx
        if idx < 0 or idx >= len(self._lines):
            return
        line = self._lines[idx]

        from core_logic.config.models import LineStatus

        is_used  = getattr(line, "is_used",          True)
        override = getattr(line, "manager_override",  False)

        if is_used and not override:
            # NORMAL → EXCLUDED
            line.is_used          = False
            line.manager_override = False
            state_str    = "excluded"
            emit_status  = "excluded"
        elif not is_used:
            # EXCLUDED → OVERRIDE
            line.is_used          = True
            line.manager_override = True
            line.status           = LineStatus.VALID_BY_MANAGER
            state_str    = "Valid by Manager (override)"
            emit_status  = line.status.value
        else:
            # OVERRIDE → NORMAL
            line.is_used          = True
            line.manager_override = False
            # Restore the correct invalid status from ValidationResult
            if idx < len(self._val_results):
                _, vr = self._val_results[idx]
                if not vr.is_valid:
                    if not vr.endpoint_valid:
                        line.status = LineStatus.INVALID_ENDPOINT
                    elif not vr.naming_valid:
                        line.status = LineStatus.NAMING_ERROR
                    elif not vr.data_complete:
                        line.status = LineStatus.INCOMPLETE
                    elif not vr.tolerance_valid:
                        line.status = LineStatus.EXCEEDED_TOLERANCE
                    else:
                        line.status = LineStatus.INVALID_ENDPOINT
                else:
                    line.status = LineStatus.VALID
            else:
                line.status = LineStatus.VALID
            state_str    = "included (normal)"
            emit_status  = line.status.value

        list_item = self.line_list.item(idx)
        if list_item:
            list_item.setText(self._line_label(line))
            list_item.setForeground(self._list_item_color(idx))

        self._refresh_val_table()
        self.log(line.filename + " → " + state_str)
        self.override_changed.emit(line.filename, emit_status)

    def _on_val_table_context_menu(self, pos):
        """
        Right-click context menu on the Validation table.

        Offers:
          • "Force Valid (Manager Override)"  — when row is INVALID and not yet overridden
          • "Remove Manager Override"         — when row is already overridden
          • "Exclude from Adjustment"         — when row is currently included (normal or override)
          • "Re-include in Adjustment"        — when row is excluded

        All actions write through to the same (is_used, manager_override, status) fields
        used by the 3-way Toggle Use button, keeping both UI paths in sync.
        """
        row = self.val_table.rowAt(pos.y())
        if row < 0 or row >= len(self._lines):
            return

        line     = self._lines[row]
        is_used  = getattr(line, "is_used",          True)
        override = getattr(line, "manager_override",  False)
        is_valid = True
        if row < len(self._val_results):
            _, vr = self._val_results[row]
            is_valid = vr.is_valid

        menu = QMenu(self)

        # ── Override actions ───────────────────────────────────────────
        if not is_valid and not override and is_used:
            act = QAction("Force Valid (Manager Override)", self)
            act.setToolTip(
                "Include this INVALID line in all LSA calculations.\n"
                "Use only when authorised by the responsible engineer or manager."
            )
            act.triggered.connect(lambda: self._ctx_set_override(row, True))
            menu.addAction(act)
        elif override:
            act = QAction("Remove Manager Override", self)
            act.setToolTip("Revert to standard validation state.")
            act.triggered.connect(lambda: self._ctx_set_override(row, False))
            menu.addAction(act)

        menu.addSeparator()

        # ── Exclude / Re-include ───────────────────────────────────────
        if is_used:
            act2 = QAction("Exclude from Adjustment", self)
            act2.triggered.connect(lambda: self._ctx_set_excluded(row, True))
            menu.addAction(act2)
        else:
            act2 = QAction("Re-include in Adjustment", self)
            act2.triggered.connect(lambda: self._ctx_set_excluded(row, False))
            menu.addAction(act2)

        menu.exec_(self.val_table.viewport().mapToGlobal(pos))

    # -- context-menu helpers ------------------------------------------

    def _ctx_set_override(self, idx, enable):
        """Apply or remove the Manager Override directly (context-menu path)."""
        if idx < 0 or idx >= len(self._lines):
            return
        line = self._lines[idx]

        if enable:
            confirm = QMessageBox.question(
                self, "Manager Override",
                "Force-include an INVALID line in all LSA calculations.\n\n"
                "File:  {}\nLine:  {} → {}\n\n"
                "Use only with authorisation from the responsible engineer.".format(
                    os.path.basename(line.filename),
                    line.start_point, line.end_point
                ),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No
            )
            if confirm != QMessageBox.Yes:
                return

        from core_logic.config.models import LineStatus
        line.is_used          = True
        line.manager_override = enable
        if enable:
            line.status = LineStatus.VALID_BY_MANAGER
        else:
            # Restore correct invalid status from stored ValidationResult
            if idx < len(self._val_results):
                _, vr = self._val_results[idx]
                if not vr.is_valid:
                    if not vr.endpoint_valid:
                        line.status = LineStatus.INVALID_ENDPOINT
                    elif not vr.naming_valid:
                        line.status = LineStatus.NAMING_ERROR
                    elif not vr.data_complete:
                        line.status = LineStatus.INCOMPLETE
                    elif not vr.tolerance_valid:
                        line.status = LineStatus.EXCEEDED_TOLERANCE
                    else:
                        line.status = LineStatus.INVALID_ENDPOINT
                else:
                    line.status = LineStatus.VALID
            else:
                line.status = LineStatus.VALID

        list_item = self.line_list.item(idx)
        if list_item:
            list_item.setText(self._line_label(line))
            list_item.setForeground(self._list_item_color(idx))

        self._refresh_val_table()
        action = "applied" if enable else "removed"
        self.log("Manager override {} for: {}".format(action, line.filename))
        self.override_changed.emit(line.filename, line.status.value)

    def _ctx_set_excluded(self, idx, exclude):
        """Exclude or re-include a line from the context menu."""
        if idx < 0 or idx >= len(self._lines):
            return
        line = self._lines[idx]
        line.is_used = not exclude
        if exclude:
            line.manager_override = False   # can't be overridden AND excluded
        list_item = self.line_list.item(idx)
        if list_item:
            list_item.setText(self._line_label(line))
            list_item.setForeground(self._list_item_color(idx))
        self._refresh_val_table()
        self.log(line.filename + (" → excluded" if exclude else " → re-included"))
        # Emit so _on_override_changed updates the QGIS layer attribute and
        # triggers a map repaint (transparent rule for excluded lines).
        emit_status = "excluded" if exclude else line.status.value
        self.override_changed.emit(line.filename, emit_status)

    def _export_validation_to_excel(self):
        """Export the current validation table to a colour-coded .xlsx file."""
        if not self._lines:
            from qgis.PyQt.QtWidgets import QMessageBox
            QMessageBox.information(self, "Export to Excel", "No validation data to export.")
            return

        base = (getattr(self, "project_name", "") or "validation") + "_validation.xlsx"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Validation Table",
            os.path.join(getattr(self, "export_dir", "") or "", base),
            "Excel Workbook (*.xlsx)"
        )
        if not path:
            return

        try:
            import openpyxl
            from openpyxl.styles import Font, PatternFill, Alignment
        except ImportError:
            from qgis.PyQt.QtWidgets import QMessageBox
            QMessageBox.critical(
                self, "Export to Excel",
                "The 'openpyxl' library is required for Excel export.\n"
                "Install it with:  pip install openpyxl"
            )
            return

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Validation Results"

        # Header row — dark navy background, white bold text
        hdr_font = Font(bold=True, color="FFFFFF")
        hdr_fill = PatternFill(start_color="2C3E50", end_color="2C3E50", fill_type="solid")
        for col_idx, col_name in enumerate(VAL_COLS, start=1):
            cell = ws.cell(row=1, column=col_idx, value=col_name)
            cell.font = hdr_font
            cell.fill = hdr_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")

        # Data rows — colour by status
        green_fill  = PatternFill(start_color="C8E6C9", end_color="C8E6C9", fill_type="solid")
        red_fill    = PatternFill(start_color="FFCDD2", end_color="FFCDD2", fill_type="solid")
        grey_fill   = PatternFill(start_color="E0E0E0", end_color="E0E0E0", fill_type="solid")
        amber_fill  = PatternFill(start_color="FFF8E1", end_color="FFF8E1", fill_type="solid")

        for row_idx in range(self.val_table.rowCount()):
            status_item = self.val_table.item(row_idx, 6)
            status_text = status_item.text() if status_item else ""
            if status_text == "VALID":
                row_fill = green_fill
            elif status_text == "EXCLUDED":
                row_fill = grey_fill
            elif status_text == "Valid by Manager":
                row_fill = amber_fill
            else:
                row_fill = red_fill

            for col_idx in range(self.val_table.columnCount()):
                tbl_item = self.val_table.item(row_idx, col_idx)
                value = tbl_item.text() if tbl_item else ""
                cell = ws.cell(row=row_idx + 2, column=col_idx + 1, value=value)
                cell.fill = row_fill
                cell.alignment = Alignment(horizontal="center", vertical="center",
                                           wrap_text=True)

        # Auto-fit column widths (capped at 60)
        for col_cells in ws.columns:
            max_len = max((len(str(c.value or "")) for c in col_cells), default=10)
            ws.column_dimensions[col_cells[0].column_letter].width = min(max_len + 4, 60)

        wb.save(path)
        self.log("Validation table exported to: " + path)

    def clear_all(self):
        """Reset the entire dock to an empty/startup state (New Project)."""
        # Internal state
        self._lines       = []
        self._val_results = []
        self._current_idx = -1

        # Left panel
        self.line_filter.blockSignals(True)
        self.line_filter.clear()
        self.line_filter.blockSignals(False)
        self.lbl_filter.setVisible(False)
        self.line_list.clear()
        self.btn_toggle_dir.setEnabled(False)
        self.btn_toggle_use.setEnabled(False)
        self.set_project_settings(DEFAULT_CLASS, DEFAULT_METHOD)

        # Tab 0 — Line Details
        self.line_info_lbl.setText("No line selected")
        self.setup_table.setRowCount(0)
        self.btn_adjust_line.setEnabled(False)
        self.btn_edit_points.setEnabled(False)

        # Tab 1 — Validation
        self.val_table.setRowCount(0)
        self.val_detail_text.clear()

        # Tab 2 — Analysis
        self.double_run_table.setRowCount(0)
        self.loop_table.setRowCount(0)

        # Tab 3 — Log
        self.log_text.clear()
