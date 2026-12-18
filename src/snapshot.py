"""Snapshot: alles, was zu einem Kamerabild gehört.

Pro Bild entsteht ein neuer Snapshot, und jede Station hängt ihren Teil an:
  perception/         Bild, Zeit, Position in px und mm, Geschwindigkeit, Abstand zur Spur,
                      optional Position und Rundenanteil des Player-Cars
  state.py            State für das Modell (nur beim Fahren)
  control.py          Aktion des Modells und Throttle
  crash_detection.py  Crash
Weil alles in einem Objekt steckt, gehören die Werte sicher zum selben Bild.

control.py legt den fertigen Snapshot für das Frontend ab. Danach wird er nicht mehr verändert,
sonst könnte das Frontend einen halb gefüllten Snapshot sehen.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:  # nur für den Typ, ein normaler Import wäre zirkulär
    from crash_detection import Crash


@dataclass
class Snapshot:
    # Von perception/
    frame: np.ndarray  # Kamerabild (BGR), wie von der Kamera geliefert
    time_seconds: float  # time.perf_counter() direkt nach dem Lesen des Bildes
    position_px: tuple[int, int] | None  # None = Auto nicht erkannt
    position_mm: float | None  # ab Anfang des Startteils, None ohne Auto oder ohne eingerichtete Strecke
    speed_mm_per_s: float | None  # None, solange es dafür zu wenige Positionen gibt
    distance_to_lane_px: float | None = None  # Lot aufs Spur-Polygon, None ohne Auto oder ohne Strecke
    # Player-Car (zweites Auto, per Handregler), nur mit Perception(track_player_car=True)
    player_car_position_px: tuple[int, int] | None = None  # None = nicht erkannt oder nicht gesucht
    # Anteil der Runde ab Start (0 bis 1) auf dem Polygon der Modellspur, None ohne Player-Car oder Strecke
    player_car_lap_fraction: float | None = None
    # Von state.py, nur beim Fahren
    state: np.ndarray | None = None  # None, wenn Position oder Geschwindigkeit fehlen
    # Von control.py
    action: float | None = None  # Aktion des Modells von -1 bis 1, nur beim Fahren
    throttle: int | None = None  # 0 bis 100, was an den Arduino ging
    # Von crash_detection.py
    crash: Crash | None = None  # None = kein Crash
