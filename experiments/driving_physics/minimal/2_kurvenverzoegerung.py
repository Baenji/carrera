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
# Coasting Log laden, aber immer nur Abschnittweise -> alles mit fahren markiert ist ein Abschnitt
for log in helpers.load_logs("coasting"):
    # Jeder "fahren"-Abschnitt ist ein Durchgang: 2 Runden mit festem Gas
    for first_row, last_row in helpers.find_phase_blocks(log, "fahren"):
        gas = int(log.driving_throttle[first_row]) # Gas auf den ersten Wert des Messwertblocks stellen
        if gas < MIN_GAS:# Wert ignorieren, wenn der Gaswert des Blocks kleiner als der min Wert ist
            continue

        run = helpers.detected_rows(log.loc[first_row:last_row])
        times_s = run.time_s.to_numpy()
        positions_mm = run.position_mm.to_numpy()
        keep = times_s >= times_s[0] + SKIP_AFTER_START_SECONDS # Nur die Zeiten behalten nach den ersten 2 Sekunden damit das Auto anfahren kann
        speeds = helpers.calculate_speeds(times_s, positions_mm, times_s[keep], track.lane_length_mm) # Wir brauchen für die Geschwindigkeitsbrechenung trotzdem die Zeitpunkte der ersten beiden Sekundne das wir wieder über ein Fenster von 50ms vor und 50ms nach dem Zeitpunkt die Geschwindigkeit berechnen
        accelerations = helpers.calculate_accelerations(times_s, positions_mm, times_s[keep], track.lane_length_mm) # Bei der Beschleunigung selbes Prinzip wie bei der Geschwindigkeit

        for position_mm, speed, acceleration in zip(positions_mm[keep], speeds, accelerations):
            if np.isnan(speed) or np.isnan(acceleration):# Werte nicht übernehmen, Geschwindigkeit oder Beschleunigung nicht vorhanden 
                continue
            if track.calculate_distance_to_transition_mm(position_mm) < MIN_DISTANCE_TO_TRANSITION_MM: # Werte nicht übernehmen, wenn die Messpunkte zu nah an einer Grenze sind (Gefahr von überschneidung durch Sliding Window)
                continue

            # Geschwindigkeitsbereich: 0, 200, 400, ... (abgerundet auf ein Vielfaches von 200)
            speed_bin = int((speed // SPEED_BIN_MM_PER_S) * SPEED_BIN_MM_PER_S) # Geschwindigkeitsbereiche festlegen, in 200er Schritten 
            group_key = (gas, speed_bin) # Für diesen Gaswert die Geschwindigkeitsbereiche speichern

            if group_key not in groups: # group_key im dict groups anlegen wenn noch nicht enthalten
                groups[group_key] = {"straight": [], "curve": []} # für einen Group-key gibt es jeweils eine Liste für Gerade und Kurve, damit die Messpunkte seppariert werden können -> später erhalten wir aus diesem Unterschied also einem Messwert in Kurve und Gerade bei gleichem Gas die Kurvenverzögerung
            # groups sieht danach so aus (Schlüssel: (Gas in %, Geschwindigkeitsbereich in mm/s), Werte: a in mm/s²):
            #   (30, 1000): {"straight": [2694, 2538, 2629, ...], "curve": [-2722, -2490, -3073, ...]}
            #   (30, 1200): {"straight": [3199, 2926, 1458, ...], "curve": [474, 308, 172, ...]}
            #   (30, 1600): {"straight": [2084, 218, 1922, ...],  "curve": [-1191]}
            #   (33, 1000): {"straight": [1084, 878, -1167, ...], "curve": [1334, -3070, -3210, ...]}

            # Festlegung ob der Messpunkt auf der Geraden oder in der Kurve liegt demensprechend die Beschleunigung in der passenden Liste ablegen
            if track.is_in_curve(position_mm):
                groups[group_key]["curve"].append(acceleration)
            else:
                groups[group_key]["straight"].append(acceleration)

# Je Gruppe: Median auf der Geraden minus Median in der Kurve
curve_decelerations = []
for group_key in groups:
    # Messwerte auf Kurven sowie auf Geraden auswählen 
    straight = groups[group_key]["straight"]
    curve = groups[group_key]["curve"]
    # Überprüfung das genügend Messpunkte enthalten sind
    if len(straight) < MIN_POINTS_PER_SIDE or len(curve) < MIN_POINTS_PER_SIDE:
        continue
    curve_decelerations.append(np.median(straight) - np.median(curve)) # Median nehmen und für diesen Gaswert mit dem Geschwindigkeitswert als Kurvenverzögerung annehmen

# Median über alle Kurvenverzögerungen nehmen 
median_curve_deceleration = np.median(curve_decelerations)
curve_deceleration = int(round(median_curve_deceleration, -2))  # auf 100 mm/s² gerundet

print(f"{len(curve_decelerations)} Gruppen")
print(f"Kurvenverzögerung: {curve_deceleration} mm/s²")
helpers.save_result("kurvenverzoegerung_mm_per_s2", curve_deceleration)
