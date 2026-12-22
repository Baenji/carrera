"""Steuerung: verbindet Wahrnehmung, Agent und Hardware und ist die einzige Schnittstelle fürs Frontend.

Das Frontend kennt nur den Controller:
  controller = Controller()
  controller.start_driving(), stop(), start_track_setup(), start_drive_to_start()
  controller.start_battle()    Rennen gegen das Player-Car: Countdown, config.BATTLE_LAPS Runden, Ergebnis
  controller.start_training()  geladenes Modell auf der echten Bahn weitertrainieren, bis stop()
  controller.start_dot_calibration(klick, farbe)  Farbbereich des blauen oder grünen Punkts messen
  controller.get_telemetry()   etwa 30-mal pro Sekunde, aus dem GUI-Thread
  controller.load_model(datei) anderes Modell aus find_model_files(), nur wenn kein Befehl läuft
  controller.close()           beim Beenden

Ein Worker-Thread liest als Einziger die Kamera und setzt das Gas. Befehle kommen über eine Queue.
Ein Befehl läuft, bis ein neuer kommt oder er von selbst fertig ist. Ohne Befehl läuft watch: messen,
kein Gas, damit das Frontend immer ein Live-Bild hat. Stopp ist einfach der Befehl watch.

Pro Kamerabild entsteht ein Snapshot (siehe snapshot.py): perception und state.py füllen ihn, der
Controller hängt Aktion, Throttle und Crash an und legt ihn für das Frontend ab. Ablauf wie im
Sequenzdiagramm im Wiki (Architektur, Frontend). Die Crash-Erkennung prüft nur, solange das Modell
fährt (Befehle drive und battle) oder eine Trainingsepisode läuft. Erkennt sie beim Fahren einen
Crash, nimmt der Controller das Gas weg, wartet, bis das Auto wieder auf der Spur steht, und fährt
dann weiter. Die Befehle drive, battle und train zeichnet run_recorder.py auf.

Training auf der echten Bahn (Befehl train, siehe real_training/): PPO läuft in einem eigenen
Thread, das Env dort holt pro Schritt mit step_training() den Snapshot des nächsten Kamerabilds.
Der Worker liest weiter als Einziger Kamera und Arduino und reicht Snapshot und Throttle über zwei
Queues hin und her.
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
from stable_baselines3 import PPO, SAC, TD3

import arduino
import config
import track_parts
from crash_detection import MAX_DISTANCE_TO_LANE_PX, CrashDetector
from lap_timer import LapTimer
from perception.perception import Perception
from perception.track_detector import TrackError
from run_recorder import RunRecorder
from snapshot import Snapshot
from state import generate_states

# Trainierte Modelle aus src/sim/train.py. Pfad relativ zu dieser Datei, damit es egal ist, von wo
# aus gestartet wird.
MODEL_FOLDER = Path(__file__).parent / "sim/valid_model"
MODEL_FILE = MODEL_FOLDER / "ppo_2026-12-18_10-39_lauf1_crash2025.zip"  # wird beim Start geladen
STATE_SHAPE = (3,)  # Form des States aus state.calculate_state, das Modell muss genau den erwarten
SETUP_THROTTLE = 30  # 0-100, beim Einrichten: langsam, aber schnell genug zum Anfahren. An der Bahn ausprobieren.
DRIVE_TO_START_THROTTLE = 25  # 0-100, beim Fahren zum Start
# So weit vor dem Start geht das Gas weg: Das Auto rollt noch aus, und das Kamerabild ist schon
# etwas alt. An der Bahn ausprobieren.
START_STOP_DISTANCE_MM = 50
LAP_TIMEOUT_SECONDS = 60.0  # so lange darf die langsame Runde beim Einrichten dauern
# Nach einem Crash beim Fahren muss das Auto so lange wieder auf der Spur stehen, bevor es weiterfährt.
# Die Hand soll nach dem Einsetzen erst weg sein. Wie ON_LANE_SECONDS in real_training/environment.py.
ON_LANE_SECONDS_AFTER_CRASH = 0.35
FPS_WINDOW_SECONDS = 1.0  # fps = verarbeitete Bilder in diesem Zeitfenster, pro Sekunde
BATTLE_COUNTDOWN_SECONDS = 4.5  # vom Klick auf Battle bis zum Start. Ab 3 zählt die GUI herunter.
# So lange hat der Spieler im Battle noch Zeit, wenn das Modell schon im Ziel ist. Danach gibt es das
# Ergebnis auch ohne ihn, sonst würde es bei einem Spieler, der aufgibt, nie erscheinen.
BATTLE_PLAYER_FINISH_SECONDS = 15.0
COMMANDS_NEEDING_ARDUINO = ("drive", "battle", "set_up_track", "drive_to_start", "train")
RECORDED_COMMANDS = ("drive", "battle", "train")  # diese Befehle zeichnet run_recorder.py auf
# Beim Training wartet der Worker nach jedem Bild so lange auf den Throttle vom Env. Das Env braucht
# normalerweise unter 1 ms. Kommt nichts, lernt PPO gerade oder das Env wartet auf das Auto, dann
# nimmt der Worker das Gas weg.
TRAINING_THROTTLE_WAIT_SECONDS = 0.01
# So oft prüft das Env, während es auf einen Snapshot wartet, ob das Training gestoppt wurde
TRAINING_STOP_CHECK_SECONDS = 1.0


class TrainingStopped(Exception):
    """Der Befehl train läuft nicht mehr, z. B. nach stop(). Beendet model.learn() im Trainings-Thread."""


def find_model_files() -> list[Path]:
    """Alle Modelle im Ordner model/, neueste zuerst (das Datum steht im Dateinamen)."""
    return sorted(MODEL_FOLDER.glob("*.zip"), reverse=True)


def load_model_file(model_file: Path):
    """Lädt ein Modell mit dem passenden Algorithmus. Der steht vorne im Dateinamen, wie ihn
    src/sim/train.py vergibt: td3_..., sac_..., sonst PPO (ppo_... und ältere Namen).
    PPO.load kann kein TD3- oder SAC-Modell laden, weil deren Netze anders aufgebaut sind."""
    if model_file.name.startswith("td3_"):
        algorithm = TD3
    elif model_file.name.startswith("sac_"):
        algorithm = SAC
    else:
        algorithm = PPO
    # Auf der CPU, weil das Netz winzig ist: Eine Vorhersage dauert unter 0,1 ms.
    return algorithm.load(model_file, device="cpu")


def convert_action_to_throttle(action: float) -> int:
    """Aktion -1 bis 1 linear auf Throttle 0 bis 100, genau wie in src/sim/environment.py (step)."""
    return round((action + 1) / 2 * 100)


@dataclass(frozen=True)
class BattleResult:
    """Ergebnis eines zu Ende gefahrenen Battles."""

    model_lap_times_seconds: tuple[float, ...]  # immer config.BATTLE_LAPS Runden
    player_lap_times_seconds: tuple[float, ...]  # weniger, wenn der Spieler nicht ins Ziel kam
    player_won: bool  # Wer zuerst alle Runden gefahren ist, gewinnt


@dataclass(frozen=True)
class Telemetry:
    """Was das Frontend bei jeder Abfrage bekommt."""

    snapshot: Snapshot | None  # letzter fertiger Snapshot, None vor dem ersten Bild
    lane_polygon: np.ndarray | None  # Spur in px, None ohne eingerichtete Strecke
    fps: int  # verarbeitete Bilder pro Sekunde im Worker
    # "watch", "drive", "battle", "set_up_track", "drive_to_start", "train" oder "calibrate_dot"
    running_command: str
    arduino_connected: bool  # ohne Arduino gehen nur watch und das Live-Bild
    worker_running: bool  # False nach einem unerwarteten Fehler, dann hilft nur ein Neustart
    message: str  # letzte Meldung, z. B. ein Fehler beim Einrichten, sonst ""
    model_name: str  # Dateiname des geladenen Modells
    # Rundenzeiten, nur beim Fahren gemessen und bei jeder neuen Fahrt zurückgesetzt. None vor der
    # ersten vollständigen Runde.
    last_lap_seconds: float | None
    best_lap_seconds: float | None
    # Player-Car, nur mit config.TRACK_PLAYER_CAR. Bei beiden Autos zählt ein Crash zur Rundenzeit.
    player_last_lap_seconds: float | None
    player_best_lap_seconds: float | None
    # Vollständige Runden der aktuellen Fahrt, beginnen bei jedem ▶ wieder bei 0. Daran erkennt das
    # Leaderboard neue Runden.
    lap_count: int
    player_lap_count: int
    track_layout: tuple[list[str], str] | None  # (tag_list, Spur) der eingerichteten Strecke, sonst None
    # Battle: Zeit bis zum Start, nach dem Start negativ. None, wenn kein Battle läuft.
    seconds_to_battle_start: float | None
    battle_result: BattleResult | None  # letztes Battle, None davor und während eines neuen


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
        self.perception = Perception(track_player_car=config.TRACK_PLAYER_CAR)
        self.model = load_model_file(MODEL_FILE)
        self.model_file = MODEL_FILE
        self.commands: queue.Queue[str | None] = queue.Queue()
        self.running_command = "watch"
        # Letzter Klick zum Kalibrieren und welcher Punkt damit gemeint war
        self.calibration_click_px: tuple[int, int] | None = None
        self.calibration_color: str | None = None  # "blue" oder "green"
        self.throttle = 0
        self.latest_snapshot: Snapshot | None = None
        self.crash_detector = CrashDetector()
        self.run_recorder = RunRecorder()
        self.frame_times: deque[float] = deque()  # Zeitpunkte der Bilder im fps-Fenster
        self.fps = 0
        # Rundenzeiten, nur beim Fahren (drive und battle). Ein Crash zählt bei beiden Autos zur Rundenzeit.
        self.model_lap_timer = LapTimer()
        self.player_lap_timer = LapTimer()
        self.model_driving = False  # True, solange das Modell fährt, nur dann prüft die Crash-Erkennung
        self.battle_start_seconds: float | None = None  # wann der Countdown endet, None ohne Battle
        self.battle_result: BattleResult | None = None
        # Training auf der echten Bahn: Übergabe zwischen Worker und Env (siehe train)
        self.training_snapshots: queue.Queue[Snapshot] = queue.Queue()
        self.training_throttles: queue.Queue[int] = queue.Queue()
        self.training_episode_running = False  # setzt das Env, nur dann prüft die Crash-Erkennung
        self.training_thread: threading.Thread | None = None
        self.worker = threading.Thread(target=self.run_worker, daemon=True)
        self.worker.start()

    # Für das Frontend. Die Befehle landen nur in der Queue, der Worker führt sie aus.

    def start_driving(self) -> None:
        self.commands.put("drive")

    def start_battle(self) -> None:
        self.commands.put("battle")

    def start_track_setup(self) -> None:
        self.commands.put("set_up_track")

    def start_drive_to_start(self) -> None:
        self.commands.put("drive_to_start")

    def start_dot_calibration(self, click_position_px: tuple[int, int], color: str) -> None:
        """Misst die Farbe des Punkts ("blue" oder "green") an der angeklickten Stelle. Das Auto steht dabei."""
        self.calibration_click_px = click_position_px
        self.calibration_color = color
        self.commands.put("calibrate_dot")

    def stop(self) -> None:
        self.commands.put("watch")

    def start_training(self) -> None:
        """Trainiert das geladene Modell auf der echten Bahn weiter, bis stop() kommt."""
        if self.training_thread is not None and self.training_thread.is_alive():
            return  # das letzte Training speichert gerade noch sein Modell
        # Erst hier importieren: real_training importiert selbst control.py
        from real_training.train import train

        self.commands.put("train")
        self.training_thread = threading.Thread(target=train, args=(self, self.model_file), daemon=True)
        self.training_thread.start()

    def get_telemetry(self) -> Telemetry:
        """Letzter fertiger Snapshot und der Zustand der Steuerung. Wird aus dem GUI-Thread aufgerufen."""
        try:
            track_layout = self.perception.get_track_layout()
        except TrackError:  # noch keine Strecke, oder sie passt nicht zur Spur in config.py
            track_layout = None
        battle_start_seconds = self.battle_start_seconds  # einmal lesen, der Worker kann es ändern
        if battle_start_seconds is None:
            seconds_to_battle_start = None
        else:
            seconds_to_battle_start = battle_start_seconds - time.perf_counter()
        return Telemetry(
            snapshot=self.latest_snapshot,
            lane_polygon=self.perception.get_lane_polygon(),
            fps=self.fps,
            running_command=self.running_command,
            arduino_connected=self.arduino_connected,
            worker_running=self.worker.is_alive(),
            message=self.message,
            model_name=self.model_file.name,
            last_lap_seconds=self.model_lap_timer.last_lap_seconds,
            best_lap_seconds=self.model_lap_timer.best_lap_seconds,
            player_last_lap_seconds=self.player_lap_timer.last_lap_seconds,
            player_best_lap_seconds=self.player_lap_timer.best_lap_seconds,
            lap_count=self.model_lap_timer.lap_count,
            player_lap_count=self.player_lap_timer.lap_count,
            track_layout=track_layout,
            seconds_to_battle_start=seconds_to_battle_start,
            battle_result=self.battle_result,
        )

    def load_model(self, model_file: Path) -> None:
        """Lädt ein anderes Modell. Läuft im GUI-Thread, die GUI erlaubt das nur, wenn kein Befehl läuft.

        Das Laden dauert nur wenige Millisekunden. Passt das Modell nicht zum State aus state.py,
        bleibt das alte, denn predict() würde sonst erst beim Fahren abstürzen.
        """
        try:
            model = load_model_file(model_file)
        except Exception as error:  # z. B. eine kaputte Datei
            self.message = f"Modell {model_file.name} lässt sich nicht laden: {error}"
            return
        if model.observation_space.shape != STATE_SHAPE:
            self.message = (
                f"Modell {model_file.name} erwartet einen State der Form {model.observation_space.shape}, "
                f"state.py liefert {STATE_SHAPE}."
            )
            return
        # Eine Zuweisung: Der Worker sieht das alte oder das neue Modell, nie ein halbes
        self.model = model
        self.model_file = model_file
        self.message = f"Modell {model_file.name} geladen."

    # Für das Env im Trainings-Thread (real_training/environment.py)

    def get_training_snapshot(self) -> Snapshot:
        """Wartet auf den nächsten Snapshot. Wirft TrainingStopped, sobald der Befehl train nicht mehr läuft."""
        while True:
            try:
                return self.training_snapshots.get(timeout=TRAINING_STOP_CHECK_SECONDS)
            except queue.Empty:
                if self.running_command != "train" or not self.worker.is_alive():
                    raise TrainingStopped

    def step_training(self, throttle: int) -> Snapshot:
        """Setzt den Throttle und gibt den Snapshot des nächsten Kamerabilds zurück."""
        # Bilder, die liegen geblieben sind, während PPO gelernt hat, sind schon veraltet
        while not self.training_snapshots.empty():
            self.training_snapshots.get_nowait()
        self.training_throttles.put(throttle)
        return self.get_training_snapshot()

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
            "battle": self.battle,
            "set_up_track": self.set_up_track,
            "drive_to_start": self.drive_to_start,
            "train": self.train,
            "calibrate_dot": self.calibrate_dot,
        }
        try:
            while True:
                try:
                    command = self.commands.get_nowait()
                    # Meldung und Crash gehören immer zum letzten Befehl, jeder neue beginnt ohne
                    self.message = ""
                    self.crash_detector.reset()
                except queue.Empty:
                    # Ein Befehl ist von selbst fertig. Meldung und Crash bleiben sichtbar, bis der
                    # nächste Befehl kommt.
                    command = "watch"
                if command is None:  # von close()
                    return
                if command in COMMANDS_NEEDING_ARDUINO and not self.arduino_connected:
                    self.message = "Kein Arduino verbunden, nur das Live-Bild geht."
                    continue
                self.running_command = command
                try:
                    if command in RECORDED_COMMANDS:
                        self.start_recording(command)
                    command_functions[command]()
                except TrackError as error:  # z. B. fehlendes Tag oder keine Strecke eingerichtet
                    self.message = str(error)
                finally:
                    self.set_throttle(0)
                    self.model_driving = False
                    self.battle_start_seconds = None
                    self.run_recorder.stop()
        # Unerwartete Fehler beenden den Thread, das Gas ist durch finally schon 0. SystemExit, weil
        # camera.read_frame() damit abbricht, wenn die Kamera keine Bilder mehr liefert.
        except (Exception, SystemExit) as error:
            self.message = f"Steuerung abgestürzt: {error}"
            traceback.print_exc()

    def start_recording(self, command: str) -> None:
        """Zeichnet ab jetzt jeden Snapshot auf (runs/). Wirft TrackError ohne eingerichtete Strecke."""
        self.perception.get_track_layout()  # prüft, ob es eine Strecke für die Spur aus config.py gibt
        self.run_recorder.start(command, self.model_file.name, STATE_SHAPE[0], self.perception.track)

    def set_throttle(self, throttle: int) -> None:
        """Setzt das Gas und merkt sich den Wert für den Snapshot."""
        if self.arduino_connected:
            arduino.set_throttle(throttle)
        self.throttle = throttle

    def publish(self, snapshot: Snapshot) -> None:
        """Hängt Throttle und Crash an, zählt fps, zeichnet den fertigen Snapshot bei einer Fahrt auf
        und legt ihn fürs Frontend ab."""
        snapshot.throttle = self.throttle
        # Die Crash-Erkennung prüft nur, solange das Modell fährt oder eine Trainingsepisode läuft.
        # Sonst bleibt nur ein schon erkannter Crash im Snapshot, damit das Frontend ihn nach dem
        # Anhalten weiter anzeigt.
        training_episode = self.running_command == "train" and self.training_episode_running
        if self.model_driving or training_episode:
            self.crash_detector.check(snapshot)  # braucht den Throttle, deshalb erst hier
        else:
            snapshot.crash = self.crash_detector.crash
        self.frame_times.append(snapshot.time_seconds)
        while snapshot.time_seconds - self.frame_times[0] > FPS_WINDOW_SECONDS:
            self.frame_times.popleft()
        self.fps = round(len(self.frame_times) / FPS_WINDOW_SECONDS)
        self.run_recorder.record(snapshot)  # schreibt nur bei den Befehlen aus RECORDED_COMMANDS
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

    def calibrate_dot(self) -> None:
        """Passt den Farbbereich des blauen oder grünen Punkts ans Licht an. Dauert nur einen Moment,
        danach läuft wieder watch. Gilt nur, bis die Anwendung endet, der Standard in config.py bleibt
        gleich. Fehlt die Farbe an der Klickstelle, bleibt der alte Bereich."""
        dot_name = {"blue": "blauer", "green": "grüner"}[self.calibration_color]
        calibrated = self.perception.calibrate_dot(
            self.latest_snapshot.frame, self.calibration_click_px, self.calibration_color
        )
        if calibrated:
            self.message = f"{dot_name.capitalize()} Punkt kalibriert, gilt bis zum Neustart der Anwendung."
        else:
            self.message = f"Dort ist kein {dot_name} Punkt. Farbbereich unverändert, bitte noch einmal versuchen."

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

    def drive(self, lap_limit: int | None = None) -> None:
        """Fährt, bis ein neuer Befehl kommt: pro Snapshot Aktion vom Modell holen, als Throttle senden.

        lap_limit: Im Battle ist nach so vielen Runden des Modells Schluss. None = ohne Ende.

        Crash: Gas weg und warten, bis das Auto ON_LANE_SECONDS_AFTER_CRASH lang wieder auf der Spur
        steht, dann weiterfahren, wie beim Training auf der echten Bahn (real_training/environment.py).
        Nach no_reaction steht das Auto meist noch auf der Spur, hängt aber fest. Dann muss es erst
        einmal von der Spur weg (anheben oder umsetzen). Die Rundenzeiten laufen dabei weiter.
        """
        tag_list, lane = self.perception.get_track_layout()
        lane_length_mm = track_parts.calculate_lane_length(tag_list, lane)
        # Jede Fahrt ist ein neues Rennen: Zeiten beider Autos vergessen. Gemessen wird erst ab der
        # ersten Überfahrt der Startlinie, die Runde, in der die Autos gerade stehen, zählt nicht.
        self.model_lap_timer.reset(lap_limit)
        self.player_lap_timer.reset(lap_limit)
        self.model_driving = True
        waiting_after_crash = False  # True ab dem Crash, bis das Auto wieder auf der Spur steht
        on_lane_since_seconds: float | None = None  # seit wann es nach dem Crash auf der Spur steht
        must_leave_lane = False  # nach no_reaction: erst von der Spur weg, dann zählt das Einsetzen
        for snapshot in generate_states(self.perception):
            if waiting_after_crash:
                self.set_throttle(0)
                # Das Modellauto wird beim Warten nicht gemessen, seine Runde läuft aber weiter. So
                # zählt die Zeit fürs Einsetzen, und das Auto in der Hand hakt keine Sektoren ab.
                self.player_lap_timer.update(snapshot.time_seconds, snapshot.player_car_lap_fraction)
                self.publish(snapshot)  # der Crash bleibt im Snapshot, bis die Fahrt weitergeht
                if self.new_command_waiting():
                    return
                # Mit State ist das Auto erkannt und die Strecke eingerichtet, also gibt es auch den Abstand
                on_lane = (
                    snapshot.state is not None
                    and snapshot.distance_to_lane_px <= MAX_DISTANCE_TO_LANE_PX
                )
                if not on_lane:
                    must_leave_lane = False  # jemand hat das Auto angefasst
                    on_lane_since_seconds = None
                elif must_leave_lane:
                    pass
                elif on_lane_since_seconds is None:
                    on_lane_since_seconds = snapshot.time_seconds
                elif snapshot.time_seconds - on_lane_since_seconds >= ON_LANE_SECONDS_AFTER_CRASH:
                    waiting_after_crash = False
                    self.crash_detector.reset()  # ab dem nächsten Bild wird wieder geprüft
                    self.message = "Auto wieder auf der Spur, die Fahrt geht weiter."
                continue
            # Kein State, wenn das Auto nicht erkannt ist, aber auch im ersten Bild danach und
            # direkt nach dem Start: Für die Geschwindigkeit braucht es mindestens zwei Bilder.
            if snapshot.state is None:
                self.set_throttle(0)
            else:
                # deterministic=True: ohne das Erkundungsrauschen aus dem Training, wie in
                # src/sim/evaluate.py. predict() gibt ein Array mit einer Aktion zurück.
                actions, _ = self.model.predict(snapshot.state, deterministic=True)
                snapshot.action = float(actions[0])
                self.set_throttle(convert_action_to_throttle(snapshot.action))
            # Kein State: Auto nicht erkannt oder noch keine Geschwindigkeit, die Runde läuft dann weiter
            lap_fraction = None if snapshot.state is None else snapshot.position_mm / lane_length_mm
            self.model_lap_timer.update(snapshot.time_seconds, lap_fraction)
            self.player_lap_timer.update(snapshot.time_seconds, snapshot.player_car_lap_fraction)
            self.publish(snapshot)  # prüft auch auf einen Crash
            if self.model_lap_timer.is_finished():  # nur im Battle
                return
            if snapshot.crash is not None:
                # Ab dem nächsten Bild warten. Das Gas geht dort weg, für dieses Bild ist es schon gesendet.
                self.set_throttle(0)
                waiting_after_crash = True
                on_lane_since_seconds = None
                must_leave_lane = snapshot.crash.reason == "no_reaction"
                if must_leave_lane:
                    self.message = "Crash (no_reaction), Auto anheben und wieder einsetzen."
                else:
                    self.message = f"Crash ({snapshot.crash.reason}), Auto wieder auf die Spur setzen."
            if self.new_command_waiting():
                return

    def battle(self) -> None:
        """Rennen gegen das Player-Car: Countdown, dann fährt das Modell config.BATTLE_LAPS Runden.

        Das Modell hält nach seiner letzten Runde an. Ist der Spieler dann noch unterwegs, darf er
        BATTLE_PLAYER_FINISH_SECONDS lang zu Ende fahren. Danach steht das Ergebnis in battle_result.
        Ein neuer Befehl (■) bricht jederzeit ab, dann gibt es kein Ergebnis.
        """
        self.battle_result = None
        for lap_timer in (self.model_lap_timer, self.player_lap_timer):
            lap_timer.reset()  # damit die GUI im Countdown keine alten Zeiten zeigt
        # Countdown: nur messen, das Auto steht. Die GUI zeigt ihn über seconds_to_battle_start an.
        self.battle_start_seconds = time.perf_counter() + BATTLE_COUNTDOWN_SECONDS
        for snapshot in self.perception.generate_measurements():
            self.publish(snapshot)
            if self.new_command_waiting():
                return
            if snapshot.time_seconds >= self.battle_start_seconds:
                break

        self.drive(lap_limit=config.BATTLE_LAPS)
        self.set_throttle(0)
        self.model_driving = False  # das Auto steht jetzt mit Absicht, das ist kein Crash
        if not self.model_lap_timer.is_finished():
            return  # abgebrochen

        if not self.player_lap_timer.is_finished():
            self.message = (
                f"Modell im Ziel, der Spieler hat noch höchstens {BATTLE_PLAYER_FINISH_SECONDS:.0f} s."
            )
            end_time = time.perf_counter() + BATTLE_PLAYER_FINISH_SECONDS
            for snapshot in self.perception.generate_measurements():
                self.player_lap_timer.update(snapshot.time_seconds, snapshot.player_car_lap_fraction)
                self.publish(snapshot)
                if self.new_command_waiting():
                    return
                if self.player_lap_timer.is_finished() or snapshot.time_seconds > end_time:
                    break

        # Im Ziel steht in lap_start_seconds der Zieleinlauf (siehe LapTimer.reset)
        player_won = (
            self.player_lap_timer.is_finished()
            and self.player_lap_timer.lap_start_seconds < self.model_lap_timer.lap_start_seconds
        )
        self.battle_result = BattleResult(
            tuple(self.model_lap_timer.lap_times_seconds),
            tuple(self.player_lap_timer.lap_times_seconds),
            player_won,
        )
        self.message = "Battle beendet."

    def train(self) -> None:
        """Fährt fürs Training, bis ein neuer Befehl kommt: reicht jeden Snapshot ans Env und setzt
        den Throttle, den es zurückschickt. Gelernt wird im Trainings-Thread (start_training)."""
        for training_queue in (self.training_snapshots, self.training_throttles):
            while not training_queue.empty():  # Reste vom letzten Training
                training_queue.get_nowait()
        self.training_episode_running = False
        episode_was_running = False
        for snapshot in generate_states(self.perception):
            if self.training_episode_running and not episode_was_running:
                self.crash_detector.reset()  # neue Episode, der alte Crash gilt nicht mehr
            episode_was_running = self.training_episode_running
            # Erst prüfen, dann ans Env: Es braucht den Crash im Snapshot. Der Throttle im Snapshot
            # ist deshalb der, mit dem das Auto in diesem Bild fuhr, nicht der neue.
            self.publish(snapshot)
            self.training_snapshots.put(snapshot)
            try:
                self.set_throttle(self.training_throttles.get(timeout=TRAINING_THROTTLE_WAIT_SECONDS))
            except queue.Empty:
                self.set_throttle(0)
            if self.new_command_waiting():
                return
