# Training auf der echten Bahn

- In der Simulation sind Physik, Latenz und Crashs nur nachgebaut. Das Training auf der echten Bahn trainiert ein Sim-Modell dort weiter, wo es später fährt.
- Gestartet in der [GUI](GUI.md) mit Train, ■ stoppt und speichert. Trainiert wird das Modell, das in der Seitenleiste gewählt ist.
- Code: `src/real_training/`, dazu der Befehl `train` in `src/control.py`.
- Was aus `src/sim/` gebraucht wird, ist kopiert, nicht geteilt, solange dort noch gearbeitet wird:

| in `src/sim/` | auf der echten Bahn |
| --- | --- |
| `observation_space`, `action_space` | gleich, sonst lässt sich das Sim-Modell nicht weitertrainieren |
| Reward: Geschwindigkeit mal dt mal 20, Crash -10 | gleich, dt aus den Zeitstempeln der Snapshots |
| PPO-Hyperparameter | kommen aus der Modelldatei |
| PT1-Physik, Latenz-Puffer | das echte Auto, die echte Latenz |
| Crash bei zu hohem Tempo in der Kurve | [Crash-Erkennung](Crash_Erkennung.md) |
| zufälliger Start, Zeitlimit 20 s | siehe Episode beginnen und Lernen |
| 8 Envs parallel | es gibt nur eine Bahn |

<!-- Screenshot der GUI beim Training hier einfügen -->

## Der Weg zur Lösung

```mermaid
flowchart LR
    A["sim/ direkt<br/>mitbenutzen"] -->|"⇒ sim/ ändert sich<br/>noch laufend"| B["relevante Teile<br/>kopieren"]
    B -->|"⇒ eigenständiges Env:<br/>GUI sieht nichts"| C["Env über<br/>den Controller"]
    C -->|"⇒ Zeitlimit überflüssig,<br/>PPO hält zum Lernen<br/>ohnehin an"| D["Lern-Pause<br/>beendet die Episode"]
    D -->|"⇒ Crash wird erst bis zu<br/>1 s später erkannt,<br/>Strafe landet auf<br/>dem falschen Schritt"| E["Strafe im Rollout-Puffer<br/>zurückverlegen"]
    E -->|"⇒ nach no_reaction bleibt<br/>das Auto auf der Spur:<br/>etwa jede Sekunde<br/>ein neuer Crash"| F["nach no_reaction<br/>erst von der Spur<br/>nehmen"]
```

---

## So funktioniert das Training

```mermaid
flowchart TD
    G(["Knopf Train"]) --> S["<b>Training starten</b><br/>Modell laden,<br/>eigener Thread"]
    S --> E["<b>Episode beginnen</b><br/>warten, bis das Auto<br/>auf der Spur steht"]
    E --> SCH["<b>Schritt</b><br/>Throttle senden,<br/>nächstes Kamerabild"]
    SCH -->|"kein Crash"| SCH
    SCH -->|"Crash erkannt"| C["<b>Crash-Strafe zurückverlegen</b><br/>auf den Schritt,<br/>der zum Crash geführt hat"]
    C --> E
    SCH -->|"n_steps gesammelt"| L["<b>Lernen</b><br/>Gas weg,<br/>PPO-Update"]
    L --> E
    STOP(["■"]) -.-> SP["<b>Speichern</b><br/>neben die anderen Modelle"]

    classDef schritt fill:#cfe5f7,stroke:#0072b2,stroke-width:2px,color:#000
    classDef crash fill:#fde2b0,stroke:#b36b00,stroke-width:2px,color:#000
    classDef ende fill:#dee2e6,stroke:#495057,stroke-width:2px,color:#000
    class S,E,SCH,L,SP schritt
    class C crash
    class G,STOP ende
```

### Training starten

- Der Controller startet einen eigenen Trainings-Thread. Der lädt das Modell mit `PPO.load`, die Hyperparameter kommen aus der Modelldatei, und ruft `model.learn()` auf.
- Das Sim-Modell wird weitertrainiert, nicht neu angefangen.
- Die Learning Rate bleibt wie in der Simulation:
  - Mit einem Env statt 8 sind die Gradienten verrauschter, eine höhere Learning Rate würde das verstärken und zerstören, was das Modell gelernt hat.
  - Das Modell streut nur noch um etwa 2 bis 4 Throttle-Stufen. Ein ganz anderes Fahrverhalten probiert es so gar nicht aus. Große Fehler der Simulation werden dort behoben, auf der Bahn bleiben die letzten Anpassungen.

### Schritt

- Ein Schritt ist ein Kamerabild. gamma ist auf 60 Schritte pro Sekunde abgestimmt, und die Kamera liefert 60 fps.
- Kamera und Arduino bedient weiter nur der Worker-Thread. Worker und Env reichen sich Snapshot und Throttle über zwei Queues zu:

```mermaid
sequenceDiagram
    participant ENV as Env im Trainings-Thread
    participant W as Worker in control.py
    participant HW as Kamera und Arduino

    loop pro Kamerabild
        HW-->>W: Kamerabild
        Note over W: Snapshot mit State,<br/>Crash-Erkennung
        W-->>ENV: Snapshot
        Note over ENV: Reward,<br/>PPO wählt die Aktion
        ENV->>W: Throttle
        W->>HW: Throttle
    end
```

- Der Worker wartet nach jedem Bild höchstens 10 ms auf den Throttle, normal braucht das Env unter 1 ms. Kommt nichts, geht das Gas auf 0, etwa wenn PPO gerade lernt.
- Reward wie in der Simulation: normierte Geschwindigkeit mal Schrittdauer mal 20. Die Schrittdauer kommt aus den Zeitstempeln, weil die Kamera nicht exakt alle 16,7 ms liefert.
- Ist das Auto kurz nicht erkannt, gibt das Env den letzten State zurück und keinen Reward. Dauert es zu lange, meldet die Crash-Erkennung einen Crash.

### Episode beginnen

- Kein zufälliger Start: `reset()` wartet, bis das Auto 1 s lang auf der Spur erkannt ist. Die Sekunde gibt Zeit, nach dem Einsetzen die Hand wegzunehmen.
- Nach einem Crash setzt jemand das Auto wieder ein, die Statusleiste sagt das an.
- Nach no_reaction steht das Auto meist noch auf der Spur und hängt fest. Im ersten Test kam so etwa jede Sekunde ein neuer Crash. Deshalb muss es erst einmal von der Spur weg, also angehoben werden.
- Nach einer Lern-Pause fährt das Auto von dort los, wo es steht. So verteilen sich die Startpunkte über die Strecke, ähnlich wie beim zufälligen Start in der Simulation.

### Crash-Strafe zurückverlegen

![Die Strafe landet auf dem Schritt vor dem Crash-Zeitpunkt minus Rückblick](img/strafe_zurueckverlegen.svg)

- Jedes Kästchen ist ein Schritt, also ein Kamerabild. Blau: normaler Reward. Orange: Crash-Schritt mit Strafe -10, dort endet die Episode. Grau: ausgelassen.
- Der Crash-Schritt ist der letzte vor Crash-Zeitpunkt minus Rückblick. Erkannt wird der Crash erst in Schritt 7.
- Die Crash-Erkennung schlägt erst nach ihrer Wartezeit an. Bis dahin hat das Env schon weitere Schritte mit normalem Reward an PPO gegeben.
- Die Strafe gehört an den Schritt, der zum Crash geführt hat:
  - Die [Crash-Erkennung](Crash_Erkennung.md#crash-zeitpunkt) liefert das erste auffällige Bild, zum Beispiel das letzte Bild mit erkanntem Auto.
  - Die verursachende Aktion liegt noch davor, wegen der Latenz von etwa 110 ms. Deshalb zieht das Env einen Rückblick pro Regel ab (`CRASH_LOOKBACK_MS`).
- PPO lernt erst, wenn n_steps Schritte gesammelt sind. Bei der Erkennung stehen die Schritte seit dem Crash also noch im Rollout-Puffer. Der Puffer
  - setzt die Strafe auf den Crash-Schritt,
  - beendet dort die Episode, damit die Returns nicht über den Crash hinausschauen,
  - lässt die Schritte danach beim Lernen aus.
- Warum auslassen statt mit Reward 0 behalten? Die Schritte zeigen nur noch das abfliegende Auto. PPO würde sonst aus Aktionen lernen, die nichts mehr bewirkt haben.

### Lernen

- Sind n_steps gesammelt (beim Sim-Modell 768, etwa 13 s Fahrt), rechnet PPO ein Update. Während der Zeit kommt kein Throttle, das Auto rollt aus.
- Der erste Schritt nach der Pause liegt mehr als 0,1 s nach dem letzten. Das Env beendet die Episode dann mit `truncated`, die nächste beginnt aus dem Stand.
- Deshalb braucht es kein Zeitlimit pro Episode wie die 20 s in der Simulation.

### Speichern

- ■ beendet `model.learn()`, das Modell kommt als `ppo_<Datum>_bahn.zip` neben die anderen. In der Modellauswahl erscheint es nach einem Neustart der GUI.
- Auch bei einem Absturz des Trainings wird gespeichert. Den Verlauf zeigt TensorBoard (`src/real_training/tb_logs`).

### Stellschrauben

| Parameter | Standard | Wirkung |
| --- | --- | --- |
| `TRAINING_THROTTLE_WAIT_SECONDS` (control.py) | 10 ms | so lange wartet der Worker auf das Env, danach Gas weg |
| `MAX_STEP_SECONDS` | 0,1 s | längerer Schritt heißt: PPO hat gelernt, die Episode endet |
| `ON_LANE_SECONDS` | 1 s | Zeit auf der Spur vor einer Episode |
| `CRASH_PENALTY` | -10 | wie in der Simulation |
| `CRASH_LOOKBACK_MS` | not_detected 50 ms, off_lane 125 ms, no_reaction 200 ms | so weit vor dem Crash-Zeitpunkt landet die Strafe |

## Ergebnis des ersten Tests

- 4.12., das Sim-Modell `ppo_2026-12-01_16-13.zip` 70 Updates lang nachtrainiert, etwa 19 Minuten.
- Im Training wurden die Episoden länger, also weniger Crashs. Der Critic hat sich angepasst (`explained_variance` von etwa 0 auf 0,48), das Tempo stieg um etwa 3 %.
- Danach beide Modelle mit ▶ gefahren, mit der korrigierten Geschwindigkeits-Heatmap:

| Sim-Modell | nachtrainiert |
| --- | --- |
| ![Sim-Modell mit Geschwindigkeits-Heatmap](img/vergleich_sim_modell.png) | ![Nachtrainiertes Modell mit Geschwindigkeits-Heatmap](img/vergleich_bahn_modell.png) |

| | Sim-Modell | nachtrainiert |
| --- | --- | --- |
| beste Runde | 2,34 s | 2,27 s |
| langsamste Stelle | 1,4 m/s | 1,4 m/s |
| schnellste Stelle | 2,2 m/s | 2,4 m/s |

- Dieselbe Strategie, die Farben liegen an denselben Stellen. Das nachtrainierte Modell holt seine Zeit auf den Geraden.
- Etwa 3 % schnellere Runden, passend zum Tempo im Training. Bei so wenig Streuung feinert das Training nach, eine neue Strategie findet es nicht.
- Noch nicht belastbar: je eine Fahrt mit wenigen Runden, und ein warmer Motor zieht weniger Leistung. Für einen fairen Vergleich beide Modelle abwechselnd über etwa 20 Runden fahren.

## Grenzen

- Der Motor wird beim Training warm und schwächer. Für ein finales Modell Pausen zum Abkühlen einplanen.
- Der Rückblick ist eine feste Zeit, der Wert für no_reaction nur geschätzt.
- Während des Trainings gibt es keine Auswertung, ob das Modell besser wird, zeigen erst Fahren und Rundenzeiten.
