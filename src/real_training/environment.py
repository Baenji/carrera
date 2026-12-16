"""Gymnasium-Env für das Training auf der echten Bahn: Ein Schritt ist ein Kamerabild.

Kopie der Teile aus src/sim/environment.py, die auch auf der echten Bahn gelten: Beobachtung,
Aktion und Reward. Wird mit der Simulation zusammengeführt, sobald beide Seiten fertig sind. Statt
der Physik fährt das echte Auto: Das Env schickt den Throttle über den Controller an die Bahn und
bekommt den Snapshot des nächsten Kamerabilds zurück (control.py, Befehl train). Den State
berechnet state.py, den Crash crash_detection.py.

Anders als in der Simulation:
  reset()    Kein zufälliger Start. Das Env wartet, bis das Auto ON_LANE_SECONDS lang auf der Spur
             erkannt ist. Nach einem Crash muss es dafür jemand wieder einsetzen, sonst steht es
             nach dem Lernen ohnehin auf der Spur und fährt von dort los. Nach no_reaction steht
             das Auto meist noch auf der Spur, hängt aber fest. Dann muss es erst einmal von der
             Spur weg (anheben oder umsetzen), sonst bestraft es sich immer wieder selbst.
  Zeitlimit  Keins. Für jedes Update hält PPO an, und ohne neuen Throttle nimmt der Controller das
             Gas weg. Der erste Schritt danach beendet die Episode (truncated), weil das Auto
             inzwischen steht.
  dt         Echt aus den Zeitstempeln der Snapshots statt fest 1/60 s.
  Latenz     Steckt in der echten Bahn, deshalb kein Puffer wie in der Simulation.
  Aussetzer  Ohne State (Auto kurz nicht erkannt) bleibt der letzte State, und es gibt keinen
             Reward. Länger nicht erkannt ist ein Crash.
  Crash      Wird erst nach dem Crash-Zeitpunkt erkannt. Das Env rechnet den Rückblick der Regel
             dazu und meldet, wie viele Schritte der Crash zurückliegt. crash_penalty.py verlegt
             die Strafe dorthin.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import gymnasium as gym
import numpy as np
from gymnasium import spaces

from control import convert_action_to_throttle
from crash_detection import MAX_DISTANCE_TO_LANE_PX

if TYPE_CHECKING:
    from control import Controller

# Wie in der Simulation: Reward pro Sekunde bei Höchstgeschwindigkeit und Strafe für einen Crash
REWARD_PER_SECOND_AT_MAX_SPEED = 20
CRASH_PENALTY = -10
# Um so viel liegt die Aktion, die zum Crash geführt hat, vor dem Crash-Zeitpunkt der Crash-Erkennung,
# pro Regel. Dazu gehört die Latenz (Throttle -> Auto -> Kamerabild) von etwa 110 ms und die Zeit, bis
# eine Regel den Crash verortet: not_detected nimmt schon das letzte Bild, in dem das Auto zu sehen
# war, off_lane erst eines, in dem es deutlich neben der Spur ist.
CRASH_LOOKBACK_MS = {
    "not_detected": 50,
    "off_lane": 125,
    # Ab dem ersten Bild ohne Geschwindigkeit: Latenz plus SPEED_WINDOW_SECONDS der Perception.
    # Geschätzt, nicht an der Bahn geprüft.
    "no_reaction": 200,
}
# Liegt zwischen zwei Schritten mehr Zeit, hat PPO dazwischen gelernt (bei 60 fps sonst etwa 17 ms)
MAX_STEP_SECONDS = 0.1
# So lange muss das Auto vor einer Episode auf der Spur stehen. Nach dem Einsetzen soll die Hand
# erst weg sein.
ON_LANE_SECONDS = 1.0


class RealTrackEnv(gym.Env):
    """Gymnasium-Env, hinter dem das echte Auto fährt. Läuft im Trainings-Thread und spricht nur mit
    dem Controller: Throttle hin, Snapshot des nächsten Kamerabilds zurück."""

    def __init__(self, controller: Controller):
        """Legt Beobachtung und Aktion wie in der Simulation fest und merkt sich den Controller."""
        self.controller = controller
        # Wie in der Simulation, sonst lässt sich das Modell aus der Simulation nicht weitertrainieren:
        # State aus state.py (Kurvenrest, Distanz zur nächsten Kurve, Geschwindigkeit) und Throttle
        self.observation_space = spaces.Box(low=0.0, high=1.0, shape=(3,), dtype=np.float32)
        self.action_space = spaces.Box(low=-1, high=1, shape=(1,), dtype=np.float32)
        self.last_state: np.ndarray | None = None
        self.last_time_seconds: float | None = None
        self.step_times_seconds: list[float] = []  # Zeit des Snapshots jedes Schritts der Episode
        self.episode_count = 0
        self.last_crash_reason: str | None = None  # Grund des Crashs, der die letzte Episode beendet hat

    def reset(self, seed=None, options=None):
        """Beginnt eine Episode: Gas weg, warten, bis das Auto ON_LANE_SECONDS lang auf der Spur
        erkannt ist, dann den Controller wieder Gas geben lassen. Gibt den ersten State zurück.

        Nach no_reaction muss das Auto erst einmal von der Spur weg, sonst startet die Episode
        sofort wieder mit dem festhängenden Auto.
        """
        super().reset(seed=seed)
        # Keine Episode: Crash-Erkennung aus. Gas gibt es bis zum Start keins, weil das Env
        # keinen Throttle mehr schickt (control.train setzt dann 0)
        self.controller.training_episode_running = False
        on_lane_since_seconds = None
        must_leave_lane = self.last_crash_reason == "no_reaction"
        self.last_crash_reason = None
        while True:
            snapshot = self.controller.get_training_snapshot()
            # Mit State ist das Auto erkannt und die Strecke eingerichtet, also gibt es auch den Abstand
            on_lane = snapshot.state is not None and snapshot.distance_to_lane_px <= MAX_DISTANCE_TO_LANE_PX
            if not on_lane:
                must_leave_lane = False  # jemand hat das Auto angefasst
                on_lane_since_seconds = None
            elif must_leave_lane:
                continue
            elif on_lane_since_seconds is None:
                on_lane_since_seconds = snapshot.time_seconds
            elif snapshot.time_seconds - on_lane_since_seconds >= ON_LANE_SECONDS:
                break
        self.controller.training_episode_running = True
        self.episode_count += 1
        self.controller.message = f"Training läuft, Episode {self.episode_count}."
        self.last_state = snapshot.state
        self.last_time_seconds = snapshot.time_seconds
        self.step_times_seconds = []
        return snapshot.state, {}

    def step(self, action):
        """Ein Schritt = ein Kamerabild: Aktion als Throttle senden, nächsten Snapshot holen und
        daraus (State, Reward, terminated, truncated, info) machen.

        Crash: Episode endet mit CRASH_PENALTY, info["crash_steps_back"] sagt crash_penalty.py,
        wie viele Schritte die Strafe zurückverlegt werden muss.
        Lernpause (Abstand zum letzten Bild über MAX_STEP_SECONDS): Episode endet ohne Strafe.
        Auto kurz nicht erkannt: letzter State, kein Reward.
        Sonst: Reward wie in der Simulation aus Geschwindigkeit und echtem dt.
        """
        snapshot = self.controller.step_training(convert_action_to_throttle(float(action[0])))
        step_seconds = snapshot.time_seconds - self.last_time_seconds
        self.last_time_seconds = snapshot.time_seconds
        self.step_times_seconds.append(snapshot.time_seconds)
        if snapshot.crash is not None:
            # Keine Episode: Crash-Erkennung aus. Gas gibt es bis zum Start keins, weil das Env
            # keinen Throttle mehr schickt (control.train setzt dann 0)
            self.controller.training_episode_running = False
            self.last_crash_reason = snapshot.crash.reason
            if snapshot.crash.reason == "no_reaction":
                self.controller.message = "Crash (no_reaction), Auto anheben und wieder einsetzen."
            else:
                self.controller.message = f"Crash ({snapshot.crash.reason}), Auto wieder auf die Spur setzen."
            # Crash-Schritt: der letzte, dessen Snapshot nicht nach dem Crash-Zeitpunkt minus Rückblick
            # liegt. Liegt dieser Zeitpunkt vor der Episode, der erste Schritt.
            crash = snapshot.crash
            crash_time_seconds = crash.time_seconds - CRASH_LOOKBACK_MS[crash.reason] / 1000
            steps_after_crash = sum(
                time_seconds > crash_time_seconds for time_seconds in self.step_times_seconds
            )
            steps_back = min(steps_after_crash, len(self.step_times_seconds) - 1)
            return self.last_state, CRASH_PENALTY, True, False, {"crash_steps_back": steps_back}
        if step_seconds > MAX_STEP_SECONDS:
            return self.last_state, 0.0, False, True, {}
        if snapshot.state is None:
            return self.last_state, 0.0, False, False, {}
        self.last_state = snapshot.state
        # Wie in der Simulation: normierte Geschwindigkeit mal Zeit
        reward = float(snapshot.state[2]) * step_seconds * REWARD_PER_SECOND_AT_MAX_SPEED
        return snapshot.state, reward, False, False, {} # observation, reward, terminated, truncated, info
