"""AprilTags (tag36h11) als PDF für DYMO-Etiketten 36 x 89 mm, zwei Tags pro Etikett.

Jede Seite des PDFs ist genau ein Etikett (36 mm breit, 89 mm lang). Jedes Tag ist inkl. weißem
Rand 33 x 33 mm groß, wie die Tags auf der Strecke: 10 x 10 Zellen à 3,3 mm, davon 1 Zelle weißer
Rand und 1 Zelle schwarzer Rand. Die Zellen sind Vektorflächen und werden beim Druck scharf.

Ausrichtung: Beide Tags zeigen mit ihrer Oberkante zur Mitte des Etiketts, dort steht für jedes Tag
ein Pfeil auf seine Oberkante und die ID. Die Oberkante ist dieselbe wie bei den offiziellen
Tag-Bildern (AprilRobotics/apriltag-imgs), pupil_apriltags liefert sie zwischen corners[3] und
corners[2]. Klebe-Regeln: Start und Geraden mit der Oberkante in Fahrtrichtung, Kurven mit der
Oberkante zum Kurvenmittelpunkt.

Drucken: PDF öffnen, Drucker DYMO LabelWriter, Papier "99012 Large Address" (36 x 89 mm),
Skalierung 100 % / "Tatsächliche Größe". Kontrolle: Das schwarze Quadrat muss 26,4 mm messen.

Aufruf:  python experiments/apriltags/generate_dymo_labels.py [ausgabe.pdf]
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

# Tag-ID -> Stückzahl. Je zwei Tags kommen auf ein Etikett, in dieser Reihenfolge.
TAG_QUANTITIES = {0: 1, 1: 1, 3: 6, 4: 8}
OUTPUT_FILE = Path(__file__).with_name("apriltags_dymo_36x89.pdf")

LABEL_WIDTH_MM = 36.0
LABEL_HEIGHT_MM = 89.0
TAG_SIZE_MM = 33.0  # inkl. weißem Rand, passt zwischen die Spurkontakte
TAG_CELLS = 10  # Zellen über die ganze Breite, inkl. weißem Rand
TAG_LEFT_MM = (LABEL_WIDTH_MM - TAG_SIZE_MM) / 2
UPPER_TAG_TOP_MM = 3.0  # oberes Tag: 3 bis 36 mm
LOWER_TAG_TOP_MM = LABEL_HEIGHT_MM - 3.0 - TAG_SIZE_MM  # unteres Tag: 53 bis 86 mm
POINTS_PER_MM = 72.0 / 25.4


def create_tag_cells(tag_id: int) -> np.ndarray:
    """10x10-Matrix in offizieller Ausrichtung (Oberkante oben), True = schwarz."""
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)
    marker = cv2.aruco.generateImageMarker(dictionary, tag_id, TAG_CELLS - 2, borderBits=1)
    marker = np.rot90(marker, 2)  # OpenCV zeichnet 180° gedreht gegenüber den offiziellen Bildern
    cells = np.zeros((TAG_CELLS, TAG_CELLS), bool)
    cells[1:-1, 1:-1] = marker < 128
    return cells


def encode_pdf_text(text: str) -> bytes:
    encoded = bytearray()
    for byte in text.encode("cp1252"):
        if byte in b"\\()":
            encoded += b"\\" + bytes([byte])
        elif byte >= 128:
            encoded += b"\\%03o" % byte
        else:
            encoded.append(byte)
    return bytes(encoded)


class LabelPage:
    """Zeichenbefehle für eine PDF-Seite, Maße in mm, Ursprung oben links."""

    def __init__(self):
        self.commands: list[bytes] = []

    def to_pdf_point(self, x_mm: float, y_mm: float) -> str:
        return f"{x_mm * POINTS_PER_MM:.3f} {(LABEL_HEIGHT_MM - y_mm) * POINTS_PER_MM:.3f}"

    def fill_rectangles(self, rectangles: list[tuple[float, float, float, float]]) -> None:
        """Alle Rechtecke (x, y, Breite, Höhe) in einem Pfad schwarz füllen, ohne Haarlinien dazwischen."""
        parts = []
        for x_mm, y_mm, width_mm, height_mm in rectangles:
            parts.append(
                f"{self.to_pdf_point(x_mm, y_mm + height_mm)} "
                f"{width_mm * POINTS_PER_MM:.3f} {height_mm * POINTS_PER_MM:.3f} re"
            )
        self.commands.append(("0 g " + " ".join(parts) + " f").encode())

    def stroke_dashed_square(self, x_mm: float, y_mm: float, size_mm: float) -> None:
        self.commands.append(
            f"0 G 0.3 w [1.5 1.5] 0 d {self.to_pdf_point(x_mm, y_mm + size_mm)} "
            f"{size_mm * POINTS_PER_MM:.3f} {size_mm * POINTS_PER_MM:.3f} re S [] 0 d".encode()
        )

    def fill_triangle(self, corners_mm: list[tuple[float, float]]) -> None:
        points = [self.to_pdf_point(x_mm, y_mm) for x_mm, y_mm in corners_mm]
        self.commands.append(f"0 g {points[0]} m {points[1]} l {points[2]} l h f".encode())

    def write_text(self, x_mm: float, y_mm: float, text: str, size_pt: float, bold: bool = False) -> None:
        font = "F2" if bold else "F1"
        self.commands.append(
            f"BT /{font} {size_pt} Tf {self.to_pdf_point(x_mm, y_mm)} Td (".encode()
            + encode_pdf_text(text)
            + b") Tj ET"
        )

    def build_content(self) -> bytes:
        return b"\n".join(self.commands)


def draw_tag(page: LabelPage, tag_id: int, top_mm: float, top_edge_faces_down: bool) -> None:
    cells = create_tag_cells(tag_id)
    if top_edge_faces_down:
        cells = np.rot90(cells, 2)
    cell_mm = TAG_SIZE_MM / TAG_CELLS
    page.fill_rectangles(
        [
            (TAG_LEFT_MM + column * cell_mm, top_mm + row * cell_mm, cell_mm, cell_mm)
            for row in range(TAG_CELLS)
            for column in range(TAG_CELLS)
            if cells[row, column]
        ]
    )
    page.stroke_dashed_square(TAG_LEFT_MM, top_mm, TAG_SIZE_MM)  # Schnittlinie


def build_label(upper_tag_id: int, lower_tag_id: int | None) -> LabelPage:
    """Ein Etikett: oberes Tag mit Oberkante nach unten, unteres Tag mit Oberkante nach oben."""
    page = LabelPage()
    arrow_x_mm, text_x_mm = 9.0, 13.0
    upper_tag_bottom_mm = UPPER_TAG_TOP_MM + TAG_SIZE_MM

    draw_tag(page, upper_tag_id, UPPER_TAG_TOP_MM, top_edge_faces_down=True)
    tip_mm = upper_tag_bottom_mm + 1.5  # Pfeil nach oben, auf die Oberkante des oberen Tags
    page.fill_triangle([(arrow_x_mm - 2, tip_mm + 3.5), (arrow_x_mm + 2, tip_mm + 3.5), (arrow_x_mm, tip_mm)])
    page.write_text(text_x_mm, tip_mm + 3.2, f"ID {upper_tag_id} · Oberkante", 7, bold=True)

    if lower_tag_id is not None:
        draw_tag(page, lower_tag_id, LOWER_TAG_TOP_MM, top_edge_faces_down=False)
        tip_mm = LOWER_TAG_TOP_MM - 1.5  # Pfeil nach unten, auf die Oberkante des unteren Tags
        page.fill_triangle([(arrow_x_mm - 2, tip_mm - 3.5), (arrow_x_mm + 2, tip_mm - 3.5), (arrow_x_mm, tip_mm)])
        page.write_text(text_x_mm, tip_mm - 0.8, f"ID {lower_tag_id} · Oberkante", 7, bold=True)
    return page


def build_labels() -> list[LabelPage]:
    tag_ids = [tag_id for tag_id, quantity in TAG_QUANTITIES.items() for _ in range(quantity)]
    labels = []
    for index in range(0, len(tag_ids), 2):
        lower_tag_id = tag_ids[index + 1] if index + 1 < len(tag_ids) else None
        labels.append(build_label(tag_ids[index], lower_tag_id))
    return labels


def write_pdf(pages: list[LabelPage], path: Path) -> None:
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        None,  # Seitenliste, wird unten gefüllt
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        b"<< /Title (AprilTags tag36h11 DYMO 36x89) >>",
    ]
    page_object_numbers = []
    for page in pages:
        content = page.build_content()
        objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.3f %.3f] "
            b"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents %d 0 R >>"
            % (LABEL_WIDTH_MM * POINTS_PER_MM, LABEL_HEIGHT_MM * POINTS_PER_MM, len(objects))
        )
        page_object_numbers.append(len(objects))
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
        b" ".join(b"%d 0 R" % number for number in page_object_numbers),
        len(page_object_numbers),
    )
    output, offsets = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
    for number, pdf_object in enumerate(objects, 1):
        offsets.append(len(output))
        output += b"%d 0 obj\n" % number + pdf_object + b"\nendobj\n"
    xref_offset = len(output)
    output += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    output += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    output += b"trailer\n<< /Size %d /Root 1 0 R /Info 5 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref_offset,
    )
    path.write_bytes(output)


if __name__ == "__main__":
    output_path = Path(sys.argv[1]) if len(sys.argv) > 1 else OUTPUT_FILE
    labels = build_labels()
    write_pdf(labels, output_path)
    print(f"{sum(TAG_QUANTITIES.values())} Tags auf {len(labels)} Etiketten -> {output_path}")
