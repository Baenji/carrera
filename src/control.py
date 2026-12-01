"""Steuerung: verbindet Wahrnehmung, Agent und Hardware und ist die einzige Schnittstelle fürs Frontend.

Das Frontend kennt nur den Controller:
  controller = Controller()
  controller.start_driving(), stop(), start_track_setup(), start_drive_to_start()
  controller.get_telemetry()   etwa 30-mal pro Sekunde, aus dem GUI-Thread
  controller.close()           beim Beenden

Ein Worker-Thread liest als Einziger die Kamera und setzt das Gas. Befehle kommen über eine Queue.
Ein Befehl läuft, bis ein neuer kommt oder er von selbst fertig ist. Ohne Befehl läuft watch: messen,
kein Gas, damit das Frontend immer ein Live-Bild hat. Stopp ist einfach der Befehl watch.

Pro Kamerabild entsteht ein Snapshot (siehe snapshot.py): perception und state.py füllen ihn, der
Controller hängt Aktion und Throttle an und legt ihn für das Frontend ab. Ablauf wie im
Sequenzdiagramm im Wiki (Architektur, Frontend).

Hardware-Test ohne Kamera (das Auto fährt stufenweise schneller), aus dem Ordner src/ starten:
  python control.py
"""

from __future__ import annotations

import queue
import threading
import time
import traceback
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import serial
from stable_baselines3 import PPO

import arduino
import config
import track_parts
from perception.perception import Perception
from perception.track_detector import TrackError
from snapshot import Snapshot
from state import generate_states

# Trainiertes Modell aus sim/train.py. Pfad relativ zu dieser Datei, damit es egal ist, von wo
# aus gestartet wird.
MODEL_FILE = Path(__file__).parent / "model" / "ppo_2026-12-01_11-44.zip"
SETUP_THROTTLE = 30  # 0-100, beim Einrichten: langsam, aber schnell genug zum Anfahren. An der Bahn ausprobieren.
DRIVE_TO_START_THROTTLE = 25  # 0-100, beim Fahren zum Start
# So weit vor dem Start geht das Gas weg: Das Auto rollt noch aus, und das Kamerabild ist schon
# etwas alt. An der Bahn ausprobieren.
START_STOP_DISTANCE_MM = 50
LAP_TIMEOUT_SECONDS = 60.0  # so lange darf die langsame Runde beim Einrichten dauern
FPS_WINDOW_SECONDS = 1.0  # fps = verarbeitete Bilder in diesem Zeitfenster, pro Sekunde
COMMANDS_NEEDING_ARDUINO = ("drive", "set_up_track", "drive_to_start")


def convert_action_to_throttle(action: float) -> int:
    """Aktion -1 bis 1 linear auf Throttle 0 bis 100, genau wie in sim/environment.py (step)."""
    return round((action + 1) / 2 * 100)


@dataclass(frozen=True)
class Telemetry:
    """Was das Frontend bei jeder Abfrage bekommt."""

    snapshot: Snapshot | None  # letzter fertiger Snapshot, None vor dem ersten Bild
    lane_polygon: np.ndarray | None  # Spur in px, None ohne eingerichtete Strecke
    fps: int  # verarbeitete Bilder pro Sekunde im Worker
    running_command: str  # "watch", "drive", "set_up_track" oder "drive_to_start"
    arduino_connected: bool  # ohne Arduino gehen nur watch und das Live-Bild
    worker_running: bool  # False nach einem unerwarteten Fehler, dann hilft nur ein Neustart
    message: str  # letzte Meldung, z. B. ein Fehler beim Einrichten, sonst ""


class Controller:
    """Hält Kamera, Modell und Arduino und führt Befehle im Worker-Thread aus."""

    def __init__(self):
        self.message = ""
        try:
            arduino.connect()
            self.arduino_connected = True
        except serial.SerialException as error:
            self.arduino_connected = False
            self.message = f"Ohne Arduino gestartet: {error}"
            print(f"[steuerung] {self.message}")
        self.perception = Perception()
        # Auf der CPU, weil das Netz winzig ist: Eine Vorhersage dauert unter 0,1 ms.
        self.model = PPO.load(MODEL_FILE, device="cpu")
        self.commands: queue.Queue[str | None] = queue.Queue()
        self.running_command = "watch"
        self.throttle = 0
        self.latest_snapshot: Snapshot | None = None
        self.frame_times: deque[float] = deque()  # Zeitpunkte der Bilder im fps-Fenster
        self.fps = 0
        self.worker = threading.Thread(target=self.run_worker, daemon=True)
        self.worker.start()

    # Für das Frontend. Die Befehle landen nur in der Queue, der Worker führt sie aus.

    def start_driving(self) -> None:
        self.commands.put("drive")

    def start_track_setup(self) -> None:
        self.commands.put("set_up_track")

    def start_drive_to_start(self) -> None:
        self.commands.put("drive_to_start")

    def stop(self) -> None:
        self.commands.put("watch")

    def get_telemetry(self) -> Telemetry:
        """Letzter fertiger Snapshot und der Zustand der Steuerung. Wird aus dem GUI-Thread aufgerufen."""
        return Telemetry(
            snapshot=self.latest_snapshot,
            lane_polygon=self.perception.get_lane_polygon(),
            fps=self.fps,
            running_command=self.running_command,
            arduino_connected=self.arduino_connected,
            worker_running=self.worker.is_alive(),
            message=self.message,
        )

    def close(self) -> None:
        """Beendet den Worker, setzt das Gas auf 0 und gibt Kamera und Arduino frei."""
        self.commands.put(None)
        self.worker.join(timeout=2)  # der laufende Befehl endet spätestens nach dem nächsten Bild
        self.perception.close()
        arduino.close()

    # Worker-Thread

    def run_worker(self) -> None:
        """Holt Befehle aus der Queue und führt sie aus, bis close() kommt. Ohne Befehl läuft watch."""
        command_functions = {
            "watch": self.watch,
            "drive": self.drive,
            "set_up_track": self.set_up_track,
            "drive_to_start": self.drive_to_start,
        }
        try:
            while True:
                try:
                    command = self.commands.get_nowait()
                    self.message = ""  # Meldungen gehören immer zum letzten Befehl
                except queue.Empty:
                    command = "watch"
                if command is None:  # von close()
                    return
                if command in COMMANDS_NEEDING_ARDUINO and not self.arduino_connected:
                    self.message = "Kein Arduino verbunden, nur das Live-Bild geht."
                    continue
                self.running_command = command
                try:
                    command_functions[command]()
                except TrackError as error:  # z. B. fehlendes Tag oder keine Strecke eingerichtet
                    self.message = str(error)
                finally:
                    self.set_throttle(0)
        # Unerwartete Fehler beenden den Thread, das Gas ist durch finally schon 0. SystemExit, weil
        # camera.read_frame() damit abbricht, wenn die Kamera keine Bilder mehr liefert.
        except (Exception, SystemExit) as error:
            self.message = f"Steuerung abgestürzt: {error}"
            traceback.print_exc()

    def set_throttle(self, throttle: int) -> None:
        """Setzt das Gas und merkt sich den Wert für den Snapshot."""
        if self.arduino_connected:
            arduino.set_throttle(throttle)
        self.throttle = throttle

    def publish(self, snapshot: Snapshot) -> None:
        """Hängt den Throttle an, zählt fps und legt den fertigen Snapshot fürs Frontend ab."""
        snapshot.throttle = self.throttle
        self.frame_times.append(snapshot.time_seconds)
        while snapshot.time_seconds - self.frame_times[0] > FPS_WINDOW_SECONDS:
            self.frame_times.popleft()
        self.fps = round(len(self.frame_times) / FPS_WINDOW_SECONDS)
        # Eine Zuweisung: Das Frontend sieht den alten oder den neuen Snapshot, nie einen halben.
        # Danach wird er nicht mehr verändert.
        self.latest_snapshot = snapshot

    def new_command_waiting(self) -> bool:
        """True, sobald ein neuer Befehl in der Queue liegt. Jeder Befehl prüft das pro Bild."""
        return not self.commands.empty()

    # Befehle, laufen im Worker-Thread

    def watch(self) -> None:
        """Nur messen, kein Gas. Läuft, bis ein neuer Befehl kommt."""
        self.set_throttle(0)
        for snapshot in self.perception.generate_measurements():
            self.publish(snapshot)
            if self.new_command_waiting():
                return

    def set_up_track(self) -> None:
        """Erkennt die Strecke und nimmt eine langsame Runde auf. Wirft TrackError bei einem Fehler."""
        self.set_throttle(0)
        self.perception.detect_track(config.LANE)  # das Auto steht dabei
        self.set_throttle(SETUP_THROTTLE)
        end_time = time.perf_counter() + LAP_TIMEOUT_SECONDS
        for snapshot in self.perception.record_lap():
            self.publish(snapshot)
            if self.new_command_waiting():
                return  # abgebrochen, record_lap() speichert dann nichts
            if snapshot.time_seconds > end_time:
                raise TrackError(f"Runde nicht innerhalb von {LAP_TIMEOUT_SECONDS:.0f} s geschlossen.")
        self.message = "Strecke eingerichtet."

    def drive_to_start(self) -> None:
        """Fährt langsam bis kurz vor den Start und hält an. Wirft TrackError ohne eingerichtete Strecke.

        Ist das Auto nicht erkannt, fährt es weiter, wie beim Einrichten. Steht es knapp hinter dem
        Start, fährt es eine ganze Runde.
        """
        tag_list, lane = self.perception.get_track_layout()
        lane_length_mm = track_parts.calculate_lane_length(tag_list, lane)
        self.set_throttle(DRIVE_TO_START_THROTTLE)
        for snapshot in self.perception.generate_measurements():
            self.publish(snapshot)
            if self.new_command_waiting():
                return
            if snapshot.position_mm is None:
                continue
            # Die Position zählt ab dem Start bis zur Spurlänge, der Rest der Runde ist der Weg zum Start
            distance_to_start_mm = lane_length_mm - snapshot.position_mm
            if distance_to_start_mm < START_STOP_DISTANCE_MM:
                self.message = "Auto steht am Start."
                return

    def drive(self) -> None:
        """Fährt, bis ein neuer Befehl kommt: pro Snapshot Aktion vom Modell holen, als Throttle senden."""
        for snapshot in generate_states(self.perception):
            # Kein State, wenn das Auto nicht erkannt ist, aber auch im ersten Bild danach und
            # direkt nach dem Start: Für die Geschwindigkeit braucht es mindestens zwei Bilder.
            if snapshot.state is None:
                self.set_throttle(0)
            else:
                # deterministic=True: ohne das Erkundungsrauschen aus dem Training, wie in
                # sim/evaluate.py. predict() gibt ein Array mit einer Aktion zurück.
                actions, _ = self.model.predict(snapshot.state, deterministic=True)
                snapshot.action = float(actions[0])
                self.set_throttle(convert_action_to_throttle(snapshot.action))
            self.publish(snapshot)
            if self.new_command_waiting():
                return


def test_throttle_steps() -> None:
    """Hardware-Test: Das Auto fährt stufenweise schneller."""
    try:
        arduino.connect()
        for throttle in range(10, 50, 10):
            print(f"throttle = {throttle}")
            arduino.set_throttle(throttle)
            time.sleep(2)
    except KeyboardInterrupt:
        print()
    finally:
        arduino.close()


if __name__ == "__main__":
    test_throttle_steps()
