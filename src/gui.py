"""GUI: zeigt das Kamerabild mit Spur und Auto und bedient den Controller.

Aus dem Ordner src/ starten (Kamera angeschlossen, Arduino optional):
  python gui.py

Aufbau wie in der Skizze (gui-mockup.jpeg): oben die Knöpfe, darunter das Kamerabild mit den
Statuswerten unten links. Der Knopf am rechten Rand klappt die Seitenleiste auf, dort lassen sich
die Ebenen über dem Kamerabild ein- und ausschalten und das Modell wählen. Der Knopf am linken Rand
klappt das Leaderboard auf, mit Bestzeit und Runden pro Modell (siehe leaderboard.py). Der Knopf
Battle startet ein Rennen Modell gegen Mensch, seine Anzeigen stehen in battle.py.

Die GUI kennt nur den Controller (siehe control.py). Die Knöpfe legen Befehle in seine Queue, und
ein Timer holt etwa 30-mal pro Sekunde get_telemetry() und zeichnet den letzten fertigen Snapshot.
So wartet die GUI nie auf Kamera oder Arduino, und der Worker-Thread wartet nie auf die GUI.

Gezeichnet wird mit pyqtgraph. Jede Ebene ist ein eigenes Objekt in derselben Ansicht und nutzt
dieselben Pixelkoordinaten wie das Kamerabild:
  Kamerabild        ImageItem
  Tracking-Polygon  PlotDataItem, die beim Einrichten aufgenommene Spur
  Heatmaps          HeatmapCurve, das Spur-Polygon mit einer Farbe pro Abschnitt, je eine für
                    Throttle, Geschwindigkeit und korrigierte Geschwindigkeit (siehe heatmap.py)
  Crash-Punkt       ScatterPlotItem, wo die Crash-Erkennung den Crash verortet (zum Debuggen)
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
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
import pyqtgraph as pg

import config
from battle import BattleBoard, BattleResultDialog, CountdownOverlay
from control import BattleResult, Controller, Telemetry, find_model_files
from heatmap import HeatmapCurve, HeatmapLegend, TrackHeatmap
from leaderboard import MODEL, LeaderboardPanel, create_model_name, create_track_key
from snapshot import Snapshot

TELEMETRY_INTERVAL_MS = 33  # etwa 30 Abfragen pro Sekunde, wie im Sequenzdiagramm
LANE_COLOR = "#ff922b"  # orange wie in der Skizze
CAR_COLOR = "#ff922b"
# Pink statt Grün wie der Punkt auf dem Player-Car: Grün und das Orange des Modellautos sind bei
# Rot-Grün-Schwäche schwer zu unterscheiden
PLAYER_CAR_COLOR = "#f06595"
# Kräftiges Rot, etwas durchsichtig, damit Spur und Kamerabild darunter sichtbar bleiben. Vom
# orangen Auto-Punkt unterscheidet er sich vor allem durch die Größe.
CRASH_COLOR = "#e03131b0"
FOUND_COLOR = "#69db7c"  # grün
NOT_FOUND_COLOR = "#ff6b6b"  # rot
# Die Farbskala reicht vom kleinsten bis zum größten Mittelwert auf der Strecke, aber mindestens so
# weit. Sonst sähe bei fast gleichem Fahren schon Rauschen bunt aus.
THROTTLE_HEATMAP_MIN_RANGE = 10  # Throttle-Stufen
SPEED_HEATMAP_MIN_RANGE_M_PER_S = 0.2
COMMAND_NAMES = {
    "watch": "Bereit",
    "drive": "Fährt",
    "battle": "Battle",
    "set_up_track": "Strecke wird eingerichtet",
    "drive_to_start": "Fährt zum Start",
    "train": "Training",
    "calibrate_dot": "Punkt wird kalibriert",
}
CALIBRATION_DOT_NAMES = {"blue": "blauen", "green": "grünen"}  # Punkte, die sich kalibrieren lassen
STYLE_SHEET = """
QPushButton { font-size: 18px; padding: 6px 16px; }
QPushButton#panel { padding: 0; }
QLabel#status { background: rgba(0, 0, 0, 170); color: white; font-family: monospace;
                font-size: 15px; padding: 8px; }
QLabel#heading { font-size: 20px; font-weight: bold; }
QLabel#battle { background: #141517; color: white; font-family: monospace; font-size: 15px; padding: 6px; }
QLabel#winner { font-size: 36px; font-weight: bold; }
QDialog QLabel, QDialog QLineEdit { font-size: 20px; }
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
        f"laps: {telemetry.lap_count}",
    ]
    if config.TRACK_PLAYER_CAR:
        if snapshot is not None and snapshot.player_car_position_px is not None:
            player_text = color_text("found", FOUND_COLOR)
        else:
            player_text = color_text("not found", NOT_FOUND_COLOR)
        detection_lines.insert(2, f"player: {player_text}")
        value_lines += [
            f"player lap (s): {format_value(telemetry.player_last_lap_seconds, 2)}",
            f"player best (s): {format_value(telemetry.player_best_lap_seconds, 2)}",
            f"player laps: {telemetry.player_lap_count}",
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
        self.shown_command = "watch"  # um den Start einer Fahrt zu erkennen
        self.shown_model_name: str | None = None
        self.shown_battle_result: BattleResult | None = None  # damit das Popup nur einmal erscheint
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
        self.battle_button = QPushButton("Battle")
        if config.TRACK_PLAYER_CAR:
            self.battle_button.setToolTip(
                f"Modell gegen Mensch über {config.BATTLE_LAPS} Runden. "
                "Vorher beide Autos kurz vor den Start stellen (Back to start)."
            )
        else:
            self.battle_button.setToolTip("Geht nur mit TRACK_PLAYER_CAR = True in config.py")
        self.battle_button.clicked.connect(controller.start_battle)
        self.train_button = QPushButton("Train")
        self.train_button.setToolTip(
            "Geladenes Modell auf der echten Bahn weitertrainieren, ■ stoppt und speichert. "
            "Nach einem Crash das Auto wieder auf die Spur setzen."
        )
        self.train_button.clicked.connect(controller.start_training)
        # Ein Knopf pro Punkt. Er bleibt gedrückt, bis der Klick ins Kamerabild kommt. Ohne ihn würde
        # jeder Klick ins Bild aus Versehen die Farbe verstellen.
        self.calibrate_buttons = {}
        for color, dot_name in CALIBRATION_DOT_NAMES.items():
            button = QPushButton(f"Calibrate {color}")
            button.setCheckable(True)
            button.setToolTip(f"Farbe des {dot_name} Punkts ans Licht anpassen: danach auf den Punkt klicken")
            button.toggled.connect(lambda active, pressed=button: self.show_calibration_mode(pressed, active))
            self.calibrate_buttons[color] = button
        button_row = QHBoxLayout()
        for button in (
            self.drive_button,
            self.rescan_button,
            self.back_to_start_button,
            self.battle_button,
            self.train_button,
            *self.calibrate_buttons.values(),
        ):
            button_row.addWidget(button)
        button_row.addStretch()

        # Kamerabild mit den Ebenen darüber. Maus aus, damit niemand das Bild aus Versehen verschiebt.
        pg.setConfigOptions(imageAxisOrder="row-major")  # Bilder als [Zeile, Spalte] wie bei OpenCV
        graphics = self.graphics = pg.GraphicsLayoutWidget()
        graphics.scene().sigMouseClicked.connect(self.calibrate_at_click)
        graphics.ci.setContentsMargins(0, 0, 0, 0)
        self.view = graphics.addViewBox(lockAspect=True, invertY=True, enableMouse=False, enableMenu=False)
        self.camera_image = pg.ImageItem()
        self.lane_curve = pg.PlotDataItem(pen=pg.mkPen(LANE_COLOR, width=2))
        self.throttle_curve = HeatmapCurve()
        self.speed_curve = HeatmapCurve()
        self.corrected_speed_curve = HeatmapCurve()
        self.crash_point = pg.ScatterPlotItem(size=36, brush=pg.mkBrush(CRASH_COLOR), pen=pg.mkPen("w", width=2))
        self.car_point = pg.ScatterPlotItem(size=14, brush=pg.mkBrush(CAR_COLOR), pen=pg.mkPen("w", width=2))
        self.player_car_point = pg.ScatterPlotItem(
            size=14, brush=pg.mkBrush(PLAYER_CAR_COLOR), pen=pg.mkPen("w", width=2)
        )
        # Was später hinzukommt, liegt oben. Der Auto-Punkt liegt über dem Crash-Punkt, sonst wäre
        # er unter dem großen Punkt verschwunden, wenn das Auto nach einem Crash dort steht.
        for item in (
            self.camera_image,
            self.lane_curve,
            self.throttle_curve,
            self.speed_curve,
            self.corrected_speed_curve,
            self.crash_point,
            self.player_car_point,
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
        # Leaderboard: Knopf am linken Bildrand, die Leiste selbst links neben dem Kamerabild
        self.leaderboard_panel = LeaderboardPanel()
        image_area.addWidget(self.leaderboard_panel.toggle_button, 0, 0, Qt.AlignLeft | Qt.AlignVCenter)
        # Battle: Ampel über dem ganzen Kamerabild, die Rundenzeiten in einer Leiste darüber
        self.countdown_overlay = CountdownOverlay()
        image_area.addWidget(self.countdown_overlay, 0, 0)
        self.battle_board = BattleBoard()

        # Seitenleiste: jede Ebene lässt sich ein- und ausschalten, Standard wie in der Skizze
        self.side_panel = QWidget()
        self.side_panel.setFixedWidth(260)
        panel_layout = QVBoxLayout(self.side_panel)
        panel_layout.addWidget(QLabel("Visuals", objectName="heading"))
        checkboxes = {}
        self.layers = []  # (Ebene, Checkbox), um beim Kalibrieren alle Ebenen kurz auszublenden
        layer_settings = [
            ("Tracking-Polygon", self.lane_curve, None, True),
            ("Auto-Punkt", self.car_point, None, True),
            ("Crash-Punkt", self.crash_point, None, True),
            ("Heatmap Throttle", self.throttle_curve, self.throttle_legend, False),
            ("Heatmap Geschwindigkeit", self.speed_curve, self.speed_legend, False),
            ("Heatmap Geschwindigkeit korrigiert", self.corrected_speed_curve, self.corrected_speed_legend, False),
        ]
        if config.TRACK_PLAYER_CAR:  # ohne Player-Car bleibt sein Punkt leer, die Checkbox wäre nutzlos
            layer_settings.insert(2, ("Player-Car-Punkt", self.player_car_point, None, True))
        for name, item, legend, visible in layer_settings:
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
            self.layers.append((item, checkbox))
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
        left_column.addWidget(self.battle_board)
        left_column.addLayout(image_area, stretch=1)
        main_layout = QHBoxLayout()
        main_layout.addWidget(self.leaderboard_panel)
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

    def get_calibration_color(self) -> str | None:
        """Welcher Punkt gerade kalibriert wird, also wessen Knopf gedrückt ist. None ohne Kalibrieren."""
        for color, button in self.calibrate_buttons.items():
            if button.isChecked():
                return color
        return None

    def show_calibration_mode(self, pressed_button: QPushButton, active: bool) -> None:
        """Beim Kalibrieren sind die Ebenen aus, sonst verdecken Auto-Punkt und Spur den Punkt."""
        if active:  # immer nur ein Punkt zur Zeit
            for button in self.calibrate_buttons.values():
                if button is not pressed_button:
                    button.setChecked(False)
        for item, checkbox in self.layers:
            item.setVisible(checkbox.isChecked() and not active)
        self.graphics.setCursor(Qt.CrossCursor if active else Qt.ArrowCursor)

    def calibrate_at_click(self, event) -> None:
        """Klick ins Kamerabild, zählt nur nach Calibrate: gibt die Stelle an den Controller weiter."""
        color = self.get_calibration_color()
        if color is None:
            return
        position = self.view.mapSceneToView(event.scenePos())  # Fensterkoordinaten -> Pixel im Kamerabild
        self.controller.start_dot_calibration((int(position.x()), int(position.y())), color)
        self.calibrate_buttons[color].setChecked(False)  # blendet auch die Ebenen wieder ein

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
        command_changed = telemetry.running_command != self.shown_command
        drive_started = command_changed and telemetry.running_command in ("drive", "battle")
        model_changed = telemetry.model_name != self.shown_model_name
        if lane_changed:
            self.shown_lane_polygon = telemetry.lane_polygon
            self.draw_lane(telemetry.lane_polygon)
        # Die Heatmaps zeigen den Durchschnitt einer Fahrt. Neu beginnen sie bei jedem ▶ und Battle, bei
        # einem anderen Modell und auf einer neuen Strecke, weil dann die alten Polygonpunkte nicht mehr passen.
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
        self.status_label.setVisible(telemetry.running_command != "battle")  # dann gilt battle_board
        self.battle_board.update_from_telemetry(telemetry)
        self.countdown_overlay.update_from_telemetry(telemetry)
        self.leaderboard_panel.update_from_telemetry(telemetry)  # auch zugeklappt, sonst fehlen Runden
        self.update_buttons(telemetry)
        self.update_status_bar(telemetry)
        if telemetry.battle_result is not None and telemetry.battle_result is not self.shown_battle_result:
            self.shown_battle_result = telemetry.battle_result
            self.show_battle_result(telemetry)

    def show_battle_result(self, telemetry: Telemetry) -> None:
        """Trägt das Modell ins Leaderboard ein und öffnet das Popup, in dem sich der Spieler einträgt."""
        result = telemetry.battle_result
        track_key = create_track_key(*telemetry.track_layout)
        self.leaderboard_panel.record_laps(
            track_key,
            create_model_name(telemetry.model_name),
            MODEL,
            len(result.model_lap_times_seconds),
            min(result.model_lap_times_seconds),
        )
        self.leaderboard_panel.refresh()
        # open() statt exec(): exec() würde hier den Timer blockieren, und das Kamerabild bliebe stehen
        BattleResultDialog(result, track_key, self.leaderboard_panel, parent=self).open()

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
        """Kamerabild, Auto-Punkt, Player-Car-Punkt und Crash-Punkt für einen neuen Snapshot."""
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
        if snapshot.player_car_position_px is None:  # immer None ohne config.TRACK_PLAYER_CAR
            self.player_car_point.clear()
        else:
            self.player_car_point.setData(
                [snapshot.player_car_position_px[0]], [snapshot.player_car_position_px[1]]
            )
        # Der Crash steht in jedem Snapshot, bis das Auto wieder auf der Spur steht und die Fahrt
        # weitergeht oder der Controller den nächsten Befehl bekommt. So lange bleibt der Punkt stehen.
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
        self.battle_button.setEnabled(
            can_move_car and track_ready and not self.is_busy and config.TRACK_PLAYER_CAR
        )
        self.train_button.setEnabled(can_move_car and track_ready and not self.is_busy)
        for button in self.calibrate_buttons.values():
            button.setEnabled(telemetry.worker_running and telemetry.snapshot is not None and not self.is_busy)
            if self.is_busy:  # z. B. ▶ statt Klick auf den Punkt: Kalibrieren abbrechen
                button.setChecked(False)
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
            color = self.get_calibration_color()
            if color is None:
                self.message_label.setText(telemetry.message)
            else:
                self.message_label.setText(f"Auf den {CALIBRATION_DOT_NAMES[color]} Punkt klicken.")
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
