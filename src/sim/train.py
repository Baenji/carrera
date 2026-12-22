from datetime import datetime
import torch
from stable_baselines3 import PPO, SAC
from environment import CarreraEnv
from stable_baselines3.common.env_util import make_vec_env
from stable_baselines3.common.vec_env import DummyVecEnv, SubprocVecEnv
from stable_baselines3.common.callbacks import EvalCallback

# Welcher Algorithmus trainiert wird: "ppo" oder "sac"
ALGORITHM = "sac"

if __name__ == "__main__":
    # Die Netze sind winzig: Das Verteilen auf mehrere CPU-Threads kostet mehr Zeit, als es bringt
    torch.set_num_threads(1)

    name = f"{ALGORITHM}_" + datetime.now().strftime("%Y-%m-%d_%H-%M") # eindeutiger Name pro Training, z. B. ppo_2026-11-20_14-30

    if ALGORITHM == "ppo":
        # PPO ist On-Policy: sammelt n_steps pro Env, lernt daraus und wirft die Daten weg -> braucht viele Schritte, mehrere Envs helfen
        n_envs = 8
        total_timesteps = 2_500_000
    elif ALGORITHM == "sac":
        # SAC ist Off-Policy: speichert alle Erfahrungen im Replay Buffer und lernt immer wieder daraus -> braucht deutlich weniger Schritte
        # 8 Envs: pro Lernschritt kommen 8 neue Erfahrungen dazu statt einer -> ca. 8x schneller
        n_envs = 8
        total_timesteps = 500_000
    else:
        raise ValueError(f"Unbekannter Algorithmus: {ALGORITHM}")

    # DummyVecEnv parallelisiert nicht
    env = make_vec_env(CarreraEnv, n_envs=n_envs, vec_env_cls=DummyVecEnv) # erzeugt n_envs Simulationen die abwechselnd je einen Schritt machen (nicht parallel) -> vielfältigere Daten pro Runde

    if ALGORITHM == "sac":
        model = SAC("MlpPolicy", env,
                gamma=0.9967, # wie bei PPO: hängt an dt, ca. 5 s Vorausschau
                learning_rate=1e-4, # kleiner als der Standard 3e-4: mit 3e-4 sprang der critic_loss und das Training brach mittendrin ein
                buffer_size=300_000, # so viele Erfahrungen werden gespeichert, die ältesten fallen raus
                learning_starts=5_000, # die ersten Schritte nur zufällig fahren und sammeln, erst dann lernen
                batch_size=512, # Erfahrungen pro Gradientenschritt, zufällig aus dem Buffer gezogen -> Mittelwert über mehr Erfahrungen, ruhigere Gradienten
                train_freq=1, # nach jeder Runde (ein Schritt in allen n_envs, also 8 Erfahrungen) ...
                gradient_steps=1, # ... ein Lernschritt
                tau=0.005, # wie schnell das Zielnetz dem gelernten Netz nachzieht (klein = stabiler)
                verbose=1, tensorboard_log="./tb_logs/",
                use_sde=False) # SAC regelt die Exploration selbst über ent_coef. Mit gSDE blieb das Rauschen bei 0,13 hängen und ent_coef fiel auf fast 0 -> das Modell probierte nichts Neues mehr
    else:
        model = PPO("MlpPolicy", env,
                gamma= 0.9967, # wie stark zukünftige Rewards zählen
                n_steps= 768, # Schritt pro Simulattion vor jedem Lernen -> 8*768=6144 Erfahrungen pro Rollout -> danach wird gelernt
                batch_size=256, # Erfahrungen pro Gradientenschritt -> 6144/256 = 24 Schritte pro Epoche (statt 96 bei 64), schneller und ruhiger
                target_kl=0.04, # bricht die Lernrunde ab, sobald sich die Policy zu stark ändert -> weniger Einbrüche im Training (TensorBoard: train/approx_kl)
                verbose=1, tensorboard_log="./tb_logs/", # Terminal Ausgabe im Trainingsprozess + Log Dateien für TensorBoard
                learning_rate=2.5e-4, # Kleinere Learningrate ->  Gewichte werden nach einem Lernschritt weniger angepasst
                use_sde = True, # Exploration mit gSDE: Abweichung bleibt mehrere Schritte gleich (ohne gSDE Abweichung in jedem Schritt) -> damit das träge Auto spürbar reagiert
                sde_sample_freq= 24, # alle 24 Schritte neue Abweichung
                policy_kwargs=dict(log_std_init=-2)) # Startwert -> Streuung wird im Training mitgelernt und sinkt meist wenn der Agent sicherer wird -> TensorBoard: train/std

    # EvalCallback sorgt dafür das immer das beste Modell übernommen wird (sonst würden wir nur das letzte nehmen) - So schauen wir alle paar runden ist das aktuelle Modell besser als das zuvor gespeicherte? Wenn ja speichere das  wenn nein altes behalten
    eval_cb = EvalCallback(
        CarreraEnv(),                                  # eigenes Env nur zum Testen
        best_model_save_path=f"models/{name}",         # Ordner, darin liegt best_model.zip
        eval_freq=25_000 // n_envs,                    # alle 25k Schritte testen (zählt pro Env, daher // n_envs)
        n_eval_episodes=50,                            # über 50 Episoden mitteln: Start und Startgeschwindigkeit sind zufällig, mit 20 schwankte der Mittelwert stärker als der Fortschritt
        deterministic=True,                            # ohne Rauschen testen, so wie du später fährst
    )

    # total_timesteps zählt env.step()-Aufrufe über alle Instanzen zusammen (1 Timestep = 1/60 s in einer Instanz)
    model.learn(total_timesteps=total_timesteps, tb_log_name=name, callback=eval_cb)
    model.save(f"models/{name}") # wird nie überschrieben, weil jeder Name anders ist
    print(f"Modell gespeichert: models/{name}.zip")


# TensorBoard, Gruppe train/ (wie das Lernen selbst läuft):
#   explained_variance    wie gut die Value-Funktion die tatsächlichen Returns vorhersagt (1 = perfekt, 0 = nutzlos)
#                         sollte gegen 0,8 bis 1 steigen. Bleibt es um 0 oder wird negativ, lernt der Kritiker nichts
#   value_loss            Fehler der Value-Funktion
#                         sollte grob sinken. Sprünge sind normal, wenn sich das Verhalten ändert
#   policy_gradient_loss  Verlust der Policy, allein schwer zu deuten, nicht überbewerten
#   approx_kl             wie stark sich die Policy pro Lernrunde ändert
#                         klein, etwa unter 0,02. Große Werte heißen zu große Sprünge, dann hilft eine kleinere Learning Rate
#   clip_fraction         Anteil der Schritte, bei denen PPO die Änderung begrenzen musste (clip_range)
#                         etwa 0,05 bis 0,2. Dauerhaft hoch heißt: Die Policy will sich zu stark ändern
#   entropy_loss          negative Entropie, also wie zufällig die Policy noch ist
#                         steigt meist langsam Richtung 0: Die Policy wird sicherer und probiert weniger aus
#   std                   Stärke des Explorationsrauschens (wegen gSDE), sinkt typischerweise im Lauf des Trainings
#   loss                  Gesamtverlust aus den Teilen oben, kaum aussagekräftig
#   learning_rate         aktuelle Lernrate, hier konstant 1e-4
#   n_updates             Anzahl Lernschritte bisher, nur ein Zähler
#
# TensorBoard, Gruppe time/:
#   fps                   Timesteps pro Sekunde, also wie schnell das Training läuft. Nur für die Laufzeit interessant