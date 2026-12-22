"""Battle in der GUI: Modell gegen Mensch über config.BATTLE_LAPS Runden.

  CountdownOverlay    Startampel und 3, 2, 1, GO! über dem Kamerabild
  BattleBoard         während des Rennens, ersetzt die Statuswerte: Runden, letzte und beste Rundenzeit
  BattleResultDialog  Popup nach dem Rennen, dort trägt sich der Spieler ins Leaderboard ein

Hier wird nur angezeigt. Countdown, Rennen und Zeitmessung laufen im Controller (control.py, Befehl
battle), damit das Auto genau dann losfährt, wenn die Ampel grün wird. Alles Nötige steht in der
Telemetrie, gui.py reicht sie bei jeder Abfrage weiter.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

import config
from leaderboard import HUMAN, MODEL, LeaderboardPanel

if TYPE_CHECKING:  # nur für die Typangabe, control.py lädt Kamera und Modell
    from control import BattleResult, Telemetry

# Wie die Punkte der beiden Autos im Kamerabild (CAR_COLOR und PLAYER_CAR_COLOR in gui.py)
MODEL_COLOR = "#ff922b"
PLAYER_COLOR = "#f06595"
RED_LIGHT_COLOR = "#ff3b30"
GREEN_LIGHT_COLOR = "#51cf66"
WARNING_COLOR = "#ff6b6b"
LIGHT_COUNT = 3  # Lampen der Ampel, gezählt wird ab dieser Zahl. Pro Sekunde geht eine mehr an.
LIGHTS_SLIDE_SECONDS = 0.7  # so lange fährt die Ampel vor dem Herunterzählen von oben ins Bild
GO_SECONDS = 1.0  # so lange steht nach dem Start noch GO! im Bild


def format_lap_time(seconds: float | None) -> str:
    return "-" if seconds is None else f"{seconds:.2f} s"


class CountdownOverlay(QWidget):
    """Startampel über dem ganzen Kamerabild. Gezeichnet wird im Takt der Telemetrie."""

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WA_TransparentForMouseEvents)  # die Knöpfe am Bildrand bleiben klickbar
        self.seconds_to_start = 0.0  # nach dem Start negativ
        self.warnings: list[str] = []
        self.setVisible(False)

    def update_from_telemetry(self, telemetry: Telemetry) -> None:
        seconds_to_start = telemetry.seconds_to_battle_start
        visible = seconds_to_start is not None and seconds_to_start > -GO_SECONDS
        self.setVisible(visible)
        if not visible:
            return
        self.seconds_to_start = seconds_to_start
        # Ohne erkanntes Auto gibt es keine Runden. Das soll vor dem Rennen auffallen, nicht danach.
        self.warnings = []
        if telemetry.snapshot is not None and telemetry.snapshot.position_px is None:
            self.warnings.append("Auto des Modells nicht erkannt")
        if telemetry.snapshot is not None and telemetry.snapshot.player_car_position_px is None:
            self.warnings.append("Auto des Spielers nicht erkannt")
        self.update()  # löst paintEvent aus

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        # 0 bis zum Start, danach in GO_SECONDS bis 1. Damit wird alles ausgeblendet, die Strecke ist
        # gleich nach dem Start wieder gut zu sehen.
        go_progress = min(max(-self.seconds_to_start / GO_SECONDS, 0.0), 1.0)
        painter.setOpacity(1 - go_progress)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 150))
        self.draw_lights(painter)
        center = QPointF(self.width() / 2, self.height() * 0.62)
        count = math.ceil(self.seconds_to_start)  # 3, 2, 1, ab dem Start 0
        if count > LIGHT_COUNT:
            self.draw_text(painter, "Bereit machen!", center, self.height() * 0.1, "white")
        elif count > 0:
            # Jede Zahl erscheint groß und schrumpft schnell auf ihre normale Größe
            shrink_progress = count - self.seconds_to_start
            text_height = self.height() * (0.35 + 0.35 * (1 - shrink_progress) ** 4)
            self.draw_text(painter, str(count), center, text_height, "white")
        else:
            # Ring um die Schrift, der nach außen aus dem Bild läuft
            ring_radius = self.width() * (0.2 + 0.5 * go_progress)
            painter.setPen(QPen(QColor(GREEN_LIGHT_COLOR), self.height() * 0.03))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(center, ring_radius, ring_radius)
            self.draw_text(painter, "GO!", center, self.height() * (0.35 + 0.2 * go_progress), GREEN_LIGHT_COLOR)
        if count > 0:
            for line, warning in enumerate(self.warnings):
                warning_center = QPointF(self.width() / 2, self.height() * (0.88 + 0.06 * line))
                self.draw_text(painter, warning, warning_center, self.height() * 0.04, WARNING_COLOR)

    def draw_lights(self, painter: QPainter) -> None:
        """Ampel mit LIGHT_COUNT Lampen: beim Herunterzählen nacheinander rot, beim Start alle grün."""
        started = self.seconds_to_start <= 0
        lit_count = LIGHT_COUNT if started else LIGHT_COUNT + 1 - math.ceil(self.seconds_to_start)
        lamp_size = self.height() * 0.16
        gap = lamp_size * 0.25
        housing_width = LIGHT_COUNT * lamp_size + (LIGHT_COUNT + 1) * gap
        housing_height = lamp_size + 2 * gap
        # 1 = noch ganz über dem Bildrand, 0 = am Platz. Quadriert bremst sie am Ende sanft ab.
        slide = min(max((self.seconds_to_start - LIGHT_COUNT) / LIGHTS_SLIDE_SECONDS, 0.0), 1.0) ** 2
        left = (self.width() - housing_width) / 2
        top = self.height() * 0.08 - slide * (self.height() * 0.08 + housing_height)

        painter.setPen(QPen(QColor("#495057"), 3))
        painter.setBrush(QColor("#141517"))
        painter.drawRoundedRect(QRectF(left, top, housing_width, housing_height), gap, gap)
        painter.setPen(Qt.NoPen)
        for lamp in range(LIGHT_COUNT):
            center = QPointF(left + gap + lamp_size / 2 + lamp * (lamp_size + gap), top + housing_height / 2)
            if lamp >= lit_count:
                painter.setBrush(QColor("#343a40"))  # Lampe aus
                painter.drawEllipse(center, lamp_size / 2, lamp_size / 2)
                continue
            color = QColor(GREEN_LIGHT_COLOR if started else RED_LIGHT_COLOR)
            # Schein um die Lampe, wird nach außen durchsichtig
            glow = QRadialGradient(center, lamp_size)
            glow.setColorAt(0.4, QColor(color.red(), color.green(), color.blue(), 150))
            glow.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
            painter.setBrush(glow)
            painter.drawEllipse(center, lamp_size, lamp_size)
            # Die Lampe selbst, in der Mitte heller
            lamp_gradient = QRadialGradient(center, lamp_size / 2)
            lamp_gradient.setColorAt(0.0, color.lighter(160))
            lamp_gradient.setColorAt(0.7, color)
            painter.setBrush(lamp_gradient)
            painter.drawEllipse(center, lamp_size / 2, lamp_size / 2)

    def draw_text(self, painter: QPainter, text: str, center: QPointF, text_height: float, color: str) -> None:
        """Text mit dunklem Rand um center, damit er auf jedem Kamerabild lesbar ist."""
        font = QFont()
        font.setBold(True)
        font.setPixelSize(max(int(text_height), 1))
        path = QPainterPath()
        # Manche Schriften setzen Buchstaben aus überlappenden Teilen zusammen. Ohne WindingFill bleiben
        # die Überlappungen leer, und der dunkle Rand scheint durch.
        path.setFillRule(Qt.WindingFill)
        path.addText(0, 0, font, text)
        path.translate(center - path.boundingRect().center())
        # Erst der Rand, dann die Füllung darüber, sonst macht der Rand die Schrift dünner
        painter.strokePath(path, QPen(QColor("black"), text_height * 0.1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.fillPath(path, QColor(color))


class BattleBoard(QWidget):
    """Leiste über dem Kamerabild, links das Modell, rechts der Spieler. Nur während eines Battles da."""

    def __init__(self):
        super().__init__()
        self.model_label = QLabel(objectName="battle")
        self.player_label = QLabel(objectName="battle")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for label in (self.model_label, self.player_label):
            label.setAlignment(Qt.AlignCenter)
            layout.addWidget(label)
        self.setVisible(False)

    def update_from_telemetry(self, telemetry: Telemetry) -> None:
        self.setVisible(telemetry.running_command == "battle")
        self.model_label.setText(
            self.create_driver_text(
                "Modell",
                MODEL_COLOR,
                telemetry.lap_count,
                telemetry.last_lap_seconds,
                telemetry.best_lap_seconds,
            )
        )
        self.player_label.setText(
            self.create_driver_text(
                "Spieler",
                PLAYER_COLOR,
                telemetry.player_lap_count,
                telemetry.player_last_lap_seconds,
                telemetry.player_best_lap_seconds,
            )
        )

    def create_driver_text(
        self, name: str, color: str, lap_count: int, last_lap_seconds: float | None, best_lap_seconds: float | None
    ) -> str:
        """Rich Text für ein Auto: Name, darunter Runden, letzte und beste Rundenzeit nebeneinander."""
        cells = (
            ("Runden", f"{lap_count} / {config.BATTLE_LAPS}"),
            ("Letzte", format_lap_time(last_lap_seconds)),
            ("Beste", format_lap_time(best_lap_seconds)),
        )
        titles = "".join(f'<td width="150" align="center">{title}</td>' for title, _ in cells)
        values = "".join(
            f'<td align="center" style="font-size:30px; font-weight:bold">{value}</td>' for _, value in cells
        )
        return (
            f'<div align="center" style="font-size:22px; font-weight:bold; color:{color}">{name}</div>'
            f'<table align="center"><tr>{titles}</tr><tr>{values}</tr></table>'
        )


class BattleResultDialog(QDialog):
    """Popup nach dem Rennen: beste und durchschnittliche Runde beider Autos, darunter das Namensfeld.

    Ohne Eintragen geschlossen, kommt der Spieler nicht ins Leaderboard. Das Modell trägt gui.py ein.
    """

    def __init__(self, result: BattleResult, track_key: str, leaderboard_panel: LeaderboardPanel, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle("Battle")
        self.player_lap_times_seconds = result.player_lap_times_seconds
        self.track_key = track_key
        self.leaderboard_panel = leaderboard_panel

        winner_label = QLabel("Spieler gewinnt!" if result.player_won else "Modell gewinnt!", objectName="winner")
        winner_label.setStyleSheet(f"color: {PLAYER_COLOR if result.player_won else MODEL_COLOR}")
        winner_label.setAlignment(Qt.AlignCenter)

        table = QGridLayout()
        table.setHorizontalSpacing(40)
        for row, title in enumerate(("Beste Runde", "Durchschnitt", "Runden"), start=1):
            table.addWidget(QLabel(title), row, 0)
        drivers = (
            ("Modell", MODEL_COLOR, result.model_lap_times_seconds),
            ("Spieler", PLAYER_COLOR, result.player_lap_times_seconds),
        )
        for column, (name, color, lap_times_seconds) in enumerate(drivers, start=1):
            if lap_times_seconds:
                best_seconds = min(lap_times_seconds)
                average_seconds = sum(lap_times_seconds) / len(lap_times_seconds)
            else:  # der Spieler hat keine Runde geschafft
                best_seconds = average_seconds = None
            cells = (
                f'<b style="color:{color}">{name}</b>',
                format_lap_time(best_seconds),
                format_lap_time(average_seconds),
                f"{len(lap_times_seconds)} / {config.BATTLE_LAPS}",
            )
            for row, text in enumerate(cells):
                table.addWidget(QLabel(text), row, column, Qt.AlignRight)

        self.name_field = QLineEdit()
        self.name_field.setPlaceholderText("Dein Name")
        self.enter_button = QPushButton("Eintragen")
        self.enter_button.setDefault(True)  # Enter im Namensfeld trägt ein
        self.enter_button.setEnabled(False)  # erst mit einem Namen
        self.name_field.textChanged.connect(lambda name: self.enter_button.setEnabled(bool(name.strip())))
        self.enter_button.clicked.connect(self.enter_player)
        close_button = QPushButton("Schließen")
        close_button.setAutoDefault(False)
        close_button.clicked.connect(self.close)
        self.leaderboard_label = QLabel("Ins Leaderboard eintragen:")
        if not self.player_lap_times_seconds:
            self.leaderboard_label.setText("Ohne vollständige Runde gibt es keinen Eintrag ins Leaderboard.")
            self.name_field.setVisible(False)
            self.enter_button.setVisible(False)
        button_row = QHBoxLayout()
        button_row.addWidget(self.name_field, stretch=1)
        button_row.addWidget(self.enter_button)
        button_row.addWidget(close_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 24, 32, 24)
        layout.setSpacing(20)
        layout.addWidget(winner_label)
        layout.addLayout(table)
        layout.addWidget(self.leaderboard_label)
        layout.addLayout(button_row)
        self.name_field.setFocus()

    def enter_player(self) -> None:
        """Trägt den Spieler ein und zeigt seinen Platz. Danach geht nur noch Schließen."""
        name = self.name_field.text().strip()
        self.leaderboard_panel.record_laps(
            self.track_key, name, HUMAN, len(self.player_lap_times_seconds), min(self.player_lap_times_seconds)
        )
        self.leaderboard_panel.refresh()
        ranking = self.leaderboard_panel.leaderboard.get_ranking(self.track_key, {MODEL, HUMAN})
        place = [driver_name for driver_name, _ in ranking].index(name) + 1
        self.leaderboard_label.setText(f"Eingetragen: Platz {place} von {len(ranking)}")
        self.name_field.setVisible(False)
        self.enter_button.setVisible(False)
