"""Native Qt orthographic globe with country and experience overlays."""
from __future__ import annotations

import math
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget
from . import theme
from .travel_geo import COUNTRIES


def vector(lon, lat):
    lon, lat = math.radians(lon), math.radians(lat)
    return math.cos(lat) * math.sin(lon), math.sin(lat), math.cos(lat) * math.cos(lon)


# Convert the geometry once, independent of the currently selected era.
_GEOMETRY = [(iso, [[vector(lon, lat) for lon, lat in ring] for ring in rings])
             for iso, _name, rings in COUNTRIES]


class TravelGlobe(QWidget):
    selected = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(390)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.lon, self.lat, self.zoom = -0.12, 0.50, 1.0
        self._last = None
        self._dragged = False
        self.markers = []
        self.visited = set()
        self.selected_id = ""
        self._hit = []

    def set_data(self, markers, visited):
        self.markers, self.visited = markers, set(visited)
        self.update()

    def focus(self, item):
        self.selected_id = item["id"]
        self.lon = -math.radians(item["lon"])
        self.lat = math.radians(item["lat"])
        self.update()

    def _rotation(self):
        a, b = self.lon, self.lat
        ca, sa, cb, sb = math.cos(a), math.sin(a), math.cos(b), math.sin(b)
        def rotate(v):
            x, y, z = v
            x, z = ca*x + sa*z, ca*z - sa*x
            return x, cb*y - sb*z, sb*y + cb*z
        return rotate

    def paintEvent(self, event):
        t = theme.current_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(t["bg_2"]))
        cx, cy = self.width()/2, self.height()/2
        radius = min(self.width(), self.height()) * .44 * self.zoom
        globe = QRectF(cx-radius, cy-radius, radius*2, radius*2)
        disk = QPainterPath(); disk.addEllipse(globe)
        grad = QRadialGradient(QPointF(cx-radius*.24, cy-radius*.26), radius*1.25)
        grad.setColorAt(0, QColor(t["surface_3"])); grad.setColorAt(1, QColor(t["bg"]))
        p.fillPath(disk, grad)
        p.save(); p.setClipPath(disk)
        rotate = self._rotation()
        def xy(v):
            return QPointF(cx+v[0]*radius, cy-v[1]*radius)
        def visible_line(coords):
            path = QPainterPath(); open_ = False
            for v in coords:
                v = rotate(v)
                if v[2] >= 0:
                    if open_: path.lineTo(xy(v))
                    else: path.moveTo(xy(v))
                    open_ = True
                else: open_ = False
            p.drawPath(path)
        p.setPen(QPen(QColor(t["grid"]), .7))
        for lat in range(-75, 90, 15):
            visible_line([vector(lon, lat) for lon in range(-180, 181, 3)])
        for lon in range(-180, 180, 15):
            visible_line([vector(lon, lat) for lat in range(-90, 91, 3)])
        def intersection(a, b):
            w = a[2]/(a[2]-b[2])
            x, y = a[0]+w*(b[0]-a[0]), a[1]+w*(b[1]-a[1])
            norm = math.hypot(x, y) or 1
            return x/norm, y/norm, 0
        for iso, rings in _GEOMETRY:
            path = QPainterPath()
            for ring in rings:
                if not ring: continue
                verts = [rotate(v) for v in ring]
                clipped = []
                last = verts[-1]
                for cur in verts:
                    if (last[2] >= 0) != (cur[2] >= 0):
                        clipped.append(intersection(last, cur))
                    if cur[2] >= 0: clipped.append(cur)
                    last = cur
                if len(clipped) < 3: continue
                path.moveTo(xy(clipped[0]))
                for v in clipped[1:]: path.lineTo(xy(v))
                path.closeSubpath()
            p.setBrush(QColor(t["accent"] if iso in self.visited else t["surface_3"]))
            p.setPen(QPen(QColor(t["border_strong"]), .6))
            p.drawPath(path)
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(t["accent"]), 1.2))
        p.drawEllipse(globe)
        self._hit = []
        used = []
        for m in sorted(self.markers, key=lambda m: m["id"] == self.selected_id):
            v = rotate(vector(m["lon"], m["lat"]))
            if v[2] < .015: continue
            point = xy(v)
            if not self.rect().contains(point.toPoint()): continue
            self._hit.append((point, m["id"]))
            color = QColor(theme.GREEN if m.get("completed") else theme.GOLD if m.get("confirmed") else theme.MUTED)
            p.setPen(QPen(color, 1.6)); p.setBrush(QColor(t["bg"]))
            p.drawEllipse(point, 6, 6); p.setBrush(color); p.drawEllipse(point, 3, 3)
            if m["id"] == self.selected_id:
                p.setBrush(Qt.BrushStyle.NoBrush); p.drawEllipse(point, 10, 10)
            if any(math.hypot(point.x()-a.x(), point.y()-a.y()) < 35 for a in used) and m["id"] != self.selected_id:
                continue
            used.append(point)
            label = m["name"]
            if m.get("completed"): label += f" · L{m['completed']}"
            p.setPen(QColor(theme.TEXT))
            p.drawText(QPointF(min(point.x()+10, self.width()-p.fontMetrics().horizontalAdvance(label)-5), point.y()-7), label)
        p.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._last = e.position()
            self._dragged = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._last is not None:
            delta = e.position() - self._last
            if abs(delta.x()) + abs(delta.y()) > 1:
                self._dragged = True
            self.lon += delta.x() * .008
            self.lat = max(-1.5, min(1.5, self.lat + delta.y() * .008))
            self._last = e.position()
            self.update()

    def mouseReleaseEvent(self, e):
        if self._last is not None and not self._dragged:
            point = e.position()
            candidates = [(math.hypot(point.x()-p.x(), point.y()-p.y()), k) for p,k in self._hit]
            if candidates:
                dist, k = min(candidates)
                if dist <= 13: self.selected.emit(k)
        self._last = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, e):
        self.zoom = max(.8, min(2.4, self.zoom + e.angleDelta().y()/1200))
        self.update()
        e.accept()
