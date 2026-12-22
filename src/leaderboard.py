"""Leaderboard: Bestzeit und gefahrene Runden pro Fahrer, dauerhaft gespeichert, als aufklappbare
Leiste am linken Rand der GUI. Fahrer sind Modelle oder Menschen.

  Leaderboard       rechnet und speichert: pro Strecke und Fahrer die Bestzeit, wann sie gefahren
                    wurde und wie viele Runden der Fahrer insgesamt geschafft hat. Steht in
                    leaderboard.json neben dieser Datei und bleibt nach dem Beenden erhalten.
  LeaderboardPanel  zeigt: die Fahrer der aktuellen Strecke, schnellster oben, und die Runden der
                    aktuellen Fahrt. Zwei Checkboxen legen fest, ob Modelle, Menschen oder beide
                    angezeigt werden. Der Knopf am linken Bildrand klappt die Leiste auf und zu.

Die Rundenzeiten misst der Controller beim Fahren (drive), je ein LapTimer (lap_timer.py) für das
Auto des Modells und das Player-Car, das ein Mensch per Handregler fährt. Das Panel erkennt an
telemetry.lap_count und telemetry.player_lap_count, dass eine Runde fertig ist, und trägt die
zugehörige letzte Rundenzeit ein: unter dem geladenen Modell bzw. unter dem Namen im Feld
„Spieler“. Das passiert auch, wenn die Leiste zugeklappt ist.

Im Battle (battle.py) wird nicht Runde für Runde eingetragen, sondern alles auf einmal am Ende: das
Modell von selbst, der Spieler erst, wenn er im Ergebnis-Popup seinen Namen eingibt.

Getrennt nach Strecke und Spur, weil Zeiten nur dort vergleichbar sind. Nach einem Umbau beginnt
das Leaderboard für die neue Strecke leer, die Zeiten der alten bleiben gespeichert.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

if TYPE_CHECKING:  # nur für die Typangabe, control.py lädt Kamera und Modell
    from control import Telemetry

LEADERBOARD_FILE = Path(__file__).resolve().parent / "leaderboard.json"
PANEL_WIDTH_PX = 520  # breit genug für Modellnamen wie ppo_2026-12-08_16-17_crash_2050
CURRENT_MODEL_COLOR = "#ff922b"  # orange wie Spur und Auto-Punkt in der GUI
COLUMN_TITLES = ("Platz", "Fahrer", "Art", "Bestzeit (s)", "Runden")
DRIVER_COLUMN = 1  # bekommt die restliche Breite
MODEL = "modell"
HUMAN = "mensch"
DRIVER_TYPE_NAMES = {MODEL: "Modell", HUMAN: "Mensch"}
DEFAULT_PLAYER_NAME = "Spieler"  # für Runden des Player-Cars, solange kein Name eingetragen ist


def create_track_key(tag_list: list[str], lane: str) -> str:
    """Name der Strecke im Leaderboard, z. B. "rechts: 1 3 R R L 3 ...". Gleiche Teile in gleicher
    Reihenfolge auf derselben Spur sind dieselbe Strecke."""
    return f"{lane}: {' '.join(map(str, tag_list))}"


def create_model_name(model_file_name: str) -> str:
    """Modellname ohne Endung, z. B. "ppo_2026-12-01_16-13" statt "ppo_2026-12-01_16-13.zip"."""
    return Path(model_file_name).stem


class Leaderboard:
    """Bestzeiten und Rundenzahlen pro Strecke und Fahrer, gespeichert in einer JSON-Datei.

    Aufbau der Datei:
      {"tracks": {"rechts: 1 3 R ...": {"ppo_2026-12-01_16-13": {"driver_type": "modell",
          "best_lap_seconds": 2.27, "best_lap_date": "2026-12-18 14:05", "laps": 42}}}}
    Einträge ohne driver_type stammen aus dem ersten Entwurf, dort gab es nur Modelle.
    """

    def __init__(self, file_path: Path = LEADERBOARD_FILE):
        self.file_path = file_path
        self.tracks: dict[str, dict[str, dict]] = self.load()

    def load(self) -> dict[str, dict[str, dict]]:
        """Liest die Datei. Fehlt sie, beginnt das Leaderboard leer."""
        if not self.file_path.exists():
            return {}
        try:
            return json.loads(self.file_path.read_text(encoding="utf-8"))["tracks"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            # Nicht einfach überschreiben, sonst wären die alten Zeiten verloren
            broken_file = self.file_path.with_name(self.file_path.stem + "_kaputt.json")
            self.file_path.replace(broken_file)
            print(f"[leaderboard] {self.file_path.name} nicht lesbar ({error}), umbenannt in {broken_file.name}")
            return {}

    def save(self) -> None:
        """Schreibt erst in eine Zwischendatei und benennt sie dann um. Stürzt das Programm beim
        Schreiben ab, bleibt so die alte Datei vollständig."""
        temporary_file = self.file_path.with_suffix(".tmp")
        content = json.dumps({"tracks": self.tracks}, indent=2, ensure_ascii=False)
        temporary_file.write_text(content + "\n", encoding="utf-8")
        temporary_file.replace(self.file_path)

    def add_laps(
        self, track_key: str, driver_name: str, driver_type: str, new_laps: int, lap_seconds: float
    ) -> None:
        """Zählt neue Runden dazu und merkt sich die Zeit, wenn sie die neue Bestzeit ist.

        driver_type ist MODEL oder HUMAN. Beim Fahren ist new_laps fast immer 1. Nur wenn die GUI hängt,
        können zwei Runden zwischen zwei Abfragen fertig werden. Dann ist nur die Zeit der letzten
        bekannt. Nach einem Battle kommen alle Runden auf einmal, lap_seconds ist dann die beste davon.
        """
        if driver_type not in DRIVER_TYPE_NAMES:
            raise ValueError(f"Unbekannte Fahrer-Art {driver_type!r}, erlaubt sind {list(DRIVER_TYPE_NAMES)}")
        drivers = self.tracks.setdefault(track_key, {})
        entry = drivers.setdefault(
            driver_name,
            {"driver_type": driver_type, "best_lap_seconds": None, "best_lap_date": None, "laps": 0},
        )
        entry["laps"] += new_laps
        if entry["best_lap_seconds"] is None or lap_seconds < entry["best_lap_seconds"]:
            entry["best_lap_seconds"] = round(lap_seconds, 3)
            entry["best_lap_date"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.save()

    def get_ranking(self, track_key: str, driver_types: set[str]) -> list[tuple[str, dict]]:
        """(Fahrername, Eintrag) der gewünschten Fahrer-Arten auf dieser Strecke, schnellste Bestzeit zuerst."""
        drivers = self.tracks.get(track_key, {})
        selected = [
            (driver_name, entry)
            for driver_name, entry in drivers.items()
            if entry.get("driver_type", MODEL) in driver_types
        ]
        return sorted(selected, key=lambda item: item[1]["best_lap_seconds"])


class LeaderboardPanel(QWidget):
    """Aufklappbare Leiste mit dem Leaderboard der aktuellen Strecke.

    toggle_button gehört an den linken Rand des Kamerabilds, die Leiste selbst links daneben.
    Beides setzt gui.py ins Layout.
    """

    def __init__(self, leaderboard: Leaderboard | None = None):
        super().__init__()
        self.leaderboard = leaderboard if leaderboard is not None else Leaderboard()
        # Runden der aktuellen Fahrt bei der letzten Abfrage, für Modell und Player-Car
        self.shown_lap_count = 0
        self.shown_player_lap_count = 0
        self.track_layout: tuple[list[str], str] | None = None  # aktuell eingerichtete Strecke
        self.current_model_name: str | None = None
        self.setFixedWidth(PANEL_WIDTH_PX)

        self.toggle_button = QPushButton(">", objectName="panel")  # gleiches Aussehen wie die Seitenleiste
        self.toggle_button.setFixedSize(32, 72)
        self.toggle_button.setToolTip("Leaderboard")
        self.toggle_button.clicked.connect(self.toggle)

        self.track_label = QLabel()
        self.current_drive_label = QLabel()
        # Filter: welche Fahrer-Arten in der Tabelle stehen. Standard: beide.
        self.model_checkbox = QCheckBox("Modelle")
        self.human_checkbox = QCheckBox("Menschen")
        filter_row = QHBoxLayout()
        for checkbox in (self.model_checkbox, self.human_checkbox):
            checkbox.setChecked(True)
            checkbox.toggled.connect(self.refresh)
            filter_row.addWidget(checkbox)
        filter_row.addStretch()
        # Name, unter dem die Runden des Player-Cars eingetragen werden. Gilt ab der nächsten Runde.
        self.player_name_field = QLineEdit()
        self.player_name_field.setPlaceholderText(DEFAULT_PLAYER_NAME)
        self.player_name_field.setToolTip("Name des Menschen am Handregler, leer = „Spieler“")
        player_row = QHBoxLayout()
        player_row.addWidget(QLabel("Spieler:"))
        player_row.addWidget(self.player_name_field)

        self.table = QTableWidget(0, len(COLUMN_TITLES))
        self.table.setHorizontalHeaderLabels(COLUMN_TITLES)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)  # nur anzeigen
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setFocusPolicy(Qt.NoFocus)  # sonst hat die erste Zelle einen Fokusrahmen
        header = self.table.horizontalHeader()
        for column in range(len(COLUMN_TITLES)):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(DRIVER_COLUMN, QHeaderView.Stretch)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Leaderboard", objectName="heading"))
        layout.addWidget(self.track_label)
        layout.addWidget(self.current_drive_label)
        layout.addLayout(player_row)
        layout.addLayout(filter_row)
        layout.addWidget(self.table, stretch=1)
        self.setVisible(False)
        self.refresh()

    def toggle(self) -> None:
        panel_visible = not self.isVisible()
        self.setVisible(panel_visible)
        self.toggle_button.setText("<" if panel_visible else ">")

    def update_from_telemetry(self, telemetry: Telemetry) -> None:
        """Läuft bei jeder Abfrage der GUI, auch zugeklappt: trägt fertige Runden von Modell und
        Player-Car ein."""
        model_name = create_model_name(telemetry.model_name)
        model_laps_added = player_laps_added = False
        # Nur beim Fahren (drive), ein Battle wird erst am Ende eingetragen. Bei einer neuen Fahrt fangen
        # die Zähler wieder bei 0 an, dann ist die Differenz negativ und es wird nichts eingetragen.
        if telemetry.running_command == "drive" and telemetry.track_layout is not None:
            track_key = create_track_key(*telemetry.track_layout)
            model_laps_added = self.record_laps(
                track_key,
                model_name,
                MODEL,
                telemetry.lap_count - self.shown_lap_count,
                telemetry.last_lap_seconds,
            )
            player_laps_added = self.record_laps(
                track_key,
                self.player_name_field.text().strip() or DEFAULT_PLAYER_NAME,
                HUMAN,
                telemetry.player_lap_count - self.shown_player_lap_count,
                telemetry.player_last_lap_seconds,
            )
        self.shown_lap_count = telemetry.lap_count
        self.shown_player_lap_count = telemetry.player_lap_count
        self.current_drive_label.setText(
            f"Runden in dieser Fahrt: Modell {telemetry.lap_count}, Spieler {telemetry.player_lap_count}"
        )
        # Die Tabelle nur neu füllen, wenn sich etwas geändert hat, nicht 30-mal pro Sekunde
        laps_added = model_laps_added or player_laps_added
        if laps_added or telemetry.track_layout != self.track_layout or model_name != self.current_model_name:
            self.track_layout = telemetry.track_layout
            self.current_model_name = model_name
            self.refresh()

    def record_laps(
        self, track_key: str, driver_name: str, driver_type: str, new_laps: int, lap_seconds: float | None
    ) -> bool:
        """Trägt neue Runden ein, falls es welche gibt. True, wenn etwas eingetragen wurde."""
        if new_laps <= 0 or lap_seconds is None:
            return False
        self.leaderboard.add_laps(track_key, driver_name, driver_type, new_laps, lap_seconds)
        return True

    def refresh(self) -> None:
        """Füllt die Tabelle mit den Fahrern der Strecke, gefiltert nach den Checkboxen. Das gerade
        geladene Modell ist hervorgehoben."""
        if self.track_layout is None:
            self.track_label.setText("Keine Strecke eingerichtet")
            self.table.setRowCount(0)
            return
        tag_list, lane = self.track_layout
        self.track_label.setText(f"Strecke: {len(tag_list)} Teile, Spur {lane}")
        driver_types = set()
        if self.model_checkbox.isChecked():
            driver_types.add(MODEL)
        if self.human_checkbox.isChecked():
            driver_types.add(HUMAN)
        ranking = self.leaderboard.get_ranking(create_track_key(tag_list, lane), driver_types)
        self.table.setRowCount(len(ranking))
        for row, (driver_name, entry) in enumerate(ranking):
            driver_type = entry.get("driver_type", MODEL)
            cells = (
                str(row + 1),
                driver_name,
                DRIVER_TYPE_NAMES[driver_type],
                f"{entry['best_lap_seconds']:.2f}",
                str(entry["laps"]),
            )
            is_current_model = driver_type == MODEL and driver_name == self.current_model_name
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setToolTip(f"{driver_name}, Bestzeit gefahren am {entry['best_lap_date']}")
                if is_current_model:
                    font = QFont()
                    font.setBold(True)
                    item.setFont(font)
                    item.setForeground(QColor(CURRENT_MODEL_COLOR))
                self.table.setItem(row, column, item)
