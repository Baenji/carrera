"""Rundenzeiten aus dem Anteil der Runde, für das Auto des Modells und das Player-Car.

Übernommen aus control.py (vorher update_lap_times), ursprünglich aus
experiments/lap_times/measure_lap_times.py.

An der Startlinie springt der Anteil der Runde vom Ende (fast 1) zurück auf fast 0. Gemessen wird bei
jedem Bild, also auf etwa 17 ms genau. Gemessen wird erst ab der ersten Überfahrt der Startlinie, die
angefangene erste Runde zählt nicht. Sonst wäre die halbe Runde von irgendwo bis zum Start die Bestzeit.
Das Auto sollte deshalb kurz vor dem Start losfahren, nicht kurz danach.

Sektoren: Die Runde ist in SECTOR_COUNT gleich lange Stücke geteilt. Eine Überfahrt beendet die Runde
nur, wenn das Auto seit dem Rundenstart in jedem Sektor gesehen wurde. Sonst wird sie ignoriert, und die
Runde läuft weiter. Ohne diese Regel sähe es wie eine Überfahrt aus, wenn das Auto per Hand über die
Startlinie gesetzt oder getragen wird, und es gäbe unrealistisch kurze Runden. So kann ein Wiedereinsetzen
eine Runde nur länger machen, nie kürzer.

Aussetzer (Auto nicht erkannt): Die Runde läuft weiter, bei beiden Autos. Fliegt ein Auto ab und wird es
wieder eingesetzt, gehört die Zeit dafür zur Runde, wie bei einem echten Rennen.

Gerechnet wird mit dem Anteil der Runde (0 bis 1) statt mit mm, weil es für das Player-Car keine
eigene Spurlänge gibt (siehe track_map.calculate_lap_fraction).
"""

from __future__ import annotations

# Kürzer schafft das Auto keine Runde (Vorprojekt: etwa 1,5 s). Schützt davor, dass eine Position,
# die genau an der Startlinie hin und her zittert, als Runde zählt.
MIN_LAP_SECONDS = 0.5
# So viele gleich lange Sektoren hat die Runde, in jedem muss das Auto gesehen worden sein. Mehr = sicherer
# gegen Abkürzen per Hand, aber ein längerer Aussetzer in einem Sektor macht dann eher eine Runde ungültig.
SECTOR_COUNT = 4


class LapTimer:
    """Misst die Rundenzeiten eines Autos. Ein LapTimer pro Auto."""

    def __init__(self):
        self.lap_start_seconds: float | None = None  # Zeitpunkt der letzten Überfahrt der Startlinie
        self.previous_lap_fraction: float | None = None  # Anteil der Runde im Bild davor
        self.visited_sectors: set[int] = set()  # Sektoren, in denen das Auto seit dem Rundenstart war
        self.last_lap_seconds: float | None = None  # letzte vollständige Runde, None vor der ersten
        self.best_lap_seconds: float | None = None  # beste Runde seit dem letzten reset()
        # Vollständige Runden seit dem letzten reset(). Daran erkennt das Leaderboard, dass eine Runde
        # fertig ist (zwei Runden können gleich lang sein, die Zeit allein reicht dafür nicht).
        self.lap_count = 0
        self.lap_times_seconds: list[float] = []  # Zeiten aller dieser Runden, für den Durchschnitt
        self.lap_limit: int | None = None  # nach so vielen Runden ist Schluss, None = ohne Ende

    def reset(self, lap_limit: int | None = None) -> None:
        """Neue Fahrt: vergisst alle Zeiten, gemessen wird wieder ab der nächsten Überfahrt.

        lap_limit: Nach so vielen Runden ist das Auto im Ziel, und es wird nicht weiter gemessen. Der
        Zieleinlauf steht dann in lap_start_seconds, das ist die letzte Überfahrt der Startlinie.
        """
        self.lap_start_seconds = None
        self.previous_lap_fraction = None
        self.visited_sectors = set()
        self.last_lap_seconds = None
        self.best_lap_seconds = None
        self.lap_count = 0
        self.lap_times_seconds = []
        self.lap_limit = lap_limit

    def is_finished(self) -> bool:
        """True, sobald das Auto alle Runden aus reset(lap_limit) gefahren ist."""
        return self.lap_limit is not None and self.lap_count >= self.lap_limit

    def update(self, time_seconds: float, lap_fraction: float | None) -> None:
        """Nimmt den Anteil der Runde aus einem Bild auf. None = Auto nicht erkannt."""
        if self.is_finished():
            return
        if lap_fraction is None:
            # Die Runde läuft weiter. Taucht das Auto hinter der Startlinie wieder auf, zählt das als
            # Überfahrt, weil previous_lap_fraction noch vom Bild vor dem Aussetzer stammt. Die Runde
            # endet dann aber nur, wenn alle Sektoren besucht sind.
            return
        crossed_start = (
            self.previous_lap_fraction is not None and self.previous_lap_fraction - lap_fraction > 0.5
        )
        if crossed_start:
            if self.lap_start_seconds is None:
                self.start_lap(time_seconds)  # erste Überfahrt: ab hier wird gemessen
            elif (
                len(self.visited_sectors) == SECTOR_COUNT
                and time_seconds - self.lap_start_seconds >= MIN_LAP_SECONDS
            ):
                self.last_lap_seconds = time_seconds - self.lap_start_seconds
                self.lap_count += 1
                self.lap_times_seconds.append(self.last_lap_seconds)
                if self.best_lap_seconds is None or self.last_lap_seconds < self.best_lap_seconds:
                    self.best_lap_seconds = self.last_lap_seconds
                self.start_lap(time_seconds)
            # Sonst fehlt ein Sektor (oder die Runde wäre zu kurz): Überfahrt ignorieren, die Runde läuft weiter
        # Erst nach der Überfahrt eintragen, damit der Sektor am Start schon zur neuen Runde gehört.
        # min(): lap_fraction ist eigentlich kleiner als 1, nur zur Sicherheit gegen Rundungsfehler.
        self.visited_sectors.add(min(int(lap_fraction * SECTOR_COUNT), SECTOR_COUNT - 1))
        self.previous_lap_fraction = lap_fraction

    def start_lap(self, time_seconds: float) -> None:
        """Startet eine neue Runde an der Startlinie, noch ohne besuchte Sektoren."""
        self.lap_start_seconds = time_seconds
        self.visited_sectors = set()
