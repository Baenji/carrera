"""K und T pro Gaswert.

Mit festem Gas nähert sich das Auto einer Endgeschwindigkeit K (PT1-Glied):

  a = (K - v) / T

K ist die Endgeschwindigkeit: Dort schiebt der Motor genauso stark, wie die Reibung bremst.
Das Auto wird dann nicht mehr schneller, fährt aber mit K weiter.
T sagt, wie schnell sich das Auto K nähert.

Ablesen geht nicht, weil die Geraden zu kurz sind, um K zu erreichen. Deshalb wird gefittet:
Für viele Paare (K, T) wird nachsimuliert, was auf der Bahn passiert ist. Das Paar, dessen
Simulation am nächsten an der Messung liegt, gewinnt.

Zwei Arten von Messungen:
  Anfahrt       aus dem Stand mit festem Gas, zeigt vor allem T
  Rundenprofil  v über eine ganze Runde mit festem Gas, zeigt vor allem K

Vorher 1_ausrollverzoegerung.py und 2_kurvenverzoegerung.py ausführen.
"""

import numpy as np

import helpers

TIME_STEP_SECONDS = 1 / 60  # Schrittweite der Simulation
LATENCY_SECONDS = 0.08  # ein Gasbefehl wirkt erst nach dieser Zeit
DEAD_ZONE_GAS = 19  # darunter fährt das Auto nicht
AFTER_GAS_OFF_SECONDS = 0.15  # Anfahrten: so lange nach Gas weg noch vergleichen
SKIP_AFTER_START_SECONDS = 2.0  # Rundenprofil: Anfahren aus dem Stand weglassen
PROFILE_BIN_MM = 50  # Rundenprofil: Länge der Streckenstücke
MIN_POINTS_PER_BIN = 3  # Rundenprofil: so viele Messpunkte braucht ein Stück
MIN_GAS = 25  # Rundenprofil: darunter kriecht das Auto nur

track = helpers.Track()
saved_results = helpers.load_results()
COAST_DECELERATION = saved_results["ausrollverzoegerung_mm_per_s2"]
CURVE_DECELERATION = saved_results["kurvenverzoegerung_mm_per_s2"]


# ---------------------------------------------------------------------------
# Daten
# ---------------------------------------------------------------------------

def find_launches():
    """Alle Anfahrten aus dem Stand: Gas, Startposition, wie lange Gas, gemessene v über der Zeit."""
    launches = []
    for experiment in ("acceleration", "v_crash"):
        for log in helpers.load_logs(experiment):
            all_seen = helpers.detected_rows(log)

            for first_row, last_row in helpers.find_phase_blocks(log, "beschleunigen"):
                gas_on_time_s = log.time_s[first_row - 1]  # danach wurde das Gas gesetzt
                gas_off_time_s = log.time_s[last_row]  # danach wurde das Gas weggenommen

                # Startposition: letzte erkannte Position, bevor das Gas kam
                before_gas = all_seen[all_seen.time_s <= gas_on_time_s]
                start_position_mm = before_gas.position_mm.iloc[-1] # Lezte Zeile befor das Gas kam

                # Verglichen wird von Gas an bis kurz nach Gas weg
                # Legt fest welche gemessenen Werte später mit der Simulation verglichen werden
                compared = all_seen[(all_seen.time_s > gas_on_time_s)
                                    & (all_seen.time_s <= gas_off_time_s + AFTER_GAS_OFF_SECONDS)]
                compared_times_s = compared.time_s.to_numpy()
                speeds = helpers.calculate_speeds(all_seen.time_s, all_seen.position_mm, compared_times_s,
                                                  track.lane_length_mm)

                # Nur Zeitpunkte mit gültigem v behalten
                times_since_gas_on_s = []
                measured_speeds = []
                for time_s, speed in zip(compared_times_s, speeds):
                    if not np.isnan(speed):
                        times_since_gas_on_s.append(time_s - gas_on_time_s)
                        measured_speeds.append(speed)

                launches.append({
                    "gas": int(log.throttle[first_row]),
                    "start_position_mm": start_position_mm,
                    "gas_duration_s": gas_off_time_s - gas_on_time_s,
                    "times_s": np.array(times_since_gas_on_s),
                    "speeds": np.array(measured_speeds),
                })
    return launches


def build_lap_profiles():
    """Je Gaswert: Median von v in jedem 50-mm-Stück der Runde, über alle Runden mit diesem Gas.
    Die Idee ist, wir brauchen ein Rundenprofil der Messwerte damit wir später nachsimulieren können. 
    Wir brauchen verleichbare Messbereiche, deshalb unterteilen wir die Strecke in 50mm Teile. (Kamerabilder über mehrere Runden würden nicht an den selben Positionen Werte liefern)
    Wir nehmen also für jeden Messteil eine Geschwindigkeit (durch den Median der Messwerte der Runden).
    Später vergleichen wir die simulierten Geschwindigkeiten mit den tatsächlichen in den entsprechenden Bereichen. 
    """
    speeds_per_bin = {}  # speeds_per_bin[gas][stück] = Liste von v
    for log in helpers.load_logs("coasting"):
        for first_row, last_row in helpers.find_phase_blocks(log, "fahren"):
            gas = int(log.driving_throttle[first_row])
            if gas < MIN_GAS: # Werte für Gas unter 25% wollen wir verwerfen
                continue
            run = helpers.detected_rows(log.loc[first_row:last_row])
            times_s = run.time_s.to_numpy()
            positions_mm = run.position_mm.to_numpy()
            keep = times_s >= times_s[0] + SKIP_AFTER_START_SECONDS # Werte der ersten zwei Sekunden verwerfen da wird noch Beschleunigt
            speeds = helpers.calculate_speeds(times_s, positions_mm, times_s[keep], track.lane_length_mm) # brauchen wieder alle Zeiten, da die Geschwindigkeit über ein Zeitfenster gemessen wird -> erste Geschwindigkeit, hat ein Zeitfenster innerhalb der 2 Sekunden

            # Geschwindigkeiten in Messbereiche (50mm einteilen)
            if gas not in speeds_per_bin: 
                speeds_per_bin[gas] = {}
            for position_mm, speed in zip(positions_mm[keep], speeds):
                if np.isnan(speed):
                    continue
                bin_number = int(position_mm // PROFILE_BIN_MM)
                if bin_number not in speeds_per_bin[gas]:
                    speeds_per_bin[gas][bin_number] = []
                speeds_per_bin[gas][bin_number].append(speed)

    # Wenn genug Messdaten pro bin vorhanden sind wird der Median der Geschwindigkeiten angenommen
    profiles = {}
    for gas in speeds_per_bin:
        bin_numbers = []
        median_speeds = []
        for bin_number in sorted(speeds_per_bin[gas]):
            bin_speeds = speeds_per_bin[gas][bin_number]
            if len(bin_speeds) >= MIN_POINTS_PER_BIN:
                bin_numbers.append(bin_number)
                median_speeds.append(np.median(bin_speeds))
        profiles[gas] = {"bins": np.array(bin_numbers), "speeds": np.array(median_speeds)}
    return profiles


# ---------------------------------------------------------------------------
# Simulation, dieselbe Rechnung wie in src/sim/environment.py
# ---------------------------------------------------------------------------

def calculate_acceleration(speed, position_mm, K, T, gas_is_on):
    if gas_is_on:
        # Motor minus Reibung auf der Geraden. Der Motor kann nur schieben, nicht stärker bremsen als Ausrollen.
        acceleration = max((K - speed) / T, -COAST_DECELERATION)
    else:
        acceleration = -COAST_DECELERATION
    if track.is_in_curve(position_mm):
        acceleration = acceleration - CURVE_DECELERATION
    return acceleration

# Neue Position und neue Geschwindigkeit berechnen
def advance_one_step(speed, position_mm, K, T, gas_is_on):
    acceleration = calculate_acceleration(speed, position_mm, K, T, gas_is_on)
    new_speed = max(speed + acceleration * TIME_STEP_SECONDS, 0.0)  # v fällt nie unter 0
    # Innerhalb eines Schritts ändert sich v gleichmäßig, deshalb fährt das Auto mit dem Mittelwert
    new_position_mm = position_mm + (speed + new_speed) / 2 * TIME_STEP_SECONDS
    return new_speed, new_position_mm

# Beantwortet die Frage: Wie schnell wäre das Auto mit diesem K und T zu jedem Zeitpunkt der Anfahrt gewesen?
def simulate_launch(K, T, launch):
    """Simulierte v zu den Messzeitpunkten einer Anfahrt."""
    speed = 0.0
    # launches ist eine Liste. Jeder Eintrag ist eine Anfahrt aus dem Stand, als Dictionary mit:
    #   "gas"                Gaswert dieser Anfahrt in %
    #   "start_position_mm"  wo das Auto vor dem Losfahren stand, in mm ab der Startlinie
    #   "gas_duration_s"     wie lange das Gas an war, von "Gas an" bis "Gas weg"
    #   "times_s"            Array der Messzeitpunkte, als Zeit seit "Gas an"
    #   "speeds"             Array der gemessenen Geschwindigkeiten in mm/s, eine pro Zeitpunkt
    
    position_mm = launch["start_position_mm"]
    step_times_s = [0.0]
    step_speeds = [0.0]
    step_count = int(np.ceil(launch["times_s"].max() / TIME_STEP_SECONDS)) + 1

    for step in range(step_count):
        time_s = step * TIME_STEP_SECONDS
        # Gas wirkt erst nach der Latenz und hört auch erst eine Latenz nach "Gas weg" auf
        gas_is_on = LATENCY_SECONDS <= time_s < launch["gas_duration_s"] + LATENCY_SECONDS # Entscheidet ob Gas gerade wirkt oder nicht (True False)
        speed, position_mm = advance_one_step(speed, position_mm, K, T, gas_is_on)
        step_times_s.append((step + 1) * TIME_STEP_SECONDS)
        step_speeds.append(speed)

    # Die Messzeitpunkte liegen zwischen den Simulationsschritten: linear interpolieren
    return np.interp(launch["times_s"], step_times_s, step_speeds) # Wir bekommen Simulierte Werte zurück und dank dem interpolieren, genau für die zeitpunkt für die wir Messwerte haben


def simulate_lap_profile(K, T, bins, max_seconds=20.0):
    """Simulierte v in der Mitte jedes Streckenstücks, in der zweiten Runde mit Dauergas.

    Die erste Runde ist Einschwingen. Schafft das Paar keine zwei Runden, gibt es None zurück.
    """
    speed = K
    position_mm = 0.0
    step_positions_mm = [position_mm]
    step_speeds = [speed]

    for step in range(int(max_seconds / TIME_STEP_SECONDS)):
        speed, position_mm = advance_one_step(speed, position_mm, K, T, gas_is_on=True)
        step_positions_mm.append(position_mm)
        step_speeds.append(speed)
        if position_mm >= 2 * track.lane_length_mm: # Beendet wenn das Auto für mehr als 2 Runden gefahren ist
            break

    if position_mm < 2 * track.lane_length_mm: # Auto schafft keine Zwei Runden in 20 sek -> Viel zu langsam
        return None  # viel zu langsam

    # Mitte jedes Stücks, in der zweiten Runde
    bin_centers_mm = track.lane_length_mm + bins * PROFILE_BIN_MM + PROFILE_BIN_MM / 2
    # Die Position wächst in jedem Schritt, deshalb kann man v über der Position interpolieren
    return np.interp(bin_centers_mm, step_positions_mm, step_speeds) # Geschwindigkeit für jedes 50mm bin simuliert


# ---------------------------------------------------------------------------
# Fehler eines Paars und Gittersuche
# ---------------------------------------------------------------------------

def calculate_rms(K, T, gas):
    """Wurzel aus dem mittleren quadrierten Unterschied zwischen Simulation und Messung (RMS).

    Alle Anfahrten und das Rundenprofil dieses Gaswerts zählen zusammen, jeder Vergleichspunkt gleich viel.
    """
    squared_sum = 0.0
    point_count = 0
    # Zwei Arten von Messungen:
    #   launches      Anfahrt aus dem Stand: Gas an, nach etwa 1 m Gas weg
    #                 aus dem acceleration- und dem v_crash-Versuch, Gas 25 bis 100 %
    #                 verglichen wird v über der Zeit
    #                 zeigt vor allem T: wie schnell das Auto beschleunigt
    #   lap_profiles  Runde um Runde mit konstantem Gas
    #                 aus dem coasting-Versuch, Gas nur 30 bis 43 %
    #                 verglichen wird v über der Position auf der Strecke
    #                 zeigt vor allem K: wie schnell das Auto dauerhaft fährt
    for launch in launches:
        if launch["gas"] != gas:
            continue
        differences = simulate_launch(K, T, launch) - launch["speeds"]
        squared_sum = squared_sum + np.sum(differences ** 2) # np.sum da differences ein Array ist
        point_count = point_count + len(differences)

    if gas in lap_profiles:
        profile = lap_profiles[gas]
        simulated = simulate_lap_profile(K, T, profile["bins"])
        if simulated is None:
            return np.inf  # schafft keine zwei Runden: schlechtestmöglicher Fehler
        differences = simulated - profile["speeds"]
        squared_sum = squared_sum + np.sum(differences ** 2) # np.sum da differences ein Array ist
        point_count = point_count + len(differences)

    return np.sqrt(squared_sum / point_count)


def find_best_pair(K_values, T_values, gas):
    """Probiert jedes Paar aus K_values und T_values aus und gibt das mit dem kleinsten RMS zurück."""
    best_K = None
    best_T = None
    best_rms = np.inf
    for K in K_values:
        for T in T_values:
            rms = calculate_rms(K, T, gas)
            if rms < best_rms:
                best_K = K
                best_T = T
                best_rms = rms
    return best_K, best_T, best_rms


launches = find_launches()
lap_profiles = build_lap_profiles()

# Alle Gaswerte, für die es Anfahrten oder ein Rundenprofil gibt
gas_values = set()
for launch in launches:
    gas_values.add(launch["gas"])
for gas in lap_profiles:
    gas_values.add(gas)
gas_values = sorted(gas_values)

fitted_K = []
fitted_T = []

# Grob und Feinanpassung für K und T
for gas in gas_values:
    # Grob: K von 100 bis 4000 mm/s, T von 0,04 bis 1,2 s
    coarse_K_values = np.arange(100, 4001, 100)
    coarse_T_values = np.round(np.arange(0.04, 1.201, 0.04), 3)
    K, T, rms = find_best_pair(coarse_K_values, coarse_T_values, gas)

    # Fein: um das beste grobe Paar herum
    fine_K_values = np.arange(K - 100, K + 101, 10)
    fine_T_values = np.arange(max(T - 0.04, 0.01), T + 0.0401, 0.005)
    K, T, rms = find_best_pair(fine_K_values, fine_T_values, gas)

    # In fitted K und T liegen nun quasi die besten Werte für K und T mit denen die Simulation am nächsten an den reelen Messwerten liegt
    fitted_K.append(K)
    fitted_T.append(round(T, 3))
    print(f"{gas:3d} %: K = {K:4.0f} mm/s, T = {T:.3f} s, RMS {rms:.0f} mm/s")


# ---------------------------------------------------------------------------
# Angleichen: K darf mit mehr Gas nicht kleiner werden
# ---------------------------------------------------------------------------
# Mehr Gas kann das Auto nicht langsamer machen. Ein kleineres K ist ein Messfehler.
# Deshalb wird jedes K mindestens so groß wie das größte K der niedrigeren Gaswerte.
largest_K_so_far = 0
for index in range(len(fitted_K)):
    largest_K_so_far = max(largest_K_so_far, fitted_K[index])
    fitted_K[index] = largest_K_so_far


# ---------------------------------------------------------------------------
# Tabelle für alle Gaswerte von 0 bis 100 %
# ---------------------------------------------------------------------------
# Unter der Totzone: K = 0 (die Simulation behandelt das wie Ausrollen, T ist nur Platzhalter).
# Von der Totzone bis zum kleinsten gemessenen Gas steigt K linear von 0 an.
# Zwischen zwei gemessenen Gaswerten liegen K und T auf der Linie zwischen den Nachbarn.
# np.interp hält unter dem kleinsten und über dem größten Stützpunkt den Randwert fest.
k_and_t_table = {}
for gas in range(101):
    if gas < DEAD_ZONE_GAS:
        K = 0.0
    else:
        K = np.interp(gas, [DEAD_ZONE_GAS] + gas_values, [0.0] + fitted_K)
    T = np.interp(gas, gas_values, fitted_T)
    k_and_t_table[str(gas)] = [round(float(K), 1), round(float(T), 4)]

helpers.save_result("k_und_t", k_and_t_table)
print(f"Gespeichert in {helpers.RESULTS_FILE.name}")
