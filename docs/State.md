# State

- Das Modell sieht weder das Kamerabild noch die Position auf der Strecke. Es bekommt drei Zahlen zwischen 0 und 1: wie viel Kurve noch vor dem Auto liegt, wie weit es bis zur nächsten Kurve ist und wie schnell das Auto fährt. Das ist der State.
- Der State beschreibt die Lage zur nächsten Kurve und nicht die Stelle auf einer bestimmten Strecke. Ein Modell, das damit lernt, ist deshalb nicht an eine Strecke gebunden.
- Die wichtigste Anforderung: An der echten Bahn muss der State für dieselbe Lage exakt dieselben Zahlen ergeben wie in der Simulation, in der das Modell trainiert wurde. Sonst fährt es anders, als es gelernt hat, und es gibt keine Fehlermeldung.
- Der Code steht in `src/state.py`, die Teillängen kommen aus `src/track_parts.py`. Genutzt wird der State beim Fahren in `src/control.py`, beim [Training auf der echten Bahn](Training_echte_Bahn.md) in `src/real_training/environment.py` und im Messskript `experiments/lap_times/measure_lap_times.py`.
- Zum Ausprobieren ohne Modell zeigt `python -m state`, aus dem Ordner `src/` gestartet, den State live an, während man mit dem Handregler fährt. Die Strecke muss vorher in der [GUI](GUI.md) eingerichtet sein.

<!-- Screenshot von "python -m state" beim Fahren hier einfügen -->

## Der Weg zur Lösung

```mermaid
flowchart LR
    A["Fortschritt in Prozent<br/>der Runde"] -->|"⇒ zeigt nicht,<br/>wo die Kurven sind"| B["Kurvenrest und<br/>Distanz zur<br/>nächsten Kurve"]
    B -->|"⇒ Kurven sind<br/>innen und außen<br/>verschieden lang"| C["Teillängen je Spur<br/>aus track_parts.py"]
    C -->|"⇒ die Simulation<br/>rechnet mit<br/>eigenem Code"| D["gleiche Rechnung<br/>und Normierung wie<br/>die Simulation,<br/>dagegen getestet"]
```

---

## So funktioniert der State

```mermaid
flowchart TD
    P(["Snapshot der Perception<br/>Position in mm, Geschwindigkeit"]) --> F{"Position und<br/>Geschwindigkeit da?"}
    F -->|"nein"| K["<b>Kein State</b><br/>snapshot.state bleibt None"]
    F -->|"ja"| T["<b>Aktuelles Teil finden</b><br/>in welchem Teil<br/>steht das Auto?"]
    V["<b>Strecke vorbereiten</b><br/>Anfang und Ende<br/>jedes Teils in mm"] --> T
    T --> D["<b>Kurvenrest und Distanz<br/>zur nächsten Kurve</b><br/>in mm"]
    D --> N["<b>Normieren</b><br/>auf 0 bis 1"]
    N --> S(["State im Snapshot<br/>Kurvenrest, nächste Kurve,<br/>Geschwindigkeit"])
    SIM(["CarreraEnv in der Simulation"]) -.-> A["<b>Abgleich mit der Simulation</b><br/>muss exakt gleich rechnen"]
    A -.-> N

    classDef schritt fill:#cfe5f7,stroke:#0072b2,stroke-width:2px,color:#000
    classDef fehlt fill:#fde2b0,stroke:#b36b00,stroke-width:2px,color:#000
    classDef ende fill:#dee2e6,stroke:#495057,stroke-width:2px,color:#000
    class V,T,D,N,A schritt
    class K fehlt
    class P,F,S,SIM ende
```

### Strecke vorbereiten

- Aus `tag_list` und Spur holt `track_parts.calculate_part_lengths` die Länge jedes Teils auf der Spur, auf der das Auto fährt.
  - Geraden sind auf beiden Spuren gleich lang.
  - Eine Kurve ist auf der inneren Spur kürzer als auf der äußeren. Welche Spur in einer Kurve innen liegt, hängt von der Kurvenrichtung ab: Die rechte Spur ist in Rechtskurven innen und in Linkskurven außen.
- Die Längen werden aufsummiert. So bekommt jedes Teil einen Anfang und ein Ende in mm, gezählt ab dem Anfang des Startteils. Dort beginnt auch die `tag_list`, und dort setzt die Perception den Nullpunkt der Position.
- Die ersten Teile der aktuellen Strecke auf der rechten Spur:

| Teil | Start | lange Gerade | R | R | L | lange Gerade |
| --- | --- | --- | --- | --- | --- | --- |
| von bis (mm) | 0 bis 114 | 114 bis 456 | 456 bis 682,2 | 682,2 bis 908,4 | 908,4 bis 1224,1 | 1224,1 bis 1566,1 |

- Das wird pro Strecke nur einmal gerechnet und dann zwischengespeichert (`lru_cache`), denn der State wird bei jedem Kamerabild gebraucht, also 60-mal pro Sekunde.

### Aktuelles Teil finden

- Nach einer Runde beginnt die Position wieder bei 0. Was über die Spurlänge hinausgeht, wird deshalb abgezogen.
- Gesucht ist das Teil, dessen Anfang als letzter vor der Position liegt. Weil die Anfänge sortiert sind, geht das mit einer binären Suche (`np.searchsorted`), ohne alle Teile durchzugehen.

### Kurvenrest und Distanz zur nächsten Kurve

- Kurvenrest: In einer Kurve der Weg bis zu ihrem Ende, auf einer Geraden 0.
- Distanz zur nächsten Kurve: der Rest des aktuellen Teils plus alle Geraden bis zur nächsten Kurve. Das gilt auch, wenn das Auto gerade in einer Kurve ist.
- Jedes Teil zählt einzeln, auch zwei Kurven direkt hintereinander. Dann sind Kurvenrest und Distanz zur nächsten Kurve gleich groß, und genau daran erkennt das Modell, dass gleich die nächste Kurve kommt. So rechnet auch die Simulation.

| Position | Teil | Kurvenrest | Distanz zur nächsten Kurve |
| --- | --- | --- | --- |
| 200 mm | lange Gerade | 0 | 256 mm, danach kommt eine R |
| 500 mm | erste R | 182,2 mm | 182,2 mm, danach kommt direkt die zweite R |
| 1000 mm | L | 224,1 mm | 566,1 mm, dazwischen liegt eine lange Gerade |

### Normieren

- Die beiden Distanzen werden durch `MAX_DISTANCE_MM` geteilt, die Geschwindigkeit durch `MAX_SPEED_MM_PER_S`. Ein neuronales Netz lernt besser, wenn alle Eingänge in einem ähnlichen Bereich liegen.
- Alles wird auf 0 bis 1 begrenzt. Was darüber liegt, wird 1, kleine negative Geschwindigkeiten durch das Zittern der Messung werden 0.
- Die Grenze für die Distanz ist so gewählt, dass auf der aktuellen Strecke nichts abgeschnitten wird: Die längste Distanz zur nächsten Kurve ist dort etwa 1250 mm, vom Anfang der R vor den drei langen Geraden bis zur nächsten Kurve.
- Ergebnis ist ein Array aus drei `float32`-Werten, genau das Format der Simulation. Bei 1000 mm und 1,7 m/s ist das `[0,178, 0,449, 0,5]`.
- Die Grenze für die Geschwindigkeit ist die gemessene Höchstgeschwindigkeit des Autos bei Vollgas (siehe `experiments/FAHRPHYSIK.md`).
- Die normierte Geschwindigkeit ist auch der Reward beim Training auf der echten Bahn. Die Normierung wirkt also nicht nur auf das, was das Modell sieht, sondern auch auf das, wofür es belohnt wird.

### Kein State

- Fehlt die Position oder die Geschwindigkeit, bleibt `snapshot.state` leer (`None`). Das passiert,
  - wenn das Auto nicht erkannt ist,
  - im ersten Bild nach einem Aussetzer, denn die Geschwindigkeit braucht mindestens zwei Bilder,
  - direkt nach dem Start aus demselben Grund.
- Erfunden wird nichts. Im Vorprojekt floss bei einem nicht erkannten Auto die Position (0, 0) als echte Messung weiter. „Nicht erkannt“ ist deshalb hier kein Wert, sondern das Fehlen eines States.
- Was die anderen daraus machen:
  - Fahren: Die Steuerung nimmt das Gas weg.
  - Training auf der echten Bahn: Das Env gibt den letzten State zurück und vergibt keinen Reward.
  - Dauert der Aussetzer zu lange, meldet die [Crash-Erkennung](Crash_Erkennung.md) einen Crash.

### Abgleich mit der Simulation

```mermaid
flowchart LR
    subgraph Training["Training in der Simulation"]
        E["CarreraEnv<br/>_get_obs()"] --> M1["Modell lernt"]
    end
    subgraph Bahn["Fahren an der echten Bahn"]
        P["Perception"] --> S["state.py<br/>calculate_state()"] --> M2["Modell fährt"]
    end
    E -.-|"muss exakt<br/>gleich rechnen"| S

    classDef sim fill:#cfe5f7,stroke:#0072b2,stroke-width:2px,color:#000
    classDef bahn fill:#fde2b0,stroke:#b36b00,stroke-width:2px,color:#000
    class E,M1 sim
    class P,S,M2 bahn
```

- Zwischen Simulation und `state.py` gibt es keine Verbindung im Code. Die Simulation hat ihre eigene Kopie der Rechnung (`_update_distances`, `_get_obs`, eigene Teillängen und eigene Normierung). Die einzige Verbindung ist das trainierte Modell, das an der Bahn die Zahlen erwartet, die es in der Simulation gesehen hat.
- Gleich gehalten wird das von Hand, deshalb ist es getestet: Bei gleichen Konstanten liefern `state.py` und `_get_obs()` für 20 000 zufällige Positionen und Geschwindigkeiten exakt denselben State.
- Später soll die Simulation `calculate_state()` direkt aufrufen. Dann gibt es die Rechnung nur noch einmal, und Abweichungen sind ausgeschlossen.
- Gleich gerechnet heißt nicht gleiche Werte im Betrieb. Die Simulation kennt Position und Geschwindigkeit exakt, an der Bahn kommen sie aus der Kamera:
  - Die Position ist Polygon-Anteil mal Spurlänge und kann an manchen Stellen einige Zentimeter danebenliegen.
  - Die Geschwindigkeit ist über ein kurzes Zeitfenster gemittelt und kommt dadurch etwas später an als in der Simulation.
  - Beide Werte zittern ein wenig, in der Simulation nicht.

### Stellschrauben

| Parameter | Standard | Wirkung |
| --- | --- | --- |
| `MAX_DISTANCE_MM` (state.py) | 1260 mm | Normierung beider Distanzen, muss gleich `d_max` der Simulation sein |
| `MAX_SPEED_MM_PER_S` (state.py) | 3400 mm/s | Normierung der Geschwindigkeit, muss gleich `v_max` der Simulation sein, mit der das Modell trainiert wurde |
| Spur (`LANE`, config.py) | rechts | entscheidet, welche Kurven innen und welche außen liegen |
| Teillängen (track_parts.py) | Geraden 114, 171, 342 mm, Kurven 226,2 mm innen und 315,7 mm außen | gemessen am Set „DTM High Speed Showdown“ |

## Grenzen und offene Punkte

- Die Normierung steht an zwei Stellen und muss von Hand gleich gehalten werden. Stand 14.12. passt sie wieder: Simulation und `state.py` nutzen beide 3400 mm/s, nachdem die Höchstgeschwindigkeit neu gemessen wurde.
  - Modelle, die vor dem 08.12. trainiert wurden, haben noch 3200 mm/s gelernt und sehen an der Bahn jetzt eine um etwa 6 % zu niedrige Geschwindigkeit. Dazu gehört `ppo_2026-12-01_16-13.zip`, das `control.py` beim Start lädt.
  - Welche Normierung ein Modell braucht, steht nicht in der Modelldatei.
- Auch die Teillängen stehen doppelt, in `track_parts.py` und in der Simulation.
- Der State sagt nicht, ob die nächste Kurve innen oder außen liegt. Vor einer Kurve kann das Modell deshalb nicht unterschiedlich stark bremsen, erst in der Kurve verrät der Kurvenrest ihre Länge. Ein vierter Wert dafür bräuchte Simulation, `state.py` und ein neues Training.
- Auf einer Strecke mit längeren Geraden als heute würde die Distanz zur nächsten Kurve über 1260 mm liegen und bei 1 abgeschnitten. Das Modell könnte dort lange und sehr lange Geraden nicht unterscheiden.
