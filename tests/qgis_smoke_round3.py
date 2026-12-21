"""PyQGIS smoke test, round 3 (needs QGIS Python):
  * Leveling Lines point-name filter
  * list click -> the SAME line is selected / centred on the map (no off-by-one)
  * map pick (click) -> the line is selected in the list
  * recent projects list (5, newest first)
  * stale Geo Level layers from a QGIS project are removed
  * Point Verification: manual coordinates record, resizable remembered columns
Run:  QT_QPA_PLATFORM=offscreen python tests/qgis_smoke_round3.py <file.FA0>
"""
import os, sys, tempfile
os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["HOME"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "GeoLevelQGIS"))
from qgis.core import (QgsApplication, QgsProject, QgsVectorLayer, QgsFeature, QgsGeometry,
                       QgsPointXY, QgsLineString)
app = QgsApplication([], True); app.initQgis()
from qgis.PyQt.QtCore import QSettings, QCoreApplication
QCoreApplication.setOrganizationName("GeoLevelSmoke"); QCoreApplication.setApplicationName("smoke")
from qgis.PyQt.QtWidgets import QMainWindow, QDialog, QMessageBox, QFileDialog, QHeaderView
from qgis.gui import QgsMapCanvas
from unittest import mock
for n in ("information", "warning", "critical"):
    setattr(QMessageBox, n, staticmethod(lambda *a, **k: QMessageBox.Ok))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QDialog.exec_ = lambda self: QDialog.Rejected
_PARENT = tempfile.mkdtemp()
QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: _PARENT)
win = QMainWindow(); canvas = QgsMapCanvas(); canvas.resize(800, 600)
from qgis.core import QgsCoordinateReferenceSystem
canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:2039"))
iface = mock.MagicMock(); iface.mainWindow.return_value = win; iface.mapCanvas.return_value = canvas
import geo_level_plugin as glp, geolevel_db_manager as dbm
dbm.get_db_manager().__class__.is_configured = lambda self: False
P = glp.GeoLevelPlugin(iface); P._create_dock()
QSettings().remove(P._RECENT_KEY)
FA0 = sys.argv[1]
FAILS = []


def check(c, m):
    print(("OK   " if c else "FAIL ") + m)
    if not c:
        FAILS.append(m)


# ---------------------------------------------------------------- load
P._process_files([FA0], "H3", "")
n = len(P._lines)
check(n == 46, f"46 lines loaded ({n})")
layer = P._results_layer()
# Give every line a distinct geometry (DB is off in the test) so map tests mean something
from qgis.core import QgsCoordinateTransform, QgsCoordinateReferenceSystem as _CRS
_to_layer = QgsCoordinateTransform(_CRS("EPSG:2039"), layer.crs(), QgsProject.instance())
layer.startEditing()
for f in layer.getFeatures():
    i = P._line_index_of_feature(f)
    y = 600000 + i * 1000
    layer.changeGeometry(f.id(), QgsGeometry.fromPolylineXY(
        [_to_layer.transform(QgsPointXY(200000, y)), _to_layer.transform(QgsPointXY(200500, y))]))
layer.commitChanges()

# ---------------------------------------------------------------- filter
dock = P.dock
dock.line_filter.setText("2764")
shown = [i for i in range(dock.line_list.count()) if not dock.line_list.item(i).isHidden()]
expect = [i for i, ln in enumerate(P._lines)
          if any((p or "").replace("/", "").upper().startswith("2764") for p in (ln.start_point, ln.end_point))]
check(shown and set(expect) <= set(shown), f"filter '2764' shows its lines ({len(shown)} rows)")
check(len(shown) < n, "filter hides the other lines")
check(not dock.lbl_filter.isHidden(), "filter count label visible")
dock.line_filter.setText("")
check(all(not dock.line_list.item(i).isHidden() for i in range(n)), "clearing the filter shows all")

# ---------------------------------------------------------------- list -> map
ok_all = True
for idx in (0, 5, 17, n - 1):
    dock.line_list.setCurrentRow(idx)
    sel = layer.selectedFeatureIds()
    if len(sel) != 1 or P._line_index_of_feature(layer.getFeature(sel[0])) != idx:
        ok_all = False
    c = canvas.extent().center()
    if abs(c.y() - (600000 + idx * 1000)) > 1:
        ok_all = False
check(ok_all, "list click selects + centres the SAME line on the map (no off-by-one)")

# ---------------------------------------------------------------- map -> list
P._set_map_pick(True)
check(canvas.mapTool() is P._pick_tool and dock.btn_map_pick.isChecked(), "Select on Map tool active")
canvas.setExtent(QgsCoordinateTransform(layer.crs(), _CRS('EPSG:2039'), QgsProject.instance()).transformBoundingBox(layer.extent()))
target = 23
P._on_map_picked(QgsPointXY(200250, 600000 + target * 1000))
check(dock.line_list.currentRow() == target, f"map click selects line {target} in the list ({dock.line_list.currentRow()})")
dock.line_filter.setText("NOSUCHPOINT")             # hides every line
hidden = dock.line_list.item(target).isHidden()
P._on_map_picked(QgsPointXY(200250, 600000 + target * 1000 + 0.5))
layer.removeSelection()
P._on_map_picked(QgsPointXY(200250, 600000 + target * 1000))
check(dock.line_list.currentRow() == target and not dock.line_list.item(target).isHidden(),
      f"map click on a filtered-out line clears the filter (was hidden: {hidden})")
P._set_map_pick(False)
check(canvas.mapTool() is not P._pick_tool and not dock.btn_map_pick.isChecked(), "Select on Map off")

# ---------------------------------------------------------------- recent projects
gp1 = P._gpkg_path
check(P._recent_projects()[:1] == [os.path.abspath(gp1)], "loaded project is first in Recent Projects")
for k in range(6):
    p = os.path.join(tempfile.mkdtemp(), f"p{k}.gpkg"); open(p, "w").close()
    P._remember_project(p)
P._remember_project(gp1)
rec = P._recent_projects()
check(len(rec) == 5 and rec[0] == os.path.abspath(gp1), "max 5, re-opened project moves to the top")
from qgis.PyQt.QtWidgets import QMenu
P._recent_menu = QMenu()
P._fill_recent_menu()
check(len([a for a in P._recent_menu.actions() if a.text().startswith("&")]) == 5, "Recent menu lists 5 projects")

# ---------------------------------------------------------------- stale layers from a QGIS project
P._reset_project_state()
stale = QgsVectorLayer("LineString?crs=EPSG:2039&field=filename:string", "Geodetic Results", "memory")
stale_pts = QgsVectorLayer("Point?crs=EPSG:2039", "Geodetic Points", "memory")
cp = QgsVectorLayer("Point?crs=EPSG:2039", "נקודות בקרה", "memory")
proj = QgsProject.instance()
proj.addMapLayer(cp)
proj.addMapLayer(stale, False); P._layer_group("ביצוע").addLayer(stale)
proj.addMapLayer(stale_pts, False); P._layer_group("ביצוע").addLayer(stale_pts)
P._on_qgis_project_read()
names = [l.name() for l in proj.mapLayers().values()]
check("Geodetic Results" not in names and "Geodetic Points" not in names, "stale Geo Level layers removed")
check("נקודות בקרה" in names, "control-points layer kept")
check(proj.layerTreeRoot().findGroup("ביצוע") is None, "stale ביצוע group removed")
# leftover before a fresh file load
stale2 = QgsVectorLayer("LineString?crs=EPSG:2039&field=filename:string", "Geodetic Results", "memory")
proj.addMapLayer(stale2)
P._process_files([FA0], "H3", "")
res = proj.mapLayersByName("Geodetic Results")
check(len(res) == 1, f"fresh load: exactly one Geodetic Results layer ({len(res)})")

# ---------------------------------------------------------------- point dialog
from geo_level_point_resolution_dialog import (GeoLevelPointResolutionDialog, ManualPointDialog,
                                               is_manual_record)
dlg = GeoLevelPointResolutionDialog(["PKT26", "1111B"], {"PKT26": [], "1111B": []},
                                    search_fn=lambda p, q: [], notes={"PKT26": "x", "1111B": "y"},
                                    allow_defer=True)
hdr = dlg._table.horizontalHeader()
check(all(hdr.sectionResizeMode(c) == QHeaderView.Interactive for c in range(dlg._table.columnCount())),
      "every column is user-resizable")
check(dlg._table.columnWidth(1) >= 400, f"DB Candidate column starts wide ({dlg._table.columnWidth(1)})")
dlg._table.setColumnWidth(2, 444)
dlg.done(0)
dlg2 = GeoLevelPointResolutionDialog(["PKT26"], {"PKT26": []}, search_fn=lambda p, q: [],
                                     notes={"PKT26": "x"})
check(dlg2._table.columnWidth(2) == 444, "column width remembered")
dlg2._handling["PKT26"].setCurrentIndex(dlg2._handling["PKT26"].findData("pkt_average"))


def fake_manual_exec(self):
    self.ed_name.setText("PKT26"); self.sp_e.setValue(173553.0); self.sp_n.setValue(623619.0)
    self.ed_h.setText("52.284")
    return QDialog.Accepted
with mock.patch.object(ManualPointDialog, "exec_", fake_manual_exec):
    dlg2._on_manual_xy("PKT26")
res = dlg2.get_resolved()
r = res["records"]["PKT26"]
check(res["modes"]["PKT26"] == "use_selected" and is_manual_record(r), "📍 PKT point -> manual record, Use Selected")
check((r.x, r.y, r.gova_ort) == (173553.0, 623619.0, 52.284), "manual E/N/H kept")
check("✎" in dlg2._combos["PKT26"].currentText(), "manual record shown in the dropdown")
# persisted like a DB record
d = P._record_to_dict(r); r2 = P._record_from_dict(d)
check(is_manual_record(r2) and r2.x == r.x, "manual record survives save / reopen")

# ---------------------------------------------------------------- mapped network drive
# Windows realpath() turns a mapped drive (T:\\...) into \\\\server\\share\\...;
# a project the user opens there must still open (it silently did nothing).
P._reset_project_state()
check(not P._lines, "reset before mapped-drive test")
with mock.patch.object(glp.os.path, "realpath", lambda p: "\\\\server\\share\\" + os.path.basename(p)):
    P._open_project_file(gp1)
check(len(P._lines) == 46 and os.path.normcase(P._gpkg_path) == os.path.normcase(os.path.abspath(gp1)),
      "project on a mapped network drive opens (realpath -> UNC no longer refused)")
P._reset_project_state()
warned = []
with mock.patch.object(glp.QMessageBox, "warning", lambda *a, **k: warned.append(a[2])):
    P._open_project_file(os.path.join(tempfile.mkdtemp(), "missing.gpkg"))
check(warned and "not found" in warned[0], "missing project file -> a message, not silence")

print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
app.exitQgis(); sys.exit(1 if FAILS else 0)
