# Streckenerkennung

- Erkennt beim Einrichten, welche Streckenteile in welcher Reihenfolge verbaut sind und wohin jede Kurve geht. Dafür klebt auf jedem Teil ein AprilTag.
- Ergebnis ist die `tag_list`, zum Beispiel `["1", "3", "R", "R", "L", ...]`, und der Anfang des Startteils in px. Mit der `tag_list` rechnet die Teiletabelle (`src/track_parts.py`) die Längen aus, der Anfang des Startteils wird zum Nullpunkt der Position (siehe [Spur und Geschwindigkeit](Perception_Spur.md)).
- Läuft einmal pro Aufbau, das Auto steht dabei. Danach steht das Ergebnis in `track_map.json`. Beim Messen kostet die Streckenerkennung deshalb keine Zeit.
- Teil der [Perception](Perception.md). Code: `src/perception/track_detector.py`, aufgerufen von `Perception.detect_track()` mit 10 Kamerabildern.

![Erkannte Strecke auf einem Foto der echten Bahn](img/streckenerkennung_ergebnis.jpg)
*Ergebnis auf einem Foto der echten Strecke. Grün: erkannte Reihenfolge. Magenta: Oberkante jedes Tags. Orange: berechnete Enden der Teile, an jeder Steckverbindung liegen zwei fast aufeinander. Beschriftung: Platz in der Runde und Eintrag der `tag_list`.*

## Der Weg zur Lösung

```mermaid
flowchart LR
    A["Vorprojekt: tag16h5,<br/>nächstes Tag<br/>nach Abstand"] -->|"⇒ Fehlerkennungen,<br/>parallele Abschnitte<br/>verwechselt"| B["tag36h11, Drehung<br/>des Tags zeigt<br/>Fahrtrichtung und<br/>Kurveninnenseite"]
    B -->|"⇒ nächstes Tag in<br/>Fahrtrichtung übersieht<br/>fehlende Tags"| C["Enden der Teile<br/>aneinanderhängen"]
    C -->|"⇒ einzelne Bilder<br/>flackern"| D["10 Bilder<br/>zusammenfassen<br/>und prüfen"]
```

---

## So funktioniert die Streckenerkennung

```mermaid
flowchart TD
    BILD(["10 Kamerabilder,<br/>das Auto steht"]) --> TE["<b>Tags erkennen</b><br/>ID, Mitte, Oberkante,<br/>Maßstab"]
    TE --> ZU["<b>Bilder zusammenfassen</b><br/>ein Tag zählt ab der<br/>Hälfte der Bilder"]
    ZU --> EN["<b>Enden berechnen</b><br/>wo jedes Teil<br/>anfängt und aufhört"]
    KR["<b>Klebe-Regeln</b><br/>Oberkante zeigt in<br/>Fahrtrichtung oder<br/>zur Kurvenmitte"] -.-> EN
    EN --> VK["<b>Verketten</b><br/>ab dem Start immer das Teil<br/>am Ausgang anhängen"]
    VK --> PR{"<b>Prüfen</b><br/>Runde<br/>vollständig?"}
    PR -->|"nein"| ERR["TrackError<br/>mit Teil und Lücke"]
    PR -->|"ja"| ER(["<b>Ergebnis</b><br/>tag_list,<br/>Anfang des Startteils"])

    classDef schritt fill:#cfe5f7,stroke:#0072b2,stroke-width:2px,color:#000
    classDef fehler fill:#fde2b0,stroke:#b36b00,stroke-width:2px,color:#000
    classDef ende fill:#dee2e6,stroke:#495057,stroke-width:2px,color:#000
    class TE,ZU,EN,KR,VK,PR schritt
    class ERR fehler
    class BILD,ER ende
```

### Klebe-Regeln

- Die Tag-ID sagt nur den Typ eines Teils. Was die Streckenerkennung sonst braucht, steckt in der Drehung des Tags. Deshalb klebt jedes Tag nach einer festen Regel:

| Teil | Tag-ID | Oberkante des Tags zeigt |
| --- | --- | --- |
| Start (mit Stromanschluss, genau einmal pro Strecke) | 0 | in Fahrtrichtung |
| kurze, mittlere, lange Gerade | 1, 2, 3 | in Fahrtrichtung, verkehrt herum stört aber nicht |
| Kurve | 4 | zum Kurvenmittelpunkt |

- Das Start-Tag gibt so die Fahrtrichtung vor. Das Vorprojekt brauchte dafür einen gelben Punkt neben dem Start, der über die Farbe erkannt werden musste.
- Aus der Lage der Kurvenmitte folgt, ob eine Kurve links oder rechts herum geht. Dasselbe Kurventeil kann je nach Einbau beides sein, deshalb haben alle Kurven dieselbe ID.
- Die Tags kleben mittig auf dem Teil, zwischen den Spuren. Sie sind 33 mm groß, inklusive weißem Rand. Die Druckvorlage liegt im Branch `ak` (`Documentation/generate_apriltags_pdf.py`).

### Tags erkennen

- Erkannt wird mit `pupil_apriltags`, Familie tag36h11. Es zählen nur Tags, die ohne Bitfehler gelesen wurden und eine bekannte ID haben (0 bis 4). Bei tag36h11 sind Fehlerkennungen damit praktisch ausgeschlossen. Das Vorprojekt nutzte tag16h5 und hatte Fehlerkennungen in der Holzmaserung.
- Pro Tag wird festgehalten:
  - die ID, also der Typ,
  - die Mitte in px,
  - die Richtung der Oberkante. Die Bibliothek liefert die vier Ecken immer in derselben Reihenfolge, daraus ist klar, wo oben ist,
  - der Maßstab in px pro mm, aus der Größe des schwarzen Quadrats (26,4 mm). Jedes Tag hat seinen eigenen Maßstab, so stört es kaum, dass Teile am Bildrand kleiner erscheinen.
- Danach wird der Detector so vorbereitet, dass sein Löschen nicht abstürzt. Ein Fehler in `pupil_apriltags` hat unter Linux sonst das Programm beendet.

### Bilder zusammenfassen

- Gesucht wird in 10 Bildern. Ein Tag zählt, wenn es in mindestens der Hälfte davon an derselben Stelle gefunden wurde. Mitte und Richtung werden über diese Bilder gemittelt.
- So stört es nicht, wenn ein Tag in einzelnen Bildern flackert oder kurz von einer Hand verdeckt ist.

### Enden berechnen

- Gerade: Die Enden liegen eine halbe Teillänge vor und hinter dem Tag, entlang der Oberkante.
- Kurve: Die Oberkante zeigt zum Kurvenmittelpunkt. Er liegt 172,5 mm vom Tag entfernt, genau zwischen innerer (144 mm) und äußerer Spur (201 mm), weil das Tag zwischen den Spuren klebt. Das Tag sitzt in der Mitte des Viertelkreises, die Enden liegen 45° davor und dahinter.
- Gerechnet wird in px, mit dem Maßstab des jeweiligen Tags.

### Verketten

- Begonnen wird am vorderen Ende des Startteils, dort, wohin die Oberkante zeigt.
- Unter allen noch freien Teilen wird das Ende gesucht, das dem aktuellen Ausgang am nächsten liegt. Dieses Teil kommt als nächstes. Sein anderes Ende ist der neue Ausgang.
- Kurvenrichtung: Liegt der Kurvenmittelpunkt rechts der Fahrtrichtung, ist es eine Rechtskurve, sonst eine Linkskurve. Die Fahrtrichtung durch die Kurve ergibt sich daraus, an welchem Ende das Auto hineinfährt.
- Bei Geraden ist egal, welches Ende zuerst kommt. Eine verkehrt herum eingebaute Gerade wird deshalb trotzdem richtig erkannt.
- Fertig ist die Runde, wenn das nächstgelegene Ende das hintere Ende des Startteils ist.
- Warum Enden und nicht einfach das nächste Tag? Getestet auf 300 zufälligen, gültigen Strecken mit leicht schief geklebten Tags:

| Verfahren | Reihenfolge richtig | ein Tag fehlt |
| --- | --- | --- |
| Vorprojekt: nächstes Tag nach Abstand | 260 von 300 | wird nicht bemerkt |
| nächstes Tag in Fahrtrichtung | 299 von 300 | meist nicht bemerkt |
| Enden aneinanderhängen | 300 von 300 | wird immer gemeldet |

- Benachbarte Teile stoßen auf wenige mm genau aneinander. Teile auf einem parallelen Abschnitt liegen dagegen mindestens eine Schienenbreite entfernt. Deshalb kann das Verfahren sie nicht verwechseln.

### Prüfen

| Fall | Folge |
| --- | --- |
| nicht genau ein Start-Tag | Fehler, Einrichten bricht ab |
| das nächste Ende liegt weiter als 80 mm weg | Fehler mit dem Teil davor: „Fehlt dort ein Tag?“ |
| die Kette kommt nicht zum Start zurück | Fehler: „Die Runde schließt nicht“ |
| Tags bleiben übrig | Warnung, zum Beispiel ein loses Teil im Bild |
| Rechtskurven minus Linkskurven ist nicht 4 oder −4 | Warnung, vermutlich ist ein Kurven-Tag verdreht. Eine geschlossene Runde aus 90°-Kurven dreht sich genau einmal |
| weniger als 3 px pro Zelle eines Tags | Warnung, die Auflösung reicht kaum |

- Die 80 mm sind größer als die Ungenauigkeit durch schief geklebte Tags und Perspektive, aber kleiner als die kürzeste Gerade (114 mm). Fehlt ein Teil, ist die Lücke also immer zu groß, und das fällt auf.
- Ein Fehler bricht das Einrichten ab. Eine falsche `tag_list` würde dagegen still alle Positionen und Distanzen verfälschen.

### Ergebnis

- `tag_list`: die Teile als Text in Fahrtrichtung. Der Start steht als `"1"` an erster Stelle, weil er so lang ist wie eine kurze Gerade. Kurven stehen als `"L"` oder `"R"`.
- Anfang des Startteils in px: das hintere Ende des Startteils, dort beginnt die `tag_list`. `track_map.py` projiziert ihn auf das Polygon der Spur, das ist der Nullpunkt der Position.
- Beides kommt zusammen mit Spur, Polygon und Nullpunkt in `track_map.json`.

### Stellschrauben

| Parameter | Standard | Wirkung |
| --- | --- | --- |
| `PARTS` | Start 114 mm, Geraden 114, 171, 342 mm, Kurve | welche Tag-ID welches Teil ist und wie lang es ist |
| `CURVE_RADIUS_MM` | 172,5 mm | Abstand vom Kurven-Tag zum Kurvenmittelpunkt |
| `TAG_BLACK_MM` | 26,4 mm | Kante des schwarzen Quadrats, daraus der Maßstab |
| `MAX_GAP_MM` | 80 mm | so weit dürfen zwei Enden auseinanderliegen |
| `DETECT_FRAMES` (perception.py) | 10 | über so viele Bilder wird gemittelt |
| Auflösung (config.py) | 1280 × 720 | dieselben Pixel wie das Polygon der Spur |

## Grenzen und offene Punkte

- Die Auflösung ist knapp. Bei 1280 × 720 hat eine Zelle eines Tags etwa 2,2 px, unter etwa 3 px wird die Erkennung unzuverlässig. Auf dem Foto der echten Strecke wurden in dieser Auflösung trotzdem alle 16 Tags gefunden, viel Reserve gibt es aber nicht. Schlägt das Einrichten fehl, hilft mehr Licht. Sonst müssten die Tags in höherer Auflösung erkannt und ihre Koordinaten umgerechnet werden.
- Die Teillängen stehen auch in der Teiletabelle (`src/track_parts.py`) und werden von Hand gleich gehalten.
- Ein falsch geklebtes Tag führt zu einer falschen Kurvenrichtung. Gewarnt wird nur, wenn dadurch die Summe der Kurven nicht mehr aufgeht.
- Bekannt sind nur 90°-Kurven mit einem Radius und drei Geraden, keine Kreuzungen. Ein neues Teil braucht eine freie ID (5 bis 7) und Einträge hier, in der Teiletabelle und in der Simulation.
- Wird die Kamera bewegt, stimmen die Pixel nicht mehr, und die Strecke muss neu eingerichtet werden.
- Zum Prüfen der Klebung auf einem 4K-Foto gibt es weiterhin das Experiment `experiments/track_detection/track_from_tags.py`. Es zeichnet ein Ergebnisbild, liefert aber noch das alte Zahlenformat.
