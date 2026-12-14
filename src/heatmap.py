"""Heatmaps für die GUI: Durchschnitt eines Messwerts pro Abschnitt der Spur, als farbige Linie
über dem Kamerabild.

  TrackHeatmap   rechnet: sammelt die Messwerte einer Fahrt pro Punkt des Spur-Polygons
  HeatmapCurve   zeichnet: das Spur-Polygon, jeder Abschnitt in der Farbe seines Mittelwerts
  HeatmapLegend  Farbskala mit dem aktuellen Bereich, unten rechts über dem Kamerabild

Wann eine Heatmap neu beginnt und welche Messwerte sie bekommt, entscheidet gui.py.
"""

from __future__ import annotations

import numpy as np

# PySide6 vor pyqtgraph importieren, dann nimmt pyqtgraph sicher PySide6 als Qt-Anbindung
from PySide6.QtCore import QLineF, QRectF, Qt
from PySide6.QtGui import QPen
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel
import pyqtgraph as pg

# Wenig Gas blau, mittel weiß, viel Gas orange. Blau und Orange sind die beiden Farbtöne, die auch
# bei Rot-Grün-Schwäche sicher auseinanderzuhalten sind (Farbpalette nach Okabe und Ito). Weiß in
# der Mitte trennt die beiden Hälften zusätzlich über die Helligkeit, und es gibt keine Mischfarben
# wie Grün, Gelb oder Rot, die verwechselt werden könnten.
HEATMAP_COLORS = pg.ColorMap(pos=[0, 0.5, 1], color=["#0072b2", "#ffffff", "#e69f00"])
HEATMAP_LINE_WIDTH_PX = 6  # Bildschirmpixel, wie beim Tracking-Polygon


class HeatmapLegend(QFrame):
    """Farbskala einer Heatmap mit dem aktuellen Bereich, liegt unten rechts über dem Kamerabild."""

    def __init__(self, title: str, digits: int):
        super().__init__(objectName="legend")
        self.digits = digits  # Nachkommastellen der Zahlen unter der Farbskala
        layout = QGridLayout(self)
        layout.addWidget(QLabel(title), 0, 0, 1, 2)
        # Farbverlauf per Stylesheet. Die Farben kommen aus HEATMAP_COLORS, damit Legende und Linie
        # immer zusammenpassen.
        positions = np.linspace(0, 1, 5)
        colors = HEATMAP_COLORS.map(positions, mode="qcolor")
        stops = ", ".join(f"stop:{position} {color.name()}" for position, color in zip(positions, colors))
        color_bar = QLabel()
        color_bar.setFixedSize(200, 16)
        color_bar.setStyleSheet(f"background: qlineargradient(x1:0, y1:0, x2:1, y2:0, {stops});")
        layout.addWidget(color_bar, 1, 0, 1, 2)
        self.lowest_label = QLabel("-")
        self.highest_label = QLabel("-")
        layout.addWidget(self.lowest_label, 2, 0, Qt.AlignLeft)
        layout.addWidget(self.highest_label, 2, 1, Qt.AlignRight)

    def set_range(self, lowest_value: float | None, highest_value: float | None) -> None:
        for label, value in ((self.lowest_label, lowest_value), (self.highest_label, highest_value)):
            label.setText("-" if value is None else f"{value:.{self.digits}f}")


class TrackHeatmap:
    """Durchschnitt eines Messwerts (Throttle oder Geschwindigkeit) pro Punkt des Spur-Polygons,
    über alle Runden einer Fahrt. Für die nächste Fahrt legt die GUI eine neue TrackHeatmap an.

    Gemerkt wird pro Polygonpunkt statt pro Pixel: Das Auto trifft nie zweimal dasselbe Pixel,
    aber jede Position lässt sich dem nächsten Polygonpunkt zuordnen. So landen die Runden
    automatisch in denselben Fächern.
    """

    def __init__(self, lane_polygon: np.ndarray, min_range: float, fill_with_new_value: bool = False):
        self.lane_polygon = lane_polygon
        self.min_range = min_range  # Mindestbreite der Farbskala, in der Einheit des Messwerts
        # Welchen Wert die Punkte zwischen zwei Snapshots bekommen, siehe add_measurement
        self.fill_with_new_value = fill_with_new_value
        # Pro Polygonpunkt Summe und Anzahl der Werte, der Durchschnitt ist Summe durch Anzahl
        self.value_sum = np.zeros(len(lane_polygon))
        self.value_count = np.zeros(len(lane_polygon), dtype=int)
        self.last_point: int | None = None  # Polygonpunkt beim letzten Snapshot
        self.last_value: float | None = None

    def add_measurement(self, position_px: tuple[int, int], value: float | None) -> None:
        """Ordnet einen Snapshot beim Fahren dem nächsten Polygonpunkt zu. value None: nur die Position merken."""
        closest_point = int(np.argmin(np.linalg.norm(self.lane_polygon - position_px, axis=1)))
        # Zwischen zwei Snapshots fährt das Auto über mehrere Polygonpunkte (die GUI sieht nur etwa
        # jedes zweite Bild). Normalerweise bekommen diese Punkte den Wert des letzten Snapshots:
        # Beim Throttle stimmt das, weil der Arduino ihn bis zum nächsten Befehl hält, und die
        # Geschwindigkeit ändert sich zwischen zwei Snapshots kaum. Mit fill_with_new_value bekommen
        # sie den neuen Wert, wenn der für das ganze Stück gilt, wie die korrigierte Geschwindigkeit.
        fill_value = value if self.fill_with_new_value else self.last_value
        if self.last_point is not None and fill_value is not None:
            number_of_points = len(self.lane_polygon)
            # Schritte vorwärts im Kreis. Das Modulo zählt auch über die Naht, an der die Nummerierung
            # vom letzten Polygonpunkt wieder auf 0 springt.
            steps_forward = (closest_point - self.last_point) % number_of_points
            # Mehr als eine halbe Runde heißt: Das Auto ist ein Stück zurückgesprungen (Messrauschen)
            if steps_forward < number_of_points / 2:
                points_to_fill = (self.last_point + np.arange(steps_forward)) % number_of_points
                self.update_points(points_to_fill, fill_value)
        self.last_point = closest_point
        self.last_value = value

    def update_points(self, points: np.ndarray, value: float) -> None:
        """Jeder überfahrene Punkt bekommt den Wert einmal pro Runde dazu, alle Runden zählen gleich."""
        self.value_sum[points] += value
        self.value_count[points] += 1

    def calculate_mean_values(self) -> np.ndarray:
        """Durchschnitt pro Polygonpunkt, NaN für Punkte, über die das Auto noch nie gefahren ist."""
        return np.where(self.value_count > 0, self.value_sum / np.maximum(self.value_count, 1), np.nan)

    def has_values(self) -> bool:
        """False, solange noch kein Polygonpunkt einen Wert hat."""
        return bool(self.value_count.any())

    def calculate_color_range(self) -> tuple[float, float]:
        """Kleinster und größter Mittelwert, mindestens min_range auseinander. Nur mit has_values()."""
        mean_values = self.calculate_mean_values()
        lowest_value = float(np.nanmin(mean_values))
        highest_value = max(float(np.nanmax(mean_values)), lowest_value + self.min_range)
        return lowest_value, highest_value

    def interrupt(self) -> None:
        """Auto verloren oder Fahrt vorbei: Die Lücke bis zum nächsten Snapshot nicht auffüllen."""
        self.last_point = None


class HeatmapCurve(pg.GraphicsObject):
    """Spur-Polygon, bei dem jeder Abschnitt die Farbe seines Mittelwerts hat.

    Ein PlotDataItem zeichnet eine Linie immer in einer einzigen Farbe. Diese Ebene zeichnet die
    Abschnitte deshalb einzeln, jeden mit eigenem Stift. Abschnitt i geht von Polygonpunkt i zu
    Punkt i+1, der letzte zurück zum ersten. Noch nie überfahrene Abschnitte bleiben leer.
    """

    def __init__(self):
        super().__init__()
        self.segment_lines: list[QLineF] = []
        self.segment_pens: list[QPen | None] = []  # None = noch nie überfahren
        self.bounds = QRectF()

    def set_lane(self, lane_polygon: np.ndarray | None) -> None:
        """Neue Strecke: Abschnitte aus dem Polygon bilden, noch alle ungefärbt."""
        self.prepareGeometryChange()  # Qt fragt danach boundingRect() neu ab
        if lane_polygon is None:
            self.segment_lines = []
            self.bounds = QRectF()
        else:
            segment_ends = np.roll(lane_polygon, -1, axis=0)  # der letzte Abschnitt endet am ersten Punkt
            self.segment_lines = [
                QLineF(float(start[0]), float(start[1]), float(end[0]), float(end[1]))
                for start, end in zip(lane_polygon, segment_ends)
            ]
            # Etwas Rand, damit Qt die halbe Linienbreite außen nicht abschneidet
            x_min, y_min = lane_polygon.min(axis=0) - 20
            x_max, y_max = lane_polygon.max(axis=0) + 20
            self.bounds = QRectF(float(x_min), float(y_min), float(x_max - x_min), float(y_max - y_min))
        self.segment_pens = [None] * len(self.segment_lines)
        self.update()

    def set_colors(self, mean_values: np.ndarray, lowest_value: float, highest_value: float) -> None:
        """Ein Stift pro Abschnitt: lowest_value bekommt die erste Farbe der Skala, highest_value die letzte."""
        fraction_of_range = (np.nan_to_num(mean_values) - lowest_value) / (highest_value - lowest_value)
        colors = HEATMAP_COLORS.map(fraction_of_range, mode="qcolor")
        self.segment_pens = []
        for mean_value, color in zip(mean_values, colors):
            if np.isnan(mean_value):
                self.segment_pens.append(None)
                continue
            pen = pg.mkPen(color, width=HEATMAP_LINE_WIDTH_PX)
            pen.setCapStyle(Qt.RoundCap)  # runde Enden, sonst klaffen an Knicken kleine Lücken
            self.segment_pens.append(pen)
        self.update()  # Qt ruft danach paint() auf

    def boundingRect(self) -> QRectF:
        return self.bounds

    def paint(self, painter, option, widget=None) -> None:
        for line, pen in zip(self.segment_lines, self.segment_pens):
            if pen is not None:
                painter.setPen(pen)
                painter.drawLine(line)
