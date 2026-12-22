# Heatmaps

- Die Heatmaps sind Ebenen der [GUI](GUI.md). Sie färben die Spur ein, gemittelt über alle Runden der aktuellen Fahrt.
- Heatmap Throttle: wo das Modell Gas gibt und wo es vor einer Kurve vom Gas geht.
- Heatmap Geschwindigkeit: wie schnell das Auto an jeder Stelle fährt, mit der Geschwindigkeit aus der Perception.
- Heatmap Geschwindigkeit korrigiert: dieselben Werte, aber dort eingetragen, wo sie hingehören.
- Alle drei funktionieren gleich, nur Messwert und Auffüllen unterscheiden sich. Es ist immer höchstens eine an.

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
    darstellung -->|"⇒ Geschwindigkeit auch interessant und folgt dem gleichen Prinzip"| geschwindigkeit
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

- In die Heatmap kommt nur, was das Modell entschieden hat. Die GUI erkennt das an der Aktion des Modells im Snapshot.
- Keine Aktion gibt es beim Einrichten, beim Fahren zum Start und in Bildern, in denen das Auto nicht erkannt ist.
- Warum die Aktion und nicht der laufende Befehl aus der Telemetrie? Der Befehl kann beim Wechsel ein Bild voraus sein. Die Aktion steckt im Snapshot und gehört sicher zu genau diesem Bild.
- Fehlt sie, wird auch das Auffüllen unterbrochen. Wird das Auto nach einem Abflug weiter vorn eingesetzt, bekommt die Strecke dazwischen keinen erfundenen Wert.

### Einrasten

![Messungen zweier Runden rasten auf denselben Polygonpunkt ein](img/heatmap_einrasten.svg)

- Die Messungen beider Runden rasten auf denselben Polygonpunkt ein, der so Werte aus beiden Runden sammelt.
- Über Runden mitteln geht nur, wenn die Werte verschiedener Runden an derselben Stelle landen. Pro Pixel klappt das nicht, das Auto trifft nie zweimal dasselbe Pixel.
- Jede Position rastet deshalb auf den nächsten Punkt des Spur-Polygons ein. Die Polygonpunkte sind die Fächer der Heatmap, in jeder Runde dieselben.
- Die genauere Projektion der Perception (Lot auf die Abschnitte) bringt hier nichts, gespeichert wird ohnehin nur ein Wert pro Punkt.

### Lücke füllen

- Zwischen zwei Snapshots fährt das Auto über mehrere Polygonpunkte, weil die GUI nur etwa jedes zweite Kamerabild sieht. Alle Punkte dazwischen werden aufgefüllt.
- Sie bekommen den Wert des älteren Snapshots A. Beim Throttle stimmt das, der Arduino hält einen Wert, bis der nächste kommt:

![Throttle als Treppe und die aufgefüllten Polygonpunkte](img/heatmap_treppe.svg)

- Oben setzt Snapshot A den Throttle 40, Snapshot B dann 60. Der Arduino hält 40, bis B kommt.
- Unten die Polygonpunkte: Die zwischen A und B (blau) bekommen den Throttle von A, die hinter B sind noch offen.
- Die Geschwindigkeit ändert sich dagegen fließend, der Wert von A ist eine Näherung. Zwischen zwei Snapshots liegen aber nur 33 ms, darum reicht sie:

![Geschwindigkeit zwischen zwei Snapshots](img/heatmap_geschwindigkeit.svg)

- Grau die echte Geschwindigkeit, gestrichelt der Wert von A, den alle Punkte bis B bekommen. Der Fehler am Ende ist übertrieben gezeichnet.

- Die Nummerierung der Polygonpunkte hat eine Naht, nach dem letzten kommt wieder Punkt 0. Die Schritte werden deshalb wie auf einer Uhr gezählt (Modulo).

#### Geschwindigkeit korrigiert

![Normale und korrigierte Geschwindigkeit: wo der Wert gilt und wo er eingetragen wird](img/heatmap_korrigiert.svg)

- Die Geschwindigkeit der Perception ist ein Durchschnitt über 0,1 s. Sie gehört zur Mitte dieses Fensters, 50 ms zurück, nicht zur aktuellen Position.
- Oben normal: Eingetragen wird zwischen A und B (blau). Zusammen mit dem Wert von A liegt die Heatmap dadurch etwa 10 cm zu weit vorn.
- Unten korrigiert: derselbe Wert, eingetragen um die Mitte des Fensters (orange). Bei 33 ms GUI-Takt ist das zwischen den beiden Snapshots vor A.
- Nachgemessen mit Logs bei konstantem Throttle gegen eine zentriert berechnete Geschwindigkeit: normal etwa 8 cm zu weit vorn, korrigiert etwa 2 cm, also ungefähr ein Polygonpunkt.

![Geschwindigkeits-Heatmap aus den Logs, links normal, rechts korrigiert](img/heatmap_vergleich_korrigiert.png)

- Gleiche Werte, gleiche Skala, rechts um etwa 10 cm gegen die Fahrtrichtung verschoben.
- Korrigiert liegt das Tempo-Maximum am Ende der Geraden statt am Boden der U-Kurve, das Minimum im Kurvenausgang. Das ist physikalisch stimmiger.

### Mitteln über die Fahrt

- Jeder Polygonpunkt hat eine Summe und eine Anzahl. Der Durchschnitt ist Summe durch Anzahl, alle Runden zählen gleich.
- Eine Fahrt geht von ▶ bis ■. Neu beginnt die Heatmap bei ▶ und Battle, bei einem anderen Modell und auf einer neuen Strecke.
- Warum kein gleitender Mittelwert? Das Modell fährt deterministisch, jede Runde ist eine Stichprobe vom selben Verhalten. Dafür ist der Durchschnitt die beste Schätzung, ein gleitender Mittelwert rauscht mehr.

### Farbskala

- Blau für wenig Gas oder langsam, Weiß für die Mitte, Orange für viel Gas oder schnell.
- Blau und Orange bleiben auch bei Rot-Grün-Schwäche unterscheidbar
- Die Skala reicht vom kleinsten bis zum größten Mittelwert, nicht von 0 bis 100. Das Modell fährt selten ganz ohne oder mit vollem Gas, die Enden wären sonst kaum zu sehen.
- Mindestens 10 Throttle-Stufen beziehungsweise 0,2 m/s breit, sonst sähen zwei Stufen Rauschen wie ein großer Unterschied aus.

### Zeichnen

- Gezeichnet wird das Spur-Polygon selbst, jeder Abschnitt in der Farbe seines Mittelwerts. Eine Linie in pyqtgraph hat nur eine Farbe, deshalb eine eigene Ebene, die jeden Abschnitt einzeln zeichnet.
- Unten rechts die Legende mit Farbskala, kleinstem und größtem Wert.
- Das Mitteln ist vom Zeichnen getrennt und kommt ohne Qt aus.

### Stellschrauben

| Parameter | Standard | Wirkung |
| --- | --- | --- |
| `THROTTLE_HEATMAP_MIN_RANGE` | 10 Stufen | Mindestbreite der Skala Throttle |
| `SPEED_HEATMAP_MIN_RANGE_M_PER_S` | 0,2 m/s | Mindestbreite der Skala Geschwindigkeit |
| `HEATMAP_LINE_WIDTH_PX` | 6 Bildschirmpixel | bei jeder Fenstergröße gleich dick |
| `HEATMAP_COLORS` | Blau, Weiß, Orange | bei Rot-Grün-Schwäche lesbar |

## Grenzen

- Die Heatmap Throttle zeigt, wo das Modell entschieden hat. Am Auto wirkt der Throttle erst später, die ganze Kette hat etwa 110 ms (siehe [Systemarchitektur](Systemarchitektur.md#latenz)).
- Weil sich die Skala anpasst, lassen sich Farben aus verschiedenen Fahrten nicht vergleichen, nur die Zahlen in der Legende.
