"""Misst die Latenz der ganzen Kette: Throttle senden -> Auto bewegt sich -> Wahrnehmung sieht es.

Das ist die Verzögerung, die der Agent an der Bahn erlebt und die es in der Simulation nicht gibt.
Sie enthält Serial, Arduino, Anlaufen des Motors, Belichtung, USB und Bildverarbeitung.

Ablauf pro Versuch: Das Auto steht. Das Skript gibt einen Throttle-Sprung und stoppt die Zeit, bis
die Wahrnehmung eine Bewegung um mehr als MOVEMENT_THRESHOLD_MM meldet. Danach geht das Gas sofort
weg, das Auto rollt nur ein paar Zentimeter.

Der Wert ist eine obere Grenze: Ein paar Millisekunden davon braucht das Auto, um die Schwelle zu
erreichen. Für die Simulation zählt aber genau diese Zeit bis zur ersten sichtbaren Reaktion.

Nutzt die Module aus src/ (Wahrnehmung, Arduino). Voraussetzung: Strecke eingerichtet
(src/main.py, Befehl e), Auto steht auf der Spur. Start vom Repo-Ordner aus:
  python experiments/latency/measure_latency.py
"""

from __future__ import annotations

import statistics
import sys
import time
from pathlib import Path

# Module aus src/ importierbar machen, ohne sie zu kopieren
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import track_parts  # noqa: E402
from arduino import connect, set_throttle  # noqa: E402
from perception.perception import Perception  # noqa: E402

TRIALS = 10
STEP_THROTTLE = 60  # 0-100, hoch genug, dass das Auto sofort und kräftig anfährt
MOVEMENT_THRESHOLD_MM = 5  # über dem Jitter der Position, aber so klein wie möglich
STOP_SECONDS = 2.0  # so lange ausrollen lassen vor dem nächsten Versuch
TIMEOUT_SECONDS = 1.0  # keine Bewegung in dieser Zeit: Versuch zählt nicht


def main() -> None:
    connect()
    perception = Perception()
    tag_list, lane = perception.get_track_layout()
    lane_length_mm = track_parts.calculate_lane_length(tag_list, lane)
    half_lap_mm = lane_length_mm / 2
    measurements = perception.generate_measurements()
    latencies_ms = []

    try:
        for trial in range(1, TRIALS + 1):
            set_throttle(0)
            time.sleep(STOP_SECONDS)

            # Ein paar Bilder verwerfen, damit die Startposition aus einem frischen Bild kommt
            for _ in range(5):
                start_position_mm = next(measurements).position_mm
            if start_position_mm is None:
                print(f"Versuch {trial}: Auto nicht erkannt, übersprungen")
                continue

            set_throttle(STEP_THROTTLE)
            command_time = time.perf_counter()
            for snapshot in measurements:
                position_mm = snapshot.position_mm
                elapsed_seconds = time.perf_counter() - command_time
                if elapsed_seconds > TIMEOUT_SECONDS:
                    print(f"Versuch {trial}: keine Bewegung erkannt")
                    break
                if position_mm is None:
                    continue
                # Über die Startlinie hinweg richtig rechnen, wie in perception.calculate_speed
                distance_mm = (position_mm - start_position_mm + half_lap_mm) % lane_length_mm - half_lap_mm
                if distance_mm > MOVEMENT_THRESHOLD_MM:
                    latencies_ms.append(elapsed_seconds * 1000)
                    print(f"Versuch {trial}: {latencies_ms[-1]:.0f} ms")
                    break
            set_throttle(0)
    except KeyboardInterrupt:
        print()
    finally:
        set_throttle(0)
        perception.close()

    if latencies_ms:
        print(
            f"\n{len(latencies_ms)} Versuche: Median {statistics.median(latencies_ms):.0f} ms, "
            f"min {min(latencies_ms):.0f} ms, max {max(latencies_ms):.0f} ms"
        )


if __name__ == "__main__":
    main()
