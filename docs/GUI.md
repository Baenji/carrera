# GUI

Die GUI zeigt live, was die Kamera sieht und was die Steuerung daraus macht: das Kamerabild, darüber die eingerichtete Spur und den erkannten Punkt auf dem Auto, dazu Geschwindigkeit, Position und Throttle. Über drei Knöpfe startet man das Fahren, richtet die Strecke ein oder schickt das Auto zum Start.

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
    SP["<b>Seitenleiste</b><br/>Ebenen ein- und ausschalten"] -.-> K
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

Kamerabild und Spur werden nur neu gezeichnet, wenn sich etwas geändert hat. Ob ein Snapshot neu ist, erkennt die GUI daran, dass es ein anderes Objekt ist als beim letzten Takt. Werte vergleichen muss sie dafür nicht, denn ein fertiger Snapshot wird nie mehr verändert. Die Spur ändert sich nur nach dem Einrichten und wird deshalb fast nie neu gezeichnet.

### Kamerabild und Ebenen

Das Kamerabild und alles darüber liegt in einer gemeinsamen Ansicht von pyqtgraph. Jede Ebene ist ein eigenes Objekt mit denselben Pixelkoordinaten wie das Kamerabild. Ein Punkt bei (310, 15) im Bild liegt also auch in der Ansicht bei (310, 15), umrechnen muss man nichts.

| Ebene | gezeichnet als | Inhalt |
| --- | --- | --- |
| Kamerabild | Bild | das aktuelle Kamerabild |
| Tracking-Polygon | Linie, orange | die beim Einrichten aufgenommene Spur, zum ersten Punkt geschlossen |
| Auto-Punkt | Punkt, orange mit weißem Rand | die erkannte Position des blauen Punkts, verschwindet bei „nicht erkannt“ |

Was später hinzugefügt wird, liegt oben. Der Auto-Punkt verdeckt deshalb die Spur und nicht umgekehrt.

Die y-Achse zeigt nach unten wie in Bildern üblich, und das Seitenverhältnis ist fest. Wird das Fenster breiter oder schmaler, bleibt das Bild unverzerrt, und an den Rändern entstehen schwarze Streifen. Maus und Rechtsklick-Menü der Ansicht sind ausgeschaltet.

Die Kamera liefert Bilder in der Farbreihenfolge Blau, Grün, Rot (BGR), Qt erwartet Rot, Grün, Blau. Die Kanäle werden deshalb vor dem Anzeigen getauscht. Hier steckt der größte Teil der Rechenzeit pro Bild, und der naheliegende Weg ist der langsame:

| Schritt | naheliegend | so gemacht |
| --- | --- | --- |
| Kanäle tauschen | NumPy mit umgekehrter Kanalachse: Beim Kopieren springt NumPy für jedes Pixel einzeln durch den Speicher | OpenCV `cvtColor`: eine fertige, optimierte C-Funktion für genau diesen Tausch, um ein Vielfaches schneller |
| Bild an pyqtgraph | mit Helligkeitsbereich 0 bis 255: jedes Pixel wird umgerechnet | ohne Helligkeitsbereich: Werte gehen direkt an Qt |

Zusammen braucht das Anzeigen eines Bildes so nur noch einen Bruchteil der Zeit, in unserer Messung etwa ein Viertel.

Der Helligkeitsbereich ist für Messdaten gedacht, etwa ein Wärmebild mit Werten von 20 bis 40 °C, das auf Farben verteilt werden soll. Gibt man ihn an, rechnet pyqtgraph jedes Pixel in Python um, auch wenn der Bereich wie hier schon 0 bis 255 ist und sich nichts ändert. Ohne Angabe nimmt es die Werte, wie sie sind.

Auf die Rechenzeit kommt es auch deshalb an, weil GUI und Steuerung im selben Python-Prozess laufen. Solange die GUI Python-Code ausführt, kann sie die Steuerung bremsen.

### Statuswerte

Unten links liegen die Messwerte als halbdurchsichtiger Kasten über dem Bild, wie in der Skizze:

| Zeile | Bedeutung |
| --- | --- |
| track | grün „detected“, wenn eine Strecke eingerichtet ist, sonst rot |
| car | grün „found“, wenn der blaue Punkt im letzten Bild erkannt wurde, sonst rot „not found“ |
| v (m/s) | Geschwindigkeit entlang der Spur |
| pos (px) | Position des Punkts im Kamerabild |
| pos (mm) | Weg ab dem Anfang des Startteils |
| fps | wie viele Bilder die Steuerung pro Sekunde verarbeitet, nicht wie viele die GUI anzeigt |
| throttle | was zuletzt an den Arduino ging, 0 bis 100 |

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

▶ und ■ sind derselbe Knopf. Er zeigt ■, sobald irgendein Befehl läuft, auch beim Einrichten und beim Fahren zum Start. So hält derselbe Knopf das Auto in jeder Lage an.

Während ein Befehl läuft, sind die anderen Knöpfe gesperrt. Der Controller käme mit einem neuen Befehl mitten in einem alten zwar zurecht, sinnvoll ist das aber selten. Ein Rescan während der Fahrt würde zum Beispiel die AprilTags erkennen, während das Auto noch rollt und womöglich ein Tag verdeckt.

Gesperrte Knöpfe sind ausgegraut. Ohne Arduino lässt sich so nichts anklicken, was doch nicht funktionieren würde, und man sieht schon vorher, dass etwas fehlt.

Ein Klick legt nur den Befehl beim Controller ab und kehrt sofort zurück. Ob der Befehl angekommen ist, zeigt die GUI erst beim nächsten Takt, wenn sich der laufende Befehl in der Telemetrie geändert hat.

### Statusleiste

Ganz unten steht links die letzte Meldung des Controllers, etwa „Strecke eingerichtet.“ oder warum das Einrichten fehlgeschlagen ist. Rechts stehen der laufende Befehl („Bereit“, „Fährt“, „Strecke wird eingerichtet“, „Fährt zum Start“) und ob ein Arduino verbunden ist.

In der Skizze gibt es die Statusleiste nicht. Ohne sie gingen aber alle Meldungen verloren, und ob das Einrichten geklappt hat, sähe man nur im Terminal.

Ist die Steuerung abgestürzt, wird die Meldung rot, und alle Knöpfe sind gesperrt. Dann hilft nur ein Neustart. Die Details stehen im Terminal.

### Seitenleiste

Der schmale Knopf mit `<` am rechten Bildrand klappt die Seitenleiste auf, `>` klappt sie wieder zu. Beim Start ist sie zu, damit das Kamerabild möglichst groß ist.

In der Seitenleiste lässt sich jede Ebene über dem Kamerabild einzeln ausschalten, zum Beispiel die Spur, wenn man sehen will, ob der blaue Punkt selbst sauber erkannt wird. Ein Schalter blendet die Ebene nur aus. Sie wird im Hintergrund weiter aktualisiert und ist beim Einschalten sofort wieder aktuell.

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
| Farben für erkannt und nicht erkannt (`FOUND_COLOR`, `NOT_FOUND_COLOR`) | Grün, Rot | in den Statuswerten, Rot auch für die Absturzmeldung |
| Schriftgrößen und Abstände (`STYLE_SHEET`) |  | wie bei CSS für Webseiten |

## Grenzen und offene Punkte

- Aus der Skizze fehlen noch die Schalter für Streckenteile und Heatmap sowie der Abschnitt „Simulation“. Für die Streckenteile bräuchte die GUI vom Controller, wo jedes Teil auf der Spur beginnt. Das liefert die Telemetrie bisher nicht.
- Beim Start öffnet der Controller Kamera und Arduino und lädt das Modell, bevor das Fenster erscheint. Das dauert ein paar Sekunden, in denen man nichts sieht. Lässt sich die Kamera nicht öffnen, erscheint das Fenster gar nicht, und der Fehler steht nur im Terminal.