"""
test_umgebung.py – prüft die Umgebung vor dem ersten Training (ohne KI).

Start (Webots mit worlds/pib_greifen.wbt muss offen sein), PowerShell:
  & $WC --robot-name=pib test_umgebung.py

Erwartung: Der Würfel erscheint dreimal an anderer Stelle, in anderer Farbe und
Größe, der grüne Punkt markiert den Griffpunkt darüber. pib bewegt den Arm
zufällig. Im Terminal steht, wie jede Episode endete.
"""

from pib_greifen_env import PibGreifenEnv


def ergebnis(info):
    if info["is_success"]:
        return "Griffposition erreicht"
    if info["selbstkollision"]:
        return "Selbstkollision"
    if info["umgestossen"]:
        return "Würfel verschoben"
    if info["tisch"]:
        return "Podest berührt"
    return "Zeit abgelaufen"


def main():
    env = PibGreifenEnv()
    env.sup.simulationSetMode(env.sup.SIMULATION_MODE_REAL_TIME)
    env.reset(options={"ziel_seed": 0})
    selbst, tisch = env.kontakte()
    hand, normale, _ = env.hand_lage()
    print(f"Grundhaltung: Hand bei {[round(float(v), 2) for v in hand]}, "
          f"Selbstkollision: {selbst}, Podest berührt: {tisch}")
    if selbst:
        print("ACHTUNG: Schon die Grundhaltung meldet Selbstkollision – Kollisionsquader prüfen.")

    for episode in range(3):
        env.reset()
        print(f"Episode {episode + 1}: Würfel {env.groesse * 100:.1f} cm bei "
              f"{[round(float(v), 2) for v in env.wuerfel_start]}")
        for _ in range(env.max_schritte):
            _, belohnung, fertig, abgeschnitten, info = env.step(env.action_space.sample())
            if fertig or abgeschnitten:
                break
        info["is_success"] = info["is_success"] and not fertig
        print(f"  {ergebnis(info)} nach {env.schritte} Schritten, "
              f"Abstand {info['abstand'] * 100:.1f} cm")
    print("Umgebung funktioniert.")


if __name__ == "__main__":
    main()
