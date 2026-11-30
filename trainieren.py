"""
trainieren.py – trainiert pib mit SAC (Stable-Baselines3) auf die Greif-Aufgabe.

Start (Webots mit worlds/pib_greifen.wbt muss offen sein):
  "C:\\Program Files\\Webots\\msys64\\mingw64\\bin\\webots-controller.exe" --robot-name=pib trainieren.py

Optionen hinter dem Skriptnamen, z. B.:
  trainieren.py --schritte 100000 --alle 10000 --name greifen
  trainieren.py --weiter checkpoints/greifen_50000.zip

Pro Checkpoint entstehen:
  checkpoints/<name>_<schritt>.zip     das gelernte Modell
  galerie/<name>_<schritt>.html        3D-Animation eines Testlaufs (im Browser öffnen)
  galerie/uebersicht.csv               Abstand und Erfolg je Checkpoint
Lernkurve:  tensorboard --logdir logs
"""

import argparse
import csv
import os
import time

from stable_baselines3 import SAC
from stable_baselines3.common.monitor import Monitor

from pib_greifen_env import PibGreifenEnv

TEST_ZIEL_SEED = 123  # jeder Testlauf hat dasselbe Ziel -> Fortschritt vergleichbar


def testlauf(env, modell, datei_html):
    """Ein Lauf ohne Zufall in der Strategie, als HTML-Animation aufgezeichnet."""
    sup = env.sup
    obs, _ = env.reset(options={"ziel_seed": TEST_ZIEL_SEED})
    sup.animationStartRecording(datei_html)
    erfolg, abstand, schritte = False, None, 0
    while True:
        aktion, _ = modell.predict(obs, deterministic=True)
        obs, _, fertig, abgeschnitten, info = env.step(aktion)
        schritte += 1
        abstand, erfolg = info["abstand"], info["is_success"]
        if fertig or abgeschnitten:
            break
    sup.animationStopRecording()
    return abstand, erfolg, schritte


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--schritte", type=int, default=100_000)
    p.add_argument("--alle", type=int, default=10_000, help="Checkpoint-Abstand")
    p.add_argument("--name", default="greifen")
    p.add_argument("--weiter", help="Training ab diesem Checkpoint fortsetzen")
    args = p.parse_args()

    basis = os.path.dirname(os.path.abspath(__file__))
    ordner_ck = os.path.join(basis, "checkpoints")
    ordner_gal = os.path.join(basis, "galerie")
    os.makedirs(ordner_ck, exist_ok=True)
    os.makedirs(ordner_gal, exist_ok=True)

    roh = PibGreifenEnv()
    env = Monitor(roh)  # schreibt Episoden-Belohnung für TensorBoard mit
    roh.sup.simulationSetMode(roh.sup.SIMULATION_MODE_FAST)

    log = os.path.join(basis, "logs")
    if args.weiter:
        modell = SAC.load(args.weiter, env=env, tensorboard_log=log)
        start = modell.num_timesteps
    else:
        modell = SAC("MlpPolicy", env, learning_starts=1000, verbose=1,
                     tensorboard_log=log)
        start = 0

    csv_pfad = os.path.join(ordner_gal, "uebersicht.csv")
    neu = not os.path.exists(csv_pfad)
    with open(csv_pfad, "a", newline="", encoding="utf-8") as f:
        schreiber = csv.writer(f, delimiter=";")
        if neu:
            schreiber.writerow(["checkpoint", "abstand_cm", "erfolg", "schritte", "uhrzeit"])

        schritt = start
        while schritt < start + args.schritte:
            modell.learn(args.alle, reset_num_timesteps=False, tb_log_name=args.name)
            schritt = modell.num_timesteps

            stamm = f"{args.name}_{schritt}"
            modell.save(os.path.join(ordner_ck, stamm))
            abstand, erfolg, n = testlauf(roh, modell, os.path.join(ordner_gal, stamm + ".html"))
            schreiber.writerow([stamm, f"{abstand * 100:.1f}", erfolg, n,
                                time.strftime("%H:%M:%S")])
            f.flush()
            print(f"== {stamm}: Abstand {abstand * 100:.1f} cm, Erfolg: {erfolg}")

            # Der Testlauf hat die Umgebung benutzt -> beim nächsten learn() neu starten
            modell._last_obs = None

    print("Training fertig.")


if __name__ == "__main__":
    main()
