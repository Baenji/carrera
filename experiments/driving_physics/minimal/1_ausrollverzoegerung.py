"""Ausrollverzögerung: wie stark das Auto ohne Gas auf der Geraden langsamer wird.

Ohne Gas bremst nur die Reibung. Sie ist ungefähr unabhängig von der Geschwindigkeit,
also fällt v als gerade Linie:  v(t) = v0 - Verzögerung * t

Für jeden Ausrollvorgang wird eine Gerade durch die Messpunkte gelegt (lineare Regression).
Ihre Steigung ist die Verzögerung. Das Ergebnis ist der Median über alle Vorgänge.
"""

import numpy as np

import helpers

LATENCY_SECONDS = 0.08  # so lange schiebt der Motor nach "Gas weg" noch
MIN_DISTANCE_TO_CURVE_MM = 60  # Punkte nah an einer Kurve würden die Kurvenbremsung mitmessen
MIN_SPEED_MM_PER_S = 150  # darunter bestimmt das Tracking-Rauschen den Wert
MIN_POINTS_PER_EVENT = 8  # mit weniger Punkten ist die Steigung zu unsicher

# In welcher Phase des Logs das Auto in welchem Versuch ausrollt
COAST_PHASES = {"coasting": "ausrollen", "acceleration": "ausrollen", "v_crash": "kurve"}

# Die Strecke enthält (Was steht in track):
#   part_starts_mm, part_ends_mm  Anfang und Ende jedes Teils in mm ab der Startlinie
#   part_is_curve                 pro Teil True (Kurve) oder False (Gerade)
#   lane_length_mm                Länge einer Runde in mm
#   transitions_mm                Positionen der Wechsel zwischen Gerade und Kurve in mm
track = helpers.Track()
decelerations = []  # eine Verzögerung pro Ausrollvorgang

for experiment in COAST_PHASES:
    for log in helpers.load_logs(experiment): # Läd das entsprechende Log
        all_seen = helpers.detected_rows(log)

        for first_row, last_row in helpers.find_phase_blocks(log, COAST_PHASES[experiment]):
            gas_off_time_s = log.time_s[first_row - 1]  # letztes Bild vor dem Ausrollen, danach ging das Gas weg
            block = helpers.detected_rows(log.loc[first_row:last_row])
            times_s = block.time_s.to_numpy()
            positions_mm = block.position_mm.to_numpy()
            speeds = helpers.calculate_speeds(all_seen.time_s, all_seen.position_mm, times_s, track.lane_length_mm)

            # Nur Punkte verwenden, die reines Ausrollen auf der Geraden zeigen
            used_times_s = []
            used_speeds = []
            for time_s, position_mm, speed in zip(times_s, positions_mm, speeds):
                time_since_gas_off_s = time_s - gas_off_time_s
                if np.isnan(speed) or speed <= MIN_SPEED_MM_PER_S:
                    continue
                if track.is_in_curve(position_mm):
                    continue
                # Das Messfenster reicht v * 0,05 s nach vorn und hinten und darf nicht in die Kurve ragen
                required_distance_mm = max(MIN_DISTANCE_TO_CURVE_MM, speed * helpers.HALF_WINDOW_SECONDS)
                if track.calculate_distance_to_transition_mm(position_mm) < required_distance_mm:
                    continue
                # Erst wenn die Latenz vorbei ist und das Fenster ganz nach "Gas weg" liegt
                if time_since_gas_off_s < LATENCY_SECONDS + helpers.HALF_WINDOW_SECONDS:
                    continue
                used_times_s.append(time_since_gas_off_s)
                used_speeds.append(speed)

            if len(used_times_s) < MIN_POINTS_PER_EVENT:
                continue

            # Gerade v = intercept + slope * t, die am besten durch die Punkte passt.
            # Die Steigung ist negativ, die Verzögerung ist ihr Betrag.
            slope, intercept = np.polyfit(used_times_s, used_speeds, 1)
            decelerations.append(-slope)

# Median statt Mittelwert: einzelne verrauschte Vorgänge verschieben ihn kaum
median_deceleration = np.median(decelerations)
coast_deceleration = int(round(median_deceleration, -2))  # auf 100 mm/s² gerundet

print(f"{len(decelerations)} Ausrollvorgänge")
print(f"Ausrollverzögerung: {coast_deceleration} mm/s²")
helpers.save_result("ausrollverzoegerung_mm_per_s2", coast_deceleration)
