"""Autos finden: farbiger Punkt, der nicht schon im Referenzbild war, dann Parallaxe korrigieren.

Übernommen aus experiments/car_diff_tracking/track_blue_dot.py (DiffTracker, find_blue_dot) und
experiments/car_to_track/car_to_track.py (correct_parallax).

Jedes Auto hat einen Punkt in eigener Farbe: blau das Auto des Modells, pink das Player-Car, das ein
Besucher per Handregler fährt. Gesucht wird nur, was find_cars() in colors bekommt.

Ablauf pro Bild (find_cars):
  1. Das Bild wird mit dem Referenzbild verglichen -> Differenzmaske (alles, was neu ist).
     Das passiert einmal pro Bild, egal wie viele Autos gesucht werden.
  2. Pro Farbe werden im Originalbild die Pixel in ihrem HSV-Farbbereich gesucht. Farbe UND
     Differenzmaske = Pixel dieser Farbe, die nicht schon im Referenzbild waren. Der größte solche
     Fleck ist der Punkt auf dem Auto, sein Schwerpunkt ist die Position.
  3. Das Referenzbild wird langsam an das aktuelle Bild angeglichen, überall außer in einem
     Kreis um die letzte Position jedes Punkts. So verschwinden Schatten, Lichtänderungen
     und neue Gegenstände nach kurzer Zeit von selbst, die Autos brennen aber nicht ein.
  4. Der Punkt liegt höher als die Bahn und erscheint deshalb zum Bildrand hin nach außen
     verschoben. Die Position wird auf die Stelle der Bahn direkt darunter zurückgerechnet.

Der Standard für die HSV-Farbbereiche steht in config.py. Bei anderem Licht berechnet
calculate_dot_hsv_range() sie neu aus einem Klick auf den Punkt, das gilt bis zum Neustart.
"""

from __future__ import annotations

import cv2
import numpy as np

import config

MIN_DOT_AREA = 15  # px: Mindestanzahl Pixel der Punktfarbe, damit einzelne Rauschpixel nicht als Punkt zählen

# Kalibrieren per Klick: Im Umkreis des Klicks zählt alles zum Punkt, was grob blau bzw. grob
# pink ist. Die Bereiche (unten, oben) sind absichtlich weit, sie müssen bei jedem Licht passen.
CLICK_RADIUS_PX = 8  # der Punkt ist etwa 12 px breit, so darf der Klick etwas daneben liegen
ROUGH_HSV_RANGES = {
    "blue": ((85, 60, 20), (140, 255, 255)),
    # Pink endet bei H=179 (Maximum in OpenCV). Die rote Karosserie (H≈6) liegt damit außerhalb.
    "pink": ((145, 60, 40), (179, 255, 255)),
}
# Puffer um die gemessene Farbe, weil der Punkt nicht überall auf der Strecke gleich aussieht.
# Pink knapp: Der rote Lack direkt am Punkt ist nur wenig röter und dunkler, mit mehr Puffer würde er
# an den Punkt anwachsen und den Schwerpunkt verschieben (gemessen, siehe PINK_DOT_HSV_* in config.py).
HUE_TOLERANCES = {"blue": 10, "pink": 3}
MIN_SATURATION_FACTOR = 0.6  # so viel der gemessenen Sättigung reicht noch
# Bei der Helligkeit mehr Puffer, Schatten ändern vor allem sie
MIN_VALUE_FACTORS = {"blue": 0.4, "pink": 0.7}


class DiffTracker:
    """Liefert die Differenzmaske: weiß = anders als das Referenzbild der leeren Strecke.

    Das Referenzbild wird über update_reference() laufend nachgeführt.
    """

    def __init__(
        self,
        threshold: int = 20,
        blur: int = 5,
        scale: float = 0.5,
        reference_alpha: float = 0.05,
        protect_radius: int = 70,
    ):
        self.threshold = threshold  # Mindestdifferenz (0-255) für "anders als Referenz"
        self.blur = blur | 1  # Gauß-Kernel, bezogen aufs verkleinerte Bild, muss ungerade sein
        self.scale = scale  # Verarbeitung auf verkleinertem Bild -> deutlich schneller
        # Anpassungsrate des Referenzbilds pro Frame (0 = aus).
        # 0.05 ≈ 0.2 s Halbwertszeit bei 60 fps, 0.005 ≈ 2 s
        self.reference_alpha = reference_alpha
        # Schutzkreis ums Auto (px im Originalbild), muss das ganze Auto abdecken
        self.protect_radius = protect_radius
        # Farbbereich (unten, oben) pro Punkt, startet mit dem Standard und ändert sich nur beim Kalibrieren
        self.dot_hsv_ranges = {
            "blue": (config.BLUE_DOT_HSV_LOW, config.BLUE_DOT_HSV_HIGH),
            "pink": (config.PINK_DOT_HSV_LOW, config.PINK_DOT_HSV_HIGH),
        }
        self.reference: np.ndarray | None = None  # uint8, zum Vergleichen
        # float32-Kopie fürs Nachführen: kleine Änderungen (alpha * Differenz < 0.5)
        # würden in uint8 weggerundet und das Referenzbild würde sich nie bewegen
        self.reference_float: np.ndarray | None = None
        # Letzte bekannte Position pro Punktfarbe, z. B. {"blue": (640, 360)}
        self.last_centers: dict[str, tuple[int, int]] = {}
        self.current_frame: np.ndarray | None = None  # zuletzt vorverarbeiteter Frame
        self.kernel_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        self.kernel_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))

    def preprocess(self, frame: np.ndarray) -> np.ndarray:
        if self.scale != 1.0:
            frame = cv2.resize(
                frame, None, fx=self.scale, fy=self.scale, interpolation=cv2.INTER_AREA
            )
        # Leichtes Weichzeichnen unterdrückt Sensorrauschen und JPEG-Artefakte
        return cv2.GaussianBlur(frame, (self.blur, self.blur), 0)

    def set_reference(self, frames: list[np.ndarray]) -> None:
        """Referenzbild = Mittelwert über mehrere Frames (Rauschen mittelt sich heraus).

        Die Strecke muss dafür nicht leer sein: Was dabei im Bild war (Hand, stehendes Auto),
        wird durch update_reference() nach kurzer Zeit herausgerechnet. Ein Auto, das schon
        beim Start auf der Strecke steht, wird allerdings erst erkannt, sobald es losfährt.
        """
        self.reference_float = np.mean(
            [self.preprocess(frame).astype(np.float32) for frame in frames], axis=0
        ).astype(np.float32)
        self.reference = cv2.convertScaleAbs(self.reference_float)
        self.last_centers = {}

    def process(self, frame: np.ndarray) -> np.ndarray:
        """Gibt die Differenzmaske in Originalauflösung zurück."""
        assert self.reference is not None
        current_frame = self.current_frame = self.preprocess(frame)
        # Differenz pro Farbkanal, dann Maximum über die Kanäle:
        # so fällt das Auto auch auf, wenn es nur in einem Kanal vom Referenzbild abweicht
        difference = cv2.absdiff(current_frame, self.reference)
        max_difference = cv2.max(
            cv2.max(difference[:, :, 0], difference[:, :, 1]), difference[:, :, 2]
        )
        _, mask = cv2.threshold(max_difference, self.threshold, 255, cv2.THRESH_BINARY)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, self.kernel_open)  # einzelne Rauschpixel weg
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, self.kernel_close)  # Löcher im Auto schließen

        if self.scale != 1.0:
            mask = cv2.resize(
                mask, (frame.shape[1], frame.shape[0]), interpolation=cv2.INTER_NEAREST
            )
        return mask

    def update_reference(self, dot_centers: dict[str, tuple[int, int] | None]) -> None:
        """Referenzbild an den zuletzt mit process() verarbeiteten Frame angleichen.

        dot_centers: aktuelle Position pro Punktfarbe (Originalkoordinaten), None = nicht erkannt.
        Wird nach find_dot() aufgerufen, weil erst dann bekannt ist, wo die Autos sind.
        Die Schutzkreise liegen um die Punkte und nicht um die größten Differenzflächen,
        damit immer die Autos geschützt werden und nicht z.B. eine Hand.
        """
        for color, dot_center in dot_centers.items():
            if dot_center is not None:
                self.last_centers[color] = dot_center
        if self.reference_alpha <= 0 or self.current_frame is None:
            return
        # Referenz langsam an das aktuelle Bild angleichen (gleitender Mittelwert):
        #   ref = (1 - alpha) * ref + alpha * aktuelles Bild
        # Überall, außer in einem Kreis um die letzte Position jedes Autos. Wird ein Punkt gerade
        # nicht erkannt (z.B. Bewegungsunschärfe), bleibt sein Kreis an der letzten Position.
        update_mask = np.full(self.current_frame.shape[:2], 255, np.uint8)
        for last_center in self.last_centers.values():
            protected_center = (int(last_center[0] * self.scale), int(last_center[1] * self.scale))
            cv2.circle(update_mask, protected_center, int(self.protect_radius * self.scale), 0, -1)
        cv2.accumulateWeighted(
            self.current_frame, self.reference_float, self.reference_alpha, mask=update_mask
        )
        self.reference = cv2.convertScaleAbs(self.reference_float)

    def forget_reference_at(self, position: tuple[int, int]) -> None:
        """Macht das Referenzbild an dieser Stelle schwarz, dann gilt dort alles als neu.

        Nach dem Kalibrieren nötig: Solange der Punkt nicht erkannt war, gab es keinen Schutzkreis,
        und das stehende Auto ist ins Referenzbild eingebrannt. Ohne das Löschen würde es erst
        wieder erkannt, sobald es losfährt.
        """
        center = (int(position[0] * self.scale), int(position[1] * self.scale))
        radius = int(2 * CLICK_RADIUS_PX * self.scale)  # doppelt: der Klick kann am Rand des Punkts liegen
        cv2.circle(self.reference_float, center, radius, (0, 0, 0), -1)
        self.reference = cv2.convertScaleAbs(self.reference_float)


def calculate_dot_hsv_range(
    frame: np.ndarray, click_position: tuple[int, int], color: str
) -> tuple[tuple[int, int, int], tuple[int, int, int]] | None:
    """Berechnet den HSV-Bereich (unten, oben) des Punkts aus einem Klick darauf.

    color: "blue" oder "pink", welcher Punkt angeklickt wurde.
    Nimmt die Pixel rund um den Klick, die grob diese Farbe haben, davon den Median pro Kanal, und
    legt einen Puffer darum. Gibt None zurück, wenn die Farbe dort fehlt, z. B. bei einem Klick daneben.
    """
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    click_mask = np.zeros(frame.shape[:2], np.uint8)
    cv2.circle(click_mask, click_position, CLICK_RADIUS_PX, 255, -1)
    rough_hsv_low, rough_hsv_high = ROUGH_HSV_RANGES[color]
    rough_color_mask = cv2.inRange(hsv, rough_hsv_low, rough_hsv_high)
    dot_pixels = hsv[cv2.bitwise_and(rough_color_mask, click_mask) > 0]  # eine Zeile (H, S, V) pro Pixel
    if len(dot_pixels) < MIN_DOT_AREA:
        return None
    hue, saturation, value = np.median(dot_pixels, axis=0)
    hsv_low = (
        int(hue - HUE_TOLERANCES[color]),
        int(saturation * MIN_SATURATION_FACTOR),
        int(value * MIN_VALUE_FACTORS[color]),
    )
    # Nach oben sind S und V offen: kräftiger oder heller als gemessen ist immer noch der Punkt.
    # H geht in OpenCV nur bis 179.
    hsv_high = (min(int(hue + HUE_TOLERANCES[color]), 179), 255, 255)
    return hsv_low, hsv_high


def find_dot(
    hsv: np.ndarray,
    diff_mask: np.ndarray,
    hsv_low: tuple[int, int, int],
    hsv_high: tuple[int, int, int],
) -> tuple[int, int] | None:
    """Gibt den Mittelpunkt des Punkts in dieser Farbe in px zurück oder None.

    hsv:       Kamerabild in HSV und Originalauflösung. Nicht verkleinern, der Punkt ist nur wenige
               Pixel groß.
    diff_mask: Differenzmaske vom DiffTracker in derselben Auflösung
    hsv_low, hsv_high: Farbbereich des Punkts
    """
    color_mask = cv2.inRange(hsv, hsv_low, hsv_high)
    # Nur Pixel der Farbe, die nicht schon im Referenzbild waren (z.B. blaue Dinge neben der Strecke)
    color_mask = cv2.bitwise_and(color_mask, diff_mask)  # Masken nur 0/255, Bit-UND = Pixel-UND

    # Zusammenhängende Flecken mit Pixelanzahl und Schwerpunkt. Label 0 ist der Hintergrund.
    label_count, _, stats, centroids = cv2.connectedComponentsWithStats(color_mask)
    if label_count < 2:
        return None
    largest_label = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))  # größter Fleck ohne Hintergrund, 1 + gleicht [1:] aus
    if stats[largest_label, cv2.CC_STAT_AREA] < MIN_DOT_AREA:  # zu klein: nur Rauschen
        return None
    center_x, center_y = centroids[largest_label]
    return int(round(center_x)), int(round(center_y))


def correct_parallax(
    position: tuple[int, int], frame_shape: tuple[int, ...]
) -> tuple[int, int]:
    """Rechnet die Position des Punkts auf die Stelle der Bahn direkt darunter zurück.

    Der Punkt erscheint um den Faktor H / (H - h) weiter von der Bildmitte entfernt als die
    Bahn unter ihm (H = Kamerahöhe, h = Punkthöhe über der Bahn, beide aus config), also wird er
    um (H - h) / H zur Bildmitte hin gezogen.
    Annahme: Die Kamera schaut senkrecht nach unten (Bildmitte = Stelle unter der Kamera).
    """
    camera_height_cm = config.CAMERA_HEIGHT_ABOVE_TRACK_CM
    scale = (camera_height_cm - config.DOT_HEIGHT_ABOVE_TRACK_CM) / camera_height_cm
    center_x, center_y = frame_shape[1] / 2, frame_shape[0] / 2
    return (
        round(center_x + (position[0] - center_x) * scale),
        round(center_y + (position[1] - center_y) * scale),
    )


def find_cars(
    tracker: DiffTracker, frame: np.ndarray, colors: list[str]
) -> dict[str, tuple[int, int] | None]:
    """Gibt pro Punktfarbe die Stelle der Bahn unter dem Punkt in px zurück, None = nicht erkannt.

    colors: welche Punkte gesucht werden, z. B. ["blue"] oder ["blue", "pink"].
    """
    diff_mask = tracker.process(frame)  # einmal pro Bild, gilt für alle Autos
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)  # Bild von BGR in HSV umwandeln, auch nur einmal
    dot_centers = {}
    for color in colors:
        hsv_low, hsv_high = tracker.dot_hsv_ranges[color]
        dot_centers[color] = find_dot(hsv, diff_mask, hsv_low, hsv_high)
    tracker.update_reference(dot_centers)
    return {
        color: None if dot_center is None else correct_parallax(dot_center, frame.shape)
        for color, dot_center in dot_centers.items()
    }
