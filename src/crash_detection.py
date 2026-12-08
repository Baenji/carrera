"""Crash-Erkennung auf der echten Bahn: prüft pro Kamerabild, ob das Auto abgeflogen ist.

Gebraucht wird sie fürs Training auf der echten Bahn: Dort soll das Env bei einem Crash die Strafe
vergeben und die Episode beenden (siehe Architektur im Wiki). Bis es diese Trainingspipeline gibt,
hängt die Steuerung den Crash an den Snapshot, damit das Frontend ihn anzeigt, und hält beim
Fahren an. Die Steuerung ruft check() nur auf, solange das Modell fährt: Beim Einrichten, beim
Fahren zum Start oder wenn das Auto mit dem Handregler gefahren oder umgesetzt wird, ist ein
Abflug kein Fehler des Modells.

Drei Regeln, jede liest nur Werte aus dem fertigen Snapshot:
  not_detected  Das Auto ist länger als NOT_DETECTED_SECONDS nicht erkannt.
  off_lane      Das Auto ist weiter als MAX_DISTANCE_TO_LANE_PX von der Spur entfernt.
  no_reaction   Das Gas ist mindestens MIN_THROTTLE, aber das Auto ist länger als
                NO_REACTION_SECONDS langsamer als MIN_SPEED_MM_PER_S.

Crash-Zeitpunkt: Für den Reward zählt, wann der Crash passiert ist, nicht wann die Regel anschlägt.
Bei not_detected ist das das letzte Bild mit erkanntem Auto, bei no_reaction das erste Bild ohne
Geschwindigkeit trotz Gas. Die Aktion, die zum Crash geführt hat, kam noch etwas früher. Um diesen
Rückblick verlegt das Training die Strafe weiter zurück (CRASH_LOOKBACK_MS in
real_training/environment.py).

Ein Crash bleibt bestehen, bis reset() aufgerufen wird.

Test ohne Steuerung (Strecke vorher mit perception einrichten, Auto mit dem Handregler fahren oder
von der Bahn nehmen), aus dem Ordner src/ starten:
  python crash_detection.py
Ohne Steuerung gibt es keinen Throttle, no_reaction lässt sich so nicht testen.
"""

from __future__ import annotations

from dataclasses import dataclass

from snapshot import Snapshot

# Alle Werte an der Bahn ausprobieren.
NOT_DETECTED_SECONDS = 0.5  # länger als die üblichen Aussetzer des Trackings
# Die andere Spur ist bei 720p etwa 40 px entfernt.
MAX_DISTANCE_TO_LANE_PX = 30
MIN_THROTTLE = 25  # ab diesem Gas fährt das Auto sicher los
MIN_SPEED_MM_PER_S = 100
NO_REACTION_SECONDS = 0.5  # länger als die Latenz von etwa 110 ms plus Anfahren


@dataclass(frozen=True)
class Crash:
    # Crash-Zeitpunkt, wie ihn die Regel verortet (siehe oben). Dieselbe Uhr wie snapshot.time_seconds.
    time_seconds: float
    # Position des Autos im selben Bild. Bei allen drei Regeln ist es im Bild zum Crash-Zeitpunkt
    # erkannt, bei no_reaction, weil es ohne Position keine Geschwindigkeit gibt.
    position_px: tuple[int, int]
    reason: str  # "not_detected", "off_lane" oder "no_reaction"


class CrashDetector:
    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self.crash: Crash | None = None
        self.last_detected_snapshot: Snapshot | None = None  # letztes Bild mit erkanntem Auto
        self.no_reaction_since_snapshot: Snapshot | None = None  # erstes Bild ohne Geschwindigkeit trotz Gas

    def check(self, snapshot: Snapshot) -> None:
        """Prüft den fertigen Snapshot (mit Throttle) und hängt den Crash an. Für jedes Bild aufrufen."""
        if self.crash is None:
            self.crash = (
                self.check_not_detected(snapshot)
                or self.check_off_lane(snapshot)
                or self.check_no_reaction(snapshot)
            )
        snapshot.crash = self.crash

    def check_not_detected(self, snapshot: Snapshot) -> Crash | None:
        if snapshot.position_px is not None:
            self.last_detected_snapshot = snapshot
        elif (
            self.last_detected_snapshot is not None  # vor dem ersten erkannten Bild kein Crash
            and snapshot.time_seconds - self.last_detected_snapshot.time_seconds > NOT_DETECTED_SECONDS
        ):
            last_detected = self.last_detected_snapshot
            return Crash(last_detected.time_seconds, last_detected.position_px, "not_detected")
        return None

    def check_off_lane(self, snapshot: Snapshot) -> Crash | None:
        distance_px = snapshot.distance_to_lane_px  # None ohne Auto oder ohne Strecke
        if distance_px is not None and distance_px > MAX_DISTANCE_TO_LANE_PX:
            return Crash(snapshot.time_seconds, snapshot.position_px, "off_lane")
        return None

    def check_no_reaction(self, snapshot: Snapshot) -> Crash | None:
        if snapshot.throttle is None or snapshot.throttle < MIN_THROTTLE:
            self.no_reaction_since_snapshot = None
        elif snapshot.speed_mm_per_s is not None and snapshot.speed_mm_per_s < MIN_SPEED_MM_PER_S:
            if self.no_reaction_since_snapshot is None:
                self.no_reaction_since_snapshot = snapshot
            no_reaction_since = self.no_reaction_since_snapshot
            if snapshot.time_seconds - no_reaction_since.time_seconds > NO_REACTION_SECONDS:
                return Crash(no_reaction_since.time_seconds, no_reaction_since.position_px, "no_reaction")
        elif snapshot.speed_mm_per_s is not None:
            self.no_reaction_since_snapshot = None  # das Auto fährt
        return None


def main() -> None:
    # Erst hier importieren, damit das Modul auch ohne Kamera ladbar ist
    from perception.perception import Perception

    perception = Perception()
    detector = CrashDetector()
    try:
        for snapshot in perception.generate_measurements():
            detector.check(snapshot)
            if snapshot.crash is not None:
                print(f"Crash: {snapshot.crash.reason}")
                detector.reset()  # weiter testen
    except KeyboardInterrupt:
        print()
    finally:
        perception.close()


if __name__ == "__main__":
    main()
