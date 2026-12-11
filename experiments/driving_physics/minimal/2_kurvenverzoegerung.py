"""Kurvenverzögerung: wie stark eine Kurve das Auto zusätzlich bremst.

Auf der Geraden:  a_Gerade = Motor - Reibung
In der Kurve:     a_Kurve  = Motor - Reibung - Kurve

Vergleicht man Punkte mit gleichem Gas und ähnlicher Geschwindigkeit, sind Motor und Reibung
auf beiden gleich. Die Differenz ist dann nur die Kurve:

  Kurvenverzögerung = a_Gerade - a_Kurve

Dafür braucht man kein Modell für den Motor, also auch kein K und T.
"""

import numpy as np

import helpers

MIN_GAS = 30  # darunter kriecht das Auto nur
SKIP_AFTER_START_SECONDS = 2.0  # Anfahren aus dem Stand weglassen
MIN_DISTANCE_TO_TRANSITION_MM = 80  # sonst mischt das Messfenster Gerade und Kurve
SPEED_BIN_MM_PER_S = 200  # Breite der Geschwindigkeitsbereiche
MIN_POINTS_PER_SIDE = 5  # so viele Punkte braucht eine Gruppe auf der Geraden und in der Kurve

track = helpers.Track()

# Gruppen aus (Gas, Geschwindigkeitsbereich). Jede Gruppe sammelt a auf der Geraden und in der Kurve.
groups = {}

for log in helpers.load_logs("coasting"):
    # Jeder "fahren"-Abschnitt ist ein Durchgang: 2 Runden mit festem Gas
    for first_row, last_row in helpers.find_phase_blocks(log, "fahren"):
        gas = int(log.driving_throttle[first_row])
        if gas < MIN_GAS:
            continue

        run = helpers.detected_rows(log.loc[first_row:last_row])
        times_s = run.time_s.to_numpy()
        positions_mm = run.position_mm.to_numpy()
        keep = times_s >= times_s[0] + SKIP_AFTER_START_SECONDS
        speeds = helpers.calculate_speeds(times_s, positions_mm, times_s[keep], track.lane_length_mm)
        accelerations = helpers.calculate_accelerations(times_s, positions_mm, times_s[keep], track.lane_length_mm)

        for position_mm, speed, acceleration in zip(positions_mm[keep], speeds, accelerations):
            if np.isnan(speed) or np.isnan(acceleration):
                continue
            if track.calculate_distance_to_transition_mm(position_mm) < MIN_DISTANCE_TO_TRANSITION_MM:
                continue

            # Geschwindigkeitsbereich: 0, 200, 400, ... (abgerundet auf ein Vielfaches von 200)
            speed_bin = int(speed // SPEED_BIN_MM_PER_S * SPEED_BIN_MM_PER_S)
            group_key = (gas, speed_bin)
            if group_key not in groups:
                groups[group_key] = {"straight": [], "curve": []}

            if track.is_in_curve(position_mm):
                groups[group_key]["curve"].append(acceleration)
            else:
                groups[group_key]["straight"].append(acceleration)

# Je Gruppe: Median auf der Geraden minus Median in der Kurve
curve_decelerations = []
for group_key in groups:
    straight = groups[group_key]["straight"]
    curve = groups[group_key]["curve"]
    if len(straight) < MIN_POINTS_PER_SIDE or len(curve) < MIN_POINTS_PER_SIDE:
        continue
    curve_decelerations.append(np.median(straight) - np.median(curve))

# Die Werte hängen weder erkennbar vom Gas noch von v ab (siehe Notebook),
# deshalb bekommt die Simulation einen einzigen Wert: den Median über alle Gruppen
median_curve_deceleration = np.median(curve_decelerations)
curve_deceleration = int(round(median_curve_deceleration, -2))  # auf 100 mm/s² gerundet

print(f"{len(curve_decelerations)} Gruppen")
print(f"Kurvenverzögerung: {curve_deceleration} mm/s²")
helpers.save_result("kurvenverzoegerung_mm_per_s2", curve_deceleration)
