import sys
from pathlib import Path
import numpy as np
import matplotlib.pyplot as plt
from stable_baselines3 import PPO, SAC, TD3
from environment import CarreraEnv

# Welches Modell? Entweder als Argument angeben (python evaluate.py models/ppo_...zip),
# sonst wird automatisch das neueste aus models/ genommen
if len(sys.argv) > 1:
    pfad = Path(sys.argv[1])
else:
    pfad = max(Path("models").glob("*.zip"), key=lambda p: p.stat().st_mtime)
print(f"Lade Modell: {pfad}")

env = CarreraEnv()
# Der Algorithmus steht vorne im Namen (td3_..., sac_..., sonst PPO). Bei best_model.zip steht er im Ordnernamen.
# PPO.load kann kein TD3- oder SAC-Modell laden, weil deren Netze anders aufgebaut sind.
modell_name = pfad.parent.name if pfad.name == "best_model.zip" else pfad.name
if modell_name.startswith("td3_"):
    model = TD3.load(pfad)
elif modell_name.startswith("sac_"):
    model = SAC.load(pfad)
else:
    model = PPO.load(pfad)

# Eine Episode fahren und alles mitschreiben
obs, _ = env.reset(seed=0) # seed 0 sorgt dafür, das alle Modelle für Evaluate an der selben Stelle mit der selben Geschwindigkeit starten
pos, speed, throttle, done = [], [], [], False 
while not done:
    action, _ = model.predict(obs, deterministic=True) # Über Predict und dem State als Parameter liefert das Model die entsprechende Aktion (deterministic = True -> Es wird nicht exploriert)
    obs, r, term, trunc, _ = env.step(action)
    # Für eine Episode werden Listen mit Werten für pos, speed und throttle angelegt
    pos.append(env._pos)
    speed.append(env._speed)
    throttle.append((float(action[0]) + 1) / 2 * 100)
    # Sobald die Episode endet (durch terminated oder trucated), wird done gesetzt und die while-Schleife wird verlassen
    done = term or trunc
t = np.arange(len(speed)) * env.dt # Zeitpunkte (relevant für fig 2 und 3) bei dt = 1/60 -> 1/60, 2/60, .... n/60

fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(12, 9)) # 3 Plots in einem Fenster

# 1) Geschwindigkeit über Streckenposition, Kurven orange hinterlegt
for s, e, kurve in zip(env.seg_start, env.seg_end, env.is_curve):
    if kurve:
        ax1.axvspan(s, e, color="orange", alpha=0.2) # Einen orangenen Balken für die Kurven (s,e für start- und endposition der Kurven)

# scatter-Argumente:
#   pos             x-Achse: Position auf der Strecke
#   speed           y-Achse: Geschwindigkeit
#   c=t             Farbe jedes Punkts aus der Zeit t (c = color)
#   cmap="viridis"  Farbverlauf von Dunkelviolett (kleine Werte) über Grün bis Gelb (große Werte)
#   s=8             Punktgröße (s = size)
punkte = ax1.scatter(pos, speed, c=t, cmap="viridis", s=8)   # Farbe = Zeit (spätere Runden heller)
fig.colorbar(punkte, ax=ax1, label="Zeit [s]") # zeichnet neben das Diagramm einen Balken mit dem Farbverlauf und einer Zeitachse
ax1.axhline(env.v_crash, color="red", ls="--", label="v_crash")
ax1.set(xlabel="Position [mm]", ylabel="Geschwindigkeit [mm/s]", title="Speed über Strecke (orange = Kurve)")
ax1.legend()

# 2) Geschwindigkeit über Zeit
ax2.plot(t, speed)
ax2.axhline(env.v_crash, color="red", ls="--")
ax2.set(xlabel="Zeit [s]", ylabel="Geschwindigkeit [mm/s]")

# 3) Gewählter Throttle über Zeit
ax3.plot(t, throttle, color="green")
ax3.set(xlabel="Zeit [s]", ylabel="Throttle [%]", ylim=(0, 100))

fig.suptitle(f"{pfad.stem}: " + ("CRASH" if term else "Episode ohne Crash"))
plt.tight_layout()
plt.show()
