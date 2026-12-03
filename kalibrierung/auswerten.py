"""
auswerten.py – bestimmt aus den Marker-Messungen, wie gut der Zwilling zum echten pib passt.

Für jede Haltung kennen wir
  - die Cerebra-Winkel (was pib fahren sollte) und
  - die gemessene Lage des Markers relativ zur Kamera.
Der Zwilling sagt voraus, wo die Hand sein müsste. Gesucht sind die Werte, mit denen
Vorhersage und Messung am besten übereinstimmen (Ausgleichsrechnung, kleinste Quadrate):
  - Nullpunkt-Versatz von shoulder_horizontal, upper_arm_rotation, elbow
  - Lage der Kamera im Rumpf
  - Lage des Markers auf der Hand (er klebt nicht exakt dort, wo das Modell ihn vermutet)
Nicht trennbar und deshalb nicht bestimmt:
  - shoulder_vertical: dreht den ganzen Arm um die Schulterachse – das sieht für die Kamera
    genauso aus, als wäre die Kamera selbst etwas gekippt. Sein Versatz steckt in der Kameralage.
    (Festlegen ließe er sich mit einem zusätzlichen Marker fest auf der Brust.)
  - lower_arm_rotation und wrist: stecken in der Markerlage auf der Hand.

Aufruf im Repo-Ordner:
  python kalibrierung/auswerten.py kamera/messung_<datum>/messung.json
  python kalibrierung/auswerten.py --simulieren      # Probe mit erfundenen Messfehlern
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np
from scipy.optimize import least_squares

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HIER))
from pib_gelenke import cerebra_zu_zwilling  # noqa: E402
from pib_kinematik import Kinematik  # noqa: E402

ARM = ["shoulder_vertical_right", "shoulder_horizontal_right", "upper_arm_right_rotation",
       "elbow_right", "lower_arm_right_rotation", "wrist_right"]
MIT_VERSATZ = ARM[1:4]
MM_PRO_RAD = 100.0             # Gewichtung: 1 rad Drehfehler zählt wie 100 mm Lagefehler
kin = Kinematik()
handflaeche = kin.kette("urdf_palm_right")      # schnell: nur die Kette bis zur Hand


def matrix(rvec, t):
    T = np.eye(4)
    T[:3, :3] = cv2.Rodrigues(np.asarray(rvec, float))[0]
    T[:3, 3] = t
    return T


def hand(cerebra, versatz_grad):
    """Lage der rechten Handfläche (4x4, mm) für Cerebra-Winkel plus Nullpunkt-Versatz."""
    c = dict(cerebra)
    for m, v in zip(MIT_VERSATZ, versatz_grad):
        c[m] = c[m] + v
    T = handflaeche(cerebra_zu_zwilling(c), grenzen_beachten=False).copy()
    T[:3, 3] *= 1000
    return T


def kamera_geschaetzt():
    """Startwert: Kamera am Kamera-Bauteil des Modells, Blick nach vorn (OpenCV: x rechts, y unten, z vorn)."""
    T = kin.lagen()["urdf_camera_link"].copy()
    T[:3, 3] *= 1000
    T[:3, :3] = np.array([[-1, 0, 0], [0, 0, -1], [0, -1, 0]]).T    # Spalten: Bild-x, Bild-y, Blickrichtung
    return T


def zerlegen(x):
    return x[:3], matrix(x[3:6], x[6:9]), matrix(x[9:12], x[12:15])


def fehler(x, messungen):
    versatz, T_bk, T_hm = zerlegen(x)          # Basis->Kamera, Hand->Marker
    r = []
    for m in messungen:
        vorhersage = hand(m["cerebra_grad"], versatz) @ T_hm
        gemessen = T_bk @ matrix(m["rvec"], m["tvec_mm"])
        r.extend(vorhersage[:3, 3] - gemessen[:3, 3])
        dR = vorhersage[:3, :3].T @ gemessen[:3, :3]
        r.extend(cv2.Rodrigues(dR)[0].ravel() * MM_PRO_RAD)
    return np.array(r)


def startwerte(messungen):
    T_bk = kamera_geschaetzt()
    # Marker auf der Hand: aus jeder Messung zurückrechnen und mitteln
    Ts = [np.linalg.inv(hand(m["cerebra_grad"], np.zeros(3))) @ T_bk @ matrix(m["rvec"], m["tvec_mm"])
          for m in messungen]
    t = np.mean([T[:3, 3] for T in Ts], axis=0)
    u, _, vt = np.linalg.svd(np.mean([T[:3, :3] for T in Ts], axis=0))
    r_hm = cv2.Rodrigues(u @ vt)[0].ravel()
    r_bk = cv2.Rodrigues(T_bk[:3, :3])[0].ravel()
    return np.concatenate([np.zeros(3), r_bk, T_bk[:3, 3], r_hm, t])


def auswerten(messungen):
    x0 = startwerte(messungen)
    los = least_squares(fehler, x0, args=(messungen,), loss="soft_l1", f_scale=10.0)
    versatz, T_bk, T_hm = zerlegen(los.x)
    r = fehler(los.x, messungen).reshape(-1, 6)
    # Unsicherheit der Versätze aus der Jacobi-Matrix (grobe Schätzung)
    J = los.jac
    s2 = np.sum(los.fun ** 2) / max(1, len(los.fun) - len(los.x))
    try:
        unsicher = np.sqrt(np.diag(np.linalg.inv(J.T @ J) * s2))[:3]
    except np.linalg.LinAlgError:
        unsicher = np.full(3, np.nan)
    return {"versatz_grad": dict(zip(MIT_VERSATZ, np.round(versatz, 1).tolist())),
            "unsicherheit_grad": dict(zip(MIT_VERSATZ, np.round(unsicher, 1).tolist())),
            "kamera_in_basis_mm": np.round(T_bk[:3, 3], 1).tolist(),
            "kamera_drehung": np.round(T_bk[:3, :3], 4).tolist(),
            "marker_in_hand_mm": np.round(T_hm[:3, 3], 1).tolist(),
            "restfehler_lage_mm": np.round(np.linalg.norm(r[:, :3], axis=1), 1).tolist(),
            "restfehler_drehung_grad": np.round(np.degrees(np.linalg.norm(r[:, 3:], axis=1) / MM_PRO_RAD), 1).tolist()}


def simulieren():
    """Erfundene Messungen mit bekannten Fehlern – prüft, ob die Auswertung sie wiederfindet."""
    rng = np.random.default_rng(0)
    posen = json.load(open(os.path.join(HIER, "posen_rechts.json"), encoding="utf-8"))["posen"]
    wahr = np.array([-3.0, 5.0, 15.0])
    T_bk = kamera_geschaetzt() @ matrix([0.03, -0.05, 0.02], [15, -10, 20])
    T_hm = matrix([0, -np.pi / 2, 0], [-14, -47, -26]) @ matrix([0, 0, 0.2], [3, -5, 2])
    messungen = []
    for p in posen:
        c = {m: p[m] for m in ARM}
        T_km = np.linalg.inv(T_bk) @ hand(c, wahr) @ T_hm
        T_km = T_km @ matrix(rng.normal(0, np.radians(1.0), 3), rng.normal(0, 2.0, 3))   # Messrauschen
        messungen.append({"cerebra_grad": c, "rvec": cv2.Rodrigues(T_km[:3, :3])[0].ravel().tolist(),
                          "tvec_mm": T_km[:3, 3].tolist()})
    print("wahrer Versatz (Grad):", dict(zip(MIT_VERSATZ, wahr)))
    return messungen


def main():
    a = argparse.ArgumentParser()
    a.add_argument("messung", nargs="?", help="messung.json von kalibrierung_aufnehmen.py")
    a.add_argument("--simulieren", action="store_true")
    args = a.parse_args()
    if args.simulieren:
        messungen = simulieren()
    else:
        messungen = json.load(open(args.messung, encoding="utf-8"))["messungen"]
    print(f"{len(messungen)} Haltungen")
    e = auswerten(messungen)
    print(json.dumps(e, indent=1, ensure_ascii=False))
    if not args.simulieren:
        ziel = os.path.join(os.path.dirname(os.path.abspath(args.messung)), "ergebnis.json")
        json.dump(e, open(ziel, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        print("gespeichert:", ziel)


if __name__ == "__main__":
    main()
