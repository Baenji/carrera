"""Beschleunigen messen: Wie fährt das Auto mit festem Gas aus dem Stand los?

Ablauf pro Durchgang:
  positionieren  Mit POSITIONING_THROTTLE zum Anfang der längsten Geraden fahren. Das Gas geht so früh
                 weg, dass das Auto dort ungefähr zum Stehen kommt.
  anhalten       Ausrollen bis zum Stillstand.
  beschleunigen  Mit dem Gas des Durchgangs aus dem Stand losfahren. Sobald der Rest der Geraden gerade
                 noch zum Ausrollen reicht, geht das Gas weg. So fliegt das Auto auch bei viel Gas nicht
                 in der Kurve ab.
  ausrollen      Ausrollen bis zum Stillstand (liefert nebenbei Ausrolldaten bei hoher Geschwindigkeit).

Für jeden Wert in THROTTLE_VALUES gibt es RUNS_PER_THROTTLE Durchgänge. Pro Kamerabild wird eine
Zeile in logs/acceleration_<Datum>.csv neben diesem Skript geschrieben, Werte roh und ohne Korrektur.

Fliegt das Auto ab (länger als CRASH_SECONDS nicht erkannt), geht das Gas weg und das Skript endet.
Strg+C stoppt ebenfalls.

Nutzt die Module aus src/ (Wahrnehmung, Arduino). Voraussetzung: Strecke eingerichtet
(src/main.py, Befehl e). Start vom Repo-Ordner aus:
  python experiments/acceleration/measure_acceleration.py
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

THROTTLE_VALUES = [25, 30, 40, 50, 60, 70, 85, 100]  # mit diesem Gas aus dem Stand losfahren
RUNS_PER_THROTTLE = 3
POSITIONING_THROTTLE = 30  # langsam zum Startpunkt fahren
COAST_DECELERATION_MM_PER_S2 = 5000  # gemessen mit experiments/coasting (04.12.)
REACTION_SECONDS = 0.08  # vom Befehl bis das Auto langsamer wird (gemessen mit experiments/coasting)
# Beim Beschleunigen hinkt die Geschwindigkeit hinterher, weil sie ein Durchschnitt über 0,1 s ist.
# Deshalb dort mehr Reaktionszeit einrechnen.
ACCELERATING_REACTION_SECONDS = 0.15
SAFETY_MARGIN_MM = 150  # so viel Gerade soll nach dem Ausrollen mindestens übrig bleiben
STANDSTILL_SPEED_MM_PER_S = 30  # langsamer gilt als Stillstand
STANDSTILL_SECONDS = 0.3  # so lange langsamer als STANDSTILL_SPEED_MM_PER_S = Auto steht
CRASH_SECONDS = 0.5  # so lange nicht erkannt = abgeflogen
LOG_FOLDER = Path(__file__).parent / "logs"


def find_longest_straight_mm(tag_list: list[str], part_lengths_mm: list[float]) -> tuple[float, float]:
    """(Anfang, Ende) der längsten Folge von Geraden in mm ab Start. Über das Rundenende hinweg wird nicht gesucht."""
    best_start_mm, best_length_mm = 0.0, 0.0
    run_start_mm, run_length_mm = 0.0, 0.0
    position_mm = 0.0
    for part, length_mm in zip(map(str, tag_list), part_lengths_mm):
        if part in track_parts.STRAIGHT_LENGTHS_MM: # Ist das Streckenteil eine Gerade
            if run_length_mm == 0: # run_lenght_mm wird in Kurven immer auf 0 zurück gesetzt, sind wir also auf einer Geraden, heißt es wir sind am Anfang
                run_start_mm = position_mm
            run_length_mm += length_mm # Mit jeder weiteren Geraden wächst die run_lenght_mm um die Streckenlänge
            if run_length_mm > best_length_mm: # Wenn die aktuelle länge dieses Runs länger ist als die bisher beste, werden die Werte des aktuellen Runs als bester Run übernommen
                best_start_mm, best_length_mm = run_start_mm, run_length_mm
        else: # Das teil ist ein Kurventeil
            run_length_mm = 0.0 # run_lenght_mm wird auf 0 zurückgesetzt
        position_mm += length_mm # Unabhängig von Kurve oder Gerade wird mit jedem Teil die Position um die länge des Teils erhöht
    return best_start_mm, best_start_mm + best_length_mm # Werte der längsten Gerade zurückgeben


# Bremsweg wir benötigt, einmal damit wir genau am Anfang der Kurve zum stehen kommen und das wir nicht aus der Kurve fliegen wollen wir vor der Kurve stehen bleiben -> Wenn wir abhängig von der Geschwindigkeit den Bremsweg berechnen können können wir vorraussagen ab wemlchem Messwert kein Gas mehr gegeben werden darf
def calculate_stopping_distance_mm(speed_mm_per_s: float, reaction_seconds: float) -> float:
    """So weit fährt das Auto noch, wenn jetzt das Gas weggeht."""
    speed_mm_per_s = max(speed_mm_per_s, 0.0)
    return ( # Formel lautet s = v^2 / (2 * a)  -> a ist die Ausrollverzögerung auf Geraden bestimmt durch das coasting-Skript
        speed_mm_per_s * reaction_seconds
        + speed_mm_per_s**2 / (2 * COAST_DECELERATION_MM_PER_S2)
    )


def main() -> None:
    connect()
    perception = Perception()
    tag_list, lane = perception.get_track_layout()
    part_lengths_mm = track_parts.calculate_part_lengths(tag_list, lane)
    lane_length_mm = sum(part_lengths_mm)
    straight_start_mm, straight_end_mm = find_longest_straight_mm(tag_list, part_lengths_mm)
    print(f"Gerade von {straight_start_mm:.0f} bis {straight_end_mm:.0f} mm")

    # Initiale Werte
    throttle_index = 0
    run = 1
    phase = "positionieren"
    throttle = POSITIONING_THROTTLE
    slow_since_time = None  # seit wann das Auto langsamer als STANDSTILL_SPEED_MM_PER_S ist
    last_seen_time = None

    # Log ordner und log anlegen
    LOG_FOLDER.mkdir(exist_ok=True)
    log_path = LOG_FOLDER / f"acceleration_{datetime.now():%Y-%m-%d_%H-%M-%S}.csv"
    log_file = open(log_path, "w", newline="")
    log_writer = csv.writer(log_file)
    log_writer.writerow( # Spalten beschreiben
        ["time_s", "throttle", "phase", "run_throttle", "run", "position_mm", "speed_mm_per_s"]
    )
    # Ab hier gehts los
    start_time = time.perf_counter()

    # Auto fährt mit der Positioniergeschwindigkeit los
    set_throttle(throttle)
    print(f"Throttle {THROTTLE_VALUES[throttle_index]}, Durchgang {run}: positionieren")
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
                throttle,
                phase,
                THROTTLE_VALUES[throttle_index],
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
            last_seen_time = now # sobald last_seen_time das erste mal gesetzt wurde, ist bekannt das es angefangen hat -> wenn nun position = None ist heißt das es gab einen Crash
            speed_mm_per_s = speed_mm_per_s or 0.0

            # Stillstand erkennen (für "anhalten" und "ausrollen")
            if speed_mm_per_s < STANDSTILL_SPEED_MM_PER_S:
                slow_since_time = slow_since_time or now
            else:
                slow_since_time = None # Wenn die Geschwindigkeit nicht mehr langsam ist, wird slow_since_time zurückgesetzt
            is_standing = slow_since_time is not None and now - slow_since_time >= STANDSTILL_SECONDS # Ist das Auto für eine gewisse Zeit langsam, wird dies als Stillstand gewertet

            if phase == "positionieren":
                # Abstand bis zum Anfang der Geraden, in Fahrtrichtung
                distance_to_start_mm = (straight_start_mm - position_mm) % lane_length_mm # % operator sorgt dafür, das wenn sich die Positon hinter der Startposition der Geraden befindet, die restliche Strecke bis zum Ende und dann der Umschlag ab dem Nullpunkt stattfindet
                # Stoppen wenn die distanz zum Start kleiner oder gleich dem Bremsweg ist + Phase auf Anhalten wechseln
                if distance_to_start_mm <= calculate_stopping_distance_mm(speed_mm_per_s, REACTION_SECONDS):
                    throttle = 0
                    set_throttle(throttle)
                    phase = "anhalten" 

            # Wenn das Auto steht und in der anhalten Phase ist, wird der entsprechende Gaswert ausgewählt und beschleunigt -> Phase auf Beschleunigen stellen
            elif phase == "anhalten" and is_standing:
                throttle = THROTTLE_VALUES[throttle_index]
                set_throttle(throttle)
                phase = "beschleunigen"
                print(f"  steht bei {position_mm:.0f} mm, Gas {throttle}")
            # Wenn das Auto beschleunigt, wird die Distanz zur Kurve sowie der Bremsweg ausgerechnet, damit das Auto nicht crashed
            elif phase == "beschleunigen":
                distance_to_curve_mm = straight_end_mm - position_mm
                stopping_distance_mm = calculate_stopping_distance_mm(
                    speed_mm_per_s, ACCELERATING_REACTION_SECONDS
                )
                if distance_to_curve_mm <= stopping_distance_mm + SAFETY_MARGIN_MM:
                    throttle = 0
                    set_throttle(throttle)
                    phase = "ausrollen"
                    print(f"  Gas 0 bei {position_mm:.0f} mm, {speed_mm_per_s:.0f} mm/s")
            # Sobald das Auto in der Phase ausrolle stehen bleibt, wird der Run erhöht (gibt 3 pro Gaswert)-> Wenn diese erreicht sind, wird der Gaswert erhöht
            # Anschließend geht es wieder in die Phase Positionieren
            elif phase == "ausrollen" and is_standing:
                print(f"  ausgerollt bei {position_mm:.0f} mm")
                run += 1
                if run > RUNS_PER_THROTTLE:
                    run = 1
                    throttle_index += 1
                    if throttle_index >= len(THROTTLE_VALUES):
                        print("Alle Messungen fertig")
                        break
                throttle = POSITIONING_THROTTLE
                set_throttle(throttle)
                phase = "positionieren"
                print(f"Throttle {THROTTLE_VALUES[throttle_index]}, Durchgang {run}: positionieren")
    except KeyboardInterrupt:
        print()
    finally:
        set_throttle(0)
        perception.close()
        log_file.close()
        print(f"Log: {log_path}")


if __name__ == "__main__":
    main()
