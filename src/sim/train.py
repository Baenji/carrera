from datetime import datetime
from stable_baselines3 import PPO
from environment import CarreraEnv
from stable_baselines3.common.env_util import make_vec_env
from stable_baselines3.common.vec_env import DummyVecEnv, SubprocVecEnv
from stable_baselines3.common.callbacks import EvalCallback 

if __name__ == "__main__":
    name = "ppo_" + datetime.now().strftime("%Y-%m-%d_%H-%M") # eindeutiger Name pro Training, z. B. ppo_2026-11-20_14-30

    # DummyVecEnv parallelisiert nicht
    env = make_vec_env(CarreraEnv, n_envs=8, vec_env_cls=DummyVecEnv) # erzeugt 8 Simulationen die abwechselnd je einen Schritt machen (nicht parallel) -> vielfältigere Daten pro Runde
    model = PPO("MlpPolicy", env,
                gamma= 0.9967, # wie stark zukünftige Rewards zählen
                n_steps= 768, # Schritt pro Simulattion vor jedem Lernen -> 8*768=6144 Erfahrungen pro Rollout -> danach wird gelernt
                verbose=1, tensorboard_log="./tb_logs/", # Terminal Ausgabe im Trainingsprozess + Log Dateien für TensorBoard
                learning_rate=1e-4, # Kleinere Learningrate ->  Gewichte werden nach einem Lernschritt weniger angepasst
                use_sde = True, # Exploration mit gSDE: Abweichung bleibt mehrere Schritte gleich (ohne gSDE Abweichung in jedem Schritt) -> damit das träge Auto spürbar reagiert
                sde_sample_freq= 24, # alle 24 Schritte neue Abweichung
                policy_kwargs=dict(log_std_init=-2)) # Startwert -> Streuung wird im Training mitgelernt und sinkt meist wenn der Agent sicherer wird -> TensorBoard: train/std

    # EvalCallback sorgt dafür das immer das beste Modell übernommen wird (sonst würden wir nur das letzte nehmen) - So schauen wir alle paar runden ist das aktuelle Modell besser als das zuvor gespeicherte? Wenn ja speichere das  wenn nein altes behalten
    eval_cb = EvalCallback(
        CarreraEnv(),                                  # eigenes Env nur zum Testen
        best_model_save_path=f"models/{name}",         # Ordner, darin liegt best_model.zip
        eval_freq=150_000 // 8,                         # alle 150k Schritte testen (zählt pro Env, daher // n_envs)
        n_eval_episodes=20,                            # über 20 Episoden mitteln
        deterministic=True,                            # ohne Rauschen testen, so wie du später fährst
    )

    # total_timesteps zählt env.step()-Aufrufe über alle Instanzen zusammen (1 Timestep = 1/60 s in einer Instanz)
    model.learn(total_timesteps=4_500_000, tb_log_name=name, callback=eval_cb)
    model.save(f"models/{name}") # wird nie überschrieben, weil jeder Name anders ist
    print(f"Modell gespeichert: models/{name}.zip")
