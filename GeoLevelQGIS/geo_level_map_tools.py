"""
geo_level_map_tools.py
Map tool of the Geo Level plugin.

PanPickTool behaves exactly like the QGIS Pan tool (drag = pan, wheel =
zoom), and a plain click (mouse not moved) picks the nearest leveling line
of the "Geodetic Results" layer: the plugin selects that line on the map
and in the Leveling Lines list.
"""

from qgis.PyQt.QtCore import pyqtSignal, Qt
from qgis.gui import QgsMapToolPan

CLICK_TOLERANCE_PX = 4      # movement under this is a click, not a pan
PICK_TOLERANCE_PX = 8       # search radius around the click


class PanPickTool(QgsMapToolPan):
    """Pan tool that also reports plain clicks (map coordinates)."""

    picked = pyqtSignal(object)          # QgsPointXY in map units

    def __init__(self, canvas):
        super().__init__(canvas)
        self._press = None

    def canvasPressEvent(self, e):
        self._press = e.pos() if e.button() == Qt.LeftButton else None
        super().canvasPressEvent(e)

    def canvasReleaseEvent(self, e):
        press, self._press = self._press, None
        super().canvasReleaseEvent(e)
        if press is None or e.button() != Qt.LeftButton:
            return
        if (e.pos() - press).manhattanLength() <= CLICK_TOLERANCE_PX:
            self.picked.emit(self.toMapCoordinates(e.pos()))


def nearest_feature(layer, point, canvas, tolerance_px=PICK_TOLERANCE_PX):
    """Feature of *layer* nearest to *point* (map CRS) within the pixel
    tolerance, or None."""
    from qgis.core import (QgsRectangle, QgsFeatureRequest, QgsGeometry,
                           QgsCoordinateTransform, QgsProject)
    if layer is None or not layer.isValid():
        return None
    tol = tolerance_px * canvas.mapUnitsPerPixel()
    map_crs = canvas.mapSettings().destinationCrs()
    pt = point
    if layer.crs().isValid() and map_crs.isValid() and layer.crs() != map_crs:
        xf = QgsCoordinateTransform(map_crs, layer.crs(), QgsProject.instance())
        pt = xf.transform(point)
        # tolerance in layer units (approximate, from a transformed offset)
        p2 = xf.transform(point.x() + tol, point.y())
        tol = max(abs(p2.x() - pt.x()), abs(p2.y() - pt.y())) or tol
    rect = QgsRectangle(pt.x() - tol, pt.y() - tol, pt.x() + tol, pt.y() + tol)
    probe = QgsGeometry.fromPointXY(pt)
    best, best_d = None, None
    for f in layer.getFeatures(QgsFeatureRequest().setFilterRect(rect)):
        g = f.geometry()
        if g is None or g.isEmpty():
            continue
        d = g.distance(probe)
        if d <= tol and (best_d is None or d < best_d):
            best, best_d = f, d
    return best
