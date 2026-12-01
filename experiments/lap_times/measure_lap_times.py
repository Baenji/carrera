"""Lässt das Modell fahren wie control.drive() und misst dabei die Rundenzeiten.

Nach jeder Runde wird die Zeit ausgegeben, bei Strg+C Mittel und beste Runde. Gezählt wird ab der
ersten Überfahrt der Startlinie, die angefangene erste Runde zählt nicht.

Nutzt die Module aus src/ (Wahrnehmung, State, Arduino, Modell aus control.py).
Voraussetzung: Strecke eingerichtet (src/main.py, Befehl e). Start vom Repo-Ordner aus:
  python experiments/lap_times/measure_lap_times.py
"""

from __future__ import annotations

import statistics
import sys
import time
from pathlib import Path

# Module aus src/ importierbar machen, ohne sie zu kopieren
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from stable_baselines3 import PPO  # noqa: E402

import track_parts  # noqa: E402
from arduino import connect, set_throttle  # noqa: E402
from control import MODEL_FILE, convert_action_to_throttle  # noqa: E402
from perception.perception import Perception  # noqa: E402
from state import calculate_state  # noqa: E402


def main() -> None:
    connect()
    perception = Perception()
    model = PPO.load(MODEL_FILE, device="cpu")
    tag_list, lane = perception.get_track_layout()
    lane_length_mm = track_parts.calculate_lane_length(tag_list, lane)
    lap_times_seconds = []
    lap_start_time = None
    previous_position_mm = None

    try:
        for snapshot in perception.generate_measurements():
            position_mm, speed_mm_per_s = snapshot.position_mm, snapshot.speed_mm_per_s
            # Ohne Position oder Geschwindigkeit kein State, dann Gas weg wie in control.drive()
            if position_mm is None or speed_mm_per_s is None:
                set_throttle(0)
                continue
            state = calculate_state(tag_list, lane, position_mm, speed_mm_per_s)
            actions, _ = model.predict(state, deterministic=True)
            set_throttle(convert_action_to_throttle(float(actions[0])))

            # Startlinie überfahren: Die Position springt vom Ende der Runde zurück auf fast 0
            now = time.perf_counter()
            crossed_start = (
                previous_position_mm is not None
                and previous_position_mm - position_mm > lane_length_mm / 2
            )
            if crossed_start:
                if lap_start_time is not None:
                    lap_times_seconds.append(now - lap_start_time)
                    print(f"Runde {len(lap_times_seconds)}: {lap_times_seconds[-1]:.2f} s")
                lap_start_time = now
            previous_position_mm = position_mm
    except KeyboardInterrupt:
        print()
    finally:
        set_throttle(0)
        perception.close()

    if lap_times_seconds:
        print(
            f"{len(lap_times_seconds)} Runden: Mittel {statistics.mean(lap_times_seconds):.2f} s, "
            f"beste {min(lap_times_seconds):.2f} s"
        )


if __name__ == "__main__":
    main()
