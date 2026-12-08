# Crash-Erkennung

- In der Simulation ist ein Crash eine Formel: zu schnell in der Kurve. Auf der echten Bahn fliegt das Auto einfach ab, und wir müssen das im Kamerabild erkennen.
- Gebraucht wird das fürs [Training auf der echten Bahn](Training_echte_Bahn.md): Das Env vergibt bei einem Crash die Strafe und beendet die Episode. Beim normalen Fahren hält die Steuerung nach einem Crash an, und die [GUI](GUI.md) zeigt, wo er war.
- Am wichtigsten ist ein genauer Crash-Zeitpunkt. Nur dann landet die Strafe beim Training auf der Aktion, die den Crash verursacht hat.
- Der Code steht in `src/crash_detection.py` (Klasse `CrashDetector`). Aufgerufen wird er in `src/control.py` in `publish()`, einmal pro Kamerabild.

<!-- Screenshot der GUI mit Crash-Punkt hier einfügen -->

## Der Weg zur Lösung

```mermaid
flowchart LR
    A["drei Regeln,<br/>Crash nur als<br/>Statuswert anzeigen"] -->|"⇒ nicht zu sehen,<br/>wo der Crash<br/>verortet wird"| B["Crash-Punkt zeichnen,<br/>Fahrt anhalten"]
    B -->|"⇒ die Aktion, die den<br/>Crash verursacht hat,<br/>liegt noch früher"| C["Rückblick<br/>pro Regel"]
    C -->|"⇒ Umsetzen von Hand<br/>oder Einrichten zählt<br/>als Crash"| D["nur prüfen,<br/>wenn das Modell fährt"]
    D -->|"⇒ den Rückblick<br/>braucht nur<br/>das Training"| E["Rückblick<br/>ins Training<br/>verlegen"]
```

---

## So funktioniert die Crash-Erkennung

```mermaid
flowchart TD
    S(["fertiger Snapshot<br/>Position, Abstand zur Spur,<br/>Geschwindigkeit, Throttle"]) --> W{"<b>Wann geprüft wird</b><br/>fährt das Modell?"}
    W -->|"nein"| K["alter Crash<br/>bleibt stehen"]
    W -->|"ja"| R["<b>Drei Regeln</b><br/>not_detected, off_lane,<br/>no_reaction"]
    R -->|"keine schlägt an"| N(["kein Crash"])
    R -->|"eine schlägt an"| Z["<b>Crash-Zeitpunkt</b><br/>erstes auffälliges Bild"]
    Z --> C["<b>Crash im Snapshot</b><br/>Zeit, Position, Grund"]

    classDef schritt fill:#cfe5f7,stroke:#0072b2,stroke-width:2px,color:#000
    classDef crash fill:#fde2b0,stroke:#b36b00,stroke-width:2px,color:#000
    classDef ende fill:#dee2e6,stroke:#495057,stroke-width:2px,color:#000
    class W,R schritt
    class Z,C crash
    class S,K,N ende
```

### Drei Regeln

- Jede Regel liest nur Werte aus dem fertigen Snapshot. Die Crash-Erkennung braucht deshalb weder Kamera noch Modell und lässt sich allein testen.
- Die Regeln werden der Reihe nach geprüft, die erste, die anschlägt, gibt den Grund vor.
- Ist ein Crash erkannt, prüft keine Regel mehr, bis `reset()` kommt. Mehr als ein Crash pro Episode wird nicht gebraucht.

| Regel | schlägt an, wenn | typischer Fall | Crash erkannt |
| --- | --- | --- | --- |
| not_detected | das Auto länger als 0,5 s nicht erkannt ist | Auto abgeflogen, der blaue Punkt ist nicht mehr zu sehen | letztes Bild, in dem das Auto noch erkannt war |
| off_lane | das Auto zu weit von der Spur weg ist | Auto rutscht neben die Spur und bleibt dort liegen | erstes Bild, in dem es zu weit weg ist |
| no_reaction | das Gas reicht zum Fahren, aber das Auto länger als 0,5 s steht | Auto hängt quer auf der Spur fest | erstes Bild, in dem es trotz Gas steht |

- not_detected
  - Kurze Aussetzer des Trackings kommen auch beim normalen Fahren vor. Deshalb erst nach einer Wartezeit, die länger ist als diese Aussetzer.
  - So wird „Auto nicht erkannt“ nie zu einer falschen Position, sondern nach kurzer Zeit zu einem Crash.
- off_lane
  - Der Abstand zur Spur ist die Länge des Lots von der Position auf das Spur-Polygon. Ihn rechnet die Perception neu mit aus (`calculate_distance_to_lane_px` in `track_map.py`).
- no_reaction
  - Der einzige Fall, in dem das Auto noch auf der Spur und erkannt ist. Ohne diese Regel würde das Training ewig auf ein stehendes Auto Gas geben.
  - Die Wartezeit ist länger als die Latenz plus Anfahren, sonst wäre jeder Start aus dem Stand ein Crash.

### Crash-Zeitpunkt

- Jede Regel schlägt erst einige Zeit nach dem Crash an, not_detected und no_reaction zum Beispiel erst nach ihrer Wartezeit von 0,5 s.
- Für die Strafe zählt aber, wann der Crash passiert ist. Deshalb merkt sich jede Regel das erste auffällige Bild (siehe Tabelle oben) und gibt dessen Zeit und Position weiter, nicht die des Bildes, in dem sie anschlägt.
- Die Aktion, die den Crash verursacht hat, liegt noch etwas früher. Diesen Rückblick rechnet erst das Training dazu, denn nur dort wird er gebraucht, siehe [Training auf der echten Bahn](Training_echte_Bahn.md).

### Crash im Snapshot

- Der Crash kommt als `snapshot.crash` in den Snapshot, mit
  - `time_seconds`: Crash-Zeitpunkt, auf derselben Uhr wie die Snapshots,
  - `position_px`: Position des Autos in diesem Bild,
  - `reason`: welche Regel angeschlagen hat.
- Er steht in jedem folgenden Snapshot, bis `reset()` kommt.
- Was damit passiert:
  - Fahren (`drive`): Die Steuerung hält an, als hätte jemand ■ gedrückt, und die Statusleiste meldet den Grund.
  - Training: Das Env vergibt die Strafe auf den Schritt kurz vor dem Crash-Zeitpunkt und beendet die Episode.
  - GUI: großer roter Crash-Punkt an `position_px` und der Statuswert `crash`.

### Stellschrauben

Alle in `src/crash_detection.py`.

| Parameter | Standard | Wirkung |
| --- | --- | --- |
| `NOT_DETECTED_SECONDS` | 0,5 s | so lange darf das Auto unerkannt sein, länger als die üblichen Aussetzer des Trackings |
| `MAX_DISTANCE_TO_LANE_PX` | 30 px | größter Abstand zur Spur, die andere Spur ist bei 720p etwa 40 px entfernt |
| `MIN_THROTTLE` | 25 | ab diesem Gas fährt das Auto sicher los, darunter prüft no_reaction nicht |
| `MIN_SPEED_MM_PER_S` | 100 mm/s | langsamer gilt bei no_reaction als stehend |
| `NO_REACTION_SECONDS` | 0,5 s | so lange darf das Auto trotz Gas stehen |

## Grenzen und offene Punkte

- `MAX_DISTANCE_TO_LANE_PX` ist in Pixeln und passt nur zur aktuellen Auflösung und Kamerahöhe.