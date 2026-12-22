"""Startet TensorBoard und das Training zusammen.

TensorBoard läuft nur so lange wie dieses Skript: Nach dem Training wartet es auf Enter und beendet
TensorBoard dann, bei Strg+C sofort. Läuft noch ein TensorBoard von einem früheren Start (z. B. weil
das Terminal einfach geschlossen wurde), wird es vorher beendet. Dafür merkt sich das Skript die
Prozess-ID in tb_logs/tensorboard.pid.

Start aus dem Ordner src/sim/:
  python start_training.py
"""

import os
import signal
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ordner = Path(__file__).parent   # der Ordner src/sim/
pid_datei = ordner / "tb_logs" / "tensorboard.pid"


def altes_tensorboard_beenden():
    """Beendet das TensorBoard vom letzten Start, falls es noch läuft."""
    if not pid_datei.exists():
        return
    alte_pid = int(pid_datei.read_text())
    try:
        os.kill(alte_pid, signal.SIGTERM)
        print(f"Altes TensorBoard beendet (PID {alte_pid})")
        time.sleep(1)   # Port 6006 freigeben lassen
    except (ProcessLookupError, OSError):
        pass            # läuft schon nicht mehr
    pid_datei.unlink()


altes_tensorboard_beenden()
pid_datei.parent.mkdir(exist_ok=True)
tensorboard = subprocess.Popen([sys.executable, "-m", "tensorboard.main", "--logdir", "tb_logs"], cwd=ordner)
pid_datei.write_text(str(tensorboard.pid))   # damit der nächste Start es beenden kann

try:
    time.sleep(3)                                              # kurz warten, bis TensorBoard bereit ist
    webbrowser.open("http://localhost:6006")                   # Browser öffnen
    subprocess.run([sys.executable, "train.py"], cwd=ordner)   # Training
    input("\nTraining fertig. [Enter] beendet TensorBoard.")   # bis dahin kann man sich die Kurven noch anschauen
except KeyboardInterrupt:
    print()
finally:
    # Läuft auch bei Strg+C oder einem Fehler im Training
    tensorboard.terminate()
    tensorboard.wait()
    pid_datei.unlink(missing_ok=True)
    print("TensorBoard beendet")
