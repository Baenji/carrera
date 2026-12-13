"""v_crash messen: Ab welcher Geschwindigkeit fliegt das Auto aus der Kurve?

Ablauf pro Versuch:
  positionieren  Mit POSITIONING_THROTTLE zum Anfang der längsten Geraden fahren und dort anhalten.
  anhalten       Ausrollen bis zum Stillstand.
  beschleunigen  Mit --throttle aus dem Stand losfahren. Das Gas geht weg, sobald das Auto nur noch
                 den Abstand dieses Versuchs vor der Kurve am Ende der Geraden ist.
  kurve          Ausrollen durch die Kurve bis zum Stillstand. In der Kurve wird das Auto nur noch
                 langsamer, die höchste Geschwindigkeit in der Kurve ist die beim Einfahren.
Bei jedem Versuch geht das Gas --cut-step-mm später weg, das Auto fährt also schneller in die Kurve.
Das geht so weiter, bis das Auto abfliegt (länger als CRASH_SECONDS nicht erkannt). Dann geht das Gas
weg und das Skript endet. Strg+C stoppt ebenfalls.

Einfahrgeschwindigkeit: aus den Positionen ENTRY_WINDOW_SECONDS um den Moment, in dem das Auto den
Kurvenanfang überfährt (Weg geteilt durch Zeit). Das ist genauer als der Geschwindigkeitswert der
Wahrnehmung, der dem Auto um ein halbes Fenster hinterherhinkt.

Pro Kamerabild wird eine Zeile in logs/v_crash_<Datum>.csv neben diesem Skript geschrieben, Werte roh.

Nutzt die Module aus src/ (Wahrnehmung, Arduino). Voraussetzung: Strecke eingerichtet
(src/main.py, Befehl e). Start vom Repo-Ordner aus:
  python experiments/v_crash/measure_v_crash.py                              # Gas weg 600, 550, ... mm vor der Kurve
  python experiments/v_crash/measure_v_crash.py --first-cut-mm 450 --cut-step-mm 25   # feiner
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

# Module aus src/ importierbar machen, ohne sie zu kopieren
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import track_parts  # noqa: E402
from arduino import connect, set_throttle  # noqa: E402
from perception.perception import Perception  # noqa: E402

POSITIONING_THROTTLE = 30  # langsam zum Startpunkt fahren
COAST_DECELERATION_MM_PER_S2 = 4900  # gemessen mit experiments/coasting und experiments/acceleration
REACTION_SECONDS = 0.08  # vom Befehl bis das Auto langsamer wird (gemessen)
ENTRY_WINDOW_SECONDS = 0.1  # Einfahrgeschwindigkeit = Weg in diesem Zeitfenster um den Kurvenanfang
STANDSTILL_SPEED_MM_PER_S = 30  # langsamer gilt als Stillstand
STANDSTILL_SECONDS = 0.3  # so lange langsamer als STANDSTILL_SPEED_MM_PER_S = Auto steht
CRASH_SECONDS = 0.5  # so lange nicht erkannt = abgeflogen
LOG_FOLDER = Path(__file__).parent / "logs"


def find_longest_straight_mm(tag_list: list[str], part_lengths_mm: list[float]) -> tuple[float, float, str]:
    """(Anfang, Ende, Teil danach) der längsten Folge von Geraden. Über das Rundenende hinweg wird nicht gesucht."""
    best_start_mm, best_length_mm, best_next_index = 0.0, 0.0, 0
    run_start_mm, run_length_mm = 0.0, 0.0
    position_mm = 0.0
    for index, (part, length_mm) in enumerate(zip(map(str, tag_list), part_lengths_mm)):
        if part in track_parts.STRAIGHT_LENGTHS_MM: # Part ist eine Gerade
            if run_length_mm == 0: # wenn die länge des runs 0 ist sind wir bei der ersten Geraden
                run_start_mm = position_mm # länge des runs auf die Position legen
            run_length_mm += length_mm # länge des runs durch die steckenteillänge erweitern
            # wenn die run-länge länger ist als die aktuell längste wird diese die neue beste
            if run_length_mm > best_length_mm:
                best_start_mm, best_length_mm = run_start_mm, run_length_mm
                best_next_index = (index + 1) % len(tag_list)
        else: # Part ist eine Kurve
            run_length_mm = 0.0 # run länge zurücksetzen
        position_mm += length_mm # Position um länge des Kurventeils erhöhen
    return best_start_mm, best_start_mm + best_length_mm, str(tag_list[best_next_index])

# Bremsweg berechnen
def calculate_stopping_distance_mm(speed_mm_per_s: float) -> float:
    """So weit fährt das Auto noch, wenn jetzt das Gas weggeht."""
    speed_mm_per_s = max(speed_mm_per_s, 0.0)
    return ( # Formel lautet s = v^2 / (2 * a)  -> a ist die Ausrollverzögerung auf Geraden bestimmt durch das coasting-Skript
        speed_mm_per_s * REACTION_SECONDS # Reaction_seconds sind die Latenz
        + speed_mm_per_s**2 / (2 * COAST_DECELERATION_MM_PER_S2)
    )

# Wie schnell war das Auto in dem Moment als es den Kurvenanfang überfahren hat
def calculate_entry_speed(track_points: list[tuple[float, float]], entry_time: float) -> float:
    """Weg geteilt durch Zeit im Fenster um entry_time. track_points: (Zeit, Position ohne Rundensprung)."""
    times = [point[0] for point in track_points]
    positions_mm = [point[1] for point in track_points]
    half_window = ENTRY_WINDOW_SECONDS / 2
    # Wir wollen die Geschwindigkeit genau zum Kurvenanfang -> wir nehmen Positionen 50ms vor und 50ms nach dem Zeitpunkt des Kurvenanfangs
    # Problem: Oft haben wir keine Bilder die genau diesen Zeitpunkt treffen, -> Daher interpolieren wir zwischen den Bildern um diesen Zeitpunkt herum, um genau die Position an diesem Zeitpunkt zu erhalten
    # Der Zeitpunkt der Kurveneinfahrt wird übrigens auf interpoliert
    # np.interp(gesuchte_zeit, times, positions_mm)
    distance_mm = np.interp(entry_time + half_window, times, positions_mm) - np.interp(
        entry_time - half_window, times, positions_mm
    )
    return distance_mm / ENTRY_WINDOW_SECONDS


def main() -> None:
    # Ablauf über die Argumente:
    #   1. cut_before_curve_mm startet bei --first-cut-mm.
    #   2. Das Auto fährt zum Anfang der Geraden und hält an.
    #   3. Es beschleunigt mit --throttle Gas.
    #   4. Ist es nur noch cut_before_curve_mm von der Kurve entfernt, geht das Gas weg,
    #      und das Auto rollt in die Kurve.
    #   5. Hält es die Kurve, wird cut_before_curve_mm um --cut-step-mm kleiner. Das Gas geht beim
    #      nächsten Versuch also später weg, und das Auto ist schneller, wenn es die Kurve erreicht.
    #      Weiter mit Schritt 2.
    #   6. Das wiederholt sich, bis das Auto abfliegt oder cut_before_curve_mm unter 0 fällt.
    #      Im zweiten Fall hat es sogar mit Gas bis zur Kurve gehalten.
    parser = argparse.ArgumentParser()
    parser.add_argument("--throttle", type=int, default=90, help="Gas beim Beschleunigen")
    parser.add_argument("--first-cut-mm", type=float, default=600, help="beim ersten Versuch so weit vor der Kurve Gas weg")
    parser.add_argument("--cut-step-mm", type=float, default=50, help="pro Versuch so viel später Gas weg")
    args = parser.parse_args()

    connect()
    perception = Perception()
    tag_list, lane = perception.get_track_layout()
    part_lengths_mm = track_parts.calculate_part_lengths(tag_list, lane)
    lane_length_mm = sum(part_lengths_mm)
    straight_start_mm, curve_start_mm, curve_part = find_longest_straight_mm(tag_list, part_lengths_mm)
    print(f"Gerade von {straight_start_mm:.0f} bis {curve_start_mm:.0f} mm, danach Kurve {curve_part}")

    # Auto vor langer Geraden positionieren und Werte initialisieren
    cut_before_curve_mm = args.first_cut_mm
    phase = "positionieren"
    throttle = POSITIONING_THROTTLE
    slow_since_time = None  # seit wann das Auto langsamer als STANDSTILL_SPEED_MM_PER_S ist
    last_seen_time = None
    track_points = []  # (Zeit, Position ohne Rundensprung) seit dem Losfahren aus dem Stand
    entry_time = None  # wann das Auto den Kurvenanfang überfahren hat
    entry_speed_mm_per_s = None
    results = []  # (Gas weg vor der Kurve in mm, Einfahrgeschwindigkeit, abgeflogen?)

    # Log-File inkl. Ordner anlegen, falls noch nicht geschehen
    LOG_FOLDER.mkdir(exist_ok=True)
    log_path = LOG_FOLDER / f"v_crash_{datetime.now():%Y-%m-%d_%H-%M-%S}.csv"
    log_file = open(log_path, "w", newline="")
    log_writer = csv.writer(log_file)
    log_writer.writerow(
        ["time_s", "throttle", "phase", "cut_before_curve_mm", "position_mm", "speed_mm_per_s"]
    )
    start_time = time.perf_counter()

    # Positionionierfahrt wird gestartet
    set_throttle(throttle)
    print(f"Gas weg {cut_before_curve_mm:.0f} mm vor der Kurve: positionieren")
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
            # Ins Log schreiben
            # None wird zu einer leeren Zelle
            log_writer.writerow([
                f"{now - start_time:.4f}",
                throttle,
                phase,
                f"{cut_before_curve_mm:.0f}",
                "" if position_mm is None else f"{position_mm:.1f}",
                "" if speed_mm_per_s is None else f"{speed_mm_per_s:.1f}",
            ])
            if position_mm is None:
                # Erst nach der ersten Erkennung prüfen: Am Anfang steht das Auto im Referenzbild
                if last_seen_time is not None and now - last_seen_time > CRASH_SECONDS:
                    if entry_time is not None and entry_speed_mm_per_s is None:
                        # Abgeflogen, bevor das Fenster hinter der Einfahrt voll war
                        entry_speed_mm_per_s = calculate_entry_speed(track_points, entry_time)
                    print(f"  ABGEFLOGEN, Einfahrt mit {entry_speed_mm_per_s or 0:.0f} mm/s")
                    results.append((cut_before_curve_mm, entry_speed_mm_per_s, True))
                    break
                continue
            # Ab hier wird sichergestellt das das Auto erkannt wurde -> Meldung wenn es nicht erkannt wird über den Abschnitt darüber
            last_seen_time = now
            speed_mm_per_s = speed_mm_per_s or 0.0

            # Stillstand erkennen (für "anhalten" und "kurve")
            if speed_mm_per_s < STANDSTILL_SPEED_MM_PER_S:
                slow_since_time = slow_since_time or now
            else: # Wenn Auto nicht stillsteht - Stillstandzeit zurücksetzten
                slow_since_time = None
            # Ab einer gewissen Zeit gilt das Auto als stillstehend
            is_standing = slow_since_time is not None and now - slow_since_time >= STANDSTILL_SECONDS

            if phase in ("beschleunigen", "kurve"):
                # Über die Startlinie hinweg weiterzählen (… 4260, 4270 statt … 4260, 2)
                # Warum was ist das Problem: Die Position läuft von 0 - 4269mm. Überschreitet sie den Startpunkt geht es wieder von vorne los.
                # Für die Geschwindigkeitsberechnung wäre das Fatal da es sonst so aussieht als wäre das Auto rückwärts gefahren
                
                # Ist die Position mehr als eine halbe runde kleiner als die letzte? -> Dann sind wir über Start gefahren
                if track_points and position_mm < track_points[-1][1] - lane_length_mm / 2: # track_points[-1] ist immer das letzte Bild als (Zeit, Position)
                    position_mm += lane_length_mm * round((track_points[-1][1] - position_mm) / lane_length_mm) # bsp. vorher 4260, jetzt 2 (4260 − 2) / 4269 = 0,997  →  round = 1  →  2 + 1 · 4269 = 4271

                # True wenn das Auto zwischen dem letzten Bild und dem jetzigen den Kurvenstart überfahren hat
                if entry_time is None and track_points and track_points[-1][1] < curve_start_mm <= position_mm:
                    previous_time, previous_position_mm = track_points[-1]
                    # entry_time = vorherige Zeit + Anteil des Wegs bis zum Kurvenanfang · Zeit zwischen den Bildern
                    entry_time = previous_time + (curve_start_mm - previous_position_mm) / (
                        position_mm - previous_position_mm
                    ) * (now - previous_time)
                track_points.append((now, position_mm))

                if ( # Geschwindigkeit zum Kurveneintritt berechnen
                    entry_time is not None
                    and entry_speed_mm_per_s is None
                    and now >= entry_time + ENTRY_WINDOW_SECONDS / 2
                ):
                    entry_speed_mm_per_s = calculate_entry_speed(track_points, entry_time)
                    print(f"  Einfahrt in die Kurve mit {entry_speed_mm_per_s:.0f} mm/s")

            if phase == "positionieren":
                distance_to_start_mm = (straight_start_mm - position_mm) % lane_length_mm
                # Gas wegnehmen, wenn die aktuelle distanz zum Anfang der letzten Geraden < ist als der Bremsweg
                if distance_to_start_mm <= calculate_stopping_distance_mm(speed_mm_per_s):
                    throttle = 0
                    set_throttle(throttle)
                    phase = "anhalten"

            elif phase == "anhalten" and is_standing:
                throttle = args.throttle
                set_throttle(throttle)
                phase = "beschleunigen"
                track_points = [(now, position_mm)]
                entry_time = None
                entry_speed_mm_per_s = None
                print(f"  steht bei {position_mm:.0f} mm, Gas {throttle}")

            # Gas wegnehmen, wenn wir in den cut_before_curve_mm bereich kommen
            elif phase == "beschleunigen" and curve_start_mm - position_mm <= cut_before_curve_mm:
                throttle = 0
                set_throttle(throttle)
                phase = "kurve"
                print(f"  Gas weg bei {position_mm:.0f} mm")

            # Wenn das Auto die Kurvenfahrt gehalten hat, die Distanz zur Kurve, wann das Gas weggenommen wird reduzieren um die Flag
            elif phase == "kurve" and is_standing and entry_speed_mm_per_s is not None:
                print("  gehalten")
                # Fürs Log, Eintritt-Geschwindigkeit 
                results.append((cut_before_curve_mm, entry_speed_mm_per_s, False))
                cut_before_curve_mm -= args.cut_step_mm
                if cut_before_curve_mm < 0:
                    print("Auch mit Gas bis zur Kurve nicht abgeflogen")
                    break
                throttle = POSITIONING_THROTTLE
                set_throttle(throttle)
                phase = "positionieren"
                print(f"Gas weg {cut_before_curve_mm:.0f} mm vor der Kurve: positionieren")
    except KeyboardInterrupt:
        print()
    finally:
        set_throttle(0)
        perception.close()
        log_file.close()
        print(f"Log: {log_path}")

    print(f"\nGas {args.throttle} %")
    print("Gas weg vor Kurve | Einfahrt mm/s | Ergebnis")
    for cut_mm, entry_mm_per_s, crashed in results:
        entry_text = "?" if entry_mm_per_s is None else f"{entry_mm_per_s:.0f}"
        print(f"{cut_mm:13.0f} mm | {entry_text:>13} | {'abgeflogen' if crashed else 'gehalten'}")


if __name__ == "__main__":
    main()
