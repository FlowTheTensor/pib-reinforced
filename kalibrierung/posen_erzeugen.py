"""
posen_erzeugen.py – wählt Armhaltungen für die Marker-Kalibrierung (rechter Arm).

Im Zwilling werden zufällige Haltungen durchprobiert. Behalten werden nur solche, bei denen
  - der Marker auf dem Handrücken im Blickfeld der Kamera liegt (22–70 cm entfernt),
  - der Marker zur Kamera zeigt (höchstens 60° schräg),
  - der Arm weder Rumpf noch Kopf berührt – auch nicht auf dem Weg dorthin.
Aus den gültigen Haltungen werden 15 möglichst verschiedene ausgesucht und in eine sichere
Reihenfolge gebracht. Ergebnis: kalibrierung/posen_rechts.json (Cerebra-Grad).

Annahmen (werden in der Kalibrierung selbst nachgemessen): Kopf gerade (beide Kopfmotoren 0),
Kamera blickt geradeaus nach vorn, Handgelenk bleibt auf 0 (es hat Spiel).

Aufruf im Repo-Ordner:  python kalibrierung/posen_erzeugen.py
"""
import json
import os
import sys

import numpy as np
import trimesh

HIER = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HIER)
sys.path.insert(0, REPO)
from pib_gelenke import cerebra_zu_zwilling  # noqa: E402
from pib_kinematik import Kinematik, transform  # noqa: E402

ANZAHL = 15
MOTOREN = ["shoulder_vertical_right", "shoulder_horizontal_right", "upper_arm_right_rotation",
           "elbow_right", "lower_arm_right_rotation"]          # wrist_right bleibt 0
GRENZEN = [(-90, 90), (-90, 90), (-90, 90), (-60, 60), (-90, 90)]   # Ellbogen: nicht überstrecken
MARKER_IN_HAND = np.array([-0.014, -0.047, -0.026])  # Markermitte im Handflächen-Bauteil (Handrücken = −x)
MARKER_NORMALE = np.array([-1.0, 0, 0])
BLICK = np.array([0, -1.0, 0])                       # Kamera schaut nach vorn
HALB_FOV_H, HALB_FOV_V = np.radians(31), np.radians(24)   # etwas enger als die OAK (69° x 55°)
ARMTEILE = ["urdf_elbow-upper_2", "urdf_elbow-lower_2", "urdf_forearm_2", "urdf_palm_right",
            "urdf_finger_distal_6", "urdf_finger_distal_7", "urdf_finger_distal_8",
            "urdf_finger_distal_9", "urdf_finger_distal_10", "urdf_thumb_rotator_right"]
GRUNDPOSE = [-90, -90, 0, 55, 0]                     # Arm hängt (wie Cerebra-Grundpose)
ABSTAND = 0.03                                       # Sicherheitsabstand zu Rumpf und Kopf (m)

kin = Kinematik()


def kasten(name):
    """Achsenparalleler Quader (min, max) um ein Bauteil in Nullstellung."""
    def finde(t, W):
        if t["art"] == "koerper":
            W = W @ transform(t["pos"], t["rot"])
            if t.get("name") == name:
                pts = []
                for k in t["kinder"]:
                    if k["art"] == "koerper":
                        for c in k["kinder"]:
                            if c["art"] == "teil":
                                m = trimesh.load(os.path.join(REPO, "protos", "resources", c["stl"]))
                                m.apply_transform(W @ transform(k["pos"], k["rot"]))
                                pts.append(m.vertices)
                return np.vstack(pts)
            for k in t["kinder"]:
                r = finde(k, W)
                if r is not None:
                    return r
        elif t["art"] == "gelenk":
            return finde(t["ende"], W)
        return None
    v = finde(kin.baum, np.eye(4))
    return v.min(0) - ABSTAND, v.max(0) + ABSTAND


HINDERNISSE = [kasten("urdf_body"), kasten("urdf_head")]


def bewerten(grad):
    """Prüft eine Haltung. Gibt (gültig, Info) zurück."""
    cer = dict(zip(MOTOREN, grad))
    L = kin.lagen(cerebra_zu_zwilling(cer))
    for teil in ARMTEILE:                         # Kollision: Bauteil-Ursprünge + Handmitte
        p = L[teil][:3, 3]
        for lo, hi in HINDERNISSE:
            if np.all(p > lo) and np.all(p < hi):
                return False, None
    H = L["urdf_palm_right"]
    m = H[:3, :3] @ MARKER_IN_HAND + H[:3, 3]
    n = H[:3, :3] @ MARKER_NORMALE
    c = L["urdf_camera_link"][:3, 3]
    d = m - c
    abstand = np.linalg.norm(d)
    vor = d @ BLICK
    if vor <= 0 or not 0.22 < abstand < 0.70:
        return False, None
    winkel_h = np.arctan2(abs(d[0]), vor)
    winkel_v = np.arctan2(abs(d[2]), vor)
    schraeg = np.degrees(np.arccos(np.clip(n @ (-d / abstand), -1, 1)))
    if winkel_h > HALB_FOV_H or winkel_v > HALB_FOV_V or schraeg > 60:
        return False, None
    return True, {"abstand_cm": round(abstand * 100, 1), "schraeg_grad": round(schraeg, 1)}


def weg_frei(a, b, schritte=25):
    """Kollisionsfrei auf direktem Weg (alle Gelenke gleichzeitig, gleichmäßig)?"""
    for s in np.linspace(0, 1, schritte):
        g = (1 - s) * np.asarray(a) + s * np.asarray(b)
        L = kin.lagen(cerebra_zu_zwilling(dict(zip(MOTOREN, g))))
        for teil in ARMTEILE:
            p = L[teil][:3, 3]
            for lo, hi in HINDERNISSE:
                if np.all(p > lo) and np.all(p < hi):
                    return False
    return True


def main():
    rng = np.random.default_rng(1)
    lo, hi = np.array(GRENZEN).T
    gueltig = []
    for _ in range(80000):
        g = rng.uniform(lo, hi).round()
        ok, info = bewerten(g)
        if ok:
            gueltig.append((g, info))
    print(f"{len(gueltig)} gültige Haltungen gefunden")
    X = np.array([g for g, _ in gueltig]) / 90.0

    # Start: Haltung nahe der Mitte, die von der Grundpose aus und zurück frei erreichbar ist
    for mitte in np.argsort(np.linalg.norm(X - X.mean(0), axis=1)):
        if weg_frei(GRUNDPOSE, gueltig[mitte][0]) and weg_frei(gueltig[mitte][0], GRUNDPOSE):
            break
    else:
        raise SystemExit("Keine Haltung von der Grundpose aus frei erreichbar")
    # möglichst verschiedene Haltungen: immer die nehmen, die am weitesten von den bisherigen weg ist
    wahl = [mitte]
    while len(wahl) < ANZAHL:
        d = np.min(np.linalg.norm(X[:, None] - X[wahl][None], axis=2), axis=1)
        wahl.append(int(np.argmax(d)))

    # Reihenfolge: jeweils die nächstgelegene Haltung, deren Weg frei ist; sonst über die Startpose
    start = gueltig[mitte][0]
    rest = wahl[1:]
    folge = [mitte]
    while rest:
        akt = gueltig[folge[-1]][0]
        rest.sort(key=lambda i: np.linalg.norm(gueltig[i][0] - akt))
        for i in rest:
            if weg_frei(akt, gueltig[i][0]):
                folge.append(i)
                rest.remove(i)
                break
        else:
            i = next(i for i in rest if weg_frei(start, gueltig[i][0]) and weg_frei(akt, start))
            folge += [mitte, i]
            rest.remove(i)

    if not weg_frei(gueltig[folge[-1]][0], GRUNDPOSE):     # Rückweg zur Grundpose über die Startpose
        folge.append(mitte)
    posen = []
    for i in folge:
        g, info = gueltig[i]
        p = {m: int(v) for m, v in zip(MOTOREN, g)}
        p["wrist_right"] = 0
        p.update(info)
        posen.append(p)
    ziel = os.path.join(HIER, "posen_rechts.json")
    json.dump({"hinweis": "Cerebra-Grad, rechter Arm; Kopf gerade (turn_head_motor = tilt_forward_motor = 0). "
                          "Start und Ende in der Grundpose, Reihenfolge einhalten "
                          "(Wege im Zwilling auf Kollision geprüft).",
               "posen": posen}, open(ziel, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    for p in posen:
        print({k: p[k] for k in MOTOREN}, p["abstand_cm"], "cm,", p["schraeg_grad"], "° schräg")
    print(f"{len(posen)} Haltungen gespeichert: {ziel}")


if __name__ == "__main__":
    main()
