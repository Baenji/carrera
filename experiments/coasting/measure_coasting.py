"""Ausrollen messen: Wie schnell wird das Auto langsamer, wenn das Gas auf 0 geht?

Für jeden Wert in THROTTLE_VALUES fährt das Auto mit konstantem Gas SETTLE_LAPS Runden, damit sich
die Geschwindigkeit einpendelt. Am Anfang der längsten Geraden geht das Gas auf 0, und das Auto
rollt aus, bis es steht (oder COAST_MAX_SECONDS vorbei sind). Das wird RUNS_PER_THROTTLE-mal
wiederholt, danach kommt der nächste Gaswert. Der Punkt zum Ausrollen ist immer derselbe.

Pro Kamerabild wird eine Zeile in logs/coasting_<Datum>.csv neben diesem Skript geschrieben. Die
Werte sind roh, die Korrektur des Geschwindigkeitsfensters macht plot_coasting.py.

Fliegt das Auto ab (länger als CRASH_SECONDS nicht erkannt), geht das Gas weg und das Skript endet.
Strg+C stoppt ebenfalls.

Nutzt die Module aus src/ (Wahrnehmung, Arduino). Voraussetzung: Strecke eingerichtet
(src/main.py, Befehl e). Start vom Repo-Ordner aus:
  python experiments/coasting/measure_coasting.py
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

THROTTLE_VALUES = [30, 35, 40, 43]  # mit diesem Gas fahren, bevor es auf 0 geht
RUNS_PER_THROTTLE = 3  # so oft pro Gaswert ausrollen
SETTLE_LAPS = 2  # so viele Runden vorher mit konstantem Gas, damit sich die Geschwindigkeit einpendelt
STANDSTILL_SPEED_MM_PER_S = 30  # langsamer gilt als Stillstand
STANDSTILL_SECONDS = 0.3  # so lange langsamer als STANDSTILL_SPEED_MM_PER_S = Auto steht
COAST_MAX_SECONDS = 4.0  # spätestens dann ist das Ausrollen vorbei
CRASH_SECONDS = 0.5  # so lange nicht erkannt = abgeflogen
LOG_FOLDER = Path(__file__).parent / "logs"


def find_longest_straight_start_mm(tag_list: list[str], part_lengths_mm: list[float]) -> float:
    """Anfang der längsten Folge von Geraden in mm ab Start. Über das Rundenende hinweg wird nicht gesucht."""
    best_start_mm, best_length_mm = 0.0, 0.0
    run_start_mm, run_length_mm = 0.0, 0.0
    position_mm = 0.0
    for part, length_mm in zip(map(str, tag_list), part_lengths_mm):
        if part in track_parts.STRAIGHT_LENGTHS_MM: # ist es eine Gerade("1", "2", "3")
            if run_length_mm == 0: # Erste Gerade nach einer Kurve (Jede Kurve setzt run_lenght_mm auf 0 zurück oder am Anfang)
                run_start_mm = position_mm
            run_length_mm += length_mm # Aktuellen Run um länge des Teils erweitern
            if run_length_mm > best_length_mm: # Wenn der aktuelle Run besser ist als die davor diesen auf best setzen
                best_start_mm, best_length_mm = run_start_mm, run_length_mm
        else: # Wenn wir auf keiner Geraden sind run_lenght_mm auf 0 setzen
            run_length_mm = 0.0
        position_mm += length_mm
    print(f"Ausrollen startet bei {best_start_mm:.0f} mm, danach {best_length_mm:.0f} mm Gerade")
    return best_start_mm # Am Ende geben wir die Position zurück, wo die längste Gerade startet


def main() -> None:
    # Daten aus anderen Files zusammenführen
    connect()
    perception = Perception()
    tag_list, lane = perception.get_track_layout()
    part_lengths_mm = track_parts.calculate_part_lengths(tag_list, lane)
    lane_length_mm = sum(part_lengths_mm)
    coast_start_mm = find_longest_straight_start_mm(tag_list, part_lengths_mm)

    # Initiale Werte setzen
    throttle_index = 0
    run = 1
    phase = "fahren"  # "fahren": konstantes Gas, "ausrollen": Gas 0
    laps_driven = 0  # Startlinie überfahren seit dem letzten Gaswechsel
    coast_start_time = None
    slow_since_time = None  # seit wann das Auto langsamer als STANDSTILL_SPEED_MM_PER_S ist
    previous_position_mm = None
    last_seen_time = None

    # Log-Ordner anlegen + Datei anlegen
    LOG_FOLDER.mkdir(exist_ok=True)
    log_path = LOG_FOLDER / f"coasting_{datetime.now():%Y-%m-%d_%H-%M-%S}.csv"
    log_file = open(log_path, "w", newline="")
    log_writer = csv.writer(log_file)
    log_writer.writerow(
        ["time_s", "driving_throttle", "phase", "run", "position_mm", "speed_mm_per_s"]
    )

    # Ab hier gehts los
    start_time = time.perf_counter()

    set_throttle(THROTTLE_VALUES[throttle_index])
    print(f"Throttle {THROTTLE_VALUES[throttle_index]}, Durchgang {run}: {SETTLE_LAPS} Runden einpendeln")
    try:
        # Pro Kamerabild ein Snapshot mit:
        #   frame                Kamerabild als NumPy-Array
        #   time_seconds         Zeitpunkt direkt nach dem Lesen des Bildes (time.perf_counter())
        #   position_px          Position des Autos im Bild in Pixeln, None wenn nicht erkannt
        #   position_mm          Position auf der Spur in mm ab Anfang des Startteils, None wenn nicht erkannt
        #   speed_mm_per_s       Geschwindigkeit, gemittelt über die letzten 0,1 s, None wenn nicht erkannt
        #   distance_to_lane_px  Abstand des Autos zur Spurlinie in Pixeln, None wenn nicht erkannt
        for snapshot in perception.generate_measurements():
            position_mm, speed_mm_per_s = snapshot.position_mm, snapshot.speed_mm_per_s
            now = time.perf_counter()
            # None wird zu einer leeren Zelle
            log_writer.writerow([
                f"{now - start_time:.4f}",
                THROTTLE_VALUES[throttle_index],
                phase,
                run,
                "" if position_mm is None else f"{position_mm:.1f}",
                "" if speed_mm_per_s is None else f"{speed_mm_per_s:.1f}",
            ])
            if position_mm is None:
                # Erst nach der ersten Erkennung prüfen: Am Anfang steht das Auto im Referenzbild
                if last_seen_time is not None and now - last_seen_time > CRASH_SECONDS:
                    print("Auto nicht mehr erkannt, abgeflogen?")
                    break
                continue
            # Ab hier wird sichergestellt das das Auto erkannt wurde -> Meldung wenn es nicht erkannt wird über den Abschnitt darüber
            last_seen_time = now

            if phase == "fahren":
                # Startlinie überfahren: Die Position springt vom Ende der Runde zurück auf fast 0
                if (
                    previous_position_mm is not None
                    and previous_position_mm - position_mm > lane_length_mm / 2 # Wenn der Sprung größer als eine halbe Runde ist zwischen zwei Bildern, muss es der Start sein
                ):
                    laps_driven += 1

                # Prüfen wann wir den Anfang der längsten Geraden erreicht haben 
                reached_coast_start = (
                    previous_position_mm is not None
                    and previous_position_mm < coast_start_mm <= position_mm
                )

                # Nach dem Einpendeln am Anfang der Geraden das Gas wegnehmen
                if laps_driven >= SETTLE_LAPS and reached_coast_start:
                    set_throttle(0)
                    phase = "ausrollen"
                    coast_start_time = now
                    slow_since_time = None
                    print(f"  Gas 0 bei {position_mm:.0f} mm, {speed_mm_per_s or 0:.0f} mm/s")

            else:  # ausrollen
                # Wenn die aktuelle Geschwindigkeit kleiner ist als die Stillstand geschwindigkeit sagen wir das Auto ist langsam
                is_slow = speed_mm_per_s is not None and speed_mm_per_s < STANDSTILL_SPEED_MM_PER_S
                # Wir führen einen Timer ein damit wir wissen ab wann das Auto langsam wird (um quasi den Stillstand zu definieren)
                if not is_slow:
                    slow_since_time = None
                elif slow_since_time is None:
                    slow_since_time = now
                # Das Auto wir als Stillstehend gewertet, der langsam Zustand für eine bestimmte Zeit anhält
                is_standing = slow_since_time is not None and now - slow_since_time >= STANDSTILL_SECONDS
                if is_standing or now - coast_start_time >= COAST_MAX_SECONDS:
                    print(f"  ausgerollt nach {now - coast_start_time:.2f} s")
                    # Nächster Durchgang oder nächster Gaswert
                    run += 1
                    # Wenn genug Runs mit einem Throttle vollzogen wurden (genug Daten) wird der nächste gestartet
                    if run > RUNS_PER_THROTTLE:
                        run = 1
                        throttle_index += 1
                        if throttle_index >= len(THROTTLE_VALUES):
                            print("Alle Messungen fertig")
                            break
                    phase = "fahren"
                    laps_driven = 0
                    set_throttle(THROTTLE_VALUES[throttle_index])
                    print(f"Throttle {THROTTLE_VALUES[throttle_index]}, Durchgang {run}: {SETTLE_LAPS} Runden einpendeln")

            previous_position_mm = position_mm
    except KeyboardInterrupt:
        print()
    finally:
        set_throttle(0)
        perception.close()
        log_file.close()
        print(f"Log: {log_path}")


if __name__ == "__main__":
    main()
