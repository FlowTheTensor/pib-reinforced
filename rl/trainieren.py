"""
trainieren.py – trainiert pib mit SAC (Stable-Baselines3).

Zwei Aufgaben (--aufgabe):
  uebergabe  (Standard) Mensch hält einen Würfel hin, pib nimmt ihn (worlds/pib_uebergabe.wbt)
  greifen    Hand in Griffposition über einen Würfel auf dem Podest (worlds/pib_greifen.wbt)

Start (Webots mit der passenden Welt muss offen sein), PowerShell:
  & $WC --robot-name=pib rl\\trainieren.py
  & $WC --robot-name=pib rl\\trainieren.py --aufgabe greifen

Optionen hinter dem Skriptnamen, z. B.:
  rl\\trainieren.py --schritte 100000 --alle 10000 --name greifen
  rl\\trainieren.py --weiter checkpoints/greifen_50000.zip

Pro Checkpoint entstehen:
  checkpoints/<name>_<schritt>.zip     das gelernte Modell
  galerie/<name>_<schritt>.html        3D-Animation eines Testlaufs (im Browser öffnen)
  galerie/uebersicht.csv               Ergebnis, Abstand und Erfolgsquote je Checkpoint
Lernkurve:  tensorboard --logdir logs
"""

import argparse
import csv
import os
import time

from stable_baselines3 import SAC
from stable_baselines3.common.monitor import Monitor

from test_umgebung import ergebnis


def umgebung(aufgabe):
    if aufgabe == "greifen":
        from pib_greifen_env import PibGreifenEnv
        return PibGreifenEnv()
    from pib_uebergabe_env import PibUebergabeEnv
    return PibUebergabeEnv()

TEST_ZIEL_SEED = 123  # jeder Testlauf hat dasselbe Ziel -> Fortschritt vergleichbar


def testlauf(env, modell, datei_html=None, seed=TEST_ZIEL_SEED):
    """Ein Lauf ohne Zufall in der Strategie, auf Wunsch als HTML-Animation."""
    sup = env.sup
    obs, _ = env.reset(options={"ziel_seed": seed})
    if datei_html:
        sup.animationStartRecording(datei_html)
    erreicht = False
    while True:
        aktion, _ = modell.predict(obs, deterministic=True)
        obs, _, fertig, abgeschnitten, info = env.step(aktion)
        erreicht = erreicht or info["is_success"]
        if fertig or abgeschnitten:
            break
    if datei_html:
        sup.animationStopRecording()
    if "losgelassen" not in info:                 # Greifen: erreicht und ohne Kollision bis zum Ende
        info["is_success"] = erreicht and not fertig
    return info


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--schritte", type=int, default=100_000)
    p.add_argument("--alle", type=int, default=10_000, help="Checkpoint-Abstand")
    p.add_argument("--aufgabe", choices=["uebergabe", "greifen"], default="uebergabe")
    p.add_argument("--name", help="Name der Checkpoints (Standard: wie die Aufgabe)")
    p.add_argument("--weiter", help="Training ab diesem Checkpoint fortsetzen")
    args = p.parse_args()
    args.name = args.name or args.aufgabe

    basis = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # Repo-Hauptordner
    ordner_ck = os.path.join(basis, "checkpoints")
    ordner_gal = os.path.join(basis, "galerie")
    os.makedirs(ordner_ck, exist_ok=True)
    os.makedirs(ordner_gal, exist_ok=True)

    roh = umgebung(args.aufgabe)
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
            schreiber.writerow(["checkpoint", "ergebnis", "abstand_cm", "erfolgsquote_10_ziele", "uhrzeit"])

        schritt = start
        while schritt < start + args.schritte:
            modell.learn(args.alle, reset_num_timesteps=False, tb_log_name=args.name)
            schritt = modell.num_timesteps

            stamm = f"{args.name}_{schritt}"
            modell.save(os.path.join(ordner_ck, stamm))
            info = testlauf(roh, modell, os.path.join(ordner_gal, stamm + ".html"))
            # Erfolgsquote auf 10 festen Zielen (ohne Aufnahme)
            quote = sum(testlauf(roh, modell, seed=1000 + i)["is_success"] for i in range(10)) / 10
            schreiber.writerow([stamm, ergebnis(info), f"{info['abstand'] * 100:.1f}",
                                f"{quote:.0%}", time.strftime("%H:%M:%S")])
            f.flush()
            print(f"== {stamm}: {ergebnis(info)}, Abstand {info['abstand'] * 100:.1f} cm, "
                  f"Erfolgsquote {quote:.0%}")

            # Der Testlauf hat die Umgebung benutzt -> beim nächsten learn() neu starten
            modell._last_obs = None

    print("Training fertig.")


if __name__ == "__main__":
    main()
