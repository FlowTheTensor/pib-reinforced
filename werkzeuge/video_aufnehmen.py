"""Nimmt Übergaben mit einem trainierten Modell als Einzelbilder auf (je Regelschritt ein Bild = 64 ms)."""
import sys, os, json, numpy as np
# Aufruf (externer Controller): video_aufnehmen.py <modell.zip> <bildordner> <anzahl>, Umgebungsvariable VERSATZ = Kamera relativ zum Ziel
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rl"))
from scipy.spatial.transform import Rotation as Rr
from stable_baselines3 import SAC
from pib_uebergabe_env import PibUebergabeEnv, GELENKE

modell_pfad, ordner, laeufe = sys.argv[1], sys.argv[2], int(sys.argv[3])
VERSATZ = json.loads(os.environ.get("VERSATZ", "[-0.75, -0.45, 0.12]"))
os.makedirs(ordner, exist_ok=True)
env = PibUebergabeEnv()
modell = SAC.load(modell_pfad)
wurzel = env.sup.getRoot().getField("children")
vp = [wurzel.getMFNode(i) for i in range(wurzel.getCount()) if wurzel.getMFNode(i).getTypeName() == "Viewpoint"][0]
handkette = env.ketten["urdf_palm_right"]
# Trick: während einer Filmaufnahme rendert Webots in 1280x720, exportImage liefert dann diese Größe
env.sup.movieStartRecording(f"{ordner}/_wegwerf.mp4", 1280, 720, 0, 50, 1, False)

def kamera(ziel, versatz):
    pos = env.welt(ziel) + env.R0 @ np.array(versatz)
    d = env.welt(ziel) - pos; d /= np.linalg.norm(d)
    rv = Rr.from_euler('ZY', [np.arctan2(d[1], d[0]), -np.arcsin(d[2])]).as_rotvec(); a = np.linalg.norm(rv)
    vp.getField("position").setSFVec3f(pos.tolist())
    vp.getField("orientation").setSFRotation(list(rv / a) + [a])

def hand_fk(q):
    return handkette(dict(zip(GELENKE, q)), grenzen_beachten=False)[:3, 3]

meta, bild = [], 0
def aufnehmen(lauf, phase, info=None):
    global bild
    q_ist = np.clip(env.q_soll + env.spiel - env.durchhang(env.q_soll), env.unten, env.oben)
    durchhang = float(np.linalg.norm(hand_fk(env.q_soll) - hand_fk(q_ist)))
    # ohne Ausgleich: wo hinge die Hand, wenn pib einfach die Startstellung befehlen würde?
    env.sup.exportImage(f"{ordner}/b{bild:05d}.jpg", 92)
    meta.append({"bild": bild, "lauf": lauf, "phase": phase, "durchhang_cm": round(durchhang * 100, 1),
                 "griff": round((env.griff + 1) / 2, 2), "abstand_cm": round(info["abstand"] * 100, 1) if info else None})
    bild += 1

for lauf in range(1, laeufe + 1):
    obs, _ = env.reset(seed=1000 + lauf)
    mitte = (env.auflagepunkt() + env.lokal(env.wuerfel.getPosition())) / 2
    ziel = mitte + np.array([0.05, 0.05, -0.02])
    kamera(ziel, VERSATZ)
    env._sim(1)
    for _ in range(12):
        aufnehmen(lauf, "start")
    ergebnis = "zeit"
    while True:
        aktion, _ = modell.predict(obs, deterministic=True)
        obs, _, fertig, abgeschnitten, info = env.step(aktion)
        if info["is_success"]: ergebnis = "erfolg"
        elif info["runtergefallen"]: ergebnis = "gefallen"
        elif info["selbstkollision"]: ergebnis = "kollision"
        phase = "gehalten" if info["losgelassen"] else "mensch"
        aufnehmen(lauf, phase, info)
        if fertig or abgeschnitten: break
    for _ in range(20):
        env._sim(env.unterschritte)
        aufnehmen(lauf, "ende_" + ergebnis, info)
    print(f"Lauf {lauf}: {ergebnis}", flush=True)

env.sup.movieStopRecording()
json.dump(meta, open(f"{ordner}/meta.json", "w"))
print("fertig", bild, flush=True)
