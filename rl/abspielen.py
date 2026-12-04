"""
abspielen.py – zeigt einen gespeicherten Trainingsstand in Echtzeit.

Start (Webots mit der passenden Welt muss offen sein), PowerShell:
  & $WC --robot-name=pib rl\\abspielen.py checkpoints\\uebergabe_50000.zip
  & $WC --robot-name=pib rl\\abspielen.py checkpoints\\greifen_50000.zip --aufgabe greifen

Optionen hinter dem Modellpfad:
  --laeufe 5          Anzahl Versuche (Standard 5)
  --testziel          immer das Galerie-Ziel statt zufälliger Ziele
  --aufnehmen         jeden Lauf zusätzlich als HTML-Animation speichern
"""

import argparse
import os

from stable_baselines3 import SAC

from test_umgebung import ergebnis
from trainieren import umgebung

TEST_ZIEL_SEED = 123


def main():
    p = argparse.ArgumentParser()
    p.add_argument("modell")
    p.add_argument("--laeufe", type=int, default=5)
    p.add_argument("--testziel", action="store_true")
    p.add_argument("--aufnehmen", action="store_true")
    p.add_argument("--aufgabe", choices=["uebergabe", "greifen"], default=None,
                   help="Standard: aus dem Dateinamen (greifen_… oder uebergabe_…)")
    args = p.parse_args()

    aufgabe = args.aufgabe or ("greifen" if os.path.basename(args.modell).startswith("greifen") else "uebergabe")
    env = umgebung(aufgabe)
    sup = env.sup
    sup.simulationSetMode(sup.SIMULATION_MODE_REAL_TIME)
    modell = SAC.load(args.modell)
    name = os.path.splitext(os.path.basename(args.modell))[0]

    for lauf in range(1, args.laeufe + 1):
        optionen = {"ziel_seed": TEST_ZIEL_SEED} if args.testziel else None
        obs, _ = env.reset(options=optionen)
        if args.aufnehmen:
            galerie = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "galerie")
            os.makedirs(galerie, exist_ok=True)
            sup.animationStartRecording(os.path.join(galerie, f"{name}_lauf{lauf}.html"))
        erreicht = False
        while True:
            aktion, _ = modell.predict(obs, deterministic=True)
            obs, _, fertig, abgeschnitten, info = env.step(aktion)
            erreicht = erreicht or info["is_success"]
            if fertig or abgeschnitten:
                break
        if "losgelassen" not in info:                 # Greifen: erreicht und ohne Kollision bis zum Ende
            info["is_success"] = erreicht and not fertig
        if args.aufnehmen:
            sup.animationStopRecording()
        print(f"Lauf {lauf}: {ergebnis(info)}, Abstand {info['abstand'] * 100:.1f} cm")
        env._sim(60)  # kurze Pause zum Anschauen


if __name__ == "__main__":
    main()
