"""Training auf der echten Bahn: trainiert ein Modell aus der Simulation mit PPO weiter.

Läuft im eigenen Thread, gestartet von controller.start_training() (Knopf "Train" in der GUI), bis
stop() kommt. Dann wird das Modell in control.MODEL_FOLDER gespeichert. In der Modellauswahl taucht
es erst nach einem Neustart der GUI auf, sie liest die Liste nur beim Start.

Übernommen aus src/sim/train.py: PPO mit denselben Hyperparametern. Die kommen beim Laden aus der
Modelldatei (learning_rate, gamma, gSDE, n_steps ...). Anders als dort:
  - Weitertrainieren statt bei null anfangen. 4,5 Mio. Schritte wären bei 60 fps etwa 21 h Fahrt.
  - Ein Env statt 8, es gibt nur eine Bahn.
  - Kein EvalCallback, jede Auswertung würde echte Fahrzeit kosten.
  - Die Crash-Strafe landet auf dem Schritt zum Crash-Zeitpunkt (crash_penalty.py).

Verlauf ansehen, aus dem Ordner src/real_training/:
  python -m tensorboard.main --logdir tb_logs
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from stable_baselines3 import PPO

from control import MODEL_FOLDER, TrainingStopped
from real_training.crash_penalty import CrashPenaltyCallback, CrashRolloutBuffer
from real_training.environment import RealTrackEnv

if TYPE_CHECKING:
    from control import Controller

TENSORBOARD_FOLDER = Path(__file__).parent / "tb_logs"
TOTAL_TIMESTEPS = 10_000_000  # praktisch unbegrenzt, das Training endet mit stop()


def train(controller: Controller, model_file: Path) -> None:
    """Trainiert model_file weiter, bis der Befehl train endet, und speichert das Ergebnis."""
    name = f"ppo_{datetime.now():%Y-%m-%d_%H-%M}_bahn"  # mit Datum vorne, wie find_model_files() sortiert
    save_file = MODEL_FOLDER / f"{name}.zip"
    model = PPO.load(
        model_file, env=RealTrackEnv(controller), device="cpu", rollout_buffer_class=CrashRolloutBuffer
    )
    model.tensorboard_log = str(TENSORBOARD_FOLDER)
    try:
        model.learn(total_timesteps=TOTAL_TIMESTEPS, tb_log_name=name, callback=CrashPenaltyCallback())
        controller.message = f"Training fertig, gespeichert als {save_file.name}."
    except TrainingStopped:
        controller.message = f"Training gestoppt, gespeichert als {save_file.name}."
    except Exception as error:
        controller.message = f"Training abgebrochen ({error}), gespeichert als {save_file.name}."
        raise
    finally:
        controller.training_episode_running = False
        model.save(save_file)
