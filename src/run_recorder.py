"""Zeichnet jede Fahrt auf, zum Debuggen und um Modelle zu vergleichen.

Eine Fahrt ist ein Befehl drive, battle oder train. Pro Fahrt entsteht ein Ordner in runs/ (nicht im Git):
  runs/<Datum_Uhrzeit>_<Befehl>_<Modell>/
    run.json        unter welchen Bedingungen gefahren wurde: Modell, Strecke, Code-Stand. Nur
                    Fahrten mit gleicher Strecke und Spur lassen sich direkt vergleichen.
    snapshots.csv   eine Zeile pro Kamerabild mit allen Werten aus dem Snapshot

Das Kamerabild selbst fehlt, roh wären das bei 60 fps etwa 10 GB pro Minute.

Zum Lesen der CSV:
  - Leere Felder sind None, z. B. die Position, wenn das Auto nicht erkannt ist.
  - Zeiten zählen in Sekunden ab dem ersten Bild der Fahrt, auch der Crash-Zeitpunkt.
  - Die Crash-Spalten sind ab dem Bild gefüllt, in dem der Crash erkannt wurde. Passiert ist er
    vorher, bei crash_time_seconds.
  - Bei battle beginnt die Aufzeichnung mit dem Countdown, dort ist throttle 0 und action leer.
  - throttle bedeutet je nach Befehl etwas anderes: Bei drive und battle ist es das Gas, das das Modell aus
    diesem Bild berechnet hat. Bei train ist es das Gas, mit dem das Auto in diesem Bild fuhr, das
    neue steht erst in der nächsten Zeile. Die Spalte action ist bei train leer.

Bekommt der Snapshot ein neues Feld, gehört es auch in build_row().
"""

from __future__ import annotations

import csv
import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import TextIO

from snapshot import Snapshot

RUNS_FOLDER = Path(__file__).resolve().parent.parent / "runs"


def read_git_commit() -> str | None:
    """Kurzer Hash des aktuellen Commits, mit "-dirty" bei Änderungen ohne Commit. None ohne Git."""
    try:
        result = subprocess.run(
            ["git", "describe", "--always", "--dirty"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:  # git ist nicht installiert
        return None
    return result.stdout.strip() or None


def build_row(snapshot: Snapshot, start_time_seconds: float) -> dict:
    """Eine CSV-Zeile: Spaltenname -> Wert. Der State fehlt hier, seine Länge hängt vom Modell ab."""
    position_x_px, position_y_px = snapshot.position_px or (None, None)
    player_car_x_px, player_car_y_px = snapshot.player_car_position_px or (None, None)
    crash = snapshot.crash
    crash_x_px, crash_y_px = crash.position_px if crash else (None, None)
    return {
        "time_seconds": snapshot.time_seconds - start_time_seconds,
        "position_x_px": position_x_px,
        "position_y_px": position_y_px,
        "position_mm": snapshot.position_mm,
        "speed_mm_per_s": snapshot.speed_mm_per_s,
        "distance_to_lane_px": snapshot.distance_to_lane_px,
        "action": snapshot.action,
        "throttle": snapshot.throttle,
        "crash_reason": crash.reason if crash else None,
        "crash_time_seconds": crash.time_seconds - start_time_seconds if crash else None,
        "crash_x_px": crash_x_px,
        "crash_y_px": crash_y_px,
        "player_car_x_px": player_car_x_px,
        "player_car_y_px": player_car_y_px,
        "player_car_lap_fraction": snapshot.player_car_lap_fraction,
    }


class RunRecorder:
    """Schreibt die Snapshots der laufenden Fahrt mit. Läuft komplett im Worker-Thread der Steuerung."""

    def __init__(self):
        # Einmal beim Start lesen: Das ist der Code, der läuft, auch wenn danach jemand weiterarbeitet
        self.git_commit = read_git_commit()
        self.csv_file: TextIO | None = None  # None = es läuft keine Aufzeichnung
        self.csv_writer: csv.DictWriter | None = None  # entsteht mit dem ersten Snapshot
        self.state_columns: list[str] = []
        self.start_time_seconds = 0.0  # Zeit des ersten Snapshots der Fahrt

    def start(self, command: str, model_name: str, state_size: int, track: dict) -> None:
        """Beginnt eine Fahrt: legt den Ordner an und schreibt run.json.

        model_name: Dateiname des Modells. Bei train das Modell, von dem aus weitertrainiert wird.
        state_size: Anzahl der Werte im State, jeder bekommt eine eigene Spalte.
        track: eingerichtete Strecke aus der Perception (tag_list, Spur, Polygon, Nullpunkt).
        """
        started_at = datetime.now()
        # Mit Millisekunden, damit zwei Fahrten kurz hintereinander nicht denselben Ordner bekommen
        timestamp = f"{started_at:%Y-%m-%d_%H-%M-%S}-{started_at.microsecond // 1000:03d}"
        run_folder = RUNS_FOLDER / f"{timestamp}_{command}_{Path(model_name).stem}"
        run_folder.mkdir(parents=True)
        run_info = {
            "command": command,
            "model_name": model_name,
            "started_at": started_at.isoformat(timespec="seconds"),
            "git_commit": self.git_commit,
            "track": {**track, "polygon": track["polygon"].tolist()},
        }
        (run_folder / "run.json").write_text(json.dumps(run_info, indent=2), encoding="utf-8")
        self.state_columns = [f"state_{index}" for index in range(state_size)]
        self.csv_writer = None
        self.csv_file = open(run_folder / "snapshots.csv", "w", newline="", encoding="utf-8")

    def record(self, snapshot: Snapshot) -> None:
        """Schreibt einen fertigen Snapshot als Zeile. Ohne laufende Aufzeichnung passiert nichts."""
        if self.csv_file is None:
            return
        if self.csv_writer is None:
            self.start_time_seconds = snapshot.time_seconds
            columns = [*build_row(snapshot, self.start_time_seconds), *self.state_columns]
            self.csv_writer = csv.DictWriter(self.csv_file, fieldnames=columns)
            self.csv_writer.writeheader()
        row = build_row(snapshot, self.start_time_seconds)
        if snapshot.state is not None:
            # strict: lieber ein Fehler als still fehlende Werte, wenn state_size nicht zum State passt
            row.update(zip(self.state_columns, snapshot.state, strict=True))
        self.csv_writer.writerow(row)

    def stop(self) -> None:
        """Beendet die Fahrt und schließt die Datei. Ohne laufende Aufzeichnung passiert nichts."""
        if self.csv_file is not None:
            self.csv_file.close()
            self.csv_file = None
