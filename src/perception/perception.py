"""Wahrnehmung: Strecke einrichten und pro Kamerabild einen Snapshot mit Position und Geschwindigkeit liefern.

Einrichten, einmal pro Aufbau (Ergebnis landet in track_map.json und wird beim Start geladen).
Beides ruft die Steuerung auf (control.py, Knopf Rescan in der GUI):
  detect_track(lane)   AprilTags erkennen -> tag_list und Anfang des Startteils. Das Auto steht.
  record_lap()         Das Auto fährt eine langsame Runde -> Polygon der Spur und Nullpunkt.
                       Liefert dabei pro Bild einen Snapshot, damit der Aufrufer mitschauen und
                       abbrechen kann.

Messen:
  generate_measurements()   Synchroner Generator: wartet auf das nächste Kamerabild, verarbeitet
                            es und liefert einen Snapshot (siehe snapshot.py) mit Bild, Position in
                            px und mm ab Start, Geschwindigkeit in mm/s und Abstand zur Spur in px.
                            Ohne eingerichtete Strecke gibt es nur die Position in px.

Player-Car (optional, Perception(track_player_car=True)): ein zweites Auto mit grünem Punkt, das ein
Besucher per Handregler fährt. Von ihm braucht es nur die Rundenzeiten, deshalb liefert der Snapshot
nur seine Position in px und den Anteil der Runde ab Start. Den Anteil gibt es aus dem Polygon der
Modellspur, eine zweite Spur muss nicht eingerichtet werden (siehe track_map.calculate_lap_fraction).
Kamera und Referenzbild teilen sich beide Autos, gesucht wird im selben Bild.

Die Geschwindigkeit ist übernommen aus experiments/car_to_track/car_speed.py. Sie wird über die
letzten SPEED_WINDOW_SECONDS gemittelt, weil schon wenige Pixel Jitter von Frame zu Frame große
Sprünge ergeben. Wird das Auto länger nicht erkannt, gibt es keine Geschwindigkeit statt einer
erfundenen.

Spur, Kamera und Auflösung stehen in config.py.
"""

from __future__ import annotations

import time
from collections import deque
from typing import Iterator

import numpy as np

import config
import track_parts
from perception import camera, car_tracker, track_detector, track_map
from perception.track_detector import TrackError
from snapshot import Snapshot

# s: über diese Zeit wird die Geschwindigkeit gemittelt. Der Wert hinkt etwa um die halbe
# Fensterlänge hinterher. Kleiner = schneller, aber unruhiger.
SPEED_WINDOW_SECONDS = 0.1
REFERENCE_FRAMES = 30  # aus so vielen Bildern wird das Referenzbild gemittelt
DETECT_FRAMES = 10  # über so viele Bilder werden die AprilTags gemittelt


def calculate_speed(
    position_samples: deque[tuple[float, float]], lane_length_mm: float
) -> float | None:
    """Geschwindigkeit in mm/s aus dem ältesten und dem neuesten (Zeit, Position in mm)-Paar."""
    if len(position_samples) < 2:
        return None
    oldest_time, oldest_position_mm = position_samples[0]
    newest_time, newest_position_mm = position_samples[-1]
    # Über die Startlinie hinweg ist z. B. 3990 mm -> 10 mm ein Schritt von +20 mm, nicht -3980 mm.
    # Kleine Rückwärtssprünge durch Jitter bleiben dabei klein negativ.
    half_lap_mm = lane_length_mm / 2
    distance_mm = (newest_position_mm - oldest_position_mm + half_lap_mm) % lane_length_mm - half_lap_mm
    return distance_mm / (newest_time - oldest_time)


class Perception:
    """Hält Kamera, Tracker und Strecke zwischen Einrichten und Fahren."""

    def __init__(self, track_player_car: bool = False):
        """track_player_car: zusätzlich das Player-Car (grüner Punkt) suchen, für seine Rundenzeiten."""
        # Punktfarben, die pro Bild gesucht werden: blau = Auto des Modells, grün = Player-Car
        self.dot_colors = ["blue", "green"] if track_player_car else ["blue"]
        device = config.CAMERA_DEVICE if config.CAMERA_DEVICE is not None else camera.find_brio()
        self.camera = camera.open_camera(
            device, config.CAMERA_WIDTH_PX, config.CAMERA_HEIGHT_PX, config.CAMERA_FPS
        )
        camera.lock_camera(self.camera, camera.DEFAULT_EXPOSURE)
        self.tracker = car_tracker.DiffTracker()
        self.tracker.set_reference(
            [camera.read_frame(self.camera) for _ in range(REFERENCE_FRAMES)]
        )
        self.track = track_map.load_track_map()  # None, solange keine Strecke eingerichtet ist
        # (tag_list, Spur, Anfang des Startteils in px) zwischen detect_track() und record_lap()
        self.detected_track: tuple[list, str, tuple[float, float]] | None = None

    def detect_track(self, lane: str) -> None:
        """Erkennt die Strecke an den AprilTags. Wirft TrackError, z. B. wenn ein Tag fehlt.

        lane: Spur, auf der das Auto fährt, in Fahrtrichtung gesehen: "links" oder "rechts".
        """
        frames = [camera.read_frame(self.camera) for _ in range(DETECT_FRAMES)]
        tag_list, start_point_px = track_detector.detect_track(frames)
        lane_length_mm = track_parts.calculate_lane_length(tag_list, lane)
        print(f"[strecke] tag_list = {tag_list}, Spur {lane}: {lane_length_mm:.0f} mm")
        self.detected_track = (tag_list, lane, start_point_px)

    def record_lap(self) -> Iterator[Snapshot]:
        """Nimmt eine Runde auf, bestimmt den Nullpunkt und speichert track_map.json.

        Das Auto muss dabei langsam fahren. Liefert pro Kamerabild einen Snapshot. Hört der Aufrufer
        vorher auf zu iterieren (Zeitlimit, Stopp), wird nichts gespeichert. Sobald die Runde
        geschlossen ist, endet der Generator, und die Strecke ist gespeichert.
        """
        if self.detected_track is None:
            raise TrackError("Erst detect_track() aufrufen.")
        tag_list, lane, start_point_px = self.detected_track
        polygon_points: list[tuple[int, int]] = []
        for snapshot in self.generate_measurements():
            lap_closed = snapshot.position_px is not None and track_map.add_lap_point(
                polygon_points, snapshot.position_px
            )
            yield snapshot
            if lap_closed:
                break
        polygon = np.array(polygon_points, dtype=np.int32)
        self.track = {
            "tag_list": tag_list,
            "lane": lane,
            "polygon": polygon,
            "start_progress": track_map.find_start_point(start_point_px, polygon),
        }
        track_map.save_track_map(self.track)
        self.detected_track = None

    def get_track_layout(self) -> tuple[list[str], str]:
        """Gibt (tag_list, Spur) der eingerichteten Strecke zurück."""
        if self.track is None:
            raise TrackError("Noch keine Strecke eingerichtet.")
        if self.track["lane"] != config.LANE:
            raise TrackError(
                f"Die Strecke wurde für Spur {self.track['lane']} eingerichtet, in config.py steht "
                f"Spur {config.LANE}. Strecke neu einrichten."
            )
        return self.track["tag_list"], self.track["lane"]

    def get_lane_polygon(self) -> np.ndarray | None:
        """Polygon der eingerichteten Spur in px. None ohne Strecke oder bei anderer Spur als in config.py."""
        track = self.track  # einmal lesen: record_lap() kann self.track währenddessen ersetzen
        if track is None or track["lane"] != config.LANE:
            return None
        return track["polygon"]

    def generate_measurements(self) -> Iterator[Snapshot]:
        """Liefert pro Kamerabild einen Snapshot mit Bild, Position und Geschwindigkeit.

        Die Strecke wird beim Start gelesen. Ohne passende Strecke sind position_mm,
        speed_mm_per_s und player_car_lap_fraction immer None. Endlos, der Aufrufer hört einfach auf zu iterieren.
        """
        polygon = self.get_lane_polygon()
        if polygon is not None:
            tag_list, lane = self.get_track_layout()
            lane_length_mm = track_parts.calculate_lane_length(tag_list, lane)
            start_progress = self.track["start_progress"]
        position_samples: deque[tuple[float, float]] = deque()  # (Zeit in s, Position in mm)
        while True:
            frame = camera.read_frame(self.camera)
            now = time.perf_counter()
            car_positions_px = car_tracker.find_cars(self.tracker, frame, self.dot_colors)
            position_px = car_positions_px["blue"]
            position_mm = None
            speed_mm_per_s = None
            distance_to_lane_px = None
            if position_px is not None and polygon is not None:
                position_mm = track_map.calculate_position_mm(
                    position_px, polygon, start_progress, lane_length_mm
                )
                distance_to_lane_px = track_map.calculate_distance_to_lane_px(position_px, polygon)
                position_samples.append((now, position_mm))
            # Nicht erkannte Frames fügen nichts hinzu. Alte Werte fallen nach SPEED_WINDOW_SECONDS
            # raus, bei einem längeren Aussetzer gibt es deshalb keine Geschwindigkeit.
            while position_samples and now - position_samples[0][0] > SPEED_WINDOW_SECONDS:
                position_samples.popleft()
            if position_mm is not None:
                speed_mm_per_s = calculate_speed(position_samples, lane_length_mm)
            # Player-Car: nur Position und Anteil der Runde, auf dem Polygon der Modellspur
            player_car_position_px = car_positions_px.get("green")  # None ohne Player-Car
            player_car_lap_fraction = None
            if player_car_position_px is not None and polygon is not None:
                player_car_lap_fraction = track_map.calculate_lap_fraction(
                    player_car_position_px, polygon, start_progress
                )
            yield Snapshot(
                frame,
                now,
                position_px,
                position_mm,
                speed_mm_per_s,
                distance_to_lane_px=distance_to_lane_px,
                player_car_position_px=player_car_position_px,
                player_car_lap_fraction=player_car_lap_fraction,
            )

    def calibrate_dot(self, frame: np.ndarray, click_position: tuple[int, int], color: str) -> bool:
        """Passt den Farbbereich eines Punkts an die angeklickte Stelle an. False, wenn die Farbe dort fehlt.

        color: "blue" oder "green". Der neue Bereich steht nur im Tracker. Nach einem Neustart gilt
        wieder der aus config.py.
        """
        hsv_range = car_tracker.calculate_dot_hsv_range(frame, click_position, color)
        if hsv_range is None:
            return False
        self.tracker.dot_hsv_ranges[color] = hsv_range
        print(f"[auto] Punkt {color} kalibriert: HSV {hsv_range[0]} bis {hsv_range[1]}")
        self.tracker.forget_reference_at(click_position)  # damit das Auto auch im Stand sofort erkannt wird
        return True

    def close(self) -> None:
        self.camera.release()
