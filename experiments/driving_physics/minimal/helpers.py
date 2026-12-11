"""Gemeinsame Bausteine der drei Skripte: Strecke, Logs, Geschwindigkeit und Beschleunigung.

Die Geschwindigkeit wird aus den Positionen berechnet, symmetrisch um den Zeitpunkt t:

  v(t) = ( x(t + 0,05 s) - x(t - 0,05 s) ) / 0,1 s
  a(t) = ( v(t + 0,05 s) - v(t - 0,05 s) ) / 0,1 s
"""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_FOLDER = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_FOLDER / "src"))
import track_parts  # noqa: E402  (liegt in src/, deshalb erst nach dem sys.path-Eintrag)

TRACK_MAP_FILE = REPO_FOLDER / "src" / "perception" / "track_map.json"
LOG_FOLDERS = {
    "coasting": REPO_FOLDER / "experiments" / "coasting" / "logs",
    "acceleration": REPO_FOLDER / "experiments" / "acceleration" / "logs",
    "v_crash": REPO_FOLDER / "experiments" / "v_crash" / "logs",
}
# Dieselbe Datei, aus der src/sim/environment.py die Werte liest
RESULTS_FILE = REPO_FOLDER / "experiments" / "driving_physics" / "fahrphysik_werte.json"

HALF_WINDOW_SECONDS = 0.05  # halbe Fensterbreite für v und a
# Liegt zwischen zwei erkannten Bildern mehr als diese Zeit, wird über die Lücke kein v berechnet.
# Normal sind 1/60 s ≈ 0,017 s.
MAX_GAP_SECONDS = 0.06


class Track:
    """Die Strecke, auf der gemessen wurde: wo jedes Teil anfängt und aufhört und ob es eine Kurve ist."""

    def __init__(self):
        track_map = json.loads(TRACK_MAP_FILE.read_text(encoding="utf-8"))
        parts = track_map["tag_list"]  # z. B. ["1", "3", "R", "R", "L", ...]
        part_lengths_mm = track_parts.calculate_part_lengths(parts, track_map["lane"])

        self.part_starts_mm = []
        self.part_ends_mm = []
        self.part_is_curve = []
        position_mm = 0.0
        for part, length_mm in zip(parts, part_lengths_mm):
            self.part_starts_mm.append(position_mm)
            position_mm = position_mm + length_mm
            self.part_ends_mm.append(position_mm)
            self.part_is_curve.append(part in ("R", "L"))
        self.lane_length_mm = position_mm

        # Übergänge: Anfang jedes Teils, das eine andere Art hat als das Teil davor.
        # Für das erste Teil ist das Teil davor das letzte (Index -1), die Strecke ist ja ein Kreis.
        self.transitions_mm = []
        for index in range(len(parts)):
            if self.part_is_curve[index] != self.part_is_curve[index - 1]:
                self.transitions_mm.append(self.part_starts_mm[index])

    def is_in_curve(self, position_mm):
        position_mm = position_mm % self.lane_length_mm  # nach einer Runde wieder bei 0 anfangen
        for start_mm, end_mm, is_curve in zip(self.part_starts_mm, self.part_ends_mm, self.part_is_curve):
            if start_mm <= position_mm < end_mm:
                return is_curve
        return False

    def calculate_distance_to_transition_mm(self, position_mm):
        """Abstand zum nächsten Wechsel zwischen Gerade und Kurve, egal ob davor oder dahinter."""
        position_mm = position_mm % self.lane_length_mm
        smallest_distance_mm = self.lane_length_mm
        for transition_mm in self.transitions_mm:
            distance_mm = abs(position_mm - transition_mm)
            # Über die Startlinie hinweg kann der Weg andersherum kürzer sein
            distance_mm = min(distance_mm, self.lane_length_mm - distance_mm)
            smallest_distance_mm = min(smallest_distance_mm, distance_mm)
        return smallest_distance_mm


def load_logs(experiment):
    """Alle Logs eines Versuchs ("coasting", "acceleration" oder "v_crash") als Tabellen."""
    logs = []
    for log_path in sorted(LOG_FOLDERS[experiment].glob("*.csv")):
        logs.append(pd.read_csv(log_path))
    return logs


def detected_rows(log):
    """Nur die Bilder, in denen das Auto erkannt wurde."""
    return log[log.position_mm.notna()]


def find_phase_blocks(log, phase):
    """Zusammenhängende Abschnitte mit dieser Phase, als Liste von (erste Zeile, letzte Zeile)."""
    blocks = []
    block_start = None
    phases = log.phase.to_list()
    for row in range(len(phases)):
        if phases[row] == phase and block_start is None:
            block_start = row  # ein Abschnitt beginnt
        if phases[row] != phase and block_start is not None:
            blocks.append((block_start, row - 1))  # der Abschnitt endete eine Zeile vorher
            block_start = None
    if block_start is not None:
        blocks.append((block_start, len(phases) - 1))  # Abschnitt läuft bis zum Ende des Logs
    return blocks


def calculate_speeds(sample_times_s, positions_mm, at_times_s, lane_length_mm):
    """v in mm/s zu den Zeitpunkten at_times_s. NaN, wo es keinen sauberen Wert gibt.

    sample_times_s und positions_mm sind die erkannten Bilder, zeitlich sortiert.
    """
    sample_times_s = np.asarray(sample_times_s, dtype=float)
    positions_mm = np.asarray(positions_mm, dtype=float)
    at_times_s = np.asarray(at_times_s, dtype=float)

    # Über die Startlinie hinweg weiterzählen (… 4260, 4268, 4276 statt … 4260, 0, 8),
    # sonst ergäbe der Sprung von 4260 auf 0 eine riesige negative Geschwindigkeit
    continuous_positions_mm = np.unwrap(positions_mm, period=lane_length_mm)

    # Position 0,05 s vor und nach jedem Zeitpunkt, zwischen den Bildern linear interpoliert
    position_before_mm = np.interp(at_times_s - HALF_WINDOW_SECONDS, sample_times_s, continuous_positions_mm)
    position_after_mm = np.interp(at_times_s + HALF_WINDOW_SECONDS, sample_times_s, continuous_positions_mm)
    speeds = (position_after_mm - position_before_mm) / (2 * HALF_WINDOW_SECONDS)

    # Kein Wert, wenn das Fenster über den Anfang oder das Ende der Messung hinausragt
    window_starts_s = at_times_s - HALF_WINDOW_SECONDS
    window_ends_s = at_times_s + HALF_WINDOW_SECONDS
    outside = (window_starts_s < sample_times_s[0]) | (window_ends_s > sample_times_s[-1])
    speeds[outside] = np.nan

    # Kein Wert, wenn im Fenster eine Erkennungslücke liegt. Dort wüsste man nicht, wo das Auto war.
    for index in range(len(sample_times_s) - 1):
        gap_start_s = sample_times_s[index]
        gap_end_s = sample_times_s[index + 1]
        if gap_end_s - gap_start_s > MAX_GAP_SECONDS:
            overlaps_gap = (window_starts_s < gap_end_s) & (window_ends_s > gap_start_s)
            speeds[overlaps_gap] = np.nan

    return speeds


def calculate_accelerations(sample_times_s, positions_mm, at_times_s, lane_length_mm):
    """a in mm/s² aus zwei Geschwindigkeiten, 0,05 s vor und 0,05 s nach dem Zeitpunkt."""
    at_times_s = np.asarray(at_times_s, dtype=float)
    speeds_before = calculate_speeds(sample_times_s, positions_mm, at_times_s - HALF_WINDOW_SECONDS, lane_length_mm)
    speeds_after = calculate_speeds(sample_times_s, positions_mm, at_times_s + HALF_WINDOW_SECONDS, lane_length_mm)
    return (speeds_after - speeds_before) / (2 * HALF_WINDOW_SECONDS)


def load_results():
    return json.loads(RESULTS_FILE.read_text(encoding="utf-8"))


def save_result(key, value):
    """Schreibt einen Wert in fahrphysik_werte.json. Die übrigen Werte bleiben erhalten."""
    results = load_results()
    results[key] = value
    RESULTS_FILE.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
