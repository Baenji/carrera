# Heatmaps

Die Heatmaps sind Ebenen der [GUI](GUI.md). Sie färben die Spur ein, gemittelt über alle Runden der aktuellen Fahrt:

- Heatmap Throttle: wie viel Gas das Modell an jeder Stelle gibt, also wo es beschleunigt und wo es vor einer Kurve vom Gas geht.
- Heatmap Geschwindigkeit: wie schnell das Auto an jeder Stelle fährt, mit der Geschwindigkeit aus der Perception.
- Heatmap Geschwindigkeit korrigiert: dieselben Werte, aber dort eingetragen, wo sie hingehören (siehe Lücke füllen).
- Im Vergleich sieht man die Trägheit des Autos: Der Throttle fällt vor einer Kurve, die Geschwindigkeit erst etwas später.
- Eingeschaltet werden sie in der Seitenleiste, beim Start sind alle aus. Es ist immer höchstens eine an (siehe Zeichnen).

Alle Heatmaps funktionieren gleich, nur der Messwert und der Wert zum Auffüllen sind andere.

<!-- Screenshot der Heatmap an der echten Bahn hier einfügen -->

## Der Weg zur Lösung

```mermaid
flowchart TB
    subgraph darstellung ["Throttle-Heatmap"]
        direction LR
        P["Throttle pro<br/>Pixelposition"] -->|"⇒ Runden treffen nie<br/>dasselbe Pixel"| PP["pro Punkt<br/>des Spur-Polygons"]
        PP -->|"⇒ GUI sieht nur jedes<br/>zweite Bild, Lücken"| PU["Lücken füllen,<br/>dicke Punkte"]
        PU -->|"⇒ Punkte ungleichmäßig<br/>verteilt"| LI["Polygon<br/>einfärben"]
        LI -->|"⇒ Farben bei Rot-Grün-Schwäche<br/>nicht unterscheidbar,<br/>Skala 0 bis 100 zu breit"| BW["blau, weiß, orange,<br/>Skala nach den Werten"]
    end
    subgraph geschwindigkeit ["Geschwindigkeits-Heatmaps"]
        direction LR
        SP["zweite Heatmap<br/>mit der Geschwindigkeit<br/>aus der Perception"] -->|"⇒ Auto scheinbar schnell<br/>in der Kurve: Werte liegen<br/>etwa 10 cm zu weit vorn"| AB["Tempo selbst aus<br/>dem Weg von A nach B"]
        AB -->|"⇒ unruhiger und ein anderes<br/>Zeitfenster als beim Modell"| KO["derselbe Wert,<br/>eingetragen in der Mitte<br/>des Zeitfensters"]
    end
    subgraph mittelung ["Mitteln"]
        direction LR
        G["gleitender Mittelwert<br/>über die letzten Runden"] -->|"⇒ stützt sich nur auf wenige Runden,<br/>das Modell fährt aber<br/>jede Runde gleich"| MF["Durchschnitt über<br/>die ganze Fahrt"]
    end
    darstellung -->|"⇒ die Trägheit des Autos sieht man<br/>nur zusammen mit der Geschwindigkeit"| geschwindigkeit
    geschwindigkeit --> mittelung
```

---

## So funktioniert die Heatmap

```mermaid
flowchart TD
    S(["neuer Snapshot<br/>Position, Throttle,<br/>Geschwindigkeit"]) --> F{"<b>Nur Fahren zählt</b><br/>hat das Modell<br/>entschieden?"}
    F -->|"nein"| U["Auffüllen unterbrechen"]
    F -->|"ja"| E["<b>Einrasten</b><br/>nächster Punkt<br/>des Spur-Polygons"]
    E --> L["<b>Lücke füllen</b><br/>Punkte seit dem letzten Snapshot<br/>bekommen dessen Wert,<br/>korrigiert: Mitte des Zeitfensters"]
    L --> M["<b>Mitteln über die Fahrt</b><br/>Durchschnitt pro Punkt<br/>seit dem letzten ▶"]
    M --> FS["<b>Farbskala</b><br/>vom kleinsten bis zum<br/>größten Mittelwert"]
    FS --> Z["<b>Zeichnen</b><br/>Linie und Legende"]

    classDef schritt fill:#cfe5f7,stroke:#0072b2,stroke-width:2px,color:#000
    classDef ende fill:#dee2e6,stroke:#495057,stroke-width:2px,color:#000
    class F,E,L,M,FS,Z schritt
    class S,U ende
```

### Nur Fahren zählt

- In die Heatmap kommt nur, was das Modell entschieden hat. Die GUI erkennt das an der Aktion des Modells im Snapshot. Sie fehlt
  - beim Einrichten der Strecke und beim Fahren zum Start, dort kommt der Throttle nicht vom Modell,
  - in einzelnen Bildern beim Fahren: Ist das Auto nicht erkannt oder fehlt noch die Geschwindigkeit, setzt die Steuerung das Gas auf 0, ohne das Modell zu fragen.
- Warum nicht der laufende Befehl aus der Telemetrie?
  - Er wird getrennt vom Snapshot gelesen und kann beim Wechsel ein Bild voraus sein.
  - Nach ▶ steht dort zum Beispiel schon „fahren“, der letzte Snapshot stammt aber noch aus dem reinen Zuschauen, mit Throttle 0.
  - Die Aktion steckt dagegen im Snapshot selbst und gehört sicher zu genau diesem Bild.
- Das gilt für alle Heatmaps. Mit Aktion gibt es immer auch eine Geschwindigkeit, denn ohne sie hätte das Modell keinen State.
- Fehlt die Aktion, wird außerdem das Auffüllen unterbrochen (siehe Lücke füllen).
  - Fliegt das Auto ab und wird ein Stück weiter wieder eingesetzt, bekommt die Strecke dazwischen keinen erfundenen Wert.

### Einrasten

- Über Runden mitteln geht nur, wenn die Werte verschiedener Runden an derselben Stelle landen.
- Pro Pixel klappt das nicht: Die gemessene Position streut von Runde zu Runde, und das Auto trifft nie zweimal genau dasselbe Pixel.
- Jede Position rastet deshalb auf den nächsten Punkt des Spur-Polygons ein, das beim Einrichten aufgenommen wurde.
  - Die Polygonpunkte sind die Fächer der Heatmap, und die sind in jeder Runde dieselben.
  - Position und Polygon liegen beide in Pixeln des Kamerabilds vor, der nächste Punkt ist einfach der mit dem kleinsten Abstand.
- Warum nicht die genauere Umrechnung aus der Perception?
  - Sie rechnet die Position auf die Abschnitte zwischen den Punkten um.
  - Die Heatmap speichert aber ohnehin nur einen Wert pro Punkt, die Genauigkeit brächte also nichts.
  - Die GUI müsste dafür außerdem auf die Perception zugreifen statt nur auf den Controller.

### Lücke füllen

- Zwischen zwei Snapshots fährt das Auto über mehrere Polygonpunkte, weil die GUI nur etwa jedes zweite Kamerabild sieht.
- Bekäme nur der eingerastete Punkt einen Wert, wäre die Linie voller Lücken. Deshalb werden alle Punkte vom letzten Snapshot bis zum neuen aufgefüllt.
- Sie bekommen den Wert des älteren Snapshots A, bei der Throttle- und der normalen Geschwindigkeits-Heatmap. Die korrigierte macht es anders, siehe unten.
- Beim Throttle stimmt das, denn der Arduino hält einen Wert, bis der nächste Befehl kommt. Der Throttle verläuft also in Stufen, und während das Auto von A nach B fuhr, lag der Throttle von A an.

![Throttle als Treppe und die aufgefüllten Polygonpunkte](img/heatmap_treppe.svg)

- Ganz genau ist das beim Throttle nicht. Die Steuerung rechnet mit jedem Kamerabild, zwischen A und B gab es also noch ein Bild mit eigenem Throttle, das die GUI nie gesehen hat.
- Die Geschwindigkeit ändert sich dagegen fließend, zwischen A und B liegt sie irgendwo dazwischen. Der Wert von A ist dort eine Näherung.

![Geschwindigkeit zwischen zwei Snapshots und die aufgefüllten Polygonpunkte](img/heatmap_geschwindigkeit.svg)

- Ein Mittelwert aus A und B wäre bei beiden etwas genauer. Zwischen zwei Snapshots liegen aber nur 33 ms, und in dieser Zeit ändert sich wenig. Deshalb bleibt es beim einfacheren Wert von A.
- Die korrigierte Geschwindigkeit trägt den Wert an einer anderen Stelle ein:
  - Die Geschwindigkeit aus der Perception ist der Durchschnitt über ein Zeitfenster von 0,1 s. Sie gehört deshalb zur Mitte des Fensters, 50 ms zurück, und nicht zur aktuellen Position. Zusammen mit dem Wert von A liegt die normale Geschwindigkeits-Heatmap dadurch etwa 10 cm zu weit vorn.
  - Die korrigierte Heatmap nimmt denselben Wert und trägt ihn dort ein, wo die Mitte des Fensters liegt. Bei etwa 33 ms Takt ist das das Stück zwischen den beiden Snapshots vor dem aktuellen.
  - Werte und Glättung bleiben wie bei der normalen Heatmap, nur die Lage stimmt. Das setzt das Zeitfenster von 0,1 s voraus. Ändert es sich in der Perception, muss die Korrektur angepasst werden.
  - Mit den Logs bei konstantem Throttle nachgemessen, verglichen mit einer zentriert berechneten Geschwindigkeit als Referenz: Die normale Heatmap liegt etwa 8 cm zu weit vorn, die korrigierte etwa 2 cm daneben, also ungefähr ein Polygonpunkt.

![Normale und korrigierte Geschwindigkeit: wo der Wert gilt und wo er eingetragen wird](img/heatmap_korrigiert.svg)

- So sieht das mit echten Daten aus. Die Logs bei konstantem Throttle 40 sind wie live durch die GUI gespielt, links normal, rechts korrigiert:
  - Gleiche Werte, gleiche Skala, die korrigierte ist um etwa 10 cm gegen die Fahrtrichtung verschoben.
  - In der U-Kurve unten rechts liegt das Tempo-Maximum korrigiert am Ende der Geraden statt am Boden der Kurve.
  - In der U-Kurve unten links beginnt das blaue Minimum korrigiert schon im Kurvenausgang statt erst auf der linken Geraden.
  - Das korrigierte Bild ist physikalisch stimmiger: am schnellsten vor der Kurve, am langsamsten im Ausgang der U-Kurve.

![Geschwindigkeits-Heatmap aus den Logs, links normal, rechts korrigiert](img/heatmap_vergleich_korrigiert.png)

- Die Nummerierung der Polygonpunkte hat eine Naht:
  - Nach dem letzten Punkt kommt wieder Punkt 0, dort, wo beim Einrichten die Aufnahme begann.
  - Die Schritte vom alten zum neuen Punkt werden deshalb wie auf einer Uhr gezählt (Modulo), sonst bliebe an der Naht in jeder Runde ein Loch.
  - Kommt dabei mehr als eine halbe Runde heraus, ist die Messung ein Stück zurückgesprungen, und es wird nichts aufgefüllt.

### Mitteln über die Fahrt

- Jeder Polygonpunkt hat in jeder Heatmap eine Summe und eine Anzahl. Kommt das Auto vorbei, kommt der Wert dazu, einmal pro Runde. Der Durchschnitt ist Summe durch Anzahl, alle Runden zählen gleich.
- Eine Fahrt geht von ▶ bis ■. Neu beginnen die Heatmaps
  - bei jedem ▶,
  - bei einem anderen Modell,
  - auf einer neuen Strecke, weil dann die alten Polygonpunkte nicht mehr passen.
- Nach ■ bleibt die Heatmap der letzten Fahrt stehen, bis die nächste beginnt.
- Warum der Durchschnitt über die ganze Fahrt?
  - Das Modell fährt deterministisch auf derselben Strecke. Innerhalb einer Fahrt ist jede Runde eine Stichprobe vom selben Verhalten, und dafür ist der Durchschnitt über alle Runden die beste Schätzung.
  - Ein gleitender Mittelwert, bei dem neue Runden mehr zählen, stützt sich dagegen nur auf die letzten paar Runden und rauscht deshalb mehr. Sein Vorteil, sich an ein geändertes Fahrverhalten anzupassen, bringt innerhalb einer Fahrt nichts.
- Nachteil: Die erste Runde mit dem Anfahren aus dem Stand und Runden nach dem Wiedereinsetzen bleiben mit ihrem Anteil drin. Betroffen ist nur das Stück, auf dem das Auto beschleunigt, und nach 10 Runden zählt es noch mit 10 %.

### Farbskala

- Blau steht für wenig Gas oder langsam, Weiß für die Mitte, Orange für viel Gas oder schnell.
- Die Farben müssen auch bei Rot-Grün-Schwäche lesbar sein:
  - Blau und Orange lassen sich dann noch sicher unterscheiden (Farbpalette nach Okabe und Ito).
  - Weiß in der Mitte trennt die beiden Hälften zusätzlich über die Helligkeit.
  - Grün, Gelb und Rot kommen nicht vor, denn Hellgrün und Gelb oder Orange und Gelb sind sonst kaum auseinanderzuhalten.
- Die Skala reicht vom kleinsten bis zum größten Mittelwert, der gerade auf der Strecke liegt:
  - Sie wird bei jedem Snapshot neu berechnet und kann auch wieder schrumpfen, wenn weitere Runden einen einzelnen Extremwert ausgleichen.
  - Bei einer festen Skala von 0 bis 100 wären die Farben an den Enden kaum zu sehen, weil das Modell selten ganz ohne oder mit vollem Gas fährt.
- Die Skala ist immer mindestens 10 Throttle-Stufen beziehungsweise 0,2 m/s breit:
  - Fährt das Modell überall fast gleich, etwa zwischen 40 und 42, wäre 40 sonst blau und 42 orange.
  - Zwei Stufen Rauschen sähen dann aus wie ein großer Unterschied.

### Zeichnen

- Gezeichnet wird das Spur-Polygon selbst, jeder Abschnitt in der Farbe seines Mittelwerts.
  - Abschnitte, über die das Auto noch nie gefahren ist, bleiben leer.
- Eine Linie in pyqtgraph hat nur eine Farbe. Die Heatmap hat deshalb eine eigene Ebene, die jeden Abschnitt einzeln zeichnet.
- Die Farben werden nur neu berechnet, wenn ein Wert dazukommt. Neu gezeichnet wird die Ebene viel öfter, etwa bei jedem Kamerabild, und das muss schnell gehen.
- Alle Heatmaps liegen auf derselben Linie, die obere würde die anderen verdecken. Wird eine eingeschaltet, gehen deshalb die anderen aus.
- Solange eine Heatmap an ist, liegt unten rechts im Bild ihre Legende mit der Farbskala und dem aktuellen kleinsten und größten Wert.
  - Die Überschrift sagt, welche Heatmap gerade zu sehen ist: „Throttle“, „Geschwindigkeit (m/s)“ oder „Geschwindigkeit korrigiert (m/s)“.
  - Ihre Farben kommen aus derselben Farbskala wie die der Linie, die beiden passen also immer zusammen.
- Die ausgeblendeten Heatmaps rechnen im Hintergrund weiter, gezeichnet wird aber nur die eingeschaltete. Das spart Rechenzeit im GUI-Takt. Beim Einschalten wird sie sofort gezeichnet und ist damit aktuell.
- Das Mitteln ist vom Zeichnen getrennt und kommt ohne Qt aus:
  - Darstellung und Farben lassen sich ändern, ohne die Mittelung anzufassen.
  - Die Mittelung ließe sich auch ohne Fenster nutzen, etwa in einem Auswertungsskript.

### Stellschrauben

| Parameter | Standard | Wirkung |
| --- | --- | --- |
| Mindestbreite der Skala Throttle (`THROTTLE_HEATMAP_MIN_RANGE`) | 10 Throttle-Stufen | verhindert, dass kleine Unterschiede bunt aussehen |
| Mindestbreite der Skala Geschwindigkeit (`SPEED_HEATMAP_MIN_RANGE_M_PER_S`) | 0,2 m/s | dasselbe für die Geschwindigkeit |
| Linienbreite (`HEATMAP_LINE_WIDTH_PX`) | 6 Bildschirmpixel | bei jeder Fenstergröße gleich dick, wie das Tracking-Polygon |
| Farben (`HEATMAP_COLORS`) | Blau, Weiß, Orange | bei Rot-Grün-Schwäche lesbar |

## Grenzen und offene Punkte

- Die Heatmap Throttle zeigt, wo das Modell entschieden hat. Am Auto wirkt der Throttle erst etwas später:
  - Allein das Kamerabild ist schon etwa 40 ms alt, wenn der Befehl an den Arduino geht. Bei 1,8 m/s ist das Auto bis dahin etwa 7 cm weiter.
  - Dazu kommen Serial, Arduino und die Reaktion des Motors. Die ganze Kette wurde mit `experiments/latency/measure_latency.py` gemessen: etwa 110 ms, recht konstant. Gemessen wird dabei aus dem Stand bis zur ersten sichtbaren Bewegung, das ist eine obere Grenze. Wie viel davon beim Fahren als Totzeit wirkt, ist nicht einzeln gemessen.
  - Stellen, an denen das Modell vom Gas geht, erscheinen deshalb früher, als sie am Auto wirken. Eine verschobene Throttle-Heatmap gibt es bewusst nicht, solange die Totzeit unsicher ist.
- Die normale Geschwindigkeits-Heatmap liegt etwa 8 bis 10 cm zu weit vorn (Zeitfenster und Wert von A). Die korrigierte hat diesen Versatz nicht.
- Weil sich die Skala anpasst, lassen sich Farben aus verschiedenen Fahrten nicht direkt vergleichen, nur die Zahlen in der Legende.
- Kreuzt sich die Spur, kann eine Position an der Kreuzung am falschen Polygonpunkt einrasten.
- Gespeichert wird nichts. Nach einem Neustart der GUI sind die Heatmaps leer.
