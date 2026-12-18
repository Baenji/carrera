import numpy as np
import gymnasium as gym
from gymnasium import spaces
from collections import deque

import json
from pathlib import Path

TOTZONE = 19   # darunter fährt das Auto nicht
FAHRPHYSIK_DATEI = Path(__file__).parents[2] / "experiments" / "driving_physics" / "fahrphysik_werte.json"
# So lange dauert es an der echten Bahn, bis eine Änderung beim Modell ankommt
# (Throttle -> Auto -> Kamerabild -> State)
LATENZ_S = 0.11
RANDOMIZATION_RANGE = 0.1
LETZTE_GASWERTE = 7


class CarreraEnv(gym.Env):

    def __init__(self, layout: str = "1 3 R R L 3 L R R 3 1 R 3 3 3 R"):
        
        # Streckensegmente werden durch (Länge, Radius) angegeben
        # Geraden: kurz (1), mittel (2), lang (3); Kurven: Linkskurve (L), Rechtskurve (R)
        self.TEILE = {
         "3": (342.0, 0.0), "1": (114.0, 0.0), "2": (171.0, 0.0),
         "L": (226.2, 226.2),
         "R": (315.7, 315.7)
         }

        # Wie schaut unsere Strecke aus basiernd auf den definierten Segmenten in self.TEILE
        self.LAYOUT = layout.split() 

        # Streckengeometrie einmal vorberechnen
        self.seg_len   = np.array([self.TEILE[t][0] for t in self.LAYOUT])
        self.is_curve  = np.array([self.TEILE[t][1] > 0 for t in self.LAYOUT])
        self.seg_start = np.concatenate([[0.0], np.cumsum(self.seg_len)[:-1]]) # berechnet an welcher Position (in mm ab dem Start) jedes Streckenteil beginnt -> 0, 114...
        self.seg_end   = self.seg_start + self.seg_len
        self.track_len = self.seg_len.sum()

        # Stateparameter initialisieren -  wird in reset() auf Zufall gesetzt werden
        self._pos = 0.0
        self._dst_curve_end = 0.0 
        self._dst_next_curve = 0.0 
        self._speed = 0.0 

        # Define what the agent can observe (Input des Netzes)
        # Ende zur aktuellen Kurve, Distanz zur nächsten Kurve, Geschwindigkeit
        # Box-Space: 3 + letzte Gaswerte normierte zwischen 0 und 1
        self.observation_space = spaces.Box(
            low=0.0, high=1.0, shape=(3 + LETZTE_GASWERTE,), dtype=np.float32
        )

        # Quasi Output des Netzes
        # Wir brauchen shape(1, ) weil unser Netz am Ende einen Output gibt -> Eine Zahl für den Throttle
        self.action_space = spaces.Box(low=-1, high=1, shape=(1,), dtype=np.float32)

        # Physik Konstanten 
        self.dt = 1 / 60  # Weil 60 fps liegt zwischen zwei Bildern 1/60 einer Sekunde
        self.max_steps = round(20/self.dt) # Dadurch wird festgelegt, das eine Episode immer 20sek lang ist -> mit 2 m/s ca 10 Runden 
        self.latenz_schritte = round(LATENZ_S / self.dt) # Entspricht rund 7 Schritten bei 1/60 als dt
        self.v_max = 3400 # Maximal Geschwindigkeit die das Auto erreichen kann 
        self.d_max = 1350 # Wie hoch die Distanz zur nächsten Kurve maximal sein kann

        werte = json.load(open(FAHRPHYSIK_DATEI))
        self.throttle_consts = [tuple(werte["k_und_t"][str(gas)]) for gas in range(101)] # K T Paare

        self.measured_crash_speed = 2000 # Auto crasht auf der echten Bahn sobald v_crash >= 2000       
        self.measured_coasting_deceleration = werte["ausrollverzoegerung_mm_per_s2"] # Ausrollverzögerung
        self.measured_cornering_deceleration = werte["kurvenverzoegerung_mm_per_s2"] # Kurvenverzögerung

    def _get_obs(self):
        obs = np.array([
            self._dst_curve_end / self.d_max, 
            self._dst_next_curve / self.d_max, 
            self._speed / self.v_max
        ], dtype=np.float32) 
        return np.clip(obs, 0.0, 1.0) # Begrenz jeden Wert im Array auf den Berich zwischen 0 und 1 -> Werte kleiner 0 werden 0 und Werte größer 1 werden 1

    # reset: pro Episode neu würfeln
    def _randomize_around(self, measured_value):
        return measured_value * self.np_random.uniform(1 - RANDOMIZATION_RANGE, 1 + RANDOMIZATION_RANGE)

    def reset(self, seed=None, options=None):
        super().reset(seed=seed)

        # am Anfang kein Gas
        self._letzte_gaswerte = deque([0.0] * LETZTE_GASWERTE, maxlen=LETZTE_GASWERTE)

        # Track len enthält die gesammtlänge der Strecke 
        # np_random.uniform setzt die pos gleichverteilt auf Werte in diesem Wertebereich
        # über np.searchsorted lässt sich später wieder auf das tatsächliche streckensegment schließen
        self._pos = self.np_random.uniform(0, self.track_len)

        # Physikalische Werte neu Auswürfeln
        self.v_crash = self._randomize_around(self.measured_crash_speed)
        self.cornering_deceleration = self._randomize_around(self.measured_cornering_deceleration)
        self.coasting_deceleration = self._randomize_around(self.measured_coasting_deceleration)

        # Eine zufällige Geschwindigkeit zwischen 0 und der Maximalgeschwindigkeit zum Start wählen
        self._speed = self.np_random.uniform(0.0, self.v_crash)
        self._update_distances()
        self.step_count = 0
        self._obs_puffer = deque([self._get_obs()] * (self.latenz_schritte + 1),
                         maxlen=self.latenz_schritte + 1)
        return np.concatenate([self._obs_puffer[0], self._letzte_gaswerte]).astype(np.float32), {}

    def _update_distances(self):
        idx = int(np.searchsorted(self.seg_start, self._pos, side="right") - 1) # Aus der Position wird das Segment herausgefunden
        rest = self.seg_end[idx] - self._pos # Wie viel Distanz bleibt auf dem Segement übrig

        # Wenn wir in einer Kurve sind können wir die distanz zum Kurvenende bestimmen
        if self.is_curve[idx]:
            self._dst_curve_end = rest

        else: # Hier sind wir auf einer Geraden -> distanz zu kurvenende ist daher 0 
            # relevant ist nur die Distanz zur nächsten Kurve
            self._dst_curve_end = 0.0

        # Wir wollen immer ob in Kurve oder nicht die Distanz zum nächsten Kurvenanfang erhalten
            # ist das nächste Teil außerhalb von den Teilen in der Liste LAYOUT soll wieder auf die erste position geschaut werden
        d, j = rest, (idx + 1) % len(self.LAYOUT)

        # Solange das nächste Teil keine Kurve ist wollen wir die längen auf den aktuellen Rest aufaddieren
        while not self.is_curve[j]:               
            d += self.seg_len[j]
            j = (j + 1) % len(self.LAYOUT)        
        self._dst_next_curve = d

    def step(self, action):
        terminated = False
        truncated = False
        #Aktion umrechnen wie ich mich bewegen muss 
        throttle = (float(action[0]) + 1 ) / 2 * 100

        # Gaswert merken
        self._letzte_gaswerte.append(throttle / 100)

        # Parameter für PT1-Glied auswählen
        K,T = self.throttle_consts[int(round(throttle))] # Listenindex muss ein Integer sein (0..100)
        v_alt = self._speed
        
        # Beschleunigung berechnen
        if throttle <= TOTZONE: # Totzohne
            acceleration = -self.coasting_deceleration
        else: 
           acceleration = (K - self._speed) / T
           acceleration = max(acceleration, -self.coasting_deceleration) 

        # wenn wir in einer Kurve sind ziehen wir von der Beschleunigung noch die Kurvenverzögerung ab
        if self._dst_curve_end > 0:
            acceleration -= self.cornering_deceleration

        self._speed = max(v_alt + (acceleration * self.dt), 0.0)
        strecke = (v_alt + self._speed) / 2 * self.dt # Innerhalb eines Schritts, ist die Beschleunigung konstant. Die Geschwindigkeit, ändert sich aber gleichmäßig -> wir nehmen den Durchschnitt

        # Laufband: am Streckenende wieder bei 0 anfangen
        self._pos = (self._pos + strecke) % self.track_len

        self._update_distances()
        self.step_count += 1

        # Crash prüfen
        if self._dst_curve_end != 0.0: # wir sind in einer Kurve
            if self._speed >= self.v_crash:
                terminated = True

        # Truncated prüfen
        if self.step_count >= self.max_steps:
            truncated = True

        # Reward: normierte Geschwindigkeit -> pro Schritt zwischen 0 und 1
        reward = self._speed / self.v_max * self.dt * 20 # Reward robust gegen änderungen von dt -> sonst bei kürzerem dt würde die crashstrafe nicht mehr so stark ins Gewicht fallen 

        if terminated:
            reward += -10 # entspricht ca. 50-100 Schritten Fahrt; zusätzlich entgehen die restlichen Rewards der Episode

        self._obs_puffer.append(self._get_obs())   # neuester rein, ältester fällt wegen maxlen raus
        return np.concatenate([self._obs_puffer[0], self._letzte_gaswerte]).astype(np.float32), reward, terminated, truncated, {}



