"""Crash-Strafe auf den Schritt zum Crash-Zeitpunkt verlegen.

Die Crash-Erkennung schlägt erst nach dem Crash an, bei not_detected zum Beispiel eine halbe Sekunde
später. Bis dahin hat das Env schon weitere Schritte mit normalem Reward an PPO gegeben. Die Strafe
gehört aber an den Schritt, der zum Crash geführt hat (crash.time_seconds aus crash_detection.py
minus CRASH_LOOKBACK_MS aus environment.py), und dort endet die Episode. Die Schritte danach zeigen
nur noch das abfliegende oder stehende Auto, ihre Aktionen bewirken nichts mehr.

PPO sammelt n_steps Schritte im Rollout-Puffer und lernt erst danach. Wird ein Crash erkannt, stehen
die Schritte seit dem Crash-Zeitpunkt also noch im Puffer und lassen sich dort korrigieren:
  CrashPenaltyCallback  bekommt vom Env, wie viele Schritte der Crash zurückliegt, und korrigiert
                        den Puffer, bevor der aktuelle Schritt hineinkommt.
  CrashRolloutBuffer    Rollout-Puffer von SB3, der die Strafe verlegt, die Episode beim
                        Crash-Schritt beendet und die Schritte danach beim Lernen auslässt.
"""

from __future__ import annotations

import numpy as np
from stable_baselines3.common.buffers import RolloutBuffer
from stable_baselines3.common.callbacks import BaseCallback

from real_training.environment import CRASH_PENALTY


class CrashRolloutBuffer(RolloutBuffer):
    """Ausgelegt auf ein Env: Dann ist der Index im Puffer auch nach dem Umformen der Schritt."""

    def reset(self) -> None:
        # True = Schritt nach einem Crash-Zeitpunkt, wird nicht gelernt
        self.ignored_steps = np.zeros(self.buffer_size, dtype=bool)
        super().reset()

    def move_crash_back(self, steps_back: int) -> None:
        """Verlegt die Strafe des aktuellen Schritts steps_back Schritte zurück. Aufrufen, bevor der
        aktuelle Schritt in den Puffer kommt, self.pos zeigt dann auf ihn."""
        crash_step = max(self.pos - steps_back, 0)  # was davor liegt, ist schon gelernt
        if crash_step == self.pos:
            return  # Crash im aktuellen Schritt, nichts zu verlegen
        self.rewards[crash_step] = CRASH_PENALTY
        self.ignored_steps[crash_step + 1 : self.pos + 1] = True  # bis einschließlich des aktuellen

    def compute_returns_and_advantage(self, last_values, dones) -> None:
        # Ausgelassene Schritte zählen als Episodenanfang. Dann endet die Episode beim Crash-Schritt,
        # und die Rechnung schaut nicht über den Crash hinaus.
        self.episode_starts[self.ignored_steps] = 1.0
        super().compute_returns_and_advantage(last_values, dones)

    def get(self, batch_size: int | None = None):
        """Wie RolloutBuffer.get, aber ohne die ausgelassenen Schritte."""
        assert self.full
        if not self.generator_ready:
            for name in ("observations", "actions", "values", "log_probs", "advantages", "returns"):
                self.__dict__[name] = self.swap_and_flatten(self.__dict__[name])
            self.generator_ready = True
        indices = np.random.permutation(np.flatnonzero(~self.ignored_steps))
        if batch_size is None:
            batch_size = len(indices)
        for start_index in range(0, len(indices), batch_size):
            yield self._get_samples(indices[start_index : start_index + batch_size])


class CrashPenaltyCallback(BaseCallback):
    def _on_step(self) -> bool:
        info = self.locals["infos"][0]  # ein Env
        if "crash_steps_back" in info:
            self.model.rollout_buffer.move_crash_back(info["crash_steps_back"])
        return True  # weitertrainieren
