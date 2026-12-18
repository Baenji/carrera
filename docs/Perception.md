# Perception

- Die Perception macht aus jedem Kamerabild einen Snapshot: Bild, Zeit, Position des Autos in px und in mm ab Start, Geschwindigkeit und Abstand zur Spur.
- Wird das Auto nicht erkannt, sind Position und Geschwindigkeit `None`.
- Der Code liegt in `src/perception/`. Von außen wird nur die Klasse `Perception` in `perception.py` benutzt.

## Der Weg zur Lösung

```mermaid
flowchart LR
    A["vier Experiment-<br/>Skripte"] -->|"⇒ jedes mit eigener<br/>Kamera, eigenem Fenster,<br/>eigener Schleife"| B["fünf Module,<br/>eine Klasse<br/>Perception"]
    B -->|"⇒ Polygon beginnt,<br/>wo die Aufnahme<br/>zufällig startet"| C["Nullpunkt<br/>am Startteil"]
    C -->|"⇒ GUI braucht<br/>das Bild zur<br/>Messung"| D["Snapshot<br/>pro Bild"]
```

- Leitlinie beim Umbau: möglichst wenig neuer Code. Das Team kannte die Experimente schon, also wurde ihr Code übernommen. Neu ist nur, was zwischen den Experimenten fehlte.

---

## So funktioniert die Perception

```mermaid
flowchart TD
    subgraph EIN["Einrichten: einmal pro Aufbau"]
        direction TB
        SE["<b>Streckenerkennung</b><br/>AprilTags → tag_list,<br/>Anfang des Startteils<br/><i>track_detector.py</i>"]
        SA["<b>Spur aufnehmen und Nullpunkt</b><br/>eine langsame Runde → Polygon,<br/>Startteil aufs Polygon<br/><i>track_map.py</i>"]
        SE --> SA
    end
    SA --> FILE[("track_map.json<br/>tag_list, Spur,<br/>Polygon, Nullpunkt")]

    subgraph MESS["Messen: jedes Kamerabild"]
        direction TB
        KAM["<b>Kamera</b><br/>60 fps, feste Belichtung<br/><i>camera.py</i>"]
        AF["<b>Auto finden</b><br/>neu UND blau → px oder None<br/><i>car_tracker.py</i>"]
        PG["<b>Position und Geschwindigkeit</b><br/>Lot aufs Polygon → mm ab Start,<br/>Weg im Zeitfenster → mm/s<br/><i>track_map.py, perception.py</i>"]
        SN(["<b>Snapshot</b>"])
        KAM --> AF --> PG --> SN
    end

    KAM -.->|"10 Bilder"| SE
    AF -.->|"Positionen<br/>einer Runde"| SA
    FILE --> PG

    classDef einrichten fill:#fde2b0,stroke:#b36b00,stroke-width:2px,color:#000
    classDef messen fill:#cfe5f7,stroke:#0072b2,stroke-width:2px,color:#000
    classDef datei fill:#dee2e6,stroke:#495057,stroke-width:2px,color:#000
    class SE,SA einrichten
    class KAM,AF,PG messen
    class FILE,SN datei
```

- Zwei Wege
  - Einrichten: einmal pro Aufbau, das Auto fährt dabei eine langsame Runde.
  - Messen: für jedes Kamerabild, das ist der Echtzeitpfad.
- Die AprilTag-Erkennung läuft nur beim Einrichten und kostet beim Messen keine Zeit.

### Kamera

- Webcams regeln Helligkeit, Weißabgleich und Fokus ständig nach. Fährt ein dunkles Auto ins Bild, wird das ganze Bild heller, und jedes Pixel weicht vom Referenzbild des [Auto-Trackings](Perception_Auto_Tracking.md) ab.
  - Deshalb: 2 s einschwingen lassen, dann alles sperren.
- Belichtung fest und kurz (3,9 ms), damit der blaue Punkt bei voller Fahrt nicht verschmiert.
  - Das Bild wird dadurch dunkler. Farbbereich und Schwellwert des Trackings sind auf genau diese Belichtung eingestellt.
- 1280 × 720 bei 60 fps. Eine Auflösung für alles, damit Polygon und AprilTags dieselben Pixelkoordinaten haben.
- Was je Betriebssystem anders ist, steckt nur in `camera.py`. Auf dem Mac liefert OpenCV höchstens 30 fps und kann die Kamera nicht sperren, dort laufen die Bilder über PyAV und die Einstellungen über uvc-util.

### Auto finden

- Auf dem Auto klebt ein blauer Punkt. Gesucht wird, was neu (anders als die leere Strecke) und blau ist.
- Ergebnis: die Stelle der Bahn unter dem Punkt in px, oder `None`.
- Optional, mit `Perception(track_player_car=True)`: zusätzlich der pinke Punkt auf dem Player-Car, das ein Besucher per Handregler fährt. Gesucht wird im selben Kamerabild, Kamera und Referenzbild gibt es nur einmal.
- Details: [Auto-Tracking](Perception_Auto_Tracking.md)

### Streckenerkennung

- Auf jedem Streckenteil klebt ein AprilTag, die Tag-ID sagt den Typ (Start, Gerade, Kurve).
- Aus Lage und Drehung jedes Tags wird berechnet, wo sein Teil endet. Ab dem Start wird immer das Teil angehängt, das am Ausgang des vorherigen liegt.
- Ergebnis
  - `tag_list`: die Teile in Fahrtrichtung, z. B. `["1", "3", "R", "R", "L", ...]`
  - Anfang des Startteils in px, gebraucht für den Nullpunkt
- Details: [Streckenerkennung](../experiments/track_detection/README.md)

### Spur aufnehmen und Nullpunkt

- Das Auto fährt eine langsame Runde. Die Positionen kommen in Fahrtreihenfolge und sind damit direkt das Polygon der Spur.
- Das Polygon beginnt dort, wo die Aufnahme zufällig angefangen hat, die `tag_list` aber beim Start. Der Anfang des Startteils wird deshalb aufs Polygon projiziert, das ist der Nullpunkt.
- Gespeichert in `track_map.json` und beim nächsten Start geladen. Die Datei gilt nur für diesen Kameraaufbau.
- Details: [Spur und Geschwindigkeit](Perception_Spur.md)

### Position und Geschwindigkeit

- Position: die Stelle auf dem Polygon, die dem Auto am nächsten ist, als Anteil der Runde ab dem Nullpunkt, mal Spurlänge = mm ab Start.
  - Die Spurlänge kommt aus der `tag_list` und den gemessenen Teilemaßen (`track_parts.py`).
- Geschwindigkeit: Weg in den letzten 0,1 s geteilt durch die Zeit.
- Abstand zur Spur: Länge des Lots aufs Polygon, für die [Crash-Erkennung](Crash_Erkennung.md).
- Player-Car: nur der Anteil der Runde ab Start, auf dem Polygon der Modellspur. Mehr braucht es für seine Rundenzeiten nicht.
- Details: [Spur und Geschwindigkeit](Perception_Spur.md)

### Snapshot

- `Perception` hält Kamera, Tracker und Strecke zwischen Einrichten und Messen. Steuerung und State sehen nur diese Klasse, Änderungen in den Untermodulen merken sie nicht.
- Einrichten: `detect_track(Spur)`, dann `record_lap()`. Auch `record_lap()` liefert pro Bild einen Snapshot, damit die GUI mitschauen und abbrechen kann.
- Messen: `generate_measurements()` ist ein synchroner Generator.
  - Pro Schritt: auf das nächste Bild warten, verarbeiten, Snapshot zurückgeben.
  - Kein eigener Thread, keine Warteschlange. Den Takt bestimmt der Aufrufer.
  - Ist der Aufrufer langsamer als die Kamera, werden alte Bilder verworfen. Er bekommt immer das neueste, es entsteht kein Stau.
- Die Perception füllt im Snapshot Bild, Zeit, Position und Geschwindigkeit. State, Steuerung und Crash-Erkennung hängen danach ihren Teil an, so gehören alle Werte sicher zum selben Bild.

### Stellschrauben

Alles, was pro Aufbau angepasst wird, steht in `src/config.py`.

| Parameter | Standard | Wirkung |
| --- | --- | --- |
| `LANE` | `"rechts"` | Spur, auf der das Auto fährt. Nach einer Änderung neu einrichten |
| `CAMERA_WIDTH_PX`, `CAMERA_HEIGHT_PX`, `CAMERA_FPS` | 1280 × 720, 60 fps | Nach einer Änderung neu einrichten |
| `DEFAULT_EXPOSURE` (in `camera.py`) | 3,9 ms | kürzer: weniger Unschärfe, aber dunkleres Bild |
| `DETECT_FRAMES` (in `perception.py`) | 10 | über so viele Bilder werden die AprilTags gemittelt |
