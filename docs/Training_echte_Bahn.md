# Training auf der echten Bahn

- In der Simulation sind Physik, Latenz und Crashs nur nachgebaut. Auf der echten Bahn fährt das Modell deshalb anders, als es gelernt hat. Das Training auf der echten Bahn trainiert es dort weiter, wo es später fährt.
- Gestartet wird es in der [GUI](GUI.md) mit dem Knopf Train, ■ stoppt und speichert. Es trainiert das Modell, das gerade in der Seitenleiste gewählt ist. Das Ergebnis taucht als `ppo_<Datum>_bahn.zip` in der Modellauswahl auf, sobald die GUI neu gestartet ist.
- Der Code steht in `src/real_training/`, dazu kommt der Befehl `train` in `src/control.py`.
- Was wir aus `src/sim/` brauchen, ist kopiert. Solange dort noch gearbeitet wird, teilen wir keinen Code. Zusammengeführt wird, wenn beide Seiten fertig sind:

| in `src/sim/` | auf der echten Bahn |
| --- | --- |
| `observation_space`, `action_space` | gleich, sonst lässt sich das Sim-Modell nicht weitertrainieren |
| Reward: Geschwindigkeit mal dt mal 20, Crash −10 | gleich, dt kommt aus den Zeitstempeln der Snapshots |
| PPO-Hyperparameter | kommen beim Laden aus der Modelldatei |
| Streckengeometrie und State | `state.py` und `track_parts.py` |
| PT1-Physik und Throttle-Konstanten | das echte Auto |
| Crash bei zu hohem Tempo in der Kurve | [Crash-Erkennung](Crash_Erkennung.md) |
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

- `controller.start_training()` legt den Befehl `train` in die Queue und startet einen eigenen Trainings-Thread.
- Der Trainings-Thread lädt das Modell mit `PPO.load`. Die Hyperparameter (Learning Rate, gamma, gSDE, n_steps) kommen dabei aus der Modelldatei. Danach ruft er `model.learn()` auf.
- Das Sim-Modell wird weitertrainiert, nicht neu angefangen.
- Die Learning Rate bleibt wie in der Simulation:
  - Sie bestimmt, wie groß ein Update-Schritt ist, nicht wie schnell in Echtzeit gelernt wird.
  - Mit einem Env statt 8 sind die Gradienten verrauschter. Eine höhere Learning Rate würde das Rauschen verstärken.
  - Zu große Schritte würden zerstören, was das Modell in der Simulation gelernt hat.
  - Größere Fehler der Simulation, etwa eine fehlende Kurvenreibung, kann das Training auf der echten Bahn ohnehin kaum ausgleichen, auch nicht mit höherer Learning Rate. Das Modell streut beim Training nur noch um etwa 2 bis 4 Throttle-Stufen (gSDE, `log_std` um −3). PPO lernt nur aus Aktionen, die es ausprobiert, und ein ganz anderes Fahrverhalten probiert es so nicht aus. Solche Fehler werden in der Simulation behoben, auf der echten Bahn bleiben die letzten kleinen Anpassungen.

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

### Episode beginnen

- Einen zufälligen Start wie in der Simulation gibt es nicht. `reset()` wartet, bis das Auto 1 s lang auf der Spur erkannt ist. Dafür muss es einen State geben und das Auto nah genug an der Spur sein (`MAX_DISTANCE_TO_LANE_PX` aus der Crash-Erkennung).
  - Nach einem Crash muss jemand das Auto wieder einsetzen, die Statusleiste der GUI sagt das an.
  - Nach `no_reaction` steht das Auto meist noch auf der Spur, hängt aber fest. Beginnt die Episode dann einfach nach 1 s, bestraft es sich immer wieder selbst. Im ersten Test an der Bahn kam so etwa jede Sekunde ein neues `no_reaction`. Deshalb muss das Auto erst einmal von der Spur weg (nicht erkannt oder zu weit weg), also angehoben oder umgesetzt werden.
  - Die eine Sekunde gibt Zeit, die Hand wegzunehmen.
  - Nach einer Lern-Pause steht das Auto schon auf der Spur und fährt von dort los. So verteilen sich die Startpunkte über die Strecke, ähnlich wie beim zufälligen Start in der Simulation.
- Zu Beginn jeder Episode setzt der Worker die Crash-Erkennung zurück. Geprüft wird nur, solange eine Episode läuft, beim Warten auf das Auto nicht.

### Crash-Strafe zurückverlegen

- Die Crash-Erkennung schlägt erst nach dem Crash an, bei `not_detected` etwa 0,5 s später, bei `no_reaction` noch später. Bis dahin hat das Env schon weitere Schritte mit normalem Reward an PPO gegeben.
- Die Crash-Erkennung kann das allein nicht lösen. Sie muss abwarten, damit kurze Aussetzer des Trackings kein Crash sind, und bis dahin hat PPO die Schritte schon bekommen.
- Die Strafe gehört an den Schritt, der zum Crash geführt hat:
  - Die [Crash-Erkennung](Crash_Erkennung.md) liefert in `crash.time_seconds` das erste auffällige Bild, zum Beispiel das letzte Bild, in dem das Auto noch zu sehen war.
  - Die Aktion, die den Crash verursacht hat, liegt noch etwas davor: Zwischen Throttle und Kamerabild vergeht die Latenz von etwa 110 ms, und off_lane erkennt das Auto erst, wenn es schon deutlich neben der Spur ist.
  - Deshalb zieht das Env noch einen Rückblick pro Regel ab (`CRASH_LOOKBACK_MS`). Die Werte für not_detected und off_lane hat das Team an der Bahn eingestellt, der Wert für no_reaction ist aus Latenz plus Zeitfenster der Geschwindigkeit geschätzt.
- PPO sammelt n_steps Schritte im Rollout-Puffer und lernt erst danach. Wenn der Crash erkannt wird, stehen die Schritte seit dem Crash also noch im Puffer:

```mermaid
flowchart LR
    A["Schritt 3<br/>normaler Reward"] --> B["Schritt 4<br/>verursacht den Crash:<br/>Strafe, Episodenende"]
    B --> C["Schritt 5<br/>ausgelassen"] --> D["Schritt 6<br/>ausgelassen"]
    D --> E["Schritt 7<br/>Crash erkannt,<br/>ausgelassen"] --> F["Schritt 8<br/>neue Episode"]

    classDef normal fill:#cfe5f7,stroke:#0072b2,stroke-width:2px,color:#000
    classDef crash fill:#fde2b0,stroke:#b36b00,stroke-width:2px,color:#000
    classDef ausgelassen fill:#dee2e6,stroke:#495057,stroke-width:2px,stroke-dasharray:6 4,color:#000
    class A,F normal
    class B crash
    class C,D,E ausgelassen
```

- Das Env zählt, wie viele seiner Schritte nach dem Crash-Zeitpunkt minus Rückblick liegen, und meldet die Zahl zusammen mit dem Crash.
- Ein Callback gibt sie an den Rollout-Puffer weiter, bevor der aktuelle Schritt hineinkommt. Der Puffer
  - setzt die Strafe auf den Crash-Schritt,
  - beendet dort die Episode, damit die Returns nicht über den Crash hinausschauen,
  - lässt die Schritte danach beim Lernen aus.
- Warum auslassen und nicht mit Reward 0 behalten? Die Schritte zeigen nur noch das abfliegende oder stehende Auto. PPO würde sonst aus Aktionen lernen, die nichts mehr bewirkt haben.
- Liegt dieser Zeitpunkt vor dem Beginn der Episode, landet die Strafe auf ihrem ersten Schritt. Was noch weiter zurückliegt, gehört zum letzten Rollout und ist schon gelernt.

### Lernen

- Sind n_steps Schritte gesammelt, rechnet PPO ein Update. Beim Sim-Modell sind das 768 Schritte, etwa 13 s Fahrt. Während des Updates ruft niemand `step()` auf.
- Ohne neuen Throttle nimmt der Worker nach 10 ms das Gas weg, und das Auto rollt aus.
- Der erste Schritt nach der Pause liegt mehr als 0,1 s nach dem letzten. Das Env beendet die Episode dann mit `truncated` und ohne Reward, und die nächste beginnt aus dem Stand.
- Deshalb braucht es kein Zeitlimit pro Episode wie die 20 s in der Simulation.
- Das Update rechnet ein zweiter Thread im selben Prozess. Solange das Auto steht, sinken die fps deshalb auf etwa 40 bis 50. Sobald es wieder fährt, lernt PPO nicht mehr, und die Kamera liefert zuverlässig ihre 60 fps.

### Speichern

- ■ legt `watch` in die Queue, und der Worker hört auf zu fahren.
- Das Env merkt beim Warten auf den nächsten Snapshot, dass `train` nicht mehr läuft, und beendet `model.learn()`.
- Das Modell kommt als `ppo_<Datum>_bahn.zip` neben die anderen Modelle in `src/sim/valid_model/`. Die GUI liest die Modellauswahl nur beim Start, deshalb taucht es erst nach einem Neustart von `gui.py` auf.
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
| Rückblick pro Regel (`CRASH_LOOKBACK_MS`) | not_detected 50 ms, off_lane 125 ms, no_reaction 200 ms | so weit vor dem Crash-Zeitpunkt der Crash-Erkennung landet die Strafe |
| Reward pro Sekunde bei Höchstgeschwindigkeit (`REWARD_PER_SECOND_AT_MAX_SPEED`) | 20 | wie in der Simulation |

## Ergebnis des ersten Tests

- Am 4.12. an der echten Bahn: das Sim-Modell `ppo_2026-12-01_16-13.zip` 70 Updates lang nachtrainiert, etwa 19 Minuten. Das Ergebnis ist `ppo_2026-12-04_16-15_bahn.zip`.
- Im Training:
  - Der Critic hat sich an die echte Bahn angepasst (`explained_variance` stieg von etwa 0 auf 0,48).
  - Die Episoden wurden länger, es gab also weniger Crashs.
  - Der Reward pro Schritt, also das Tempo, stieg nur um etwa 3 %.
- Danach sind beide Modelle mit ▶ gefahren, mit der Heatmap Geschwindigkeit korrigiert (siehe [Heatmaps](GUI_Heatmap.md)):

| Sim-Modell | nachtrainiert |
| --- | --- |
| ![Sim-Modell ppo_2026-12-01_16-13 mit Geschwindigkeits-Heatmap](img/vergleich_sim_modell.png) | ![Nachtrainiertes Modell ppo_2026-12-04_16-15_bahn mit Geschwindigkeits-Heatmap](img/vergleich_bahn_modell.png) |

| | Sim-Modell | nachtrainiert |
| --- | --- | --- |
| letzte Runde | 2,39 s | 2,30 s |
| beste Runde | 2,34 s | 2,27 s |
| Skala der Heatmap: langsamste Stelle | 1,4 m/s | 1,4 m/s |
| Skala der Heatmap: schnellste Stelle | 2,2 m/s | 2,4 m/s |

- Beide Modelle fahren dieselbe Strategie. Die Farben liegen an denselben Stellen: langsam (blau) in den Kurven, schnell (orange) auf den Geraden.
- Die Farbskala passt sich an die Werte an. Vergleichen lassen sich deshalb nur die Zahlen an der Legende, nicht die Farben selbst:
  - Die langsamste Stelle ist bei beiden gleich schnell.
  - Die schnellste Stelle ist beim nachtrainierten Modell schneller. Es holt seine Zeit also eher auf den Geraden als in den Kurven.
- Die Runden sind etwa 3 bis 4 % schneller. Das passt zum Tempo im Training.
- Bei so wenig Streuung feinert das Training nur nach, eine neue Strategie findet es nicht (siehe Training starten).
- Belastbar ist der Vergleich noch nicht. Es ist je eine Fahrt mit wenigen Runden, und ob der Motor bei beiden gleich warm war, ist nicht festgehalten. Direkt nach dem Training fuhr das Sim-Modell mit heißem Motor nur 2,42 s als beste Runde. Für einen fairen Vergleich beide Modelle abwechselnd fahren und über etwa 20 Runden mitteln.

## Grenzen und offene Punkte

- Der Motor wird beim Training warm und zieht dann weniger Leistung. Das Modell lernt also auf einem Auto, das langsam schwächer wird. Für ein finales Modell Pausen zum Abkühlen einplanen.
- Der Rückblick ist eine feste Zeit. Ob er bei jedem Tempo und in jeder Kurve gleich gut passt, ist nicht geprüft. Der Wert für no_reaction ist nur geschätzt.
- Der Crash-Punkt in der GUI zeigt den Crash-Zeitpunkt ohne Rückblick. Wo die Strafe genau landet, sieht man dort nicht.
- Ausgelassene Schritte zählen trotzdem zu den n_steps eines Rollouts. Crasht das Auto oft, braucht ein Update entsprechend mehr Fahrzeit.
- Der erste Schritt nach einer Lern-Pause fährt kurz mit einer Aktion, die PPO aus dem State vor der Pause gewählt hat.
- Die Hyperparameter stammen aus der Simulation. Im ersten Test hat das Modell damit kontrolliert gelernt (`approx_kl` um 0,01, `clip_fraction` um 0,1), andere Werte sind nicht ausprobiert.
- Während des Trainings gibt es keine Auswertung. Ob das Modell besser geworden ist, zeigen danach Fahren und Rundenzeiten in der GUI. Später soll das Frontend auch Hyperparameter und einen Vorher-nachher-Vergleich zeigen.
