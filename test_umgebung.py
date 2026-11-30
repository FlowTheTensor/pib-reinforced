"""
test_umgebung.py – prüft die Umgebung vor dem ersten Training (ohne KI).

Start (Webots mit worlds/pib_greifen.wbt muss offen sein):
  "C:\\Program Files\\Webots\\msys64\\mingw64\\bin\\webots-controller.exe" --robot-name=pib test_umgebung.py

Erwartung: Der Ball springt an drei verschiedene Stellen, pib zeigt kurz die
Zielhaltung und bewegt danach den Arm zufällig. Im Terminal stehen Abstände.
"""

from pib_greifen_env import PibGreifenEnv


def main():
    env = PibGreifenEnv()
    env.sup.simulationSetMode(env.sup.SIMULATION_MODE_REAL_TIME)
    print("Hand gefunden:", env.hand.getTypeName(), "an", [round(float(v), 3) for v in env._hand_pos()])
    for episode in range(3):
        obs, _ = env.reset()
        print(f"Episode {episode + 1}: Ziel bei {[round(float(v), 3) for v in env.ziel]}")
        for _ in range(60):
            obs, belohnung, fertig, abgeschnitten, info = env.step(env.action_space.sample())
            if fertig or abgeschnitten:
                break
        print(f"  Abstand nach Zufallsbewegung: {info['abstand'] * 100:.1f} cm, Belohnung {belohnung:.3f}")
    print("Umgebung funktioniert.")


if __name__ == "__main__":
    main()
