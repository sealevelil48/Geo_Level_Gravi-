"""PyQGIS smoke test (needs QGIS Python): New Project -> plan points -> load
measurement files in stages -> one GeoPackage holds planning + execution,
no .glp is written, reopening shows every loaded file; Save As / old .glp.
Run:  QT_QPA_PLATFORM=offscreen python tests/qgis_smoke_one_gpkg.py <full.FA0> <partA.FA0> <partB.FA0>
"""
import os, sys, json, tempfile, sqlite3
os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["HOME"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "GeoLevelQGIS"))
from qgis.core import QgsApplication, QgsProject, QgsFeature, QgsGeometry, QgsPointXY
app = QgsApplication([], True); app.initQgis()
from qgis.PyQt.QtWidgets import QMainWindow, QDialog, QMessageBox
from qgis.gui import QgsMapCanvas
from unittest import mock
for n in ("information", "warning", "critical"):
    setattr(QMessageBox, n, staticmethod(lambda *a, **k: QMessageBox.Ok))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QDialog.exec_ = lambda self: QDialog.Rejected
from qgis.PyQt.QtWidgets import QFileDialog
_FILES_PARENT = tempfile.mkdtemp()     # "where to create the project folder?"
QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: _FILES_PARENT)
win = QMainWindow(); canvas = QgsMapCanvas()
iface = mock.MagicMock(); iface.mainWindow.return_value = win; iface.mapCanvas.return_value = canvas
import geo_level_plugin as glp, geo_level_new_project_dialog as nd, geolevel_db_manager as dbm
dbm.get_db_manager().__class__.is_configured = lambda self: False
P = glp.GeoLevelPlugin(iface); P._create_dock()
FULL, PART_A, PART_B = sys.argv[1:4]
FAILS = []


def check(c, m):
    print(("OK   " if c else "FAIL ") + m)
    if not c:
        FAILS.append(m)


def tables(p):
    c = sqlite3.connect(p); r = sorted(x[0] for x in c.execute("select table_name from gpkg_contents")); c.close(); return r


def count(p, t):
    c = sqlite3.connect(p); n = c.execute(f'select count(*) from "{t}"').fetchone()[0]; c.close(); return n


def plan_pts():
    return QgsProject.instance().mapLayersByName("נקודות תכנון")


def dock_files():
    return sorted({os.path.abspath(ln.source_path) for ln in P._lines if getattr(ln, "source_path", None)})


def glps(folder):
    return [f for f in os.listdir(folder) if f.lower().endswith(".glp")]


def new_project(title):
    parent = tempfile.mkdtemp()

    def fake_exec(self):
        self.edit_name.setText(title); self.edit_dir.setText(parent); self._accept(); return self.result()
    with mock.patch.object(nd.GeoLevelNewProjectDialog, "exec_", fake_exec):
        P._new_project()
    return parent


def add_point(name, commit):
    lyr = plan_pts()[0]
    f = QgsFeature(lyr.fields()); f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(180000, 650000)))
    f["point_name"] = name; lyr.addFeature(f)
    if commit:
        lyr.commitChanges(False)


# 1. New Project -> only the GeoPackage
new_project("K6177")
folder, name = P._project_dir, P._project_name
gpkg = os.path.join(folder, name + ".gpkg")
check(P._plan_gpkg == gpkg and os.path.isfile(gpkg), "New Project: <name>.gpkg with planning layers")
check(glps(folder) == [], "New Project: no .glp written")
add_point("BM-1", commit=True)
add_point("BM-2", commit=False)

# 2. First files -> results into the same GeoPackage
P._process_files([PART_A], "H3", "")
n_a = len(P._lines)
check(n_a == 23, f"stage 1: {n_a} lines from part A")
check(P._gpkg_path == gpkg, "stage 1: results in the project GeoPackage")
check(sorted(f for f in os.listdir(folder) if f.endswith(".gpkg")) == [name + ".gpkg"], "one GeoPackage in folder")
check(glps(folder) == [], "stage 1: no .glp written")
check(count(gpkg, "plan_points") == 1 and plan_pts()[0].featureCount() == 2,
      "plan untouched by the execution save (committed 1 + 1 pending)")
plan_pts()[0].commitChanges(False)

# 3. Close, reopen the GeoPackage, add more files later
P._reset_project_state()
P._open_project_file(gpkg)
check(len(P._lines) == n_a and dock_files() == [os.path.abspath(PART_A)], "reopen: part A listed")
check(P.dock.line_list.count() == n_a, "reopen: dock file/line column filled")
P._process_files([PART_B], "H3", "")
check(len(P._lines) == 46, f"stage 2: {len(P._lines)} lines after adding part B")
check(P._gpkg_path == gpkg and glps(folder) == [], "stage 2: same GeoPackage, still no .glp")

# 4. Reopen again -> both files, plan points, groups
P._reset_project_state()
P._open_project_file(gpkg)
check(len(P._lines) == 46, "reopen: all 46 lines")
check(dock_files() == sorted([os.path.abspath(PART_A), os.path.abspath(PART_B)]),
      f"reopen: both loaded files in the project ({len(dock_files())})")
check(P.dock.line_list.count() == 46, "reopen: dock list shows all lines")
check(plan_pts() and plan_pts()[0].featureCount() == 2, "reopen: plan points")
t = tables(gpkg)
check(all(x in t for x in ("plan_points", "plan_lines", "project_info", "geo_lines",
                           "geo_points", "lv_lines", "lv_setups", "lv_meta")), "all tables in one file")
root = QgsProject.instance().layerTreeRoot()
tree = [(c.name(), [l.name() for l in c.findLayers()]) for c in root.children()]
check(tree == [("ביצוע", ["Geodetic Results", "Geodetic Points"]),
               ("תכנון", ["נקודות תכנון", "קווי תכנון"])], f"layer groups {tree}")
check(P._project_info.get("title") == "K6177", "project details from the GeoPackage")

# 5. Save As -> plan travels, project continues there, no .glp
other_dir = tempfile.mkdtemp()
other = os.path.join(other_dir, "copy.gpkg")
P._save_project_gpkg(other)
check(P._gpkg_path == other and P._plan_gpkg == other, "Save As: project continues in the copy")
check(count(other, "plan_points") == 2 and count(other, "lv_lines") == 46, "Save As copy: plan + execution")
check(glps(other_dir) == [], "Save As: no .glp")

# 6. Planning-only project: open + Save As
new_project("Plan only")
g2 = P._plan_gpkg
P._reset_project_state()
P._open_project_file(g2)
check(P._plan_gpkg == g2 and not P._lines and plan_pts(), "plan-only .gpkg opens as planning project")
g3 = os.path.join(tempfile.mkdtemp(), "plan_copy.gpkg")
P._save_project_gpkg(g3)
check(P._plan_gpkg == g3 and os.path.isfile(g3), "plan-only Save As")

# 7. Measured project without planning -> Add Planning Layers
P._reset_project_state()
P._process_files([FULL], "H3", "")
g4 = P._gpkg_path
check(g4 and not P._plan_gpkg, "project from files only: no planning layers")
P._add_plan_layers_to_project()
check(P._plan_gpkg == g4 and plan_pts() and count(g4, "lv_lines") == 46,
      "Add Planning Layers: added into the same GeoPackage")

# 8. Old .glp still opens (read only) and converts to the GeoPackage
old_dir = tempfile.mkdtemp()
old = os.path.join(old_dir, "old_project.glp")
json.dump({"version": 1, "class": "H3", "files": [FULL]}, open(old, "w"))
P._reset_project_state()
P._open_project_file(old)
check(len(P._lines) == 46 and P._gpkg_path.endswith(".gpkg"), "old .glp: files re-parsed into a GeoPackage")
check(json.load(open(old)) == {"version": 1, "class": "H3", "files": [FULL]}, "old .glp left untouched")

print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
app.exitQgis(); sys.exit(1 if FAILS else 0)
