"""GUI: zeigt das Kamerabild mit Spur und Auto und bedient den Controller.

Aus dem Ordner src/ starten (Kamera angeschlossen, Arduino optional):
  python gui.py

Aufbau wie in der Skizze (gui-mockup.jpeg): oben die Knöpfe, darunter das Kamerabild mit den
Statuswerten unten links. Der Knopf am rechten Rand klappt die Seitenleiste auf, dort lassen sich
die Ebenen über dem Kamerabild ein- und ausschalten und das Modell wählen.

Die GUI kennt nur den Controller (siehe control.py). Die Knöpfe legen Befehle in seine Queue, und
ein Timer holt etwa 30-mal pro Sekunde get_telemetry() und zeichnet den letzten fertigen Snapshot.
So wartet die GUI nie auf Kamera oder Arduino, und der Worker-Thread wartet nie auf die GUI.

Gezeichnet wird mit pyqtgraph. Jede Ebene ist ein eigenes Objekt in derselben Ansicht und nutzt
dieselben Pixelkoordinaten wie das Kamerabild:
  Kamerabild        ImageItem
  Tracking-Polygon  PlotDataItem, die beim Einrichten aufgenommene Spur
  Heatmaps          HeatmapCurve, das Spur-Polygon mit einer Farbe pro Abschnitt, je eine für
                    Throttle, Geschwindigkeit und korrigierte Geschwindigkeit (siehe TrackHeatmap)
  Crash-Punkt       ScatterPlotItem, wo die Crash-Erkennung den Crash verortet (zum Debuggen)
  Auto-Punkt        ScatterPlotItem
"""

from __future__ import annotations

import signal
import sys

import cv2
import numpy as np

# PySide6 vor pyqtgraph importieren, dann nimmt pyqtgraph sicher PySide6 als Qt-Anbindung
from PySide6.QtCore import QLineF, QRectF, Qt, QTimer
from PySide6.QtGui import QPen
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
import pyqtgraph as pg

from control import Controller, Telemetry, find_model_files
from snapshot import Snapshot

TELEMETRY_INTERVAL_MS = 33  # etwa 30 Abfragen pro Sekunde, wie im Sequenzdiagramm
LANE_COLOR = "#ff922b"  # orange wie in der Skizze
CAR_COLOR = "#ff922b"
# Kräftiges Rot, etwas durchsichtig, damit Spur und Kamerabild darunter sichtbar bleiben. Vom
# orangen Auto-Punkt unterscheidet er sich vor allem durch die Größe.
CRASH_COLOR = "#e03131b0"
FOUND_COLOR = "#69db7c"  # grün
NOT_FOUND_COLOR = "#ff6b6b"  # rot
# Wenig Gas blau, mittel weiß, viel Gas orange. Blau und Orange sind die beiden Farbtöne, die auch
# bei Rot-Grün-Schwäche sicher auseinanderzuhalten sind (Farbpalette nach Okabe und Ito). Weiß in
# der Mitte trennt die beiden Hälften zusätzlich über die Helligkeit, und es gibt keine Mischfarben
# wie Grün, Gelb oder Rot, die verwechselt werden könnten.
HEATMAP_COLORS = pg.ColorMap(pos=[0, 0.5, 1], color=["#0072b2", "#ffffff", "#e69f00"])
HEATMAP_LINE_WIDTH_PX = 6  # Bildschirmpixel, wie beim Tracking-Polygon
# Die Farbskala reicht vom kleinsten bis zum größten Mittelwert auf der Strecke, aber mindestens so
# weit. Sonst sähe bei fast gleichem Fahren schon Rauschen bunt aus.
THROTTLE_HEATMAP_MIN_RANGE = 10  # Throttle-Stufen
SPEED_HEATMAP_MIN_RANGE_M_PER_S = 0.2
COMMAND_NAMES = {
    "watch": "Bereit",
    "drive": "Fährt",
    "set_up_track": "Strecke wird eingerichtet",
    "drive_to_start": "Fährt zum Start",
    "train": "Training",
}
STYLE_SHEET = """
QPushButton { font-size: 18px; padding: 6px 16px; }
QPushButton#panel { padding: 0; }
QLabel#status { background: rgba(0, 0, 0, 170); color: white; font-family: monospace;
                font-size: 15px; padding: 8px; }
QLabel#heading { font-size: 20px; font-weight: bold; }
QFrame#legend { background: rgba(0, 0, 0, 170); }
QFrame#legend QLabel { color: white; font-family: monospace; font-size: 15px; }
"""


def format_value(value: float | None, digits: int = 0) -> str:
    """Zahl mit fester Anzahl Nachkommastellen, "-" für einen fehlenden Wert."""
    return "-" if value is None else f"{value:.{digits}f}"


def color_text(text: str, color: str) -> str:
    return f'<span style="color:{color}">{text}</span>'


def create_status_text(telemetry: Telemetry) -> str:
    """Statuswerte unten links als Rich Text, wie in der Skizze."""
    snapshot = telemetry.snapshot
    if telemetry.lane_polygon is not None:
        track_text = color_text("detected", FOUND_COLOR)
    else:
        track_text = color_text("not detected", NOT_FOUND_COLOR)
    position_px = None if snapshot is None else snapshot.position_px
    if position_px is not None:
        car_text = color_text("found", FOUND_COLOR)
        position_px_text = f"({position_px[0]}, {position_px[1]})"
    else:
        car_text = color_text("not found", NOT_FOUND_COLOR)
        position_px_text = "-"
    speed_mm_per_s = None if snapshot is None else snapshot.speed_mm_per_s
    speed_m_per_s = None if speed_mm_per_s is None else speed_mm_per_s / 1000
    position_mm = None if snapshot is None else snapshot.position_mm
    throttle = None if snapshot is None else snapshot.throttle
    crash = None if snapshot is None else snapshot.crash
    if crash is None:
        crash_text = color_text("none", FOUND_COLOR)
    else:
        crash_text = color_text(crash.reason, NOT_FOUND_COLOR)
    detection_lines = [f"track: {track_text}", f"car: {car_text}", f"crash: {crash_text}"]
    value_lines = [
        f"v (m/s): {format_value(speed_m_per_s, 2)}",
        f"pos (px): {position_px_text}",
        f"pos (mm): {format_value(position_mm)}",
        f"fps: {telemetry.fps}",
        f"throttle: {format_value(throttle)}",
        f"lap (s): {format_value(telemetry.last_lap_seconds, 2)}",
        f"best (s): {format_value(telemetry.best_lap_seconds, 2)}",
    ]
    return "<br>".join(detection_lines) + "<hr>" + "<br>".join(value_lines)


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
        self.lowest_label.setText(format_value(lowest_value, self.digits))
        self.highest_label.setText(format_value(highest_value, self.digits))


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


class MainWindow(QMainWindow):
    def __init__(self, controller: Controller):
        super().__init__()
        self.controller = controller
        self.setWindowTitle("Carrera RL")
        self.is_busy = False  # True, solange ein Befehl außer watch läuft
        # Zuletzt gezeichnet, damit jedes Bild und jedes Polygon nur einmal gezeichnet wird
        self.shown_snapshot: Snapshot | None = None
        self.shown_lane_polygon: np.ndarray | None = None
        self.shown_command = "watch"  # um den Start einer Fahrt zu erkennen
        self.shown_model_name: str | None = None
        self.frame_size_px: tuple[int, int] | None = None  # (Breite, Höhe) des Kamerabilds
        # None ohne eingerichtete Strecke
        self.throttle_heatmap: TrackHeatmap | None = None
        self.speed_heatmap: TrackHeatmap | None = None
        self.corrected_speed_heatmap: TrackHeatmap | None = None
        # Voriger Snapshot beim Fahren, für die korrigierte Geschwindigkeit. None nach einer Lücke.
        self.previous_driving_snapshot: Snapshot | None = None

        # Knöpfe
        self.drive_button = QPushButton("▶")
        self.drive_button.clicked.connect(self.toggle_driving)
        self.rescan_button = QPushButton("Rescan")
        self.rescan_button.setToolTip("Strecke neu einrichten, das Auto fährt dabei eine langsame Runde")
        self.rescan_button.clicked.connect(controller.start_track_setup)
        self.back_to_start_button = QPushButton("Back to start")
        self.back_to_start_button.setToolTip("Langsam bis kurz vor den Start fahren und anhalten")
        self.back_to_start_button.clicked.connect(controller.start_drive_to_start)
        self.train_button = QPushButton("Train")
        self.train_button.setToolTip(
            "Geladenes Modell auf der echten Bahn weitertrainieren, ■ stoppt und speichert. "
            "Nach einem Crash das Auto wieder auf die Spur setzen."
        )
        self.train_button.clicked.connect(controller.start_training)
        button_row = QHBoxLayout()
        for button in (self.drive_button, self.rescan_button, self.back_to_start_button, self.train_button):
            button_row.addWidget(button)
        button_row.addStretch()

        # Kamerabild mit den Ebenen darüber. Maus aus, damit niemand das Bild aus Versehen verschiebt.
        pg.setConfigOptions(imageAxisOrder="row-major")  # Bilder als [Zeile, Spalte] wie bei OpenCV
        graphics = pg.GraphicsLayoutWidget()
        graphics.ci.setContentsMargins(0, 0, 0, 0)
        self.view = graphics.addViewBox(lockAspect=True, invertY=True, enableMouse=False, enableMenu=False)
        self.camera_image = pg.ImageItem()
        self.lane_curve = pg.PlotDataItem(pen=pg.mkPen(LANE_COLOR, width=2))
        self.throttle_curve = HeatmapCurve()
        self.speed_curve = HeatmapCurve()
        self.corrected_speed_curve = HeatmapCurve()
        self.crash_point = pg.ScatterPlotItem(size=36, brush=pg.mkBrush(CRASH_COLOR), pen=pg.mkPen("w", width=2))
        self.car_point = pg.ScatterPlotItem(size=14, brush=pg.mkBrush(CAR_COLOR), pen=pg.mkPen("w", width=2))
        # Was später hinzukommt, liegt oben. Der Auto-Punkt liegt über dem Crash-Punkt, sonst wäre
        # er unter dem großen Punkt verschwunden, wenn das Auto nach einem Crash dort steht.
        for item in (
            self.camera_image,
            self.lane_curve,
            self.throttle_curve,
            self.speed_curve,
            self.corrected_speed_curve,
            self.crash_point,
            self.car_point,
        ):
            self.view.addItem(item)

        # Statuswerte und Knopf für die Seitenleiste liegen über dem Kamerabild: Widgets in derselben
        # Zelle eines Grid-Layouts überlappen sich, die Ausrichtung legt die Ecke fest.
        self.status_label = QLabel(objectName="status")
        self.panel_button = QPushButton("<", objectName="panel")
        self.panel_button.setFixedSize(32, 72)
        self.panel_button.clicked.connect(self.toggle_side_panel)
        self.throttle_legend = HeatmapLegend("Throttle", digits=0)
        self.speed_legend = HeatmapLegend("Geschwindigkeit (m/s)", digits=1)
        self.corrected_speed_legend = HeatmapLegend("Geschwindigkeit korrigiert (m/s)", digits=1)
        image_area = QGridLayout()
        image_area.addWidget(graphics, 0, 0)
        image_area.addWidget(self.status_label, 0, 0, Qt.AlignLeft | Qt.AlignBottom)
        # Alle Legenden in derselben Ecke, es ist immer höchstens eine Heatmap an
        for legend in (self.throttle_legend, self.speed_legend, self.corrected_speed_legend):
            image_area.addWidget(legend, 0, 0, Qt.AlignRight | Qt.AlignBottom)
        image_area.addWidget(self.panel_button, 0, 0, Qt.AlignRight | Qt.AlignVCenter)

        # Seitenleiste: jede Ebene lässt sich ein- und ausschalten, Standard wie in der Skizze
        self.side_panel = QWidget()
        self.side_panel.setFixedWidth(260)
        panel_layout = QVBoxLayout(self.side_panel)
        panel_layout.addWidget(QLabel("Visuals", objectName="heading"))
        checkboxes = {}
        for name, item, legend, visible in (
            ("Tracking-Polygon", self.lane_curve, None, True),
            ("Auto-Punkt", self.car_point, None, True),
            ("Crash-Punkt", self.crash_point, None, True),
            ("Heatmap Throttle", self.throttle_curve, self.throttle_legend, False),
            ("Heatmap Geschwindigkeit", self.speed_curve, self.speed_legend, False),
            ("Heatmap Geschwindigkeit korrigiert", self.corrected_speed_curve, self.corrected_speed_legend, False),
        ):
            checkbox = QCheckBox(name)
            checkbox.setChecked(visible)
            item.setVisible(visible)
            checkbox.toggled.connect(item.setVisible)
            if legend is not None:  # Legende nur, solange ihre Heatmap an ist
                checkbox.setToolTip("Durchschnitt über die aktuelle Fahrt, seit dem letzten ▶")
                legend.setVisible(visible)
                checkbox.toggled.connect(legend.setVisible)
            panel_layout.addWidget(checkbox)
            checkboxes[name] = checkbox
        self.heatmap_checkboxes = [
            checkboxes[name]
            for name in ("Heatmap Throttle", "Heatmap Geschwindigkeit", "Heatmap Geschwindigkeit korrigiert")
        ]
        for checkbox in self.heatmap_checkboxes:
            checkbox.toggled.connect(lambda checked, box=checkbox: self.show_only_heatmap(box) if checked else None)

        # Modellauswahl: alle Dateien aus src/model/, neueste zuerst. Die Liste wird beim Start gelesen.
        panel_layout.addWidget(QLabel("Modell", objectName="heading"))
        self.model_box = QComboBox()
        self.model_box.setToolTip("Wechseln geht nur, solange kein Befehl läuft")
        for model_file in find_model_files():
            self.model_box.addItem(model_file.name, model_file)  # angezeigter Name, dahinter der Pfad
        # Erst nach dem Füllen verbinden, sonst würde schon das erste addItem ein Modell laden
        self.model_box.currentIndexChanged.connect(self.select_model)
        panel_layout.addWidget(self.model_box)
        panel_layout.addStretch()
        self.side_panel.setVisible(False)

        left_column = QVBoxLayout()
        left_column.addLayout(button_row)
        left_column.addLayout(image_area, stretch=1)
        main_layout = QHBoxLayout()
        main_layout.addLayout(left_column, stretch=1)
        main_layout.addWidget(self.side_panel)
        central_widget = QWidget()
        central_widget.setLayout(main_layout)
        self.setCentralWidget(central_widget)

        # Statusleiste: Meldung des Controllers links, laufender Befehl und Arduino rechts
        self.message_label = QLabel()
        self.command_label = QLabel()
        self.statusBar().addWidget(self.message_label, stretch=1)
        self.statusBar().addPermanentWidget(self.command_label)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_from_telemetry)
        self.timer.start(TELEMETRY_INTERVAL_MS)

    def toggle_driving(self) -> None:
        """▶ startet das Fahren, ■ stoppt jeden laufenden Befehl, auch Einrichten und Zum Start."""
        if self.is_busy:
            self.controller.stop()
        else:
            self.controller.start_driving()

    def show_only_heatmap(self, checkbox: QCheckBox) -> None:
        """Alle Heatmaps liegen auf derselben Linie, die obere würde die anderen verdecken. Wird eine
        eingeschaltet, gehen deshalb die anderen aus."""
        for other in self.heatmap_checkboxes:
            if other is not checkbox:
                other.setChecked(False)
        self.draw_visible_heatmap()  # die ausgeblendete Heatmap hat nur gerechnet, nicht gezeichnet

    def select_model(self, index: int) -> None:
        """Lädt das ausgewählte Modell. Klappt das nicht, setzt update_model_box die Auswahl zurück."""
        self.controller.load_model(self.model_box.itemData(index))

    def toggle_side_panel(self) -> None:
        panel_visible = not self.side_panel.isVisible()
        self.side_panel.setVisible(panel_visible)
        self.panel_button.setText(">" if panel_visible else "<")

    def update_from_telemetry(self) -> None:
        """Läuft im Takt des Timers: holt den letzten Stand vom Controller und zeichnet ihn."""
        telemetry = self.controller.get_telemetry()
        lane_changed = telemetry.lane_polygon is not self.shown_lane_polygon
        drive_started = telemetry.running_command == "drive" and self.shown_command != "drive"
        model_changed = telemetry.model_name != self.shown_model_name
        if lane_changed:
            self.shown_lane_polygon = telemetry.lane_polygon
            self.draw_lane(telemetry.lane_polygon)
        # Die Heatmaps zeigen den Durchschnitt einer Fahrt. Neu beginnen sie bei jedem ▶, bei einem
        # anderen Modell und auf einer neuen Strecke, weil dann die alten Polygonpunkte nicht mehr passen.
        if lane_changed or drive_started or model_changed:
            self.reset_heatmaps(telemetry.lane_polygon)
        self.shown_command = telemetry.running_command
        self.shown_model_name = telemetry.model_name
        if telemetry.snapshot is not None and telemetry.snapshot is not self.shown_snapshot:
            self.shown_snapshot = telemetry.snapshot
            self.draw_snapshot(telemetry.snapshot)
            if telemetry.lane_polygon is not None:
                self.update_heatmaps(telemetry.snapshot)
        self.status_label.setText(create_status_text(telemetry))
        self.update_buttons(telemetry)
        self.update_status_bar(telemetry)

    def reset_heatmaps(self, lane_polygon: np.ndarray | None) -> None:
        """Leere Heatmaps für eine neue Fahrt, ohne Strecke gar keine."""
        if lane_polygon is None:
            self.throttle_heatmap = None
            self.speed_heatmap = None
            self.corrected_speed_heatmap = None
        else:
            self.throttle_heatmap = TrackHeatmap(lane_polygon, THROTTLE_HEATMAP_MIN_RANGE)
            self.speed_heatmap = TrackHeatmap(lane_polygon, SPEED_HEATMAP_MIN_RANGE_M_PER_S)
            self.corrected_speed_heatmap = TrackHeatmap(
                lane_polygon, SPEED_HEATMAP_MIN_RANGE_M_PER_S, fill_with_new_value=True
            )
        self.previous_driving_snapshot = None
        for curve in (self.throttle_curve, self.speed_curve, self.corrected_speed_curve):
            curve.set_lane(lane_polygon)  # löscht auch die Farben
        for legend in (self.throttle_legend, self.speed_legend, self.corrected_speed_legend):
            legend.set_range(None, None)

    def draw_lane(self, lane_polygon: np.ndarray | None) -> None:
        if lane_polygon is None:
            self.lane_curve.clear()
            return
        closed_polygon = np.vstack([lane_polygon, lane_polygon[:1]])  # zurück zum ersten Punkt
        self.lane_curve.setData(closed_polygon[:, 0], closed_polygon[:, 1])

    def draw_snapshot(self, snapshot: Snapshot) -> None:
        """Kamerabild, Auto-Punkt und Crash-Punkt für einen neuen Snapshot."""
        # OpenCV liefert BGR. Ohne levels zeigt pyqtgraph die uint8-Werte direkt an, mit levels
        # würde es jedes Bild in Python umrechnen (mehrere ms pro Bild).
        frame_rgb = cv2.cvtColor(snapshot.frame, cv2.COLOR_BGR2RGB)
        self.camera_image.setImage(frame_rgb, autoLevels=False)
        height_px, width_px = frame_rgb.shape[:2]
        if self.frame_size_px != (width_px, height_px):  # erstes Bild oder andere Auflösung
            self.frame_size_px = (width_px, height_px)
            self.view.setRange(QRectF(0, 0, width_px, height_px), padding=0)
        if snapshot.position_px is None:
            self.car_point.clear()
        else:
            self.car_point.setData([snapshot.position_px[0]], [snapshot.position_px[1]])
        # Der Crash steht in jedem Snapshot, bis der Controller den nächsten Befehl bekommt. So lange
        # bleibt auch der Punkt stehen, nach dem automatischen Stopp also, bis man ▶ oder ■ drückt.
        if snapshot.crash is None:
            self.crash_point.clear()
        else:
            self.crash_point.setData([snapshot.crash.position_px[0]], [snapshot.crash.position_px[1]])

    def update_heatmaps(self, snapshot: Snapshot) -> None:
        """Nimmt den Snapshot in alle Heatmaps auf und zeichnet die eingeschaltete neu."""
        # Eine Aktion gibt es nur beim Fahren und nur mit erkanntem Auto. Beim Einrichten und beim
        # Fahren zum Start kommt der Throttle nicht vom Modell und gehört nicht in die Heatmaps.
        if snapshot.action is None:
            for heatmap in (self.throttle_heatmap, self.speed_heatmap, self.corrected_speed_heatmap):
                heatmap.interrupt()
            self.previous_driving_snapshot = None
            return
        # Mit Aktion gibt es immer auch eine Geschwindigkeit, ohne sie hätte das Modell keinen State
        speed_m_per_s = snapshot.speed_mm_per_s / 1000
        self.throttle_heatmap.add_measurement(snapshot.position_px, snapshot.throttle)
        self.speed_heatmap.add_measurement(snapshot.position_px, speed_m_per_s)
        # Korrigiert: Die Geschwindigkeit ist der Durchschnitt über die letzten 0,1 s
        # (SPEED_WINDOW_SECONDS in perception/perception.py) und gilt für die Mitte des Fensters,
        # 50 ms zurück. Bei etwa 33 ms Takt liegt die Mitte zwischen dem vorletzten und dem vorigen
        # Snapshot. Deshalb bekommt die korrigierte Heatmap die Position des vorigen Snapshots und
        # füllt vom vorletzten bis dorthin mit diesem Wert. Ändert sich das Fenster, passt das nicht mehr.
        if self.previous_driving_snapshot is not None:
            previous_position_px = self.previous_driving_snapshot.position_px
            self.corrected_speed_heatmap.add_measurement(previous_position_px, speed_m_per_s)
        self.previous_driving_snapshot = snapshot
        self.draw_visible_heatmap()

    def draw_visible_heatmap(self) -> None:
        """Zeichnet die eingeschaltete Heatmap. Die anderen rechnen nur mit, das spart Rechenzeit."""
        for heatmap, curve, legend in (
            (self.throttle_heatmap, self.throttle_curve, self.throttle_legend),
            (self.speed_heatmap, self.speed_curve, self.speed_legend),
            (self.corrected_speed_heatmap, self.corrected_speed_curve, self.corrected_speed_legend),
        ):
            # Ohne Strecke gibt es keine Heatmap, direkt nach dem Start noch keine Werte
            if heatmap is None or not curve.isVisible() or not heatmap.has_values():
                continue
            lowest_value, highest_value = heatmap.calculate_color_range()
            curve.set_colors(heatmap.calculate_mean_values(), lowest_value, highest_value)
            legend.set_range(lowest_value, highest_value)

    def update_buttons(self, telemetry: Telemetry) -> None:
        """Ein Befehl zur Zeit: Während einer läuft, geht nur ■. Fahren braucht Arduino und Strecke."""
        self.is_busy = telemetry.running_command != "watch"
        can_move_car = telemetry.worker_running and telemetry.arduino_connected
        track_ready = telemetry.lane_polygon is not None
        self.drive_button.setText("■" if self.is_busy else "▶")
        self.drive_button.setToolTip("Stopp" if self.is_busy else "Fahren")
        self.drive_button.setEnabled(can_move_car and (self.is_busy or track_ready))
        self.rescan_button.setEnabled(can_move_car and not self.is_busy)
        self.back_to_start_button.setEnabled(can_move_car and track_ready and not self.is_busy)
        self.train_button.setEnabled(can_move_car and track_ready and not self.is_busy)
        self.update_model_box(telemetry)

    def update_model_box(self, telemetry: Telemetry) -> None:
        """Zeigt immer das Modell, das der Controller wirklich geladen hat, auch nach einem Fehler beim Laden."""
        if self.model_box.currentText() != telemetry.model_name:
            # Signale aus, sonst würde das Zurücksetzen selbst wieder ein Modell laden
            self.model_box.blockSignals(True)
            self.model_box.setCurrentText(telemetry.model_name)
            self.model_box.blockSignals(False)
        # Während der Fahrt kein Wechsel: Das Auto würde mitten in der Runde anders fahren
        self.model_box.setEnabled(telemetry.worker_running and not self.is_busy)

    def update_status_bar(self, telemetry: Telemetry) -> None:
        if telemetry.worker_running:
            self.message_label.setStyleSheet("")
            self.message_label.setText(telemetry.message)
        else:
            self.message_label.setStyleSheet(f"color: {NOT_FOUND_COLOR}")
            self.message_label.setText(f"{telemetry.message}. Details im Terminal, bitte neu starten.")
        arduino_text = "verbunden" if telemetry.arduino_connected else "nicht verbunden"
        self.command_label.setText(f"{COMMAND_NAMES[telemetry.running_command]}  |  Arduino {arduino_text}")


def main() -> None:
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE_SHEET)
    controller = Controller()  # öffnet Kamera und Arduino, dauert ein paar Sekunden
    # Strg+C im Terminal beendet die GUI normal, damit controller.close() das Gas auf 0 setzt.
    # Python bearbeitet das Signal, sobald der Timer das nächste Mal Python-Code ausführt.
    signal.signal(signal.SIGINT, lambda *args: app.quit())
    try:
        window = MainWindow(controller)
        window.showMaximized()
        app.exec()
    finally:
        controller.close()


if __name__ == "__main__":
    main()
