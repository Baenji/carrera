# Spur und Geschwindigkeit

- Macht aus der Position des Autos in px eine Position auf der Spur in mm ab Start und eine Geschwindigkeit in mm/s.
- Für das Player-Car, falls es mitgetrackt wird, nur den Anteil der Runde ab Start, für seine Rundenzeiten.
- Grundlage ist das Polygon der Spur. Es wird beim Einrichten aus einer gefahrenen Runde aufgenommen.
- Teil der [Perception](Perception.md). Code: `src/perception/track_map.py` (Polygon, Nullpunkt, Position), `calculate_speed()` in `perception.py`, Teilemaße in `src/track_parts.py`.

## Der Weg zur Lösung

```mermaid
flowchart LR
    V["Vorprojekt:<br/>Polygon durch die<br/>AprilTag-Mittelpunkte"] -->|"⇒ schneidet<br/>Kurven ab"| A["gefahrene Runde<br/>als Polygon"]
    A -->|"⇒ am Bildrand und<br/>in Innenkurven<br/>neben der Spur"| B["Parallaxe korrigieren,<br/>Punkt über<br/>den Leitkiel"]
    B -->|"⇒ wie weit ist<br/>das Auto?"| C["Lot aufs Polygon<br/>→ Fortschritt"]
    C -->|"⇒ Pixel haben<br/>keinen Maßstab"| D["Spurlänge aus<br/>den Teilemaßen<br/>→ mm und mm/s"]
    D -->|"⇒ Polygon beginnt<br/>zufällig, tag_list<br/>beim Start"| E["Nullpunkt<br/>am Startteil"]
```

---

## So funktioniert es

```mermaid
flowchart TD
    AT(["Auto-Tracking<br/>px oder None"])
    SE(["Streckenerkennung<br/>tag_list, Anfang<br/>des Startteils"])

    subgraph EIN["Einrichten: einmal pro Aufbau"]
        direction TB
        RA["<b>Runde aufnehmen</b><br/>Positionen in Fahrtrichtung<br/>→ Polygon"]
        NP["<b>Nullpunkt</b><br/>Anfang des Startteils<br/>aufs Polygon projizieren"]
        RA --> NP
    end
    NP --> FILE[("track_map.json<br/>tag_list, Spur,<br/>Polygon, Nullpunkt")]

    subgraph MESS["Messen: jedes Kamerabild"]
        direction TB
        LEN["<b>Spurlänge</b><br/>Teilemaße der tag_list"]
        POS["<b>Position auf der Spur</b><br/>Lot aufs Polygon → Fortschritt<br/>→ mm ab Start"]
        GE["<b>Geschwindigkeit</b><br/>Weg in den letzten 0,1 s"]
        LEN --> POS --> GE
        PC["<b>Player-Car</b><br/>Lot aufs Polygon<br/>der Modellspur<br/>→ Anteil der Runde"]
    end

    AT -.->|"eine Runde"| RA
    SE -.-> NP
    AT --> POS
    FILE --> POS
    FILE -->|"tag_list, Spur"| LEN
    GE --> OUT(["mm ab Start, mm/s,<br/>Abstand zur Spur"])
    AT -->|"pinker Punkt"| PC
    FILE --> PC
    PC --> OUTP(["Anteil der Runde<br/>des Player-Cars"])

    classDef einrichten fill:#fde2b0,stroke:#b36b00,stroke-width:2px,color:#000
    classDef messen fill:#cfe5f7,stroke:#0072b2,stroke-width:2px,color:#000
    classDef extern fill:#dee2e6,stroke:#495057,stroke-width:2px,color:#000
    class RA,NP einrichten
    class LEN,POS,GE,PC messen
    class AT,SE,FILE,OUT,OUTP extern
```

![Polygon und Position im Kamerabild](img/spur_fortschritt.png)
*Aus dem Experiment. Grün: Polygon. Gelb: erster Punkt des Polygons. Magenta: Fußpunkt, also die Stelle auf dem Polygon, die dem Auto am nächsten ist.*

### Runde aufnehmen

- Das Auto fährt eine langsame Runde. Beim Einrichten über die GUI (Rescan) fährt es sie selbst.
- Die Positionen kommen in Fahrtreihenfolge. Gesammelt sind sie schon das fertige Polygon, sortieren muss man nichts.
- Ein neuer Punkt kommt erst ab 5 px Abstand zum letzten dazu.
  - Ein stehendes Auto erzeugt so keinen Punkthaufen.
  - Langsame Stellen bekommen nicht mehr Punkte als schnelle.
- Bilder ohne erkannten Punkt fallen weg. Das Polygon verbindet die Nachbarn dann mit einer geraden Linie.
- Die Runde ist zu, wenn das Auto wieder weniger als 30 px vom ersten Punkt entfernt ist und mindestens 100 Punkte da sind. Ohne die Mindestzahl wäre sie gleich nach dem Start zu.
- Langsam, weil bei voller Fahrt der Punkt verschmiert und das Heck in den Kurven ausschwenkt.

![Erste Runde mit Punktnummern](img/spur_erste_runde.png)
*Erste Runde, die Punkte in Fahrtrichtung durchnummeriert. Die gerade Kante bei 188 ist ein Aussetzer.*

Zwei Fehler haben das Polygon anfangs neben die Spur gelegt:

| Äußere Kurve am Bildrand | Innere Kurve |
|---|---|
| ![Äußere Kurve](img/spur_ecke_aussen.png) | ![Innere Kurve](img/spur_kurve_innen.png) |

- Links liegt das Polygon außen neben der Spur. Das ist die Parallaxe: Der Punkt klebt 2 cm über der Bahn. Korrigiert wird sie im [Auto-Tracking](Perception_Auto_Tracking.md#parallaxe-korrigieren).
- Rechts schneidet es die Kurve nach innen. Der Punkt klebte hinter dem Leitkiel, und das Heck fährt wie ein LKW-Anhänger einen engeren Bogen als der Kiel. Seit der Punkt über dem Kiel sitzt, folgt das Polygon der Spur.

### Position auf der Spur

- Die Position liegt fast nie genau auf dem Polygon, schon weil keine Runde genau wie die andere gefahren wird. Deshalb wird sie aufs Polygon projiziert.
- Gespeichert sind nur die Punkte. Je zwei benachbarte Punkte bilden einen Abschnitt, der letzte führt zurück zum ersten und schließt die Runde.
- Auf jeden Abschnitt wird das Lot gefällt. Der Fußpunkt ist die Stelle auf dem Abschnitt, die der Position am nächsten ist.
- Gewinner ist der Abschnitt mit dem kürzesten Abstand zwischen Position und Fußpunkt.

![Lot auf jeden Abschnitt](img/lot_alle_abschnitte.svg)

| Abschnitt | Anteil | begrenzt | Fußpunkt | Abstand |
|---|---|---|---|---|
| P0 → P1 | 1,14 | 1 | (8, 6) | 5 |
| P1 → P2 | 0,4 | 0,4 | (12, 6) | 3 |
| P2 → P3 | -0,3 | 0 | (18, 6) | 6,7 |

- Koordinaten wie im Kamerabild in px, y zeigt nach unten.
- Bei P0 → P1 träfe das Lot hinter P1 (Anteil über 1), bei P2 → P3 vor P2 (Anteil unter 0). Ihr Fußpunkt ist deshalb der Eckpunkt, die Verbindung zur Position steht schräg.
- NumPy rechnet Anteil, Fußpunkt und Abstand für alle Abschnitte auf einmal, ohne Schleife.
- Die Lage des Fußpunkts ist ein Anteil des Abschnitts (`fractions_along_segments`): 0 heißt am Anfang, 1 am Ende. Für den Gewinner P1 → P2:

![Anteil auf dem Abschnitt P1 → P2](img/anteil.svg)

```
Anteil = (w · v) / |v|²
```

- Herleitung: P1, Fußpunkt und Position bilden ein rechtwinkliges Dreieck mit w als Hypotenuse. Die Ankathete P1 → Fußpunkt ist |w| · cos θ. Den Winkel θ kennt der Code nicht, das Skalarprodukt liefert den Kosinus aber direkt aus den Koordinaten:

```
Ankathete = |w| · cos θ
          = |w| · |v| · cos θ / |v|
          = (w · v) / |v|
          = (wx · vx + wy · vy) / |v|
```

- Die letzte Zeile braucht nur Multiplikationen und eine Addition, keine Winkelfunktion. Noch einmal durch |v| geteilt wird aus der Ankathete (px) der Anteil.
- Fußpunkt = P1 + Anteil · v = (12, 6).
- Der Anteil wird auf 0 bis 1 begrenzt, damit der Fußpunkt auf dem Abschnitt bleibt. Sonst wäre jeder Abschnitt eine unendlich lange Gerade:

![Warum der Anteil begrenzt wird](img/begrenzen.svg)

- Blau ist der Abschnitt, auf dem das Auto fährt (Abstand 60). Dunkelgrau ist ein ferner Abschnitt v, gepunktet seine Verlängerung.
- w zeigt fast in dieselbe Richtung wie v. Sein Schatten auf der Verlängerung ist dreimal so lang wie v, also ist der Anteil 3.
- Ohne Begrenzung liegt der Fußpunkt dort (hohl), nur 30 vom Auto entfernt. Der ferne Abschnitt würde gegen den richtigen gewinnen.
- Mit Begrenzung wird 3 auf 1 gekürzt. Der Fußpunkt ist das Ende des fernen Abschnitts (voll), 202 weit weg, und der Abschnitt des Autos gewinnt.

![Fortschritt entlang des Polygons](img/fortschritt.svg)

- Weg s = Länge aller Abschnitte vor dem Gewinner + Anteil · Länge des Gewinners. Im Beispiel s = 10 + 0,4 · 10 = 14 (blau).
- Fortschritt = s / L, L ist die Länge der ganzen Runde (grau). Weil Längen addiert und keine Punkte gezählt werden, ist ein Prozent überall gleich viel Weg.
- Die Länge des Lots ist der Abstand zur Spur. Ihn nutzt die [Crash-Erkennung](Crash_Erkennung.md) (Regel off_lane).

### Nullpunkt

- Der Fortschritt zählt ab dem ersten Punkt des Polygons, also dort, wo die Aufnahme zufällig begonnen hat. Die `tag_list` zählt ab dem Start.
- Die Streckenerkennung liefert den Anfang des Startteils in px. Er wird wie eine Position des Autos aufs Polygon projiziert, sein Fortschritt ist der Nullpunkt.
- Berechnet einmal beim Einrichten, gespeichert in `track_map.json`.

![Nullpunkt](img/nullpunkt.svg)

- Hohl: Anfang des Startteils, gelb: sein Fußpunkt auf dem Polygon. Der blaue Weg vom ersten Punkt bis dorthin ist der Nullpunkt, als Anteil der Runde.

```
mm ab Start = (Fortschritt - Nullpunkt) mod 1 · Spurlänge
```

- mod 1: Liegt das Auto vor dem Nullpunkt, ist es am Ende der Runde. Beispiel: Nullpunkt 0,25, Auto bei Fortschritt 0,10. Dann ist -0,15 mod 1 = 0,85, das Auto ist kurz vor dem Ende der Runde.
- Wer den Nullpunkt braucht
  - State: auf welchem Teil der `tag_list` das Auto ist und wie viel von der Kurve noch fehlt
  - Steuerung: Rundenzeit ab der Startlinie, „Back to start“ fährt bis kurz vor den Start

### Spurlänge

- Pixel haben keinen festen Maßstab, wie viele mm ein Pixel ist, hängt an der Kamerahöhe. Die echte Spur ist aber aus Teilen mit gemessenen Maßen gebaut.
- Spurlänge = Summe der Teile der `tag_list` (`track_parts.py`).
- mm ab Start = Anteil der Runde ab dem Nullpunkt · Spurlänge. Rechnerisch ist das ein einziger Faktor für die ganze Runde: Spurlänge in mm geteilt durch Länge des Polygons in px.

### Geschwindigkeit

![Geschwindigkeit über das gleitende Zeitfenster](img/geschwindigkeit.svg)

![Das Zeitfenster gleitet mit jedem Bild weiter](img/geschwindigkeit_fenster.svg)

- Das Fenster gleitet mit: Jedes Bild bringt vorne ein neues Paar, hinten fällt das älteste heraus. Berechnet wird für jedes Bild neu.
- Das ist ein gleitender Mittelwert: Die Formel ergibt den Durchschnitt der Geschwindigkeiten von Bild zu Bild im Fenster (gewichtet mit der Zeit zwischen den Bildern), denn die Positionen dazwischen heben sich weg.
- Dafür hinkt der Wert etwa eine halbe Fensterlänge (0,05 s) hinterher. Größeres Fenster: ruhiger, aber träger. Deshalb gibt es die [korrigierte Geschwindigkeits-Heatmap](GUI_Heatmap.md).
- Startlinie: Von 4260 mm auf 10 mm wären es -4250 mm. Jeder Schritt wird deshalb in den Bereich von minus bis plus einer halben Runde verschoben, hier +19 mm. Eindeutig, weil das Auto in 0,1 s nie eine halbe Runde schafft.
- Aussetzer: Bilder ohne Auto liefern keinen Wert. Ein kurzer Aussetzer fällt kaum auf, gerechnet wird über die Lücke hinweg. Dauert er länger als 0,1 s, gibt es keine Geschwindigkeit (`None`) statt der letzten.

### Player-Car

Vom Auto des Besuchers braucht es nur die Rundenzeiten, also den Moment, in dem es die Startlinie überfährt. Eine eigene Spur wird dafür nicht eingerichtet. Seine Position wird auf das Polygon der Modellspur projiziert, genau wie die des Modellautos.

- Die beiden Spuren laufen parallel, etwa 57 mm auseinander. Der Fußpunkt landet deshalb auf gleicher Höhe der Strecke, nur auf der Nachbarspur.
- In Kurven ist der Anteil der Runde dadurch etwas verzerrt, weil innen und außen verschieden lang sind. Für die Rundenzeit spielt das keine Rolle, gezählt wird nur der Sprung von fast 1 auf fast 0.
- An der Startlinie stimmt er genau: Das Startteil ist gerade, das Lot steht dort senkrecht auf beiden Spuren. Der Nullpunkt kommt vom Anfang des Startteils zwischen den Spuren, beide Autos haben also dieselbe Startlinie.
- Ohne eigene Spurlänge gibt es keine mm und keine Geschwindigkeit, nur den Anteil der Runde ab Start (`calculate_lap_fraction`).
- Rundenzeiten misst die Steuerung mit `LapTimer` (`src/lap_timer.py`), siehe [GUI](GUI.md#statuswerte).

### Stellschrauben

| Parameter | Standard | Wirkung |
|---|---|---|
| `MIN_POINT_DISTANCE` (`track_map.py`) | 5 px | ab diesem Abstand zum letzten Punkt kommt ein neuer dazu |
| `CLOSE_DISTANCE` (`track_map.py`) | 30 px | so nah am ersten Punkt gilt die Runde als zu |
| `MIN_POINTS` (`track_map.py`) | 100 | verhindert, dass die Runde gleich nach dem Start zugeht |
| `SPEED_WINDOW_SECONDS` (`perception.py`) | 0,1 s | größer: ruhiger, aber träger |
| Teilemaße (`track_parts.py`) | siehe Tabelle oben | für ein anderes Streckenset neu messen |

## Grenzen und offene Punkte

- Der Faktor mm pro px gilt nur im Mittel über die Runde. Wo das Objektiv das Bild zum Rand hin staucht, zeigt die Geschwindigkeit etwas zu wenig an, an anderen Stellen etwas zu viel.
- Hat eine Strecke eine Kreuzung, ist direkt an der Kreuzung nicht eindeutig, welcher Abschnitt am nächsten liegt.
- Player-Car: Liegt irgendwo ein anderer Streckenabschnitt näher als die Nachbarspur, kann sein Fußpunkt dort springen. Als Überfahrt zählt aber nur ein Rücksprung um mehr als eine halbe Runde, und eine Runde endet nur, wenn das Auto in allen vier Sektoren gesehen wurde (siehe [GUI](GUI.md#statuswerte)).
