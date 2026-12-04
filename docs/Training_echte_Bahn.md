# Training auf der echten Bahn

- In der Simulation sind Physik, Latenz und Crashs nur nachgebaut. Auf der echten Bahn fährt das Modell deshalb anders, als es gelernt hat. Das Training auf der echten Bahn trainiert es dort weiter, wo es später fährt.
- Gestartet wird es in der [GUI](GUI.md) mit dem Knopf Train, ■ stoppt und speichert. Es trainiert das Modell, das gerade in der Seitenleiste gewählt ist. Das Ergebnis taucht als `ppo_<Datum>_bahn.zip` in der Modellauswahl auf.
- Der Code steht in `src/real_training/`, dazu kommt der Befehl `train` in `src/control.py`.
- Was wir aus `src/sim/` brauchen, ist kopiert. Solange dort noch gearbeitet wird, teilen wir keinen Code. Zusammengeführt wird, wenn beide Seiten fertig sind:

| in `src/sim/` | auf der echten Bahn |
| --- | --- |
| `observation_space`, `action_space` | gleich, sonst lässt sich das Sim-Modell nicht weitertrainieren |
| Reward: Geschwindigkeit mal dt mal 20, Crash −10 | gleich, dt kommt aus den Zeitstempeln der Snapshots |
| PPO-Hyperparameter | kommen beim Laden aus der Modelldatei |
| Streckengeometrie und State | `state.py` und `track_parts.py` |
| PT1-Physik und Throttle-Konstanten | das echte Auto |
| Crash bei zu hohem Tempo in der Kurve | `crash_detection.py` |
| Latenz-Puffer | die echte Latenz |
| zufälliger Start, Zeitlimit 20 s | siehe Episode beginnen und Lernen |
| 8 Envs parallel, EvalCallback | es gibt nur eine Bahn, und jede Auswertung kostet Fahrzeit |

<!-- Screenshot der GUI beim Training hier einfügen -->

## Der Weg zur Lösung

```mermaid
flowchart LR
    A["sim/ direkt<br/>mitbenutzen"] -->|"⇒ sim/ ändert sich<br/>noch laufend"| B["relevante Teile<br/>kopieren"]
    B -->|"⇒ eigenständiges Env:<br/>GUI sieht nichts"| C["Env über<br/>den Controller"]
    C -->|"⇒ Zeitlimit überflüssig,<br/>PPO hält zum Lernen<br/>ohnehin an"| D["Lern-Pause<br/>beendet die Episode"]
    D -->|"⇒ Strafe kommt bis zu<br/>1 s nach dem Crash"| E["Strafe im Rollout-Puffer<br/>zurückverlegen"]
```

---

## So funktioniert das Training

```mermaid
flowchart TD
    G(["Knopf Train"]) --> S["<b>Training starten</b><br/>Modell laden,<br/>eigener Thread"]
    S --> E["<b>Episode beginnen</b><br/>warten, bis das Auto<br/>auf der Spur steht"]
    E --> SCH["<b>Schritt</b><br/>Throttle senden,<br/>nächstes Kamerabild"]
    SCH -->|"kein Crash"| SCH
    SCH -->|"Crash erkannt"| C["<b>Crash-Strafe zurückverlegen</b><br/>auf den Schritt<br/>zum Crash-Zeitpunkt"]
    C --> E
    SCH -->|"n_steps gesammelt"| L["<b>Lernen</b><br/>Gas weg,<br/>PPO-Update"]
    L --> E
    STOP(["■"]) -.-> SP["<b>Speichern</b><br/>in die Modellauswahl"]

    classDef schritt fill:#cfe5f7,stroke:#0072b2,stroke-width:2px,color:#000
    classDef crash fill:#fde2b0,stroke:#b36b00,stroke-width:2px,color:#000
    classDef ende fill:#dee2e6,stroke:#495057,stroke-width:2px,color:#000
    class S,E,SCH,L,SP schritt
    class C crash
    class G,STOP ende
```

### Training starten

- `controller.start_training()` legt den Befehl `train` in die Queue und startet einen eigenen Trainings-Thread.
- Der Trainings-Thread lädt das Modell mit `PPO.load`. Die Hyperparameter (Learning Rate, gamma, gSDE, n_steps) kommen dabei aus der Modelldatei. Danach ruft er `model.learn()` auf.
- Das Sim-Modell wird weitertrainiert, nicht neu angefangen. 4,5 Mio. Schritte wie in der Simulation wären bei 60 fps etwa 21 Stunden Fahrt.
- Die Learning Rate bleibt wie in der Simulation:
  - Sie bestimmt, wie groß ein Update-Schritt ist, nicht wie schnell in Echtzeit gelernt wird.
  - Mit einem Env statt 8 sind die Gradienten verrauschter. Eine höhere Learning Rate würde das Rauschen verstärken.
  - Zu große Schritte würden zerstören, was das Modell in der Simulation gelernt hat.
  - Größere Fehler der Simulation, etwa eine fehlende Kurvenreibung, kann das Training auf der echten Bahn ohnehin kaum ausgleichen, auch nicht mit höherer Learning Rate. Das Modell streut beim Training nur noch um etwa 2 bis 4 Throttle-Stufen (gSDE, `log_std` um −3). PPO lernt nur aus Aktionen, die es ausprobiert, und ein ganz anderes Fahrverhalten probiert es so nicht aus. Solche Fehler werden in der Simulation behoben, auf der echten Bahn bleiben die letzten kleinen Anpassungen.
  - Ändern lässt sie sich beim Laden über `custom_objects`.

### Schritt

- Ein Schritt ist ein Kamerabild. gamma und `sde_sample_freq` sind auf 60 Schritte pro Sekunde abgestimmt, und die Kamera liefert 60 fps.
- Kamera und Arduino bedient weiter nur der Worker-Thread des Controllers. Worker und Env reichen sich Snapshot und Throttle über zwei Queues zu:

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

- Der Worker wartet nach jedem Bild höchstens 10 ms auf den Throttle, das Env braucht normalerweise unter 1 ms. Kommt nichts, geht das Gas auf 0:
  - wenn PPO gerade lernt,
  - wenn das Env auf das Auto wartet,
  - wenn das Training abgestürzt ist.
- Bilder, die liegen geblieben sind, während PPO gelernt hat, verwirft das Env vor dem nächsten Schritt.
- Der Reward ist derselbe wie in der Simulation: normierte Geschwindigkeit aus dem State mal Schrittdauer mal 20.
  - Die Schrittdauer kommt aus den Zeitstempeln der Snapshots, weil die Kamera nicht genau alle 16,7 ms ein Bild liefert.
- Ist das Auto kurz nicht erkannt, gibt es keinen State. Das Env gibt dann den letzten State zurück und keinen Reward. Dauert der Aussetzer zu lange, meldet die Crash-Erkennung einen Crash.
- Einen Latenz-Puffer wie in der Simulation braucht es nicht, die echte Bahn hat ihre Latenz von selbst.
- Der Throttle im Snapshot ist der, mit dem das Auto in diesem Bild gefahren ist. Die Crash-Erkennung muss prüfen, bevor das Env den Snapshot bekommt, und der neue Throttle kommt erst danach.

### Episode beginnen

- Einen zufälligen Start wie in der Simulation gibt es nicht. `reset()` wartet, bis das Auto 1 s lang auf der Spur erkannt ist. Dafür muss es einen State geben und das Auto nah genug an der Spur sein (`MAX_DISTANCE_TO_LANE_PX` aus der Crash-Erkennung).
  - Nach einem Crash muss jemand das Auto wieder einsetzen, die Statusleiste der GUI sagt das an.
  - Nach `no_reaction` steht das Auto meist noch auf der Spur, hängt aber fest. Würde die Episode dann einfach nach 1 s beginnen, bestrafte es sich immer wieder selbst. Deshalb muss das Auto erst einmal von der Spur weg (nicht erkannt oder zu weit weg), also angehoben oder umgesetzt werden.
  - Die eine Sekunde gibt Zeit, die Hand wegzunehmen.
  - Nach einer Lern-Pause steht das Auto schon auf der Spur und fährt von dort los. So verteilen sich die Startpunkte über die Strecke, ähnlich wie beim zufälligen Start in der Simulation.
- Zu Beginn jeder Episode setzt der Worker die Crash-Erkennung zurück. Geprüft wird nur, solange eine Episode läuft, beim Warten auf das Auto nicht.

### Crash-Strafe zurückverlegen

- Die Crash-Erkennung schlägt erst nach dem Crash an, bei `not_detected` etwa 0,5 s später, bei `no_reaction` noch später. Bis dahin hat das Env schon weitere Schritte mit normalem Reward an PPO gegeben.
- Die Strafe gehört aber an den Schritt, der zum Bild des Crash-Zeitpunkts geführt hat.
  - Diesen Zeitpunkt liefert die Crash-Erkennung in `crash.time_seconds`, schon um den Rückblick der Regel zurückverlegt (`CRASH_LOOKBACK_MS`).
  - Es ist dasselbe Bild, an dem die GUI den Crash-Punkt zeichnet. Wer den Rückblick so einstellt, dass der Crash-Punkt an der richtigen Stelle liegt, bringt damit auch die Strafe auf den richtigen Schritt.
- PPO sammelt n_steps Schritte im Rollout-Puffer und lernt erst danach. Wenn der Crash erkannt wird, stehen die Schritte seit dem Crash-Zeitpunkt also noch im Puffer:

```mermaid
flowchart LR
    A["Schritt 3<br/>normaler Reward"] --> B["Schritt 4<br/>Crash-Zeitpunkt:<br/>Strafe, Episodenende"]
    B --> C["Schritt 5<br/>ausgelassen"] --> D["Schritt 6<br/>ausgelassen"]
    D --> E["Schritt 7<br/>Crash erkannt,<br/>ausgelassen"] --> F["Schritt 8<br/>neue Episode"]

    classDef normal fill:#cfe5f7,stroke:#0072b2,stroke-width:2px,color:#000
    classDef crash fill:#fde2b0,stroke:#b36b00,stroke-width:2px,color:#000
    classDef ausgelassen fill:#dee2e6,stroke:#495057,stroke-width:2px,stroke-dasharray:6 4,color:#000
    class A,F normal
    class B crash
    class C,D,E ausgelassen
```

- Das Env zählt, wie viele seiner Schritte nach dem Crash-Zeitpunkt liegen, und meldet die Zahl zusammen mit dem Crash.
- Ein Callback gibt sie an den Rollout-Puffer weiter, bevor der aktuelle Schritt hineinkommt. Der Puffer
  - setzt die Strafe auf den Crash-Schritt,
  - beendet dort die Episode, damit die Returns nicht über den Crash hinausschauen,
  - lässt die Schritte danach beim Lernen aus.
- Warum auslassen und nicht mit Reward 0 behalten? Die Schritte zeigen nur noch das abfliegende oder stehende Auto. PPO würde sonst aus Aktionen lernen, die nichts mehr bewirkt haben.
- Liegt der Crash-Zeitpunkt vor dem Beginn der Episode, landet die Strafe auf ihrem ersten Schritt. Was noch weiter zurückliegt, gehört zum letzten Rollout und ist schon gelernt.

### Lernen

- Sind n_steps Schritte gesammelt, rechnet PPO ein Update. Beim Sim-Modell sind das 768 Schritte, etwa 13 s Fahrt. Während des Updates ruft niemand `step()` auf.
- Ohne neuen Throttle nimmt der Worker nach 10 ms das Gas weg, und das Auto rollt aus.
- Der erste Schritt nach der Pause liegt mehr als 0,1 s nach dem letzten. Das Env beendet die Episode dann mit `truncated` und ohne Reward, und die nächste beginnt aus dem Stand.
- Deshalb braucht es kein Zeitlimit pro Episode wie die 20 s in der Simulation.

### Speichern

- ■ legt `watch` in die Queue, und der Worker hört auf zu fahren.
- Das Env merkt beim Warten auf den nächsten Snapshot, dass `train` nicht mehr läuft, und beendet `model.learn()`.
- Das Modell kommt als `ppo_<Datum>_bahn.zip` neben die anderen Modelle und steht sofort in der Modellauswahl.
- Bricht das Training mit einem Fehler ab, wird das Modell trotzdem gespeichert, und die Statusleiste zeigt den Fehler.
- Den Verlauf von Reward und Episodenlänge zeigt TensorBoard, aus dem Ordner `src/real_training/` gestartet: `python -m tensorboard.main --logdir tb_logs`

### Stellschrauben

| Parameter | Standard | Wirkung |
| --- | --- | --- |
| Wartezeit auf den Throttle (`TRAINING_THROTTLE_WAIT_SECONDS`, control.py) | 10 ms | so lange wartet der Worker nach jedem Bild auf das Env, danach Gas weg |
| Stopp-Prüfung (`TRAINING_STOP_CHECK_SECONDS`, control.py) | 1 s | so schnell merkt das Env, dass ■ gedrückt wurde |
| längster Schritt (`MAX_STEP_SECONDS`) | 0,1 s | länger zwischen zwei Schritten heißt: PPO hat gelernt, die Episode endet |
| Zeit auf der Spur vor einer Episode (`ON_LANE_SECONDS`) | 1 s | Zeit, die Hand nach dem Einsetzen wegzunehmen |
| Crash-Strafe (`CRASH_PENALTY`) | −10 | wie in der Simulation |
| Reward pro Sekunde bei Höchstgeschwindigkeit (`REWARD_PER_SECOND_AT_MAX_SPEED`) | 20 | wie in der Simulation |

## Grenzen und offene Punkte

- Bisher nur mit einer simulierten Bahn statt Kamera und Arduino getestet, noch nicht an der echten Bahn.
- Ausgelassene Schritte zählen trotzdem zu den n_steps eines Rollouts. Crasht das Auto oft, braucht ein Update entsprechend mehr Fahrzeit.
- Während PPO lernt, rechnet ein zweiter Thread im selben Prozess, im Test sanken die fps dabei etwas. Beim Sammeln der Schritte lernt PPO nicht, dann sollten die 60 fps halten. Das muss an der Bahn geprüft werden.
- Der erste Schritt nach einer Lern-Pause fährt kurz mit einer Aktion, die PPO aus dem State vor der Pause gewählt hat.
- Die Hyperparameter sind auf die Simulation abgestimmt und an der Bahn noch nicht ausprobiert.
- Während des Trainings gibt es keine Auswertung. Ob das Modell besser geworden ist, zeigen danach Fahren und Rundenzeiten in der GUI. Später soll das Frontend auch Hyperparameter und einen Vorher-nachher-Vergleich zeigen.
