"""GUI: zeigt das Kamerabild mit Spur und Auto und bedient den Controller.

Aus dem Ordner src/ starten (Kamera angeschlossen, Arduino optional):
  python gui.py

Aufbau wie in der Skizze (gui-mockup.jpeg): oben die Knöpfe, darunter das Kamerabild mit den
Statuswerten unten links. Der Knopf am rechten Rand klappt die Seitenleiste auf, dort lassen sich
die Ebenen über dem Kamerabild ein- und ausschalten.

Die GUI kennt nur den Controller (siehe control.py). Die Knöpfe legen Befehle in seine Queue, und
ein Timer holt etwa 30-mal pro Sekunde get_telemetry() und zeichnet den letzten fertigen Snapshot.
So wartet die GUI nie auf Kamera oder Arduino, und der Worker-Thread wartet nie auf die GUI.

Gezeichnet wird mit pyqtgraph. Jede Ebene ist ein eigenes Objekt in derselben Ansicht und nutzt
dieselben Pixelkoordinaten wie das Kamerabild:
  Kamerabild        ImageItem
  Tracking-Polygon  PlotDataItem, die beim Einrichten aufgenommene Spur
  Auto-Punkt        ScatterPlotItem
"""

from __future__ import annotations

import signal
import sys

import cv2
import numpy as np

# PySide6 vor pyqtgraph importieren, dann nimmt pyqtgraph sicher PySide6 als Qt-Anbindung
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
import pyqtgraph as pg

from control import Controller, Telemetry
from snapshot import Snapshot

TELEMETRY_INTERVAL_MS = 33  # etwa 30 Abfragen pro Sekunde, wie im Sequenzdiagramm
LANE_COLOR = "#ff922b"  # orange wie in der Skizze
CAR_COLOR = "#ff922b"
FOUND_COLOR = "#69db7c"  # grün
NOT_FOUND_COLOR = "#ff6b6b"  # rot
COMMAND_NAMES = {
    "watch": "Bereit",
    "drive": "Fährt",
    "set_up_track": "Strecke wird eingerichtet",
    "drive_to_start": "Fährt zum Start",
}
STYLE_SHEET = """
QPushButton { font-size: 18px; padding: 6px 16px; }
QPushButton#panel { padding: 0; }
QLabel#status { background: rgba(0, 0, 0, 170); color: white; font-family: monospace;
                font-size: 15px; padding: 8px; }
QLabel#heading { font-size: 20px; font-weight: bold; }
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
    detection_lines = [f"track: {track_text}", f"car: {car_text}"]
    value_lines = [
        f"v (m/s): {format_value(speed_m_per_s, 2)}",
        f"pos (px): {position_px_text}",
        f"pos (mm): {format_value(position_mm)}",
        f"fps: {telemetry.fps}",
        f"throttle: {format_value(throttle)}",
    ]
    return "<br>".join(detection_lines) + "<hr>" + "<br>".join(value_lines)


class MainWindow(QMainWindow):
    def __init__(self, controller: Controller):
        super().__init__()
        self.controller = controller
        self.setWindowTitle("Carrera RL")
        self.is_busy = False  # True, solange ein Befehl außer watch läuft
        # Zuletzt gezeichnet, damit jedes Bild und jedes Polygon nur einmal gezeichnet wird
        self.shown_snapshot: Snapshot | None = None
        self.shown_lane_polygon: np.ndarray | None = None
        self.frame_size_px: tuple[int, int] | None = None  # (Breite, Höhe) des Kamerabilds

        # Knöpfe
        self.drive_button = QPushButton("▶")
        self.drive_button.clicked.connect(self.toggle_driving)
        self.rescan_button = QPushButton("Rescan")
        self.rescan_button.setToolTip("Strecke neu einrichten, das Auto fährt dabei eine langsame Runde")
        self.rescan_button.clicked.connect(controller.start_track_setup)
        self.back_to_start_button = QPushButton("Back to start")
        self.back_to_start_button.setToolTip("Langsam bis kurz vor den Start fahren und anhalten")
        self.back_to_start_button.clicked.connect(controller.start_drive_to_start)
        button_row = QHBoxLayout()
        for button in (self.drive_button, self.rescan_button, self.back_to_start_button):
            button_row.addWidget(button)
        button_row.addStretch()

        # Kamerabild mit den Ebenen darüber. Maus aus, damit niemand das Bild aus Versehen verschiebt.
        pg.setConfigOptions(imageAxisOrder="row-major")  # Bilder als [Zeile, Spalte] wie bei OpenCV
        graphics = pg.GraphicsLayoutWidget()
        graphics.ci.setContentsMargins(0, 0, 0, 0)
        self.view = graphics.addViewBox(lockAspect=True, invertY=True, enableMouse=False, enableMenu=False)
        self.camera_image = pg.ImageItem()
        self.lane_curve = pg.PlotDataItem(pen=pg.mkPen(LANE_COLOR, width=2))
        self.car_point = pg.ScatterPlotItem(size=14, brush=pg.mkBrush(CAR_COLOR), pen=pg.mkPen("w", width=2))
        # Was später hinzukommt, liegt oben
        for item in (self.camera_image, self.lane_curve, self.car_point):
            self.view.addItem(item)

        # Statuswerte und Knopf für die Seitenleiste liegen über dem Kamerabild: Widgets in derselben
        # Zelle eines Grid-Layouts überlappen sich, die Ausrichtung legt die Ecke fest.
        self.status_label = QLabel(objectName="status")
        self.panel_button = QPushButton("<", objectName="panel")
        self.panel_button.setFixedSize(32, 72)
        self.panel_button.clicked.connect(self.toggle_side_panel)
        image_area = QGridLayout()
        image_area.addWidget(graphics, 0, 0)
        image_area.addWidget(self.status_label, 0, 0, Qt.AlignLeft | Qt.AlignBottom)
        image_area.addWidget(self.panel_button, 0, 0, Qt.AlignRight | Qt.AlignVCenter)

        # Seitenleiste: jede Ebene lässt sich ein- und ausschalten, Standard wie in der Skizze
        self.side_panel = QWidget()
        self.side_panel.setFixedWidth(260)
        panel_layout = QVBoxLayout(self.side_panel)
        panel_layout.addWidget(QLabel("Visuals", objectName="heading"))
        for name, item, visible in (
            ("Tracking-Polygon", self.lane_curve, True),
            ("Auto-Punkt", self.car_point, True),
        ):
            checkbox = QCheckBox(name)
            checkbox.setChecked(visible)
            item.setVisible(visible)
            checkbox.toggled.connect(item.setVisible)
            panel_layout.addWidget(checkbox)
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

    def toggle_side_panel(self) -> None:
        panel_visible = not self.side_panel.isVisible()
        self.side_panel.setVisible(panel_visible)
        self.panel_button.setText(">" if panel_visible else "<")

    def update_from_telemetry(self) -> None:
        """Läuft im Takt des Timers: holt den letzten Stand vom Controller und zeichnet ihn."""
        telemetry = self.controller.get_telemetry()
        if telemetry.lane_polygon is not self.shown_lane_polygon:
            self.shown_lane_polygon = telemetry.lane_polygon
            self.draw_lane(telemetry.lane_polygon)
        if telemetry.snapshot is not None and telemetry.snapshot is not self.shown_snapshot:
            self.shown_snapshot = telemetry.snapshot
            self.draw_snapshot(telemetry.snapshot)
        self.status_label.setText(create_status_text(telemetry))
        self.update_buttons(telemetry)
        self.update_status_bar(telemetry)

    def draw_lane(self, lane_polygon: np.ndarray | None) -> None:
        if lane_polygon is None:
            self.lane_curve.clear()
            return
        closed_polygon = np.vstack([lane_polygon, lane_polygon[:1]])  # zurück zum ersten Punkt
        self.lane_curve.setData(closed_polygon[:, 0], closed_polygon[:, 1])

    def draw_snapshot(self, snapshot: Snapshot) -> None:
        """Kamerabild und Auto-Punkt für einen neuen Snapshot."""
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
