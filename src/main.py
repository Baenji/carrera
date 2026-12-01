"""Terminal-Frontend, bis es gui.py gibt: bedient den Controller genau wie später die GUI.

Aus dem Ordner src/ starten:
  python main.py

Befehle, jeweils mit Enter:
  e   Strecke einrichten (Spur aus config.LANE), das Auto fährt dabei eine langsame Runde
  s   Langsam zum Start fahren und dort anhalten
  f   Fahren
  x   Stopp
  t   Telemetrie einmal ausgeben
  q   Beenden (Strg+C ebenso)

Der Controller arbeitet im Hintergrund weiter, während hier auf die Eingabe gewartet wird.
"""

from __future__ import annotations

from control import Controller

MENU = "\n[e] Einrichten  [s] Zum Start  [f] Fahren  [x] Stopp  [t] Telemetrie  [q] Beenden: "


def format_number(value: float | None, digits: int = 0) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def print_telemetry(controller: Controller) -> None:
    telemetry = controller.get_telemetry()
    print(
        f"Befehl {telemetry.running_command}, {telemetry.fps} fps, "
        f"Arduino {'verbunden' if telemetry.arduino_connected else 'fehlt'}, "
        f"Strecke {'eingerichtet' if telemetry.lane_polygon is not None else 'fehlt'}"
    )
    snapshot = telemetry.snapshot
    if snapshot is not None:
        speed_m_per_s = None if snapshot.speed_mm_per_s is None else snapshot.speed_mm_per_s / 1000
        print(
            f"Auto {'nicht erkannt' if snapshot.position_px is None else snapshot.position_px}, "
            f"Position {format_number(snapshot.position_mm)} mm, "
            f"Geschwindigkeit {format_number(speed_m_per_s, 2)} m/s, "
            f"State {snapshot.state}, Aktion {format_number(snapshot.action, 2)}, "
            f"Throttle {snapshot.throttle}"
        )
    if telemetry.message:
        print(f"Meldung: {telemetry.message}")
    if not telemetry.worker_running:
        print("Die Steuerung ist abgestürzt (Fehler steht oben im Terminal), bitte neu starten.")


def main() -> None:
    controller = Controller()
    actions = {
        "e": controller.start_track_setup,
        "s": controller.start_drive_to_start,
        "f": controller.start_driving,
        "x": controller.stop,
    }
    try:
        while True:
            command = input(MENU).strip().lower()
            if command == "q":
                break
            if command == "t":
                print_telemetry(controller)
            elif command in actions:
                actions[command]()
    except (KeyboardInterrupt, EOFError):
        print()
    finally:
        controller.close()


if __name__ == "__main__":
    main()
