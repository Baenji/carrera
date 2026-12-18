# Auto-Tracking

- Findet in jedem Kamerabild den blauen Punkt auf dem Auto des Modells, auf Wunsch auch den pinken Punkt auf dem Player-Car (siehe [Player-Car](#player-car)).
- Ergebnis: pro Punkt die Stelle der Bahn darunter in px, oder `None` („nicht erkannt“).
- Teil der [Perception](Perception.md). Der Code steht in `src/perception/car_tracker.py`, Einstieg ist `find_cars()`.

## Der Weg zur Lösung

```mermaid
flowchart LR
    V["Vorprojekt:<br/>größte grüne<br/>Fläche"] -->|"⇒ alles Grüne stört,<br/>nichts gefunden<br/>= (0, 0)"| A["Differenz zum<br/>Referenzbild"]
    A -->|"⇒ Hand, Schatten,<br/>zweites Auto"| B["blauer Punkt<br/>UND Differenz"]
    B -->|"⇒ Referenzbild<br/>veraltet bei<br/>anderem Licht"| C["Referenzbild<br/>nachführen"]
    C -->|"⇒ Punkt verschmiert<br/>bei voller Fahrt"| D["kurze, feste<br/>Belichtung"]
    D -->|"⇒ Polygon liegt<br/>am Bildrand neben<br/>der Spur"| E["Parallaxe<br/>korrigieren"]
```

---

## So funktioniert das Auto-Tracking

```mermaid
flowchart TD
    subgraph Start["einmal beim Start"]
        R0["<b>Referenzbild</b><br/>die ersten 30 Bilder mitteln"]
    end
    R0 --> REF[("Referenzbild")]
    subgraph Loop["jedes Kamerabild"]
        F["Kamerabild"] --> D["<b>Ist das neu?</b><br/>Differenzmaske,<br/>halbe Auflösung"]
        F --> H["<b>Ist das blau?</b><br/>Blau-Maske in HSV,<br/>volle Auflösung"]
        D --> X((UND))
        H --> X
        X --> G["<b>Punkt finden</b><br/>größter Fleck ab 15 px<br/>→ Schwerpunkt oder None"]
        G --> N["<b>Referenzbild nachführen</b><br/>außer im Schutzkreis<br/>um den Punkt"]
        G --> P["<b>Parallaxe korrigieren</b><br/>auf die Bahn darunter<br/>zurückrechnen"]
        P --> OUT(["Position in px oder None"])
    end
    REF --> D
    N -.->|"fürs nächste Bild"| REF

    classDef schritt fill:#cfe5f7,stroke:#0072b2,stroke-width:2px,color:#000
    classDef ende fill:#dee2e6,stroke:#495057,stroke-width:2px,color:#000
    class R0,D,H,G,N,P schritt
    class REF,F,OUT,X ende
```

<table>
<tr>
<th width="33%">Kamerabild mit erkanntem Punkt</th>
<th width="33%">Differenzmaske</th>
<th width="33%">Blau-Maske</th>
</tr>
<tr>
<td><img src="img/tracking_kamerabild.png" alt="Kamerabild" width="100%"></td>
<td><img src="img/tracking_differenzmaske.png" alt="Differenzmaske" width="100%"></td>
<td><img src="img/tracking_blaumaske.png" alt="Blau-Maske" width="100%"></td>
</tr>
</table>

*Roter Ring: erkannter Punkt. In der Differenzmaske ist das ganze Auto weiß, in der Blau-Maske nur der Punkt.*

### Referenzbild

- Die ersten 30 Bilder nach dem Start werden gemittelt. Das Sensorrauschen hebt sich dabei weitgehend auf.
- Die Strecke muss dafür nicht leer sein. Eine Hand im Bild rechnet das Nachführen nach Sekundenbruchteilen wieder heraus.
- Steht das Auto beim Start schon auf der Strecke, gehört es zum Referenzbild. Erkannt wird es dann erst, wenn es losfährt.

### Ist das neu?

Background Subtraction: Was sich gegenüber dem Referenzbild verändert hat, ist neu.

```mermaid
flowchart LR
    F["Kamerabild"] --> P["auf 50 %<br/>verkleinern,<br/>weichzeichnen"]
    P --> D["Differenz pro<br/>Farbkanal,<br/>davon das Maximum"]
    D --> S["Schwellwert 20<br/>→ Schwarz-Weiß-<br/>Maske"]
    S --> M["Opening,<br/>dann Closing"]
    M --> U["auf volle<br/>Auflösung<br/>hochskalieren"]
```

- Verkleinern: Es bleibt ein Viertel der Pixel. Das spart Rechenzeit und reicht für einen Fleck von der Größe eines Autos. Weichzeichnen unterdrückt Rauschen und JPEG-Artefakte.
- Maximum über die Farbkanäle: So fällt auch etwas auf, das genauso hell ist wie die Fahrbahn, aber eine andere Farbe hat.
- Schwellwert
  - zu niedrig: Rauschen wird weiß
  - zu hoch: dunkle Teile des Autos fehlen
  - 20 statt anfangs 30, weil die kurze Belichtung das Bild dunkler macht und die Abweichungen kleiner werden
- Opening entfernt einzelne weiße Rauschpunkte, Closing schließt Löcher, etwa an den Fenstern des Autos ([Visualisierung bei OpenCV](https://docs.opencv.org/4.x/d9/d61/tutorial_py_morphological_ops.html)).

### Ist das blau?

- Das Bild wird in den HSV-Farbraum umgerechnet, markiert werden alle Pixel in einem Farbbereich. Der Standard steht in `config.py`.
- Warum HSV statt RGB: In RGB steckt die Helligkeit in allen drei Kanälen, wird der Punkt dunkler, ändern sich R, G und B gleichzeitig. HSV trennt Farbe und Helligkeit, ein Schatten ändert vor allem V.

| Kanal | Bedeutung | Beispiel: Bereich in unserem Raum |
|---|---|---|
| H (Hue) | Farbton, Winkel auf dem Farbkreis | 104 bis 125 (OpenCV halbiert: etwa 208 bis 250°, Blau) |
| S (Saturation) | Sättigung, 0 = grau | ab 90 |
| V (Value) | Helligkeit | ab 40 |

- Volle Auflösung, weil der Punkt nur wenige Pixel groß ist. Bei halber Auflösung bliebe kaum etwas von ihm übrig.
- Die Grenzen sind am echten Kamerabild gemessen. Den ersten, hellblauen Punkt haben wir dabei gegen einen kräftigeren getauscht, der sich deutlicher von der Umgebung abhebt.

#### Kalibrieren per Klick

Bei anderem Licht sieht der Punkt für die Kamera anders aus, dann passt der Farbbereich nicht mehr. In der GUI misst ihn ein Klick auf den Punkt neu (Knopf Calibrate blue, siehe [GUI](GUI.md)).

Für den pinken Punkt auf dem Player-Car geht das genauso (Calibrate pink). Sein Standard in `config.py` ist an der Bahn gemessen. Kalibrieren ändert nur den Farbbereich und schaltet das Suchen nicht ein.

```mermaid
flowchart LR
    K["Klick auf<br/>den Punkt"] --> U["grob blaue oder<br/>pinke Pixel<br/>im Umkreis<br/>von 8 px"]
    U --> M["Median<br/>von H, S und V"]
    M --> P["Puffer<br/>darum legen"]
    P --> R["Referenzbild an<br/>der Klickstelle<br/>löschen"]
```

- Grob blau und grob pink sind weite Bereiche, die bei jedem Licht passen sollen. So darf der Klick etwas daneben liegen, und andere Farben rund um den Punkt zählen nicht mit. Fehlt die Farbe dort fast ganz, bleibt der alte Bereich.
- Median statt Mittelwert: Die Randpixel des Punkts sind mit der Umgebung vermischt und sollen das Ergebnis nicht verschieben.
- Puffer: Der Punkt sieht nicht überall auf der Strecke gleich aus. Beim blauen Punkt darf H um 10 abweichen, S auf 60 % und V auf 40 % des gemessenen Werts fallen. V hat am meisten Luft, weil Schatten vor allem die Helligkeit ändern. Nach oben sind S und V offen.
- Beim pinken Punkt ist der Puffer knapp, H nur ±3 und V ab 70 %. Direkt neben dem Punkt liegt roter Lack, der nur wenig röter und dunkler ist. Mit dem Puffer von Blau wüchse er an den Punkt an (siehe unten).
- Der neue Bereich gilt nur, solange die Anwendung läuft. Das Licht ist beim nächsten Mal vielleicht wieder anders, und die Standardwerte bleiben ein fester Ausgangspunkt.
- Referenzbild löschen: Solange der Punkt nicht erkannt war, fehlte der Schutzkreis, und das stehende Auto ist Teil des Referenzbilds geworden. Ohne das Löschen würde es erst beim Losfahren wieder erkannt.

### Punkt finden

Beide Masken werden mit UND verknüpft:

|  | blau | nicht blau |
|---|---|---|
| neu | erkannt: der Punkt auf unserem Auto | ignoriert: Hand, Schatten, Player-Car |
| schon im Referenzbild | ignoriert: blaue Dinge neben der Strecke | ignoriert: Strecke, Tisch, Boden |

- Im Ergebnis werden zusammenhängende Flecken gesucht. Der größte zählt, wenn er mindestens 15 px hat, kleinere sind Rauschen.
- Die Position ist der Schwerpunkt des Flecks: Mittelwert der x- und y-Koordinaten all seiner Pixel.
- Kein passender Fleck: `None`.

### Referenzbild nachführen

Pro Bild wird jedes Pixel des Referenzbilds ein Stück an das aktuelle Bild angeglichen:

```
Referenz_neu = 0,95 · Referenz_alt + 0,05 · aktuelles Bild        (α = 0,05)
```

- Exponentiell gleitender Mittelwert: Eine Veränderung, die liegen bleibt, wird pro Bild um 5 % vergessen. Halbwertszeit etwa 13,5 Bilder, bei 60 fps also 0,2 s.
- Beispiel: Ein Schatten weicht zuerst um 60 ab. Nach 0,36 s liegt er unter dem Schwellwert und ist aus der Differenzmaske verschwunden.

```mermaid
%%{init: {"themeVariables": {"xyChart": {"plotColorPalette": "#2a78d6, #d95926"}}}}%%
xychart-beta
    title "Stehender Schatten: Abweichung vom Referenzbild"
    x-axis "Sekunden nach dem Auftauchen" ["0", "0.1", "0.2", "0.3", "0.4", "0.5", "0.6", "0.7", "0.8", "0.9", "1.0"]
    y-axis "Abweichung (0 bis 255)" 0 --> 60
    line [60, 44.1, 32.4, 23.8, 17.5, 12.9, 9.5, 7.0, 5.1, 3.8, 2.8]
    line [20, 20, 20, 20, 20, 20, 20, 20, 20, 20, 20]
```

*Blau: Abweichung des Schattens. Orange: Schwellwert 20.*

- Schutzkreis: Am Auto selbst wird nicht nachgeführt, sonst wäre ein stehendes Auto nach einer halben Sekunde Teil des Hintergrunds.
  - Kreis mit 70 px Radius um die letzte Position des blauen Punkts. Wird das Player-Car mitgesucht, bekommt es einen eigenen Kreis um seinen pinken Punkt.
  - Um den Punkt und nicht um die größte Veränderung, sonst würde zum Beispiel eine Hand geschützt statt des Autos.
  - Geht der Punkt kurz verloren, bleibt der Kreis an der letzten bekannten Position.
- Das Referenzbild wird intern mit Kommazahlen gespeichert. Mit Ganzzahlen würden 5 % einer kleinen Abweichung (5 % von 8 sind 0,4) jedes Mal auf 0 abgerundet, und das Referenzbild würde sich nie bewegen.

<table>
<tr>
<th width="50%">Hand hineingehalten</th>
<th width="50%">kurz danach</th>
</tr>
<tr>
<td><img src="img/tracking_hand_neu.png" alt="Hand in der Differenzmaske" width="100%"></td>
<td><img src="img/tracking_hand_weg.png" alt="Hand verschwunden" width="100%"></td>
</tr>
</table>

*Differenzmaske. Die stillgehaltene Hand verschwindet nach Sekundenbruchteilen. Das Auto steht ebenfalls still, bleibt aber dank Schutzkreis sichtbar.*

### Parallaxe korrigieren

- Der Punkt klebt 2 cm über der Bahn. Die Kamera sieht ihn entlang einer schrägen Sichtlinie, und die trifft die Bahn erst ein Stück weiter außen.
- In der Bildmitte (direkt unter der Kamera) fällt das nicht auf. Zum Rand hin wächst der Versatz, und er zeigt immer von der Bildmitte weg.

![Parallaxe in der Seitenansicht](img/parallaxe.svg)
*Seitenansicht, nicht maßstabsgetreu. Die Höhe h ist stark übertrieben.*

- Blau: Dort ist der Punkt wirklich, X von der Bildmitte entfernt. Orange: Dort trifft die Sichtlinie der Kamera die Bahn, dort sieht die Kamera ihn.
- Strahlensatz: Die Sichtlinie sinkt von der Kamera (Höhe H) bis zum Punkt (Höhe h) um H - h und kommt dabei X weit. Bis zur Bahn sinkt sie um H und kommt X · H / (H - h) weit.
- Der Punkt erscheint also um den Faktor H / (H - h) zu weit von der Bildmitte entfernt. Korrigiert wird mit dem Kehrwert:

```
korrigiert = Bildmitte + (gemessen - Bildmitte) · (H - h) / H
```

![Korrektur im Kamerabild](img/parallaxe_draufsicht.svg)
*Kamerabild von oben, Versatz stark übertrieben.*

- Jeder Punkt rutscht um denselben Anteil seines Abstands zur Bildmitte nach innen. Nahe der Mitte ist der Versatz kaum zu sehen, am Rand ist er groß.

- Bei uns ist der Faktor 106 / 108 ≈ 0,98. Am Bildrand sind das bis zu 12 px.
- Warum überhaupt: Das Polygon der Spur wird mit den AprilTags abgeglichen (Nullpunkt). Die Tags liegen flach auf der Bahn, also muss auch das Polygon auf Bahnhöhe liegen.
- Annahme: Die Kamera schaut genau senkrecht nach unten.

### Player-Car

Beim OpenCampus fährt ein Besucher per Handregler auf der anderen Spur gegen das Modell. Sein Auto trägt einen pinken Punkt. Gesucht wird er nur, wenn `TRACK_PLAYER_CAR` in `config.py` an ist.

- Eine Kamera, ein Referenzbild: Differenzmaske und HSV-Bild entstehen einmal pro Bild. Danach wird pro Farbe nur noch die eigene Farbmaske mit der Differenzmaske verknüpft. Eine zweite Instanz der Perception würde dagegen eine zweite Kamera öffnen wollen.
- Eigene Farbe statt Zuordnung über die Spur: Mit zwei blauen Punkten würde der größte Fleck gewinnen, und das Modell bekäme bei einem Aussetzer die Position des falschen Autos.
- Vom Player-Car braucht es nur die Rundenzeiten. Wie die Position dafür ohne eigene Spur auf die Strecke kommt, steht unter [Spur und Geschwindigkeit](Perception_Spur.md#player-car).

### Stellschrauben

| Parameter | Standard | Wirkung |
|---|---|---|
| Schwellwert (`threshold`) | 20 | ab welcher Abweichung ein Pixel als neu gilt |
| Blau-Bereich (`BLUE_DOT_HSV_LOW/HIGH` in `config.py`) | H 104 bis 125, S ab 90, V ab 40 | was als blau gilt, hängt vom Licht ab, Kalibrieren ersetzt ihn bis zum Neustart |
| Player-Car suchen (`TRACK_PLAYER_CAR` in `config.py`) | aus | an: zusätzlich den pinken Punkt suchen |
| Pink-Bereich (`PINK_DOT_HSV_LOW/HIGH` in `config.py`) | H 168 bis 176, S ab 93, V ab 100 | erspart das Kalibrieren bei jedem Start, schaltet nichts ein. Weiter gefasst wächst der rote Lack an den Punkt an |
| Umkreis des Klicks (`CLICK_RADIUS_PX`) | 8 px | wie weit der Klick beim Kalibrieren daneben liegen darf |
| Puffer beim Kalibrieren (`HUE_TOLERANCES`, `MIN_SATURATION_FACTOR`, `MIN_VALUE_FACTORS`) | Blau 10, 0,6, 0,4. Pink 3, 0,6, 0,7 | größer = toleranter gegen Licht, aber mehr Fremdes zählt zum Punkt |
| Mindestgröße Punkt (`MIN_DOT_AREA`) | 15 px | kleinere blaue Flecken gelten als Rauschen |
| Anpassungsrate (`reference_alpha`) | 0,05 | wie schnell das Referenzbild nachzieht, 0 = aus |
| Schutzkreis (`protect_radius`) | 70 px | muss das ganze Auto abdecken |
| Verkleinerung (`scale`) | 50 % | nur für die Differenzmaske |
| Bilder fürs Referenzbild (`REFERENCE_FRAMES` in `perception.py`) | 30 | |
| Kamerahöhe, Punkthöhe (`config.py`) | 108 cm, 2 cm | für die Parallaxe, bei neuem Aufbau neu messen |

## Grenzen und offene Punkte

- Pink liegt nah am roten Lack des Player-Cars. Der Lack direkt am Punkt hat H 177 bis 179 und ist dunkler, der Punkt H 171 bis 176. Nimmt der Farbbereich den Lack mit, wächst er an den Punkt an, der Fleck wird unförmig, und sein Schwerpunkt springt von Bild zu Bild um einige Pixel. Deshalb ist der Pink-Bereich eng. Ändert sich das Licht stark, lieber neu kalibrieren als den Bereich weiter machen.
- Ein Punkt steht für ein Auto. Jedes weitere Auto braucht eine eigene Farbe, die sich von Blau, Pink und der Umgebung deutlich abhebt.
- Der Blau-Bereich passt sich nicht von selbst ans Licht an. In einem anderen Raum, etwa beim OpenCampus, muss man ihn per Klick neu kalibrieren.
- Kalibriert wird an einer einzigen Stelle. Ist die Strecke sehr ungleichmäßig beleuchtet, reicht der Puffer vielleicht nicht überall.
- Belichtung und Weißabgleich bleiben beim Kalibrieren, wie sie beim Start gesperrt wurden. Ändert sich das Licht stark, während die GUI läuft, erst neu starten, dann kalibrieren.