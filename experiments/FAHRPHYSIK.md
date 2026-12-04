# Fahrphysik der Bahn

Die Simulation in `src/sim/` braucht ein Fahrzeugmodell, das sich wie das echte Auto verhält. Sonst lernt der Agent eine Fahrweise, die auf der Bahn nicht funktioniert. Diese Seite beschreibt, wie das Auto am 04.12.2026 auf der echten Bahn vermessen wurde, welches Modell daraus folgt und welche Werte die Simulation bekommen soll.

## Weg zur Lösung

```mermaid
flowchart LR
    A["Alte Tabelle<br/>K = höchster Wert bis zur ersten Kurve<br/>⇒ Ausreißer, Messung abgeschnitten"]
    B["Ausrollen als PT1 mit T = 0,4 s<br/>⇒ echtes Auto rollt nur halb so weit"]
    C["K und T nur aus dem Beschleunigen<br/>⇒ Gerade zu kurz, K zu niedrig"]
    D["Kurvenverzögerung aus Runden nachgerechnet<br/>⇒ hängt vom falschen K ab"]
    E["Gerade gegen Kurve bei gleichem Gas,<br/>danach K und T gemeinsam angepasst"]
    A --> B --> C --> D --> E

    classDef problem fill:#9c3d12,stroke:#5c2008,color:#ffffff
    classDef loesung fill:#1e6b45,stroke:#0f3d27,color:#ffffff
    class A,B,C,D problem
    class E loesung
```

## Messaufbau

Gemessen wurde mit derselben Wahrnehmung, die später auch der Agent nutzt (`src/perception/`). So sind die Werte genau das, was das Modell im Betrieb sieht, inklusive der Eigenheiten des Trackers. Gefahren wurde auf der rechten Spur, eine Runde ist dort 4268,6 mm lang.

Die Wahrnehmung liefert die Geschwindigkeit als Durchschnitt über die letzten 0,1 s. Dieser Wert gehört zur Mitte des Fensters und hinkt dem Auto deshalb 50 ms hinterher. Bei der Auswertung wurde jeder Geschwindigkeitswert um diese 50 ms nach hinten verschoben, oder die Geschwindigkeit wurde direkt aus den Positionen kurz vor und kurz nach einem Zeitpunkt berechnet.

Fast alle Versuche nutzen die längste Gerade der Strecke (rund 1 m, danach eine Rechtskurve). Die Skripte fahren das Auto langsam an den Anfang dieser Geraden, lassen es dort anhalten und starten dann den eigentlichen Versuch. Das Gas geht rechtzeitig weg, damit das Auto vor der Kurve ausgerollt ist. Den nötigen Abstand rechnen die Skripte mit der gemessenen Ausrollverzögerung aus.

```mermaid
flowchart LR
    P["positionieren<br/>langsam zum Anfang der Geraden"] --> H["anhalten<br/>ausrollen bis zum Stillstand"]
    H --> V["Versuch<br/>beschleunigen, ausrollen<br/>oder in die Kurve fahren"]
    V --> P

    classDef schritt fill:#1d4f91,stroke:#0b2545,color:#ffffff
    class P,H,V schritt
```

| Versuch | Skript | Log |
|---|---|---|
| Ausrollen und konstantes Fahren | `coasting/measure_coasting.py`, Auswertung `coasting/plot_coasting.py` | `coasting/logs/coasting_2026-12-04_14-58-35.csv`, `coasting_2026-12-04_15-11-47.csv` |
| Beschleunigen aus dem Stand | `acceleration/measure_acceleration.py` | `acceleration/logs/acceleration_2026-12-04_15-31-25.csv` |
| Abfluggeschwindigkeit | `v_crash/measure_v_crash.py` | `v_crash/logs/v_crash_2026-12-04_15-40-43.csv`, `v_crash_2026-12-04_15-44-45.csv` |

## Fahrzeugmodell

```mermaid
flowchart LR
    G["Gas-Befehl"] --> L["Latenz"]
    L --> Q{"Gas über<br/>der Totzone?"}
    Q -- ja --> B["Beschleunigen"]
    Q -- nein --> A["Ausrollen"]
    B --> S["Geschwindigkeit"]
    A --> S
    S --> K{"in einer<br/>Kurve?"}
    K -- ja --> KV["Kurvenverzögerung"]
    KV --> X{"schneller<br/>als v_crash?"}
    X -- ja --> AB["Abflug"]

    classDef baustein fill:#1d4f91,stroke:#0b2545,color:#ffffff
    classDef frage fill:#3b3b3b,stroke:#000000,color:#ffffff
    classDef ende fill:#9c3d12,stroke:#5c2008,color:#ffffff
    class G,L,B,A,S,KV baustein
    class Q,K,X frage
    class AB ende
```

## Latenz

Zwischen dem Gas-Befehl und der ersten sichtbaren Reaktion im Kamerabild vergehen beim Ausrollen im Mittel etwa 0,08 s, mit großer Streuung (0,01 bis 0,16 s). Darin stecken die serielle Übertragung zum Arduino, die Trägheit von Motor und Auto und die Zeit, bis das nächste Kamerabild kommt.

Das Team hatte vorher 0,11 s gemessen, vom Befehl bis sich das stehende Auto im Bild bewegt. Die Simulation bleibt bei diesen 0,11 s. Beide Messungen liegen innerhalb der Streuung, und Losfahren aus dem Stand dauert plausibel etwas länger als Langsamerwerden.

Dazu kommt, dass der Agent die Geschwindigkeit wegen des Mittelungsfensters 50 ms zu spät sieht. Für das Bremsen zählt also eine Reaktionszeit von über 0,1 s, in der das Auto ungebremst weiterfährt.

## Beschleunigen

Mit festem Gas nähert sich das Auto einer Endgeschwindigkeit K. Am Anfang geht das schnell, kurz vor K immer langsamer. Das ist ein PT1-Glied: Nach der Zeit T hat das Auto etwa 63 % des Wegs von der aktuellen Geschwindigkeit bis K geschafft. Das Modell passt gut zu den Messungen und bleibt deshalb. Neu sind nur die Werte für K und T.

![K und T über dem Gas, alt und neu](img/k_t_kennlinie.png)

Die alte Tabelle (27.11.) springt stark, vor allem bei T. Dafür gibt es mehrere Gründe:

- K war der höchste einzelne Messwert bis zur ersten Kurve. Ein einziger Ausreißer im Tracking setzte damit K. Bei 35 % Gas stand zum Beispiel 2000 mm/s in der Tabelle, tatsächlich erreicht das Auto auf der Geraden etwa 1500 mm/s.
- Pro Gaswert gab es nur 7 bis 18 Messpunkte mit 20 Hz, und die Messung endete an der ersten Kurve, bevor das Auto K erreicht hatte.
- T enthielt die Latenz und das zu hohe K. Beides macht T größer.
- Es war ein anderer Tracker als der, den der Agent heute nutzt.

### Daten

- Anfahren aus dem Stand (`acceleration`, Phase beschleunigen): 8 Gaswerte von 25 bis 100 %, je 3 Durchgänge auf der langen Geraden, jeweils bis kurz nach dem Gas weg.
- Runden mit konstantem Gas (`coasting`, Phase fahren): 30 bis 43 %, je 3 Durchgänge mit 2 Runden. Die ersten 2 s nach dem Losfahren fallen weg. Aus den restlichen Runden entsteht ein Geschwindigkeitsprofil über die Strecke, der Median der Geschwindigkeit in jedem 50 mm langen Stück der Runde. Dieses Profil enthält Geraden und Kurven, also auch K bei voller Fahrt.
- Anfahrten der v_crash-Messung: 50 bis 90 % Gas aus dem Stand. Nur von hier stammen die Werte für 55, 65, 75, 80 und 90 %.

Ausrollverzögerung und Kurvenverzögerung werden unten unabhängig von K und T bestimmt und stehen hier schon fest.

### Rechnung

```mermaid
flowchart LR
    M["Messung<br/>Startpunkt und Gasbefehle"] --> S["Simulation<br/>mit einem Paar K, T"]
    S --> V["Vergleich<br/>simulierte gegen<br/>gemessene Geschwindigkeit"]
    V -- "nächstes Paar" --> S
    V --> E["Paar mit dem<br/>kleinsten Fehler"]

    classDef schritt fill:#1d4f91,stroke:#0b2545,color:#ffffff
    classDef ergebnis fill:#1e6b45,stroke:#0f3d27,color:#ffffff
    class M,S,V schritt
    class E ergebnis
```

Für jeden Gaswert werden viele Paare aus K und T durchprobiert, erst grob (K in Schritten von 100 mm/s, T in Schritten von 0,04 s), dann fein um das beste Paar herum. Mit jedem Paar fährt eine kleine Simulation genau das nach, was auf der Bahn passiert ist: gleicher Startpunkt, gleiche Gasbefehle, Schritte von 1/60 s, 0,08 s Latenz, Ausrollen mit 4900 mm/s² und in Kurven zusätzlich 2700 mm/s². Danach wird die simulierte Geschwindigkeit Bild für Bild mit der gemessenen verglichen. Der Fehler ist die Wurzel aus dem mittleren quadrierten Unterschied (RMS), über alle Datensätze dieses Gaswerts. Das Paar mit dem kleinsten Fehler gewinnt.

Zum Schluss wurden die K so angeglichen, dass sie mit mehr Gas nie kleiner werden. Ein Auto, das mit mehr Gas langsamer fährt, wäre ein Messfehler, und der Agent könnte so eine Lücke ausnutzen. Die Simulation liegt danach im Mittel 80 bis 190 mm/s neben der Messung. So stark rauscht auch die Messung selbst.

Zwei Dinge fallen auf. Zwischen 35 und 50 % Gas ändert sich K kaum, das Auto wird dort mit mehr Gas kaum schneller. Und unter etwa 19 % Gas fährt das Auto gar nicht (Totzone, K = 0, wie bisher in der Simulation). Zwischen den gemessenen Gaswerten werden K und T linear interpoliert, also auf der geraden Linie zwischen den beiden Nachbarpunkten abgelesen.

## Ausrollen

Geht das Gas auf 0, verliert das Auto auf der Geraden gleichmäßig an Geschwindigkeit, etwa 4900 mm/s pro Sekunde. Die Geschwindigkeit fällt also linear und nicht exponentiell wie bei einem PT1-Glied. Das passt zu Reibung, die unabhängig von der Geschwindigkeit ungefähr gleich stark bremst.

![Ausrollen gemessen, altes und neues Modell](img/ausrollen.png)

### Daten

Jedes Mal, wenn in einer der drei Messungen das Gas auf der langen Geraden wegging, ist das Auto dort ausgerollt: in `coasting` nach zwei Runden mit konstantem Gas (Phase ausrollen), in `acceleration` nach dem Beschleunigen (Phase ausrollen, aus bis zu 2800 mm/s) und in `v_crash` auf dem Stück vor der Kurve. Zusammen sind das 40 Ausrollvorgänge.

### Rechnung

Für jeden Vorgang wird die Geschwindigkeit aus den Positionen berechnet, als Weg in 0,1 s um jeden Zeitpunkt. Verwendet werden nur Punkte, die

- auf der Geraden liegen, mit 60 mm Abstand zu Anfang und Ende,
- nach dem Gas weg plus 0,08 s Latenz plus halbem Messfenster liegen, also wirklich schon ausrollen,
- schneller als 150 mm/s sind, weil das Rauschen kurz vor dem Stillstand die Werte verfälscht.

Durch diese Punkte wird eine Gerade gelegt (Geschwindigkeit über der Zeit). Ihre Steigung ist die Verzögerung dieses Vorgangs. Der Median über alle 40 Vorgänge ist 4896 mm/s², die Streuung etwa 650. Die Werte hängen weder vom Gas davor noch von der Anfangsgeschwindigkeit ab. Nur oberhalb von etwa 2700 mm/s sind sie etwas kleiner (um 4400).

Dass konstante Verzögerung das richtige Modell ist, zeigt das Bild oben: Die gemessenen Kurven fallen als gerade Linien bis auf 0. Ein PT1-Glied würde immer flacher und nie ganz 0 erreichen. Das bisherige Modell (K = 0, T = 0,4 s) lässt das Auto deshalb etwa doppelt so weit rollen wie in echt. Ein Agent, der so trainiert wurde, nimmt das Gas zu früh weg.

Mit konstanter Verzögerung ergibt sich der Bremsweg direkt: In der Latenz fährt das Auto mit voller Geschwindigkeit weiter, danach kommt der Ausrollweg v² / (2 · Verzögerung). Aus 2000 mm/s sind das rund 220 mm plus 410 mm, also etwa 630 mm bis zum Stillstand.

## Kurvenverzögerung

In einer Kurve ist das Auto bei gleichem Gas langsamer als auf der Geraden. Leitkiel und Reifen reiben in der Kurve seitlich und bremsen zusätzlich. Das gilt mit und ohne Gas.

### Daten

Die Runden mit konstantem Gas aus `coasting` (Phase fahren, 30 bis 43 %), ohne das Anfahren aus dem Stand. Das sind etwa 2900 Messpunkte, davon 1400 auf Geraden und 1500 in Kurven.

### Rechnung

Die Idee: Bei gleichem Gas und gleicher Geschwindigkeit schiebt der Motor gleich stark, und die normale Reibung ist auch gleich. Wenn das Auto in der Kurve trotzdem anders beschleunigt als auf der Geraden, liegt das nur an der Kurve.

```mermaid
flowchart LR
    P["Messpunkte<br/>Geschwindigkeit und<br/>Beschleunigung"] --> G["Gruppen<br/>gleiches Gas,<br/>ähnliche Geschwindigkeit"]
    G --> GE["Median auf<br/>der Geraden"]
    G --> KU["Median in<br/>der Kurve"]
    GE --> D["Unterschied =<br/>Kurvenverzögerung"]
    KU --> D

    classDef schritt fill:#1d4f91,stroke:#0b2545,color:#ffffff
    classDef ergebnis fill:#1e6b45,stroke:#0f3d27,color:#ffffff
    class P,G,GE,KU schritt
    class D ergebnis
```

Für jeden Messpunkt werden Geschwindigkeit und Beschleunigung aus den Positionen berechnet, jeweils über 0,1 s. Jeder Punkt wird als Gerade oder Kurve eingeordnet. Punkte näher als 80 mm an einem Übergang zwischen Gerade und Kurve fallen weg, damit das Messfenster nicht über die Grenze reicht. Dann werden die Punkte nach Gaswert und Geschwindigkeit (Bereiche von 200 mm/s) gruppiert. In jeder Gruppe wird der Median der Beschleunigung auf der Geraden und in der Kurve gebildet, der Unterschied ist die Kurvenverzögerung dieser Gruppe.

Beispiel 43 % Gas bei 1600 bis 1800 mm/s: Auf der Geraden beschleunigt das Auto mit 2170 mm/s², in der Kurve wird es mit 1410 mm/s² langsamer. Der Unterschied ist 3580 mm/s².

Über alle Gruppen liegt der Median bei 2750 mm/s², gerundet 2700. Er wächst mit dem Gas, von etwa 2000 bei 30 % bis etwa 3200 bei 40 bis 43 %. Kurz vor dem Abfliegen ist er noch größer (etwa 3700), weil das Auto dann schon rutscht.

Ein früherer Versuch hat die Runden mit verschiedenen Kurvenverzögerungen nachsimuliert und die passendste genommen. Das Ergebnis hing aber davon ab, welche K gerade in der Simulation standen. Der Vergleich Gerade gegen Kurve braucht dagegen gar kein Modell für das Beschleunigen.

Die Simulation zieht deshalb in jeder Kurve zusätzlich 2700 mm/s pro Sekunde ab, egal ob gerade Gas gegeben wird oder das Auto ausrollt. Ein Kurvenfaktor, der nur K verkleinert, würde beim Ausrollen nichts bewirken und passt deshalb nicht zur Messung.

## Abflug

Die Abfluggeschwindigkeit v_crash ist die höchste Geschwindigkeit, mit der das Auto in eine Kurve fahren kann, ohne abzufliegen. Gemessen wurde sie an der Rechtskurve am Ende der langen Geraden, auf der Innenspur.

### Daten

Die beiden Logs aus `v_crash`. In jedem Versuch beschleunigt das Auto aus dem Stand, das Gas geht vor der Kurve weg, und das Auto rollt in die Kurve.

- Im ersten Log steigt das Gas von Versuch zu Versuch (50 bis 90 %). Wann das Gas weggeht, rechnet das Skript mit dem Bremsweg aus. Dadurch wurde das Auto nicht gleichmäßig schneller.
- Im zweiten Log fährt das Auto immer mit 90 % Gas. Das Gas geht im ersten Versuch 600 mm vor der Kurve weg und dann bei jedem Versuch 50 mm später. So kommt das Auto jedes Mal schneller in die Kurve, bis es abfliegt.

### Rechnung

Aus den Positionen wird der Moment bestimmt, in dem das Auto den Kurvenanfang überfährt, zwischen zwei Kamerabildern linear interpoliert. Die Einfahrgeschwindigkeit ist der Weg von 0,05 s vor bis 0,05 s nach diesem Moment, geteilt durch 0,1 s. Die Geschwindigkeit der Wahrnehmung eignet sich dafür nicht: Sie hinkt 50 ms hinterher und enthält, wenn sie ankommt, schon einen Teil der Kurve. Als abgeflogen zählt ein Versuch, wenn das Auto länger als 0,5 s nicht mehr erkannt wird.

| Log | Gas | Gas weg vor der Kurve | Einfahrt [mm/s] | Ergebnis |
|---|---:|---:|---:|---|
| 15-40-43 | 50 bis 85 % | aus dem Bremsweg | 1520 bis 2400 | alle gehalten |
| 15-40-43 | 90 % | aus dem Bremsweg | 3100 | abgeflogen |
| 15-44-45 | 90 % | 600 mm | 1330 | gehalten |
| 15-44-45 | 90 % | 550 bis 400 mm | 2190 bis 2260 | gehalten |
| 15-44-45 | 90 % | 350 mm | 2950 | abgeflogen |

Gehalten hat das Auto bis knapp 2400 mm/s, abgeflogen ist es bei 2950 und 3100 mm/s. Die echte Grenze liegt irgendwo dazwischen, gemessen ist dieser Bereich nicht. Für die Simulation gilt v_crash = 2400 mm/s, der höchste Wert, bei dem das Auto sicher gehalten hat.

Ein früher trainiertes Modell mit v_crash = 2200 ist auf der Bahn trotzdem abgeflogen. Es wurde ohne Latenz trainiert und hat das Gas deshalb zu spät weggenommen. In der echten Reaktionszeit von über 0,1 s gewinnt das Auto bei vollem Gas noch 650 bis 1000 mm/s dazu und kam so mit 2850 bis 3200 mm/s in die Kurve.

## Standardwerte

| Größe | Wert | Herkunft |
|---|---|---|
| Latenz | 0,11 s | Teammessung, Befehl bis Bewegung im Bild (eigene Messung: 0,08 s plus 0,05 s Mittelungsfenster) |
| Totzone | unter 19 % Gas fährt das Auto nicht | bisherige Simulation (Teammessung) |
| Ausrollverzögerung | 4900 mm/s² | 40 Ausrollvorgänge auf der Geraden |
| Kurvenverzögerung | 2700 mm/s² zusätzlich in jeder Kurve | Gerade gegen Kurve bei konstantem Gas |
| v_crash | 2400 mm/s | Rechtskurve, Innenspur, Einfahrt ausrollend |

K und T pro Gaswert, dazwischen linear interpoliert:

| Gas [%] | K [mm/s] | T [s] |
|---:|---:|---:|
| 19 | 0 | |
| 25 | 670 | 0,135 |
| 30 | 1460 | 0,265 |
| 33 | 1790 | 0,26 |
| 35 | 2020 | 0,345 |
| 40 | 2030 | 0,295 |
| 43 | 2050 | 0,235 |
| 50 | 2050 | 0,215 |
| 55 | 2130 | 0,185 |
| 60 | 2190 | 0,19 |
| 65 | 2430 | 0,195 |
| 70 | 2430 | 0,185 |
| 75 | 2480 | 0,18 |
| 80 | 2500 | 0,185 |
| 85 | 2670 | 0,175 |
| 90 | 3300 | 0,195 |
| 100 | 3300 | 0,145 |

## Offene Punkte

- Unsicher sind die Werte bei 25 % (das Auto fährt dort kaum), bei 55, 65, 75 und 80 % (je nur ein Durchgang) und bei 90 und 100 % (die Gerade ist zu kurz, um K wirklich zu erreichen).
- v_crash ist nur für Rechtskurven auf der Innenspur gemessen, und nur beim Einfahren ohne Gas. Mit Gas in der Kurve liegt die Grenze vermutlich niedriger.
- Die Kurvenverzögerung steigt mit dem Gas. Ein fester Wert ist eine Vereinfachung.
- Von Tag zu Tag schwanken die Werte um etwa 10 % (Schleifer, Reifen, Sauberkeit der Bahn). Die Simulation sollte die Werte beim Training leicht zufällig verändern, damit der Agent nicht auf genau diese Zahlen angewiesen ist.
- K und T sind mit 0,08 s Latenz angepasst, die Simulation rechnet mit 0,11 s. Wie stark das T verschiebt, ist noch nicht nachgerechnet.
- Die Werte sind noch nicht in `src/sim/environment.py` eingebaut.
