"""
posen_erzeugen.py – wählt Armhaltungen für die Marker-Kalibrierung (rechter oder linker Arm).

Im Zwilling werden zufällige Haltungen durchprobiert. Behalten werden nur solche, bei denen
  - der Marker auf dem Handrücken im Blickfeld der Kamera liegt (22–70 cm entfernt),
  - der Marker zur Kamera zeigt (höchstens 55° schräg),
  - der Arm weder Rumpf noch Kopf berührt – auch nicht auf dem Weg dorthin.
Aus den gültigen Haltungen werden 15 möglichst verschiedene ausgesucht und in eine sichere
Reihenfolge gebracht. Ergebnis: kalibrierung/posen_<seite>.json (Cerebra-Grad).

Der Kopf folgt der Hand: Ist der Marker bei geradem Kopf nicht gut im Bild, dreht und neigt pib
den Kopf so, dass der Marker möglichst in die Bildmitte kommt (in 5°-Schritten, drehen ±35°,
neigen −25…+35°). Die Kopfstellung wird je Haltung gespeichert; kalibrierung_aufnehmen.py fährt sie
mit an, und die Auswertung rechnet sie ein. Vorteil: viel mehr Haltungen sind möglich, auch weit
außen – das macht die Kalibrierung genauer.

Annahmen (werden in der Kalibrierung selbst nachgemessen): Kamera blickt bei geradem Kopf geradeaus
nach vorn, Drehrichtung der Kopfmotoren wie in KOPF_VZ, Handgelenk bleibt auf 0 (es hat Spiel).

Aufruf im Repo-Ordner:
  python kalibrierung/posen_erzeugen.py                 # rechter Arm
  python kalibrierung/posen_erzeugen.py --seite links   # linker Arm (Marker-ID 1)

Linker Arm: Drehrichtungen aus LINKER_ARM in gemeinsam/pib_gelenke.py (noch nicht am echten pib geprüft –
vor dem ersten Lauf einzelne Gelenke in Cerebra testen). Der Marker liegt gespiegelt zur rechten Hand.
"""
import argparse
import json
import os
import sys

import numpy as np
import trimesh

HIER = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HIER)
sys.path.insert(0, REPO)
from gemeinsam.pib_gelenke import GRUNDPOSE as GRUNDPOSEN, cerebra_zu_zwilling  # noqa: E402
from gemeinsam.pib_kinematik import Kinematik, transform  # noqa: E402

ANZAHL = 15
# Je Seite: Motoren (Handgelenk bleibt 0), Markermitte im Handflächen-Bauteil, Armteile für die Kollision.
# Das linke Handflächen-Bauteil ist gespiegelt zum rechten, seine z-Achse zeigt andersherum.
SEITEN = {
    "rechts": {"motoren": ["shoulder_vertical_right", "shoulder_horizontal_right", "upper_arm_right_rotation",
                           "elbow_right", "lower_arm_right_rotation"], "handgelenk": "wrist_right",
               "hand": "urdf_palm_right", "marker": [-0.014, -0.047, -0.026],
               "armteile": ["urdf_elbow-upper_2", "urdf_elbow-lower_2", "urdf_forearm_2", "urdf_palm_right",
                            "urdf_finger_distal_6", "urdf_finger_distal_7", "urdf_finger_distal_8",
                            "urdf_finger_distal_9", "urdf_finger_distal_10", "urdf_thumb_rotator_right"]},
    "links": {"motoren": ["shoulder_vertical_left", "shoulder_horizontal_left", "upper_arm_left_rotation",
                          "elbow_left", "lower_arm_left_rotation"], "handgelenk": "wrist_left",
              "hand": "urdf_palm_left", "marker": [-0.014, -0.047, 0.026],
              "armteile": ["urdf_elbow-upper", "urdf_elbow-lower", "urdf_forearm", "urdf_palm_left",
                           "urdf_finger_distal", "urdf_finger_distal_2", "urdf_finger_distal_3",
                           "urdf_finger_distal_4", "urdf_finger_distal_5", "urdf_thumb_rotator_left"]},
}
SEITE = "rechts"                                     # wird in main() aus --seite gesetzt
MOTOREN = SEITEN[SEITE]["motoren"]
ARMTEILE = SEITEN[SEITE]["armteile"]
MARKER_IN_HAND = np.array(SEITEN[SEITE]["marker"])  # Markermitte im Handflächen-Bauteil (Handrücken = −x)
GRENZEN = [(-90, 90), (-90, 90), (-90, 90), (-60, 60), (-90, 90)]   # Ellbogen: nicht überstrecken
MARKER_NORMALE = np.array([-1.0, 0, 0])
BLICK = np.array([0, -1.0, 0])                       # Kamera schaut nach vorn
HALB_FOV_H, HALB_FOV_V = np.radians(31), np.radians(24)   # etwas enger als die OAK (69° x 55°)
GRUNDPOSE = [GRUNDPOSEN[SEITE][m] for m in MOTOREN]  # Arm hängt (wie Cerebra-Grundpose)
# Kopf: Cerebra-Motor -> (Gelenk im Zwilling, Vorzeichen). Neigen am echten pib geprüft (+1),
# Drehen noch nicht – stimmt es nicht, findet kalibrierung_aufnehmen.py die Hand mit der Gegenrichtung.
KOPF_VZ = {"turn_head_motor": ("head_horizontal", 1), "tilt_forward_motor": ("head_vertical", 1)}
KOPF_GRENZEN = {"turn_head_motor": (-35, 35), "tilt_forward_motor": (-25, 35)}   # nicht bis zum Anschlag
ABSTAND = 0.03                                       # Sicherheitsabstand zu Rumpf und Kopf (m)

kin = Kinematik()


def punkte(name):
    """Alle Eckpunkte eines Bauteils in Nullstellung (Weltkoordinaten)."""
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
    return finde(kin.baum, np.eye(4))


def kasten(name):
    """Achsenparalleler Quader (min, max) um ein Bauteil in Nullstellung."""
    v = punkte(name)
    return v.min(0) - ABSTAND, v.max(0) + ABSTAND


def teilmitte(name):
    """Mitte eines Bauteils in seinem eigenen Koordinatensystem. (Die Ursprünge der Bauteile liegen
    links und rechts nicht spiegelbildlich – geprüft wird darum die Mitte, nicht der Ursprung.)"""
    W0 = kin.lagen()[name]
    return (np.linalg.inv(W0) @ np.append(punkte(name).mean(0), 1))[:3]


MITTEN = {}


def kollision(L):
    """Liegt die Mitte eines Armteils im (vergrößerten) Quader von Rumpf oder Kopf?"""
    for teil in ARMTEILE:
        if teil not in MITTEN:
            MITTEN[teil] = teilmitte(teil)
        p = L[teil][:3, :3] @ MITTEN[teil] + L[teil][:3, 3]
        for lo, hi in HINDERNISSE:
            if np.all(p > lo) and np.all(p < hi):
                return True
    return False


HINDERNISSE = [kasten("urdf_body"), kasten("urdf_head")]


kamerakette = kin.kette("urdf_camera_link")
KAMERA_0 = kamerakette({}, grenzen_beachten=False)


def kamera(kopf):
    """Lage und Achsen der Kamera für Kopfwinkel {Cerebra-Motor: Grad}: Ort, vorn, rechts, oben."""
    w = {g: v * np.radians(kopf.get(m, 0)) for m, (g, v) in KOPF_VZ.items()}
    T = kamerakette(w, grenzen_beachten=False)
    R = T[:3, :3] @ KAMERA_0[:3, :3].T          # Drehung gegenüber geradem Kopf
    return T[:3, 3], R @ BLICK, R @ np.array([-1.0, 0, 0]), R @ np.array([0, 0, 1.0])


def bildwinkel(m, kopf):
    """Wo liegt der Punkt m im Bild? (waagerecht, senkrecht) in rad, Abstand, Kameraort."""
    c, vorn, rechts, oben = kamera(kopf)
    d = m - c
    return np.arctan2(d @ rechts, d @ vorn), np.arctan2(d @ oben, d @ vorn), np.linalg.norm(d), d @ vorn, c


def kopf_ausrichten(m):
    """Kopfwinkel, die den Punkt m in die Bildmitte holen (Newton-Verfahren, 3 Runden, auf 5° gerundet)."""
    k = np.zeros(2)
    namen = list(KOPF_VZ)
    for _ in range(3):
        f = np.array(bildwinkel(m, dict(zip(namen, k)))[:2])
        J = np.zeros((2, 2))
        for j in range(2):
            kk = k.copy(); kk[j] += 2.0
            J[:, j] = (np.array(bildwinkel(m, dict(zip(namen, kk)))[:2]) - f) / 2.0
        try:
            k = k - np.linalg.solve(J, f)
        except np.linalg.LinAlgError:
            break
        k = np.array([np.clip(k[j], *KOPF_GRENZEN[n]) for j, n in enumerate(namen)])
    return {n: float(np.round(v / 5) * 5) + 0.0 for n, v in zip(namen, k)}


def bewerten(grad):
    """Prüft eine Haltung (Kopf darf sich zur Hand drehen). Gibt (gültig, Info) zurück."""
    cer = dict(zip(MOTOREN, grad))
    L = kin.lagen(cerebra_zu_zwilling(cer))
    if kollision(L):
        return False, None
    H = L[SEITEN[SEITE]["hand"]]
    m = H[:3, :3] @ MARKER_IN_HAND + H[:3, 3]
    n = H[:3, :3] @ MARKER_NORMALE
    kopf = {"turn_head_motor": 0.0, "tilt_forward_motor": 0.0}
    wh, wv, abstand, vor, c = bildwinkel(m, kopf)
    if not 0.22 < abstand < 0.70:
        return False, None
    if vor <= 0 or abs(wh) > HALB_FOV_H or abs(wv) > HALB_FOV_V:     # nicht im Bild: Kopf zur Hand drehen
        kopf = kopf_ausrichten(m)
        wh, wv, abstand, vor, c = bildwinkel(m, kopf)
        if vor <= 0 or abs(wh) > HALB_FOV_H or abs(wv) > HALB_FOV_V or not 0.22 < abstand < 0.70:
            return False, None
    schraeg = np.degrees(np.arccos(np.clip(n @ (c - m) / abstand, -1, 1)))
    if schraeg > 55:
        return False, None
    return True, {"kopf": kopf, "abstand_cm": round(abstand * 100, 1), "schraeg_grad": round(schraeg, 1)}


def weg_frei(a, b, schritte=25):
    """Kollisionsfrei auf direktem Weg (alle Gelenke gleichzeitig, gleichmäßig)?"""
    for s in np.linspace(0, 1, schritte):
        g = (1 - s) * np.asarray(a) + s * np.asarray(b)
        L = kin.lagen(cerebra_zu_zwilling(dict(zip(MOTOREN, g))))
        if kollision(L):
            return False
    return True


def main():
    global SEITE, MOTOREN, ARMTEILE, MARKER_IN_HAND, GRUNDPOSE
    a = argparse.ArgumentParser()
    a.add_argument("--seite", choices=SEITEN, default="rechts")
    SEITE = a.parse_args().seite
    MOTOREN, ARMTEILE = SEITEN[SEITE]["motoren"], SEITEN[SEITE]["armteile"]
    MARKER_IN_HAND = np.array(SEITEN[SEITE]["marker"])
    GRUNDPOSE = [GRUNDPOSEN[SEITE][m] for m in MOTOREN]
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
        p[SEITEN[SEITE]["handgelenk"]] = 0
        p.update(info)
        posen.append(p)
    ziel = os.path.join(HIER, f"posen_{SEITE}.json")
    json.dump({"seite": SEITE, "hinweis": f"Cerebra-Grad, {dict(rechts='rechter', links='linker')[SEITE]} Arm; Kopf je Haltung unter 'kopf' (Cerebra-Grad, mit anfahren). "
                          "Start und Ende in der Grundpose, Reihenfolge einhalten "
                          "(Wege im Zwilling auf Kollision geprüft).",
               "posen": posen}, open(ziel, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    for p in posen:
        print({k: p[k] for k in MOTOREN}, "Kopf", p["kopf"], p["abstand_cm"], "cm,", p["schraeg_grad"], "° schräg")
    print(f"{len(posen)} Haltungen gespeichert: {ziel}")


if __name__ == "__main__":
    main()
