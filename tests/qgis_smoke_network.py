"""PyQGIS smoke test: one position per point across load batches.

Files added to an open project used to be drawn on their own: every batch
estimated its unknown (PKT / MPI) points from its own lines only, so a point
measured in two batches was drawn at two places and the lines did not meet;
the point layer used yet another estimate.  Here a fake benchmark DB knows
the points that have heights in the FA0 header; the others are estimated.

Run:  QT_QPA_PLATFORM=offscreen python tests/qgis_smoke_network.py <partA.FA0> <partB.FA0>
(two halves of one FA0: same header points, different lines)
"""
import os, sys, tempfile, re
os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["HOME"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "GeoLevelQGIS"))
from qgis.core import QgsApplication, QgsProject, QgsCoordinateReferenceSystem
app = QgsApplication([], True); app.initQgis()
from qgis.PyQt.QtWidgets import QMainWindow, QDialog, QMessageBox, QFileDialog
from qgis.gui import QgsMapCanvas
from unittest import mock
for n in ("information", "warning", "critical"):
    setattr(QMessageBox, n, staticmethod(lambda *a, **k: QMessageBox.Ok))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QDialog.exec_ = lambda self: QDialog.Rejected
_PARENT = tempfile.mkdtemp()
QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: _PARENT)
win = QMainWindow(); canvas = QgsMapCanvas()
canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:2039"))
iface = mock.MagicMock(); iface.mainWindow.return_value = win; iface.mapCanvas.return_value = canvas
import geo_level_plugin as glp, geolevel_db_manager as dbm

PART_A, PART_B = sys.argv[1:3]
FAILS = []


def check(c, m):
    print(("OK   " if c else "FAIL ") + m)
    if not c:
        FAILS.append(m)


# Fake DB: header points with a height (not '.') get grid coordinates
known = {}
for line in open(PART_A, encoding="latin-1").read().splitlines()[1:37]:
    parts = line.split()
    if len(parts) >= 2 and parts[1] != ".":
        k = len(known)
        known[parts[0]] = (180000.0 + (k % 6) * 900.0, 650000.0 + (k // 6) * 700.0)
M = dbm.get_db_manager().__class__
_building = {"on": False}
M.is_configured = lambda self: _building["on"]          # no DB during point resolution


def _resolve(self, pid):
    xy = known.get(pid)
    if xy is None:
        return None
    return dbm.BenchmarkRecord(ot_nekuda="", mispar_nekuda=0, name=pid, gova_ort=None,
                               shem_darga_gova=None, taarih_gova_ort=None,
                               ot_nekuda_kfula=None, mispar_nekuda_kfula=None,
                               x=xy[0], y=xy[1], kfar_aher_name=None, objectid=None, hearot=None)


M.resolve_benchmark = _resolve
M.seed_from_qgis_layer = lambda self, *a, **k: 0
P = glp.GeoLevelPlugin(iface); P._create_dock()
_orig_load = P._load_line_layer


def _load_with_db(*a, **k):
    _building["on"] = True
    try:
        return _orig_load(*a, **k)
    finally:
        _building["on"] = False


P._load_line_layer = _load_with_db


def point_positions():
    """pid -> set of positions: line ends and the point marker."""
    L = P._results_layer()
    pts = QgsProject.instance().mapLayersByName("Geodetic Points")
    out = {}
    for f in L.getFeatures():
        pl = f.geometry().asPolyline()
        out.setdefault(f["start_point"], {"lines": set(), "marker": set()})["lines"].add(
            (round(pl[0].x(), 1), round(pl[0].y(), 1)))
        out.setdefault(f["end_point"], {"lines": set(), "marker": set()})["lines"].add(
            (round(pl[-1].x(), 1), round(pl[-1].y(), 1)))
    for f in pts[0].getFeatures() if pts else []:
        p = f.geometry().asPoint()
        out.setdefault(str(f["point_id"]), {"lines": set(), "marker": set()})["marker"].add(
            (round(p.x(), 1), round(p.y(), 1)))
    return out


P._process_files([PART_A], "H3", "")
P._process_files([PART_B], "H3", "")
check(len(P._lines) == 46, f"46 lines in two batches ({len(P._lines)})")
check(P._layer is not None and P._results_layer().crs().authid() == "EPSG:2039",
      "line layer from the DB builder (EPSG:2039)")
pos = point_positions()
unknown = sorted(p for p in pos if p not in known)
both = [p for p in unknown if any(ln.start_point == p or ln.end_point == p for ln in P._lines[:23])
        and any(ln.start_point == p or ln.end_point == p for ln in P._lines[23:])]
check(bool(both), f"estimated points measured in both batches: {both}")
split = [p for p, v in pos.items() if len(v["lines"]) > 1]
check(not split, f"every point has ONE position across all lines (split: {split})")
off = [p for p, v in pos.items() if v["lines"] and v["marker"] and v["lines"] != v["marker"]]
check(not off, f"point markers sit where the lines meet (off: {off})")
missing = [p for p, v in pos.items() if v["lines"] and not v["marker"]]
check(not missing, f"every line end has a point marker (missing: {missing})")
check(P._network_inconsistent_points() == [], "_network_inconsistent_points() finds nothing")

print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED")
app.exitQgis(); sys.exit(1 if FAILS else 0)
