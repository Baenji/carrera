# Systemarchitektur

- Eine Webcam filmt die Bahn von oben. Pro Kamerabild entscheidet das Modell, wie viel Gas das Auto bekommt, und ein Arduino stellt die Bahnspannung ein.
- Trainiert wird das Modell in einer eigenen Simulation und danach auf der echten Bahn weiter.
- Code in `src/`, gestartet wird `gui.py` aus dem Ordner `src/` (siehe README).

## Anforderungen

Das Team hat die nicht-funktionalen Anforderungen priorisiert, daraus folgt die Architektur:

| Anforderung | Folge | umgesetzt |
| --- | --- | --- |
| Fehlertoleranz | Aussetzer abfangen, „Auto nicht erkannt“ ist ein eigener Zustand | Position `None` statt (0, 0), ohne State kein Gas, Gas 0 bei Absturz und Beenden, Crash-Erkennung |
| Performance | kurzer Echtzeitpfad, vom Frontend entkoppelt | alte Bilder werden verworfen statt gestaut, die GUI wartet nie |
| Benutzbarkeit | es braucht eine GUI | Knöpfe statt Terminal, Statuswerte, Heatmaps |

## Der Weg zur Lösung

```mermaid
flowchart LR
    A["Experiment-Skripte,<br/>jedes für sich"] -->|"⇒ kein Gesamtablauf,<br/>jedes öffnet selbst<br/>die Kamera"| B["Architekturentwurf,<br/>Anforderungen<br/>priorisiert"]
    B -->|"⇒ nur Entwurf,<br/>der Code steckt<br/>in den Skripten"| C["Skripte zu Modulen,<br/>Perception als<br/>Generator"]
    C -->|"⇒ Werte verschiedener<br/>Module stammen aus<br/>verschiedenen Bildern"| D["ein Snapshot<br/>pro Bild"]
    D -->|"⇒ Frontend bräuchte<br/>Kamera, Modell<br/>und Arduino"| E["Controller als<br/>einzige Schnittstelle,<br/>Worker-Thread"]
    E -->|"⇒ Training und Crash-<br/>Erkennung brauchen<br/>die Hardware auch"| F["beide laufen<br/>über den Controller"]
```

---

## So funktioniert das System

```mermaid
flowchart LR
    KAM[("Kamera")] -->|"Bild, 60 fps"| PER["<b>Wahrnehmung</b><br/>perception/"]
    PER -->|"Snapshot"| ST["<b>State</b><br/>state.py"]
    ST -->|"Snapshot + State"| CON["<b>Steuerung</b><br/>control.py"]
    CON <-->|"State, Aktion"| MOD[("Modell")]
    CON -->|"Snapshot"| CD["<b>Crash-Erkennung</b><br/>crash_detection.py"]
    CON -->|"Throttle 0 bis 100"| HW["<b>Hardware</b><br/>arduino.py, Arduino, Bahn"]
    GUI["<b>Frontend</b><br/>gui.py"] -->|"Befehle"| CON
    CON -.->|"letzter Snapshot,<br/>30 Hz"| GUI
    TR["<b>Training</b><br/>sim/, real_training/"] -.->|"Modell"| MOD
    CON -.->|"echte Bahn:<br/>Snapshot"| TR
    TR -.->|"Throttle"| CON

    classDef echtzeit fill:#cfe5f7,stroke:#0072b2,stroke-width:2px,color:#000
    classDef rand fill:#fde2b0,stroke:#b36b00,stroke-width:2px,color:#000
    classDef extern fill:#dee2e6,stroke:#495057,stroke-width:2px,color:#000
    class PER,ST,CON,HW echtzeit
    class CD,GUI,TR rand
    class KAM,MOD extern
```

- Blau ist der Echtzeitpfad, er läuft für jedes Kamerabild. Gestrichelt läuft nur bei Bedarf oder in einem anderen Takt.

### Wahrnehmung

- Findet das Auto im Bild und rechnet seine Position in mm ab dem Start und seine Geschwindigkeit aus.
- Ein synchroner Generator: pro Kamerabild ein Snapshot, kein eigener Thread, keine Queue.
- Details: [Perception](Perception.md).

### State

- Was das Modell sieht, jeweils auf 0 bis 1 normiert: Rest der aktuellen Kurve, Weg bis zur nächsten Kurve, Geschwindigkeit.
- Berechnet aus der Position in mm und der `tag_list` der Streckenerkennung, mit den Teilelängen aus `track_parts.py`.
- Dieselbe Rechnung wie in der Simulation. Nur so sieht das Modell an der Bahn genau die Zahlen, mit denen es trainiert wurde.
- Der State ist streckenrelativ und hängt nicht an einer Position im Bild. So soll das Modell auch auf anderen Strecken fahren können.

### Steuerung

- `control.py` verbindet alles und ist die einzige Schnittstelle fürs Frontend.
- Ein Befehl läuft, bis ein neuer kommt oder er fertig ist: `watch` (zuschauen), `drive`, `battle` (Rennen gegen das Player-Car), `set_up_track`, `drive_to_start`, `train`.
- Ohne Befehl läuft `watch`, damit es immer ein Live-Bild gibt. Stopp ist einfach der Befehl `watch`.
- Beim Fahren pro State eine Aktion von -1 bis 1, linear umgerechnet in Throttle 0 bis 100, genau wie in der Simulation. Ohne State gibt es kein Gas.
- Nach jedem Befehl, auch bei einem Fehler, wird das Gas auf 0 gesetzt.

#### Snapshot-Kette

```mermaid
flowchart LR
    P["perception/<br/>Bild, Zeit, Position,<br/>Geschwindigkeit,<br/>Abstand zur Spur"] --> S["state.py<br/>+ State"]
    S --> C["control.py<br/>+ Aktion, Throttle"]
    C --> CD["crash_detection.py<br/>+ Crash"]
    CD --> F(["fertiger Snapshot"])
    F --> G["gui.py,<br/>Trainings-Env"]

    classDef station fill:#cfe5f7,stroke:#0072b2,stroke-width:2px,color:#000
    classDef ende fill:#dee2e6,stroke:#495057,stroke-width:2px,color:#000
    class P,S,C,CD station
    class F,G ende
```

- Pro Kamerabild entsteht ein Snapshot, und jede Station hängt ihren Teil an. Alle Werte gehören so sicher zum selben Bild.
- Der fertige Snapshot wird mit einer einzigen Zuweisung abgelegt und danach nie mehr verändert. Das Frontend sieht den alten oder den neuen, nie einen halben.
- Verworfen als zu kompliziert: ein eigener „letzter Messwert“ pro Modul und Publish-Subscribe.

#### Threads

```mermaid
flowchart LR
    subgraph GT ["GUI-Thread"]
        G["gui.py<br/>Timer, 30 Hz"]
    end
    subgraph WT ["Worker-Thread"]
        W["control.py<br/>Kamera, Modell,<br/>Arduino"]
    end
    subgraph TT ["Trainings-Thread"]
        E["real_training/<br/>Env, PPO"]
    end
    G -->|"Befehl in die Queue"| W
    W -->|"letzter Snapshot"| G
    W <-->|"zwei Queues:<br/>Snapshot, Throttle"| E

    classDef thread fill:#cfe5f7,stroke:#0072b2,stroke-width:2px,color:#000
    class G,W,E thread
```

- Kamera und Arduino bedient nur der Worker-Thread. Zwei Threads am selben Gerät gibt es so nicht.
- Die GUI legt einen Befehl ab und kehrt sofort zurück. Etwa 30-mal pro Sekunde holt sie den letzten fertigen Snapshot und wartet nie auf ein neues Bild.
- 30 Hz reichen fürs Auge. Mehr würde die Steuerung bremsen: In einem Python-Prozess rechnet immer nur ein Thread (Global Interpreter Lock), die Threads entkoppeln nur das Warten.

### Crash-Erkennung

- Prüft pro Bild drei Regeln: Auto zu lange nicht erkannt, zu weit neben der Spur, Gas ohne Bewegung.
- Liest nur den fertigen Snapshot, braucht also weder Kamera noch Modell.
- Details: [Crash-Erkennung](Crash_Erkennung.md).

### Aufzeichnung

- `run_recorder.py` schreibt bei `drive`, `battle` und `train` jeden fertigen Snapshot als CSV-Zeile nach `runs/`, zum Debuggen und um Modelle zu vergleichen.
- Dazu kommen Modell, Strecke, Spur und Git-Commit, denn zwei Fahrten sind nur unter gleichen Bedingungen vergleichbar.
- Gespeichert werden nur Rohwerte. Rundenzeiten oder Aussetzer lassen sich daraus später berechnen.
- Das Kamerabild fehlt, es wären etwa 10 GB pro Minute. Warum das Auto in einem Bild nicht erkannt wurde, sieht man deshalb nicht.

### Hardware

- `arduino.py` schickt den Throttle als Zeile `<0-100>` mit 9600 Baud. Die Firmware `carrera_pwm_controller.ino` macht daraus ein PWM-Signal auf Pin 11, das die Bahnspannung stellt.
- Beim Beenden setzt `arduino.py` die Bahn auf 0, damit das Auto nicht weiterfährt.

#### Latenz

- Gemessen über die ganze Kette mit `experiments/latency/measure_latency.py`: Throttle aus dem Stand hochsetzen, warten, bis die Perception Bewegung sieht. Etwa 110 ms, recht konstant.
- Darin steckt alles: Serial, Arduino, Motor, Belichtung, Kamera, USB und Bildverarbeitung.
- Weil aus dem Stand gemessen wird, ist das eine obere Grenze.
- Was daraus folgt:
  - Simulation: Das Modell bekommt seine Beobachtung um 0,11 s verzögert (etwa 7 Schritte), damit es mit der Verzögerung der echten Bahn umgehen lernt.
  - Crash-Erkennung: no_reaction wartet 0,5 s, länger als Latenz plus Anfahren.
  - Training auf der echten Bahn: Die Strafe für einen Crash wird ein Stück zurückverlegt.
  - Heatmap Throttle: Sie zeigt, wo das Modell entschieden hat, nicht wo das Gas wirkt.

### Frontend

- `gui.py` mit PySide6 und pyqtgraph: Kamerabild mit Spur und Auto-Punkt, Statuswerte, Knöpfe, Heatmaps.
- Kennt nur den Controller. Kamera, Modell und Arduino fasst sie nie an.
- Details: [GUI](GUI.md), [Heatmaps](GUI_Heatmap.md).

### Training

- `src/sim/`: eigene Simulation als Gymnasium-Env, trainiert mit PPO aus Stable-Baselines3. Das Ergebnis ist eine Modelldatei.
- `src/real_training/`: trainiert ein Modell aus der Simulation auf der echten Bahn weiter. Kamera und Arduino laufen dabei über den Controller, damit die GUI das Training zeigt.
- Details: [Training auf der echten Bahn](Training_echte_Bahn.md).

### Stellschrauben

| Parameter | Standard | Wirkung |
| --- | --- | --- |
| Kamera | 1280 × 720, 60 fps | ein Snapshot pro Bild |
| `TELEMETRY_INTERVAL_MS` (gui.py) | 33 ms | wie oft die GUI den Controller abfragt |
| `MODEL_FILE` (control.py) | Modell beim Start | in der GUI umschaltbar |
| `BAUDRATE` (arduino.py) | 9600 | muss zur Firmware passen |
