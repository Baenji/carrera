"""Baseline für die Modelle: Wie schnell ist ein konstanter Throttle, bevor das Auto abfliegt?

Das Auto fährt mit START_THROTTLE. Nach jeder vollen Runde steigt der Throttle um THROTTLE_STEP.
Fliegt das Auto ab (länger als CRASH_SECONDS nicht erkannt), geht das Gas weg und das Skript endet.
Strg+C stoppt ebenfalls. Am Ende steht pro Throttle die Rundenzeit. Der höchste Throttle mit voller
Runde ist die Baseline, die ein Modell schlagen muss.

Pro Kamerabild wird eine Zeile in logs/constant_throttle_<Datum>.csv neben diesem Skript
geschrieben: Zeit, Throttle, Position und Geschwindigkeit. Nicht erkannte Bilder haben leere
Position und Geschwindigkeit.

Nutzt die Module aus src/ (Wahrnehmung, Arduino). Voraussetzung: Strecke eingerichtet
(src/main.py, Befehl e). Start vom Repo-Ordner aus:
  python experiments/lap_times/measure_constant_throttle.py
"""

from __future__ import annotations

import csv
import sys
import time
from datetime import datetime
from pathlib import Path

# Module aus src/ importierbar machen, ohne sie zu kopieren
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import track_parts  # noqa: E402
from arduino import connect, set_throttle  # noqa: E402
from perception.perception import Perception  # noqa: E402

START_THROTTLE = 40  # 0-100
THROTTLE_STEP = 1  # so viel schneller pro Runde
CRASH_SECONDS = 0.5  # so lange nicht erkannt = abgeflogen
LOG_FOLDER = Path(__file__).parent / "logs"


def main() -> None:
    connect()
    perception = Perception()
    tag_list, lane = perception.get_track_layout()
    lane_length_mm = track_parts.calculate_lane_length(tag_list, lane)
    throttle = START_THROTTLE
    lap_results = []  # (Throttle, Rundenzeit in s)
    lap_start_time = None
    previous_position_mm = None
    last_seen_time = None

    LOG_FOLDER.mkdir(exist_ok=True)
    log_path = LOG_FOLDER / f"constant_throttle_{datetime.now():%Y-%m-%d_%H-%M-%S}.csv"
    log_file = open(log_path, "w", newline="")
    log_writer = csv.writer(log_file)
    log_writer.writerow(["time_s", "throttle", "position_mm", "speed_mm_per_s"])
    start_time = time.perf_counter()

    set_throttle(throttle)
    print(f"Throttle {throttle}, erste Runde zählt erst ab der Startlinie")
    try:
        for snapshot in perception.generate_measurements():
            position_mm, speed_mm_per_s = snapshot.position_mm, snapshot.speed_mm_per_s
            now = time.perf_counter()
            # None wird zu einer leeren Zelle
            log_writer.writerow([
                f"{now - start_time:.4f}",
                throttle,
                "" if position_mm is None else f"{position_mm:.1f}",
                "" if speed_mm_per_s is None else f"{speed_mm_per_s:.1f}",
            ])
            if position_mm is None:
                # Erst nach der ersten Erkennung prüfen: Am Anfang steht das Auto im Referenzbild
                if last_seen_time is not None and now - last_seen_time > CRASH_SECONDS:
                    print(f"Abgeflogen bei Throttle {throttle}")
                    break
                continue
            last_seen_time = now

            # Startlinie überfahren: Die Position springt vom Ende der Runde zurück auf fast 0
            crossed_start = (
                previous_position_mm is not None
                and previous_position_mm - position_mm > lane_length_mm / 2
            )
            if crossed_start:
                if lap_start_time is not None:
                    lap_results.append((throttle, now - lap_start_time))
                    print(f"Throttle {throttle}: {lap_results[-1][1]:.2f} s")
                    throttle = min(throttle + THROTTLE_STEP, 100)
                    set_throttle(throttle)
                lap_start_time = now
            previous_position_mm = position_mm
    except KeyboardInterrupt:
        print()
    finally:
        set_throttle(0)
        perception.close()
        log_file.close()
        print(f"Log: {log_path}")

    if lap_results:
        best_throttle, best_lap_seconds = lap_results[-1]
        print(f"\nHöchster Throttle mit voller Runde: {best_throttle}, Rundenzeit {best_lap_seconds:.2f} s")


if __name__ == "__main__":
    main()
