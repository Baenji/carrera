"""Wertet ein Log von measure_coasting.py aus und zeichnet zwei Diagramme.

Korrektur: Die Geschwindigkeit ist der Durchschnitt über die letzten SPEED_WINDOW_SECONDS
(perception/perception.py) und gilt deshalb für die Mitte des Fensters. Jeder Geschwindigkeitswert
wird um ein halbes Fenster (50 ms) nach hinten verschoben, die Position dazu wird für genau diesen
Zeitpunkt zwischen den Bildern interpoliert.

Oben:  Ausrollen, Geschwindigkeit über der Zeit seit Gas 0. Gestrichelt das Modell der Simulation
       (Totzone: K = 0, T = SIM_COAST_T), gestartet mit der Geschwindigkeit kurz vor Gas 0.
Unten: konstantes Fahren, Geschwindigkeit über der Position (ohne die ersten SETTLE_SECONDS nach dem
       Losfahren, in denen das Auto noch aus dem Stand beschleunigt), Kurven orange hinterlegt.

Braucht die eingerichtete Strecke (track_map.json) für Spurlänge und Kurven. Start vom Repo-Ordner aus:
  python experiments/coasting/plot_coasting.py                       # neuestes Log
  python experiments/coasting/plot_coasting.py experiments/coasting/logs/coasting_<Datum>.csv
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import track_parts  # noqa: E402
from perception import track_map  # noqa: E402
from perception.perception import SPEED_WINDOW_SECONDS  # noqa: E402

SIM_COAST_T = 0.4  # T der Totzone in src/sim/environment.py (throttle_consts_laden)
PLOT_BEFORE_COAST_SECONDS = 0.3  # so viel vor Gas 0 noch zeigen
SETTLE_SECONDS = 1.5  # so lange nach dem Losfahren nicht ins untere Diagramm (Anfahren aus dem Stand)
LOG_FOLDER = Path(__file__).parent / "logs"


def load_log(log_path: Path) -> list[dict]:
    rows = []
    with open(log_path, newline="") as log_file:
        for row in csv.DictReader(log_file):
            rows.append({
                "time_s": float(row["time_s"]),
                "driving_throttle": int(row["driving_throttle"]),
                "phase": row["phase"],
                "run": int(row["run"]),
                "position_mm": float(row["position_mm"]) if row["position_mm"] else None,
                "speed_mm_per_s": float(row["speed_mm_per_s"]) if row["speed_mm_per_s"] else None,
            })
    return rows


def correct_speed_times(rows: list[dict], lane_length_mm: float) -> None:
    """Hängt an jede Zeile mit Geschwindigkeit corrected_time_s und corrected_position_mm an."""
    seen_rows = [row for row in rows if row["position_mm"] is not None]
    seen_times = np.array([row["time_s"] for row in seen_rows])
    # Über die Startlinie hinweg durchzählen (… 4260, 4268, 4276 statt … 4260, 0, 8), sonst
    # würde die Interpolation dort einmal quer über die ganze Runde rechnen
    continuous_positions_mm = np.unwrap(
        [row["position_mm"] for row in seen_rows], period=lane_length_mm
    )
    for row in rows:
        if row["speed_mm_per_s"] is None:
            continue
        row["corrected_time_s"] = row["time_s"] - SPEED_WINDOW_SECONDS / 2
        position_mm = np.interp(row["corrected_time_s"], seen_times, continuous_positions_mm)
        row["corrected_position_mm"] = position_mm % lane_length_mm


def plot_coasting(axis, rows: list[dict], colors: dict) -> None:
    for throttle, color in colors.items():
        start_speeds = []
        for run in sorted({row["run"] for row in rows if row["driving_throttle"] == throttle}):
            run_rows = [row for row in rows if row["driving_throttle"] == throttle and row["run"] == run]
            driving_times = [row["time_s"] for row in run_rows if row["phase"] == "fahren"]
            if not any(row["phase"] == "ausrollen" for row in run_rows):
                continue  # abgebrochen, bevor das Gas wegging
            # Das letzte Bild beim Fahren ist das, nach dem das Gas auf 0 ging
            coast_start_time = max(driving_times)
            measured = [
                (row["corrected_time_s"] - coast_start_time, row["speed_mm_per_s"])
                for row in run_rows
                if "corrected_time_s" in row
                and row["corrected_time_s"] - coast_start_time >= -PLOT_BEFORE_COAST_SECONDS
            ]
            times_since_coast, speeds = zip(*measured)
            axis.plot(times_since_coast, speeds, color=color, alpha=0.7,
                      label=f"{throttle} %" if not start_speeds else None)
            # Geschwindigkeit kurz vor Gas 0 als Startwert für das Modell
            before_coast = [speed for time_s, speed in measured if -0.2 <= time_s <= 0]
            if before_coast:
                start_speeds.append(np.median(before_coast))
        if start_speeds:
            model_times = np.linspace(0, 2, 100)
            model_speeds = np.mean(start_speeds) * np.exp(-model_times / SIM_COAST_T)
            axis.plot(model_times, model_speeds, color=color, linestyle="--")
    axis.axvline(0, color="gray", linewidth=1)
    axis.set(xlabel="Zeit seit Gas 0 [s] (korrigiert)", ylabel="Geschwindigkeit [mm/s]",
             title=f"Ausrollen, gestrichelt: Simulation mit T = {SIM_COAST_T} s")
    axis.legend(title="Gas vorher")


def plot_constant_driving(axis, rows: list[dict], colors: dict, tag_list, part_lengths_mm) -> None:
    part_start_mm = 0.0
    for part, length_mm in zip(map(str, tag_list), part_lengths_mm):
        if part in ("R", "L"):
            axis.axvspan(part_start_mm, part_start_mm + length_mm, color="orange", alpha=0.2)
        part_start_mm += length_mm
    for throttle, color in colors.items():
        positions, speeds = [], []
        for run in sorted({row["run"] for row in rows if row["driving_throttle"] == throttle}):
            driving_rows = [
                row for row in rows
                if row["driving_throttle"] == throttle and row["run"] == run
                and row["phase"] == "fahren" and "corrected_time_s" in row
            ]
            if not driving_rows:
                continue
            # Anfahren aus dem Stand weglassen, bis sich die Geschwindigkeit eingependelt hat
            driving_start_time = driving_rows[0]["corrected_time_s"]
            for row in driving_rows:
                if row["corrected_time_s"] - driving_start_time >= SETTLE_SECONDS:
                    positions.append(row["corrected_position_mm"])
                    speeds.append(row["speed_mm_per_s"])
        axis.scatter(positions, speeds, color=color, s=6, label=f"{throttle} %")
    axis.set(xlabel="Position [mm] (korrigiert)", ylabel="Geschwindigkeit [mm/s]",
             title="Konstantes Fahren (orange = Kurve)")
    axis.legend(title="Gas")


def main() -> None:
    if len(sys.argv) > 1:
        log_path = Path(sys.argv[1])
    else:
        log_path = max(LOG_FOLDER.glob("coasting_*.csv"), key=lambda path: path.stat().st_mtime)
    print(f"Log: {log_path}")

    track = track_map.load_track_map()
    if track is None:
        sys.exit("Keine Strecke eingerichtet (track_map.json fehlt).")
    part_lengths_mm = track_parts.calculate_part_lengths(track["tag_list"], track["lane"])

    rows = load_log(log_path)
    correct_speed_times(rows, sum(part_lengths_mm))

    throttle_values = sorted({row["driving_throttle"] for row in rows})
    colors = dict(zip(throttle_values, ["tab:blue", "tab:green", "tab:red", "tab:purple"]))

    figure, (coasting_axis, driving_axis) = plt.subplots(2, 1, figsize=(12, 9))
    plot_coasting(coasting_axis, rows, colors)
    plot_constant_driving(driving_axis, rows, colors, track["tag_list"], part_lengths_mm)
    figure.suptitle(log_path.stem)
    plt.tight_layout()
    plt.show()


if __name__ == "__main__":
    main()
