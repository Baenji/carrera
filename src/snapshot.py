"""Snapshot: alles, was zu einem Kamerabild gehört.

Pro Bild entsteht ein neuer Snapshot, und jede Station hängt ihren Teil an:
  perception/  Bild, Zeit, Position in px und mm, Geschwindigkeit
  state.py     State für das Modell (nur beim Fahren)
  control.py   Aktion des Modells und Throttle
Weil alles in einem Objekt steckt, gehören die Werte sicher zum selben Bild.

control.py legt den fertigen Snapshot für das Frontend ab. Danach wird er nicht mehr verändert,
sonst könnte das Frontend einen halb gefüllten Snapshot sehen.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Snapshot:
    # Von perception/
    frame: np.ndarray  # Kamerabild (BGR), wie von der Kamera geliefert
    time_seconds: float  # time.perf_counter() direkt nach dem Lesen des Bildes
    position_px: tuple[int, int] | None  # None = Auto nicht erkannt
    position_mm: float | None  # ab Anfang des Startteils, None ohne Auto oder ohne eingerichtete Strecke
    speed_mm_per_s: float | None  # None, solange es dafür zu wenige Positionen gibt
    # Von state.py, nur beim Fahren
    state: np.ndarray | None = None  # None, wenn Position oder Geschwindigkeit fehlen
    # Von control.py
    action: float | None = None  # Aktion des Modells von -1 bis 1, nur beim Fahren
    throttle: int | None = None  # 0 bis 100, was an den Arduino ging
