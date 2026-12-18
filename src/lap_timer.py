"""Rundenzeiten aus dem Anteil der Runde, für das Auto des Modells und das Player-Car.

Übernommen aus control.py (vorher update_lap_times), ursprünglich aus
experiments/lap_times/measure_lap_times.py.

An der Startlinie springt der Anteil der Runde vom Ende (fast 1) zurück auf fast 0. Gemessen wird bei
jedem Bild, also auf etwa 17 ms genau. Die angefangene erste Runde zählt nicht. Eine Runde, in der das
Auto nicht erkannt war, zählt auch nicht: Nach einem Abflug wird es vielleicht woanders wieder
eingesetzt, und dann stimmt die Zeit nicht.

Gerechnet wird mit dem Anteil der Runde (0 bis 1) statt mit mm, weil es für das Player-Car keine
eigene Spurlänge gibt (siehe track_map.calculate_lap_fraction).
"""

from __future__ import annotations

# Kürzer schafft das Auto keine Runde (Vorprojekt: etwa 1,5 s). Schützt davor, dass eine Position,
# die genau an der Startlinie hin und her zittert, als Runde zählt.
MIN_LAP_SECONDS = 0.5


class LapTimer:
    """Misst die Rundenzeiten eines Autos. Ein LapTimer pro Auto."""

    def __init__(self):
        self.lap_start_seconds: float | None = None  # Zeitpunkt der letzten Überfahrt der Startlinie
        self.previous_lap_fraction: float | None = None  # Anteil der Runde im Bild davor
        self.last_lap_seconds: float | None = None  # letzte vollständige Runde, None vor der ersten
        self.best_lap_seconds: float | None = None  # beste Runde seit dem letzten reset()

    def reset(self) -> None:
        """Vergisst alle Zeiten, z. B. nach einem Modellwechsel oder einer neuen Strecke."""
        self.start_new_run()
        self.last_lap_seconds = None
        self.best_lap_seconds = None

    def start_new_run(self) -> None:
        """Neue Fahrt: Die Runde, in der das Auto gerade ist, zählt nicht. Die Zeiten bleiben."""
        self.lap_start_seconds = None
        self.previous_lap_fraction = None

    def update(self, time_seconds: float, lap_fraction: float | None) -> None:
        """Nimmt den Anteil der Runde aus einem Bild auf. None = Auto nicht erkannt."""
        if lap_fraction is None:
            self.start_new_run()  # Aussetzer: die laufende Runde zählt nicht
            return
        crossed_start = (
            self.previous_lap_fraction is not None and self.previous_lap_fraction - lap_fraction > 0.5
        )
        if crossed_start:
            if self.lap_start_seconds is None:
                self.lap_start_seconds = time_seconds  # erste Überfahrt: ab hier wird gemessen
            elif time_seconds - self.lap_start_seconds >= MIN_LAP_SECONDS:
                self.last_lap_seconds = time_seconds - self.lap_start_seconds
                if self.best_lap_seconds is None or self.last_lap_seconds < self.best_lap_seconds:
                    self.best_lap_seconds = self.last_lap_seconds
                self.lap_start_seconds = time_seconds
        self.previous_lap_fraction = lap_fraction
