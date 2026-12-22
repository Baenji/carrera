# Crash-Erkennung

- In der Simulation ist ein Crash eine Formel: zu schnell in der Kurve. Auf der echten Bahn fliegt das Auto einfach ab, und das muss im Kamerabild erkannt werden.
- Gebraucht wird das fürs [Training auf der echten Bahn](Training_echte_Bahn.md): Bei einem Crash gibt es eine Strafe, und die Episode endet. Beim normalen Fahren nimmt die Steuerung das Gas weg und fährt weiter, sobald das Auto wieder auf der Spur steht. Die [GUI](GUI.md) zeigt, wo der Crash war.
- Am wichtigsten ist ein genauer Crash-Zeitpunkt. Nur dann landet die Strafe auf der Aktion, die den Crash verursacht hat.
- Code: `src/crash_detection.py` (Klasse `CrashDetector`), aufgerufen in `control.py` in `publish()`, einmal pro Kamerabild.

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

### Wann geprüft wird

- Nur wenn das Modell fährt (Befehle `drive` und `battle`) oder eine Trainingsepisode läuft.
- Nicht beim Einrichten, beim Fahren zum Start, im Countdown eines Battles oder beim Zuschauen. Wird das Auto dort von Hand umgesetzt, ist das kein Fehler des Modells.
- Jeder neue Befehl und jede neue Trainingsepisode beginnt ohne Crash (`reset()`).

### Drei Regeln

![Die drei Regeln](img/crash_regeln.svg)

- Grau die Spur, orange das Auto. Bei not_detected ist es nicht mehr zu sehen.

| Regel | typischer Fall | Crash-Zeitpunkt |
| --- | --- | --- |
| not_detected | Auto abgeflogen, der blaue Punkt ist weg | letztes Bild mit erkanntem Auto |
| off_lane | Auto liegt neben der Spur | erstes Bild, in dem es zu weit weg ist |
| no_reaction | Auto hängt quer auf der Spur fest | erstes Bild, in dem es trotz Gas steht |

- Jede Regel liest nur Werte aus dem fertigen Snapshot. Kamera und Modell braucht die Crash-Erkennung nicht, sie lässt sich allein testen.
- Geprüft wird der Reihe nach, die erste Regel, die anschlägt, gibt den Grund vor. Danach prüft keine Regel mehr, bis `reset()` kommt.
- not_detected wartet 0,5 s, weil kurze Aussetzer des Trackings auch beim normalen Fahren vorkommen. „Nicht erkannt“ wird so nie zu einer falschen Position, sondern nach kurzer Zeit zu einem Crash.
- off_lane nutzt den Abstand zur Spur, also die Länge des Lots aufs Spur-Polygon (siehe [Spur](Perception_Spur.md#position-auf-der-spur)). 30 px, weil die andere Spur etwa 40 px entfernt ist.
- no_reaction ist der einzige Fall, in dem das Auto noch erkannt und auf der Spur ist. Die 0,5 s Wartezeit sind länger als Latenz (etwa 110 ms) plus Anfahren, sonst wäre jeder Start aus dem Stand ein Crash.

### Crash-Zeitpunkt

![Crash-Zeitpunkt am Beispiel not_detected](img/crash_zeitpunkt.svg)

- Beispiel not_detected: Die Regel schlägt nach 0,5 s ohne Auto an. Der Crash-Zeitpunkt ist das letzte Bild mit Auto, die Strafe im Training liegt noch 50 ms davor.
- Eine Regel schlägt erst nach ihrer Wartezeit an. Für die Strafe zählt aber, wann der Crash passiert ist.
- Jede Regel merkt sich deshalb das erste auffällige Bild und gibt dessen Zeit und Position weiter, nicht die des Bildes, in dem sie anschlägt.
- Die Aktion, die den Crash verursacht hat, liegt noch etwas davor. Diesen Rückblick zieht erst das Training ab, denn nur dort wird er gebraucht (siehe [Crash-Strafe zurückverlegen](Training_echte_Bahn.md#crash-strafe-zurückverlegen)).

### Crash im Snapshot

- `snapshot.crash` mit `time_seconds` (Crash-Zeitpunkt), `position_px` und `reason` (welche Regel).
- Bleibt in jedem folgenden Snapshot stehen, bis `reset()` kommt.
- Fahren: Die Steuerung nimmt das Gas weg, die Statusleiste nennt den Grund und sagt, was zu tun ist. Steht das Auto 1 s lang wieder auf der Spur, fährt es weiter, wie zwischen zwei Episoden beim Training. Nach no_reaction muss es dafür erst einmal von der Spur weg, weil es dort festhängt. Die Fahrt endet nur mit ■.
- Training: Strafe auf den Schritt vor dem Crash, Episode endet.
- GUI: großer roter Crash-Punkt an `position_px`.

### Stellschrauben

Alle in `src/crash_detection.py`, an der Bahn ausprobiert.

| Parameter | Standard | Wirkung |
| --- | --- | --- |
| `NOT_DETECTED_SECONDS` | 0,5 s | so lange darf das Auto unerkannt sein |
| `MAX_DISTANCE_TO_LANE_PX` | 30 px | größter Abstand zur Spur |
| `MIN_THROTTLE` | 25 | ab diesem Gas fährt das Auto sicher los |
| `MIN_SPEED_MM_PER_S` | 100 mm/s | langsamer gilt als stehend |
| `NO_REACTION_SECONDS` | 0,5 s | so lange darf das Auto trotz Gas stehen |

## Grenzen

- `MAX_DISTANCE_TO_LANE_PX` ist in Pixeln und passt nur zur aktuellen Auflösung und Kamerahöhe.
