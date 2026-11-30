"""
abspielen.py – zeigt einen gespeicherten Trainingsstand in Echtzeit.

Start (Webots mit worlds/pib_greifen.wbt muss offen sein):
  "C:\\Program Files\\Webots\\msys64\\mingw64\\bin\\webots-controller.exe" --robot-name=pib abspielen.py checkpoints/greifen_50000.zip

Optionen hinter dem Modellpfad:
  --laeufe 5          Anzahl Versuche (Standard 5)
  --testziel          immer das Galerie-Ziel statt zufälliger Ziele
  --aufnehmen         jeden Lauf zusätzlich als HTML-Animation speichern
"""

import argparse
import os

from stable_baselines3 import SAC

from pib_greifen_env import PibGreifenEnv

TEST_ZIEL_SEED = 123


def main():
    p = argparse.ArgumentParser()
    p.add_argument("modell")
    p.add_argument("--laeufe", type=int, default=5)
    p.add_argument("--testziel", action="store_true")
    p.add_argument("--aufnehmen", action="store_true")
    args = p.parse_args()

    env = PibGreifenEnv()
    sup = env.sup
    sup.simulationSetMode(sup.SIMULATION_MODE_REAL_TIME)
    modell = SAC.load(args.modell)
    name = os.path.splitext(os.path.basename(args.modell))[0]

    for lauf in range(1, args.laeufe + 1):
        optionen = {"ziel_seed": TEST_ZIEL_SEED} if args.testziel else None
        obs, _ = env.reset(options=optionen)
        if args.aufnehmen:
            os.makedirs("galerie", exist_ok=True)
            sup.animationStartRecording(os.path.abspath(f"galerie/{name}_lauf{lauf}.html"))
        while True:
            aktion, _ = modell.predict(obs, deterministic=True)
            obs, _, fertig, abgeschnitten, info = env.step(aktion)
            if fertig or abgeschnitten:
                break
        if args.aufnehmen:
            sup.animationStopRecording()
        ergebnis = "erreicht" if info["is_success"] else "verfehlt"
        print(f"Lauf {lauf}: Ziel {ergebnis}, Abstand {info['abstand'] * 100:.1f} cm")
        env._sim_schritt(30)  # kurze Pause zum Anschauen


if __name__ == "__main__":
    main()
