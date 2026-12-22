# GUI

Die GUI zeigt live, was die Kamera sieht und was die Steuerung daraus macht: das Kamerabild, darüber die eingerichtete Spur und den erkannten Punkt auf dem Auto, dazu Geschwindigkeit, Position und Throttle. Über die Knöpfe startet man das Fahren, richtet die Strecke ein, schickt das Auto zum Start, trainiert das Modell auf der echten Bahn weiter oder passt die Farben der Punkte ans Licht an.

Die GUI kennt dabei nur den Controller. Sie gibt ihm Befehle und fragt regelmäßig seinen letzten Stand ab. Kamera, Modell und Arduino fasst sie selbst nie an.

![Skizze der GUI](../gui-mockup.jpeg)

Umgesetzt ist die Skizze mit PySide6, der offiziellen Python-Anbindung an Qt. Qt bringt Knöpfe, Layouts und Statusleiste fertig mit. Für das Kamerabild und alles, was darüber gezeichnet wird, nutzen wir pyqtgraph. Es baut auf Qt auf und ist dafür gemacht, Bilder und Kurven viele Male pro Sekunde neu zu zeichnen.

---

## So funktioniert die GUI

```mermaid
flowchart TD
    T(["Timer<br/>etwa 30-mal pro Sekunde"]) --> A["<b>Aktualisierung</b><br/>letzten Stand vom Controller holen"]
    A -->|"neues Bild?"| K["<b>Kamerabild und Ebenen</b><br/>Bild, Spur, Auto-Punkt"]
    A --> S["<b>Statuswerte</b><br/>unten links im Bild"]
    A --> B["<b>Knöpfe</b><br/>freigeben oder sperren"]
    A --> L["<b>Statusleiste</b><br/>Meldung, Befehl, Arduino"]
    SP["<b>Seitenleiste</b><br/>Ebenen ein- und ausschalten,<br/>Modell wählen"] -.-> K
    SP -.->|"Modell laden"| C
    B -->|"Klick"| C[("Controller<br/>führt den Befehl aus")]
    E["<b>Beenden</b><br/>Fenster zu oder Strg+C"] -->|"Gas auf 0"| C

    classDef gui fill:#ffc9c9,stroke:#c92a2a,stroke-width:2px,color:#000
    classDef extern fill:#ffec99,stroke:#e67700,stroke-width:2px,color:#000
    classDef takt fill:#dee2e6,stroke:#495057,stroke-width:2px,color:#000
    class A,K,S,B,L,SP,E gui
    class C extern
    class T takt
```

### Aktualisierung

Ein Timer ruft etwa 30-mal pro Sekunde die Telemetrie des Controllers ab. Sie enthält den letzten fertigen Snapshot, also Kamerabild, Position, Geschwindigkeit und Throttle zu genau einem Bild, dazu die Spur, den laufenden Befehl, ob ein Arduino verbunden ist und die letzte Meldung.

Die GUI wartet nie auf ein neues Bild. Sie nimmt, was gerade da ist, und kommt beim nächsten Takt wieder. Liefert die Kamera einmal kein Bild oder hängt der Arduino, bleibt das Fenster trotzdem bedienbar. Umgekehrt muss die Steuerung nie warten, bis die GUI fertig gezeichnet hat.

Für das Auge reichen 30 Bilder pro Sekunde. Die Kamera liefert bis zu 60, die GUI zeigt also etwa jedes zweite. Gemessen und gefahren wird trotzdem mit jedem Bild, das passiert unabhängig von der GUI.

Mit 60 Abfragen pro Sekunde würde die GUI jedes Bild zeigen, aber auch doppelt so viel rechnen, und das kann die Steuerung bremsen, obwohl sie in einem eigenen Thread läuft. Der Thread entkoppelt nur das Warten: Wartet die Steuerung auf ein Kamerabild oder den Arduino, kann die GUI in der Zeit zeichnen und umgekehrt. Gleichzeitig rechnen können die beiden nicht, denn in einem Python-Prozess führt immer nur ein Thread Python-Code aus, und die Threads wechseln sich ab (Global Interpreter Lock). Wirklich parallel liefen GUI und Steuerung erst in zwei getrennten Prozessen. Dann müsste aber jedes Kamerabild von einem Prozess in den anderen kopiert werden, und das ist für ein flüssigeres Bild unnötig kompliziert. Deshalb bleibt es bei 30 Abfragen pro Sekunde. Ob die GUI die Steuerung bremst, zeigen die fps in den Statuswerten: Sie zählen die Bilder der Steuerung und sollten bei 60 bleiben.

Kamerabild und Spur werden nur neu gezeichnet, wenn sich etwas geändert hat. Ob ein Snapshot neu ist, erkennt die GUI daran, dass es ein anderes Objekt ist als beim letzten Takt. Werte vergleichen muss sie dafür nicht, denn ein fertiger Snapshot wird nie mehr verändert. Die Spur ändert sich nur nach dem Einrichten und wird deshalb fast nie neu gezeichnet.

### Kamerabild und Ebenen

Das Kamerabild und alles darüber liegt in einer gemeinsamen Ansicht von pyqtgraph. Jede Ebene ist ein eigenes Objekt mit denselben Pixelkoordinaten wie das Kamerabild. Ein Punkt bei (310, 15) im Bild liegt also auch in der Ansicht bei (310, 15), umrechnen muss man nichts.

| Ebene | gezeichnet als | Inhalt |
| --- | --- | --- |
| Kamerabild | Bild | das aktuelle Kamerabild |
| Tracking-Polygon | Linie, orange | die beim Einrichten aufgenommene Spur, zum ersten Punkt geschlossen |
| Heatmap Throttle, Heatmap Geschwindigkeit, Heatmap Geschwindigkeit korrigiert | Linie, jeder Abschnitt in eigener Farbe, mit Legende, immer höchstens eine an | mittlerer Throttle des Modells beziehungsweise mittlere Geschwindigkeit über die aktuelle Fahrt, siehe [Heatmaps](GUI_Heatmap.md) |
| Crash-Punkt | großer Punkt, rot und halb durchsichtig | wo die Crash-Erkennung den Crash verortet: bei „off_lane“ die Stelle neben der Spur, bei „not_detected“ die letzte Stelle, an der das Auto noch erkannt war, bei „no_reaction“ die Stelle, an der es stehen geblieben ist. Zum Prüfen, ob ein Crash an der richtigen Stelle erkannt wird. Den Rückblick, mit dem das Training die Strafe noch weiter zurückverlegt, zeigt er nicht. Erkannt wird nur, solange das Modell fährt. Bleibt stehen, bis das Auto wieder auf der Spur steht und die Fahrt weitergeht |
| Player-Car-Punkt | Punkt, pink mit weißem Rand | die erkannte Position des grünen Punkts auf dem Player-Car, nur mit `TRACK_PLAYER_CAR` in `config.py` |
| Auto-Punkt | Punkt, orange mit weißem Rand | die erkannte Position des blauen Punkts, verschwindet bei „nicht erkannt“ |

Was später hinzugefügt wird, liegt oben. Der Auto-Punkt verdeckt deshalb die Spur und nicht umgekehrt, und er bleibt auch über dem großen Crash-Punkt sichtbar.

Die y-Achse zeigt nach unten wie in Bildern üblich, und das Seitenverhältnis ist fest. Wird das Fenster breiter oder schmaler, bleibt das Bild unverzerrt, und an den Rändern entstehen schwarze Streifen. Maus und Rechtsklick-Menü der Ansicht sind ausgeschaltet.

Die Kamera liefert Bilder in der Farbreihenfolge Blau, Grün, Rot (BGR), Qt erwartet Rot, Grün, Blau. Die Kanäle werden deshalb vor dem Anzeigen getauscht. Hier steckt der größte Teil der Rechenzeit pro Bild, und der naheliegende Weg ist der langsame:

| Schritt | naheliegend | so gemacht |
| --- | --- | --- |
| Kanäle tauschen | NumPy mit umgekehrter Kanalachse: Beim Kopieren springt NumPy für jedes Pixel einzeln durch den Speicher | OpenCV `cvtColor`: eine fertige, optimierte C-Funktion für genau diesen Tausch, um ein Vielfaches schneller |
| Bild an pyqtgraph | mit Helligkeitsbereich 0 bis 255: jedes Pixel wird umgerechnet | ohne Helligkeitsbereich: Werte gehen direkt an Qt |

Zusammen braucht das Anzeigen eines Bildes so nur noch einen Bruchteil der Zeit, in unserer Messung etwa ein Viertel.

Der Helligkeitsbereich ist für Messdaten gedacht, etwa ein Wärmebild mit Werten von 20 bis 40 °C, das auf Farben verteilt werden soll. Gibt man ihn an, rechnet pyqtgraph jedes Pixel in Python um, auch wenn der Bereich wie hier schon 0 bis 255 ist und sich nichts ändert. Ohne Angabe nimmt es die Werte, wie sie sind.

Auf die Rechenzeit kommt es auch deshalb an, weil die GUI sonst die Steuerung bremsen kann (siehe Aktualisierung).

### Statuswerte

Unten links liegen die Messwerte als halbdurchsichtiger Kasten über dem Bild, wie in der Skizze:

| Zeile | Bedeutung |
| --- | --- |
| track | grün „detected“, wenn eine Strecke eingerichtet ist, sonst rot |
| car | grün „found“, wenn der blaue Punkt im letzten Bild erkannt wurde, sonst rot „not found“ |
| crash | grün „none“, sonst rot der Grund des Crashs („not_detected“, „off_lane“ oder „no_reaction“) |
| v (m/s) | Geschwindigkeit entlang der Spur |
| pos (px) | Position des Punkts im Kamerabild |
| pos (mm) | Weg ab dem Anfang des Startteils |
| fps | wie viele Bilder die Steuerung pro Sekunde verarbeitet, nicht wie viele die GUI anzeigt |
| throttle | was zuletzt an den Arduino ging, 0 bis 100 |
| lap (s) | Zeit der letzten vollständigen Runde beim Fahren |
| best (s) | beste Runde der aktuellen Fahrt, also seit dem letzten ▶ |
| player | nur mit `TRACK_PLAYER_CAR`: grün „found“, wenn der grüne Punkt im letzten Bild erkannt wurde, sonst rot „not found“ |
| player lap (s), player best (s) | nur mit `TRACK_PLAYER_CAR`: dasselbe für das Player-Car |

Die Rundenzeiten misst der Controller, nicht die GUI. Er sieht jedes Kamerabild und misst deshalb auf etwa 17 ms genau, die GUI sähe nur jedes zweite. Gemessen wird nur beim Fahren. Jedes ▶ ist ein neues Rennen und setzt die Zeiten beider Autos zurück.

Gemessen wird erst ab der ersten Überfahrt der Startlinie. Sonst wäre das Stück vom Losfahren bis zum Start, oft nur ein paar Zehntelsekunden, gleich die Bestzeit. Die Autos sollten deshalb kurz vor dem Start losfahren. Wer knapp dahinter steht, fährt erst eine ganze Runde ohne Zeit.

Ist ein Auto nicht erkannt, läuft seine Runde weiter, bei beiden Autos. Fliegt es ab und wird wieder eingesetzt, gehört die Zeit dafür zur Runde, wie bei einem echten Rennen. Nach einem Crash des Modellautos wartet die Fahrt, bis es wieder auf der Spur steht (siehe [Crash-Erkennung](Crash_Erkennung.md)). Solange wird es nicht gemessen, damit es in der Hand keine Sektoren abhakt.

Damit das Wiedereinsetzen keine Runde abkürzt, ist die Runde in vier gleich lange Sektoren geteilt, wie im Rennsport. Eine Überfahrt der Startlinie beendet die Runde nur, wenn das Auto seit dem Rundenstart in allen vier Sektoren gesehen wurde. Sonst wird sie ignoriert, und die Uhr läuft weiter.

| Fall | Ergebnis |
| --- | --- |
| Crash kurz vor der Startlinie, hinter ihr wieder eingesetzt | Runde zählt, die Zeit fürs Wiedereinsetzen gehört dazu |
| Crash kurz nach der Startlinie, vor ihr wieder eingesetzt | die nächste Überfahrt zählt nicht, die Runde endet erst eine Runde später. Der Crash kostet also eine Runde |
| Auto per Hand über die Startlinie gesetzt oder getragen | wird ignoriert |

Ohne Sektoren hätte im zweiten und dritten Fall schon das kurze Stück bis zur Startlinie als Runde gezählt, mit unrealistisch kurzer Zeit. So kann Wiedereinsetzen eine Runde nur länger machen, nie kürzer.

Fehlt ein Wert, steht dort „-“, zum Beispiel die Geschwindigkeit, solange das Auto nicht erkannt ist, oder die Position in mm ohne eingerichtete Strecke. Eine 0 würde dagegen behaupten, das Auto stehe.

Die Schrift hat feste Zeichenbreite. So springen die Ziffern nicht hin und her, wenn sich die Werte 30-mal pro Sekunde ändern.

Dass der Kasten über dem Bild liegt, erledigt das Layout von Qt: Kamerabild, Kasten und der Knopf für die Seitenleiste liegen in derselben Zelle eines Rasters. Widgets in derselben Zelle überlappen sich, und die Ausrichtung jedes Widgets legt fest, in welcher Ecke es sitzt.

### Knöpfe

| Knopf | Befehl an den Controller | geht nur, wenn |
| --- | --- | --- |
| ▶ | fahren | Arduino verbunden, Strecke eingerichtet, kein anderer Befehl läuft |
| ■ | stoppen, also zurück zum reinen Zuschauen | ein Befehl läuft |
| Rescan | Strecke einrichten, das Auto fährt dabei eine langsame Runde | Arduino verbunden, kein anderer Befehl läuft |
| Back to start | langsam bis kurz vor den Start fahren | Arduino verbunden, Strecke eingerichtet, kein anderer Befehl läuft |
| Battle | Rennen Modell gegen Mensch, siehe unten | Arduino verbunden, Strecke eingerichtet, kein anderer Befehl läuft, `TRACK_PLAYER_CAR` in `config.py` an |
| Train | geladenes Modell auf der echten Bahn weitertrainieren (siehe [Training auf der echten Bahn](Training_echte_Bahn.md)), ■ stoppt und speichert das Modell, in der Modellauswahl erscheint es nach einem Neustart der GUI | Arduino verbunden, Strecke eingerichtet, kein anderer Befehl läuft |
| Calibrate blue, Calibrate green | nach einem Klick auf den blauen beziehungsweise grünen Punkt im Kamerabild dessen Farbbereich neu messen | Kamerabild da, kein anderer Befehl läuft, auch ohne Arduino |

▶ und ■ sind derselbe Knopf. Er zeigt ■, sobald irgendein Befehl läuft, auch beim Einrichten und beim Fahren zum Start. So hält derselbe Knopf das Auto in jeder Lage an.

Während ein Befehl läuft, sind die anderen Knöpfe gesperrt. Der Controller käme mit einem neuen Befehl mitten in einem alten zwar zurecht, sinnvoll ist das aber selten. Ein Rescan während der Fahrt würde zum Beispiel die AprilTags erkennen, während das Auto noch rollt und womöglich ein Tag verdeckt.

Gesperrte Knöpfe sind ausgegraut. Ohne Arduino lässt sich so nichts anklicken, was doch nicht funktionieren würde, und man sieht schon vorher, dass etwas fehlt.

Ein Klick legt nur den Befehl beim Controller ab und kehrt sofort zurück. Ob der Befehl angekommen ist, zeigt die GUI erst beim nächsten Takt, wenn sich der laufende Befehl in der Telemetrie geändert hat.

#### Kalibrieren

Wird das Auto bei anderem Licht nicht mehr erkannt, drückt man Calibrate blue und klickt auf den blauen Punkt. Das Auto steht dabei still. Für den grünen Punkt auf dem Player-Car gibt es Calibrate green. Der Knopf ist immer da, gesucht wird der grüne Punkt aber nur mit `TRACK_PLAYER_CAR`. Der Knopf bleibt bis zum Klick gedrückt, ein zweiter Druck bricht ab, und es ist immer höchstens einer der beiden gedrückt. Ohne den Knopf würde jeder versehentliche Klick ins Bild die Farbe verstellen. Solange er gedrückt ist, sind alle Ebenen ausgeblendet, weil sonst der Auto-Punkt den blauen Punkt verdeckt. Es sind zwei Knöpfe, damit ein Klick daneben nicht die falsche Farbe verstellt.

```mermaid
sequenceDiagram
    actor U as Benutzer
    participant G as GUI
    participant C as Controller
    participant P as Perception
    U->>G: Calibrate blue oder green, dann Klick auf den Punkt
    G->>C: Klickstelle in px und Farbe
    C->>P: Farbbereich an der Stelle neu messen
    P-->>C: kalibriert oder Farbe nicht gefunden
    C-->>G: Meldung in der Statusleiste
```

Der neue Bereich gilt sofort, aber nur bis die Anwendung beendet wird. Beim nächsten Start gilt wieder der Standard aus `config.py`. Ob es geklappt hat, steht in der Statusleiste, bei Blau erscheint außerdem der Auto-Punkt. Wie der Bereich berechnet wird, steht unter [Auto-Tracking](Perception_Auto_Tracking.md).

### Battle

Im Battle fährt ein Mensch mit dem Handregler gegen das Modell, über fünf Runden (`BATTLE_LAPS` in `config.py`). Vorher stellt man beide Autos kurz vor den Start, das Modellauto am einfachsten mit Back to start.

```mermaid
flowchart LR
    K["<b>Countdown</b><br/>Ampel über dem Bild,<br/>das Modell wartet"] --> R["<b>Rennen</b><br/>Runden, letzte und<br/>beste Zeit"]
    R -->|"Modell im Ziel"| W["<b>Zieleinlauf</b><br/>Modell hält an,<br/>Spieler fährt zu Ende"]
    W --> P["<b>Ergebnis</b><br/>Popup und Leaderboard"]
    K & R & W -.->|"■"| A["Abbruch<br/>ohne Ergebnis"]

    classDef phase fill:#ffc9c9,stroke:#c92a2a,stroke-width:2px,color:#000
    classDef ende fill:#dee2e6,stroke:#495057,stroke-width:2px,color:#000
    class K,R,W,P phase
    class A ende
```

Den Ablauf steuert der Controller, die GUI zeigt ihn nur an. Der Countdown könnte auch in der GUI laufen, dann wären Ampel und Losfahren aber zwei getrennte Uhren. So steht die Zeit bis zum Start in der Telemetrie, und das Modell fährt genau dann los, wenn die Ampel grün wird. Außerdem ist das Battle damit ein normaler Befehl: ■ hält es in jeder Phase an, und die anderen Knöpfe sind so lange gesperrt.

Im Countdown gehen nacheinander drei rote Lampen an, beim Start werden alle grün. Ist eines der Autos nicht erkannt, steht das unter der Zahl, denn ohne Erkennung zählen keine Runden. Den Handregler kann die Software nicht sperren. Wer zu früh losfährt und noch im Countdown über die Startlinie kommt, schadet sich aber selbst: Gemessen wird erst ab der nächsten Überfahrt, der Frühstart kostet also eine ganze Runde.

Während des Rennens sind die Statuswerte ausgeblendet. Stattdessen steht über dem Kamerabild eine Leiste mit gefahrenen Runden, letzter und bester Rundenzeit für beide Autos. Sie liegt nicht auf dem Bild, damit sie die Strecke nicht verdeckt. Gefahren wird wie mit ▶, auch nach einem Crash: Das Modell wartet, bis sein Auto wieder auf der Spur steht, und die Uhr läuft weiter.

Nach seiner letzten Runde hält das Modell an. Ist der Spieler noch unterwegs, hat er noch 15 Sekunden für den Rest (`BATTLE_PLAYER_FINISH_SECONDS` in `control.py`). Ohne diese Zeit würde einem knapp langsameren Spieler immer die letzte Runde fehlen, ohne Grenze käme das Ergebnis nie, wenn er aufgibt. Gewonnen hat, wer zuerst alle Runden gefahren ist. Runden darüber hinaus zählen nicht.

Das Popup zeigt für beide Autos die beste und die durchschnittliche Runde. Das Modell steht dann schon im Leaderboard, der Spieler kann dort seinen Namen eingeben und sieht seinen Platz. Schließt er das Popup ohne Namen, wird er nicht eingetragen. Das Namensfeld in der Leaderboard-Leiste gilt nur für Runden mit ▶.

### Statusleiste

Ganz unten steht links die letzte Meldung des Controllers, etwa „Strecke eingerichtet.“ oder warum das Einrichten fehlgeschlagen ist. Rechts stehen der laufende Befehl („Bereit“, „Fährt“, „Battle“, „Strecke wird eingerichtet“, „Fährt zum Start“, „Training“, „Punkt wird kalibriert“) und ob ein Arduino verbunden ist.

In der Skizze gibt es die Statusleiste nicht. Ohne sie gingen aber alle Meldungen verloren, und ob das Einrichten geklappt hat, sähe man nur im Terminal.

Ist die Steuerung abgestürzt, wird die Meldung rot, und alle Knöpfe sind gesperrt. Dann hilft nur ein Neustart. Die Details stehen im Terminal.

### Seitenleiste

Der schmale Knopf mit `<` am rechten Bildrand klappt die Seitenleiste auf, `>` klappt sie wieder zu. Beim Start ist sie zu, damit das Kamerabild möglichst groß ist.

In der Seitenleiste lässt sich jede Ebene über dem Kamerabild einzeln ausschalten, zum Beispiel die Spur, wenn man sehen will, ob der blaue Punkt selbst sauber erkannt wird. Ein Schalter blendet die Ebene nur aus. Sie wird im Hintergrund weiter aktualisiert und ist beim Einschalten sofort wieder aktuell.

Darunter wählt man unter „Modell“, welches trainierte Modell fährt. Die Liste zeigt alle Dateien aus `src/model/`, die neueste zuerst, und wird beim Start der GUI gelesen. Beim Start geladen ist das Modell, das in `control.py` steht. Wechseln geht nur, solange kein Befehl läuft, sonst würde das Auto mitten in der Runde anders fahren. Das Laden dauert nur wenige Millisekunden und passiert direkt im Controller.

Ein Modell, das einen anderen State erwartet, als die Steuerung berechnet, wird nicht übernommen. Es würde sonst erst beim Fahren abstürzen. Dann bleibt das alte Modell geladen, und die Statusleiste nennt den Grund. Die Auswahl zeigt immer das Modell, das wirklich geladen ist.

### Beenden

Das Fenster zu schließen oder im Terminal `Strg+C` zu drücken beendet die GUI auf dieselbe Weise: Der Controller wird geschlossen, setzt das Gas auf 0 und gibt Kamera und Arduino frei.

Für `Strg+C` braucht es einen eigenen Handler. Qt fängt das Signal sonst ab, und das Programm reagiert nicht. Die naheliegende Abhilfe, das Signal einfach das Programm beenden zu lassen, wäre gefährlich: Dann würde das Gas nie auf 0 gesetzt, und das Auto führe mit dem letzten Throttle weiter. Der Handler beendet deshalb nur die GUI, und danach wird der Controller wie beim Schließen des Fensters sauber heruntergefahren.

Python bearbeitet ein Signal erst, wenn es wieder eigenen Code ausführt. Das passiert spätestens beim nächsten Takt des Timers, also nach höchstens 33 ms.

### Stellschrauben

| Parameter | Standard | Wirkung |
| --- | --- | --- |
| Abfragetakt (`TELEMETRY_INTERVAL_MS`) | 33 ms | wie oft die GUI den Controller abfragt und neu zeichnet |
| Farbe der Spur (`LANE_COLOR`) | Orange | wie in der Skizze |
| Farbe des Auto-Punkts (`CAR_COLOR`) | Orange | wie in der Skizze, mit weißem Rand, damit er sich von der Spur abhebt |
| Farbe des Player-Car-Punkts (`PLAYER_CAR_COLOR`) | Pink | nicht grün wie der Punkt auf dem Auto, weil Grün und das Orange von Spur und Modellauto bei Rot-Grün-Schwäche schwer zu unterscheiden sind |
| Farbe des Crash-Punkts (`CRASH_COLOR`) | Rot, halb durchsichtig | Spur und Kamerabild bleiben darunter sichtbar. Vom Auto-Punkt unterscheidet er sich vor allem durch die Größe |
| Farben für erkannt und nicht erkannt (`FOUND_COLOR`, `NOT_FOUND_COLOR`) | Grün, Rot | in den Statuswerten, Rot auch für die Absturzmeldung |
| Schriftgrößen und Abstände (`STYLE_SHEET`) |  | wie bei CSS für Webseiten |

## Grenzen und offene Punkte

- Aus der Skizze fehlen noch der Schalter für Streckenteile und der Abschnitt „Simulation“. Für die Streckenteile bräuchte die GUI vom Controller, wo jedes Teil auf der Spur beginnt. Das liefert die Telemetrie bisher nicht.
- Beim Start öffnet der Controller Kamera und Arduino und lädt das Modell, bevor das Fenster erscheint. Das dauert ein paar Sekunden, in denen man nichts sieht. Lässt sich die Kamera nicht öffnen, erscheint das Fenster gar nicht, und der Fehler steht nur im Terminal.