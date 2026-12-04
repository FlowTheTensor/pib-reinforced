"""
test_umgebung.py – prüft die Umgebung vor dem ersten Training (ohne KI).

Start (Webots mit der passenden Welt muss offen sein), PowerShell:
  & $WC --robot-name=pib rl\\test_umgebung.py            # Übergabe (worlds/pib_uebergabe.wbt)
  & $WC --robot-name=pib rl\\test_umgebung.py greifen    # Podest-Aufgabe (worlds/pib_greifen.wbt)

Übergabe – Erwartung: Der Würfel schwebt ruhig in der „Menschenhand“; einmal wird er direkt auf
pibs Handfläche gelegt und pib schließt die Finger (meist gehalten); danach zufällige Bewegungen.

Greifen –
Erwartung: Der Würfel erscheint dreimal an anderer Stelle, in anderer Farbe und
Größe, der grüne Punkt markiert den Griffpunkt darüber. pib bewegt den Arm
zufällig. Im Terminal steht, wie jede Episode endete.
"""

import sys

import numpy as np


def ergebnis(info):
    if "losgelassen" in info:                      # Aufgabe Übergabe
        if info["is_success"]:
            return "Würfel übernommen und gehalten"
        if info["selbstkollision"]:
            return "Selbstkollision"
        if info["runtergefallen"]:
            return "Würfel heruntergefallen"
        return "Zeit abgelaufen, Mensch hält den Würfel noch"
    if info["is_success"]:
        return "Griffposition erreicht"
    if info["selbstkollision"]:
        return "Selbstkollision"
    if info["umgestossen"]:
        return "Zeit abgelaufen, Würfel verschoben"
    return "Zeit abgelaufen"


def main_uebergabe():
    from pib_uebergabe_env import PibUebergabeEnv
    env = PibUebergabeEnv()
    env.sup.simulationSetMode(env.sup.SIMULATION_MODE_REAL_TIME)

    # 1. Hält der Mensch den Würfel ruhig? (pib bewegt sich nicht)
    env.reset(options={"ziel_seed": 0})
    for _ in range(30):
        _, _, _, _, info = env.step(np.array([0, 0, 0, 0, 0, 0, -1.0]))
    print(f"Mensch hält den Würfel: {info['gedrueckt'] * 100:.1f} cm von der Haltestelle entfernt "
          f"(soll < 1 cm), Abstand zur Hand {info['abstand'] * 100:.1f} cm")

    # 2. Würfel direkt auf die Handfläche halten, Finger schließen -> Mensch lässt los, Würfel bleibt?
    for versuch in range(2):
        env.reset(options={"ziel_seed": 10 + versuch})
        env.halt = env.auflagepunkt().copy()
        env.wuerfel.getField("translation").setSFVec3f(env.welt(env.halt).tolist())
        env.wuerfel.resetPhysics()
        for i in range(env.max_schritte):
            _, _, fertig, abgeschnitten, info = env.step(np.array([0, 0, 0, 0, 0, 0, -1.0 if i < 10 else 1.0]))
            if fertig or abgeschnitten:
                break
        print(f"Würfel in die Hand gelegt, Finger zu: {ergebnis(info)}")

    # 3. Zufällige Bewegungen
    for episode in range(2):
        env.reset()
        for _ in range(env.max_schritte):
            _, _, fertig, abgeschnitten, info = env.step(env.action_space.sample())
            if fertig or abgeschnitten:
                break
        print(f"Zufall, Episode {episode + 1}: {ergebnis(info)} nach {env.schritte} Schritten")
    print("Umgebung funktioniert.")


def main():
    if "greifen" not in sys.argv:
        return main_uebergabe()
    from pib_greifen_env import PibGreifenEnv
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
