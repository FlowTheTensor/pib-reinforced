"""
auswerten.py – bestimmt aus den Marker-Messungen, wie gut der Zwilling zum echten pib passt.

Für jede Haltung kennen wir
  - die Cerebra-Winkel (was pib fahren sollte) und
  - die gemessene Lage des Markers relativ zur Kamera.
Der Zwilling sagt voraus, wo die Hand sein müsste. Gesucht sind die Werte, mit denen
Vorhersage und Messung am besten übereinstimmen (Ausgleichsrechnung, kleinste Quadrate):
  - Nullpunkt-Versatz von shoulder_horizontal, upper_arm_rotation, elbow
  - Lage der Kamera im Kopf (bewegt sich der Kopf, wird seine Stellung mit eingerechnet;
    die Drehrichtung der Kopfmotoren wird dabei mit bestimmt)
  - Lage des Markers auf der Hand (er klebt nicht exakt dort, wo das Modell ihn vermutet)
Nicht trennbar und deshalb nicht bestimmt:
  - shoulder_vertical: dreht den ganzen Arm um die Schulterachse – das sieht für die Kamera
    genauso aus, als wäre die Kamera selbst etwas gekippt. Sein Versatz steckt in der Kameralage.
    (Festlegen ließe er sich mit einem zusätzlichen Marker fest auf der Brust.)
  - lower_arm_rotation und wrist: stecken in der Markerlage auf der Hand.

Aufruf im Repo-Ordner:
  python kalibrierung/auswerten.py kamera/messung_<datum>_<seite>/messung.json   # Seite steht in der Datei
  python kalibrierung/auswerten.py --simulieren                  # Probe mit erfundenen Messfehlern
  python kalibrierung/auswerten.py --simulieren --seite links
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
from gemeinsam.pib_gelenke import ARM as ARME, HANDFLAECHE, cerebra_zu_zwilling  # noqa: E402
from gemeinsam.pib_kinematik import Kinematik  # noqa: E402

MM_PRO_RAD = 100.0             # Gewichtung: 1 rad Drehfehler zählt wie 100 mm Lagefehler
kin = Kinematik()
# Welcher Arm, wird in seite_waehlen() gesetzt (aus der Messdatei oder --seite)
ARM, MIT_VERSATZ, SKALIERT, handflaeche = None, None, None, None


def seite_waehlen(seite):
    global ARM, MIT_VERSATZ, SKALIERT, handflaeche
    ARM = list(ARME[seite])                     # sv, sh, upper_arm, elbow, lower_arm, wrist
    MIT_VERSATZ = ARM[1:4]
    SKALIERT = ARM[:5]                          # mit --skala: diese Gelenke dürfen mehr/weniger drehen als befohlen
    handflaeche = kin.kette(HANDFLAECHE[seite])  # schnell: nur die Kette bis zur Hand
kamerateil = kin.kette("urdf_camera_link")       # Kette bis zur Kamera (über die Kopfgelenke)
KOPF = {"turn_head_motor": "head_horizontal", "tilt_forward_motor": "head_vertical"}
VORZEICHEN_KOMBIS = [(1, 1), (1, -1), (-1, 1), (-1, -1)]   # Drehrichtung der Kopfmotoren noch ungeprüft


def matrix(rvec, t):
    T = np.eye(4)
    T[:3, :3] = cv2.Rodrigues(np.asarray(rvec, float))[0]
    T[:3, 3] = t
    return T


def hand(cerebra, versatz_grad):
    """Lage der Handfläche (4x4, mm) für Cerebra-Winkel plus Nullpunkt-Versatz."""
    c = dict(cerebra)
    for m, v in zip(MIT_VERSATZ, versatz_grad):
        c[m] = c[m] + v
    T = handflaeche(cerebra_zu_zwilling(c), grenzen_beachten=False).copy()
    T[:3, 3] *= 1000
    return T


def kopf(messung, vz):
    """Lage des Kamera-Bauteils (4x4, mm) für die Kopfstellung einer Messung."""
    grad = messung.get("kopf_grad", {})
    w = {KOPF[m]: v * np.radians(grad.get(m, 0.0)) for m, v in zip(KOPF, vz)}
    T = kamerateil(w, grenzen_beachten=False).copy()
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


def fehler(x, messungen, vz=(1, 1)):
    versatz, T_tk, T_hm = zerlegen(x)          # Kamerateil->Kamera, Hand->Marker
    skala = x[15:]                              # leer ohne --skala
    r = []
    for m in messungen:
        c = dict(m["cerebra_grad"])
        for g, s in zip(SKALIERT, skala):
            c[g] = c[g] * (1 + s)               # echter Winkel = befohlener Winkel · (1 + s)
        vorhersage = hand(c, versatz) @ T_hm
        gemessen = kopf(m, vz) @ T_tk @ matrix(m["rvec"], m["tvec_mm"])
        r.extend(vorhersage[:3, 3] - gemessen[:3, 3])
        dR = vorhersage[:3, :3].T @ gemessen[:3, :3]
        r.extend(cv2.Rodrigues(dR)[0].ravel() * MM_PRO_RAD)
    r.extend(np.asarray(skala) * 20)            # sanft bei 1 halten: 1 % Abweichung kostet 0,2 mm
    return np.array(r)


def startwerte(messungen, vz):
    T_tk = np.linalg.inv(kopf({}, vz)) @ kamera_geschaetzt()
    # Marker auf der Hand: aus jeder Messung zurückrechnen und mitteln
    Ts = [np.linalg.inv(hand(m["cerebra_grad"], np.zeros(3))) @ kopf(m, vz) @ T_tk @ matrix(m["rvec"], m["tvec_mm"])
          for m in messungen]
    t = np.mean([T[:3, 3] for T in Ts], axis=0)
    u, _, vt = np.linalg.svd(np.mean([T[:3, :3] for T in Ts], axis=0))
    r_hm = cv2.Rodrigues(u @ vt)[0].ravel()
    r_tk = cv2.Rodrigues(T_tk[:3, :3])[0].ravel()
    return np.concatenate([np.zeros(3), r_tk, T_tk[:3, 3], r_hm, t])


def auswerten(messungen, mit_skala=False):
    # Hat sich der Kopf bewegt, alle vier Drehrichtungen der Kopfmotoren ausprobieren
    kopf_bewegt = any(any(v != 0 for v in m.get("kopf_grad", {}).values()) for m in messungen)
    beste = None
    for vz in (VORZEICHEN_KOMBIS if kopf_bewegt else VORZEICHEN_KOMBIS[:1]):
        x0 = np.concatenate([startwerte(messungen, vz), np.zeros(len(SKALIERT) if mit_skala else 0)])
        los = least_squares(fehler, x0, args=(messungen, vz), loss="soft_l1", f_scale=10.0)
        if kopf_bewegt:
            print(f"  Kopf-Drehrichtungen {vz}: Restfehler {los.cost:.0f}")
        if beste is None or los.cost < beste[0].cost:
            beste = (los, vz)
    los, vz = beste
    versatz, T_tk, T_hm = zerlegen(los.x)
    T_bk = kopf({}, vz) @ T_tk                  # Kameralage bei geradem Kopf
    r = fehler(los.x, messungen, vz)[:6 * len(messungen)].reshape(-1, 6)
    # Unsicherheit der Versätze aus der Jacobi-Matrix (grobe Schätzung)
    J = los.jac
    s2 = np.sum(los.fun ** 2) / max(1, len(los.fun) - len(los.x))
    try:
        unsicher = np.sqrt(np.diag(np.linalg.inv(J.T @ J) * s2))[:3]
    except np.linalg.LinAlgError:
        unsicher = np.full(3, np.nan)
    return {"versatz_grad": dict(zip(MIT_VERSATZ, np.round(versatz, 1).tolist())),
            "skala": dict(zip(SKALIERT, np.round(1 + los.x[15:], 3).tolist())) if mit_skala else "nicht geschätzt",
            "kopf_vorzeichen": dict(zip(KOPF, vz)) if kopf_bewegt else "Kopf nicht bewegt",
            "unsicherheit_grad": dict(zip(MIT_VERSATZ, np.round(unsicher, 1).tolist())),
            "kamera_in_basis_mm (Kopf gerade)": np.round(T_bk[:3, 3], 1).tolist(),
            "kamera_drehung": np.round(T_bk[:3, :3], 4).tolist(),
            "marker_in_hand_mm": np.round(T_hm[:3, 3], 1).tolist(),
            "restfehler_lage_mm": np.round(np.linalg.norm(r[:, :3], axis=1), 1).tolist(),
            "restfehler_drehung_grad": np.round(np.degrees(np.linalg.norm(r[:, 3:], axis=1) / MM_PRO_RAD), 1).tolist()}


def simulieren(seite):
    """Erfundene Messungen mit bekannten Fehlern – prüft, ob die Auswertung sie wiederfindet."""
    rng = np.random.default_rng(0)
    posen = json.load(open(os.path.join(HIER, f"posen_{seite}.json"), encoding="utf-8"))["posen"]
    wahr = np.array([-3.0, 5.0, 15.0])
    T_bk = kamera_geschaetzt() @ matrix([0.03, -0.05, 0.02], [15, -10, 20])
    T_hm = matrix([0, -np.pi / 2, 0], [-14, -47, -26 if seite == "rechts" else 26]) @ matrix([0, 0, 0.2], [3, -5, 2])
    messungen = []
    vz_wahr = (-1, 1)
    T_tk = np.linalg.inv(kopf({}, vz_wahr)) @ T_bk
    for i, p in enumerate(posen):
        c = {m: p[m] for m in ARM}
        k = p.get("kopf") or {"turn_head_motor": [0, -15, 15][i % 3], "tilt_forward_motor": [0, 15, 30][i % 3]}
        T_km = np.linalg.inv(kopf({"kopf_grad": k}, vz_wahr) @ T_tk) @ hand(c, wahr) @ T_hm
        T_km = T_km @ matrix(rng.normal(0, np.radians(1.0), 3), rng.normal(0, 2.0, 3))   # Messrauschen
        messungen.append({"cerebra_grad": c, "kopf_grad": k, "rvec": cv2.Rodrigues(T_km[:3, :3])[0].ravel().tolist(),
                          "tvec_mm": T_km[:3, 3].tolist()})
    print("wahrer Versatz (Grad):", dict(zip(MIT_VERSATZ, wahr)), " Kopf-Drehrichtungen:", vz_wahr)
    return messungen


def main():
    a = argparse.ArgumentParser()
    a.add_argument("messung", nargs="?", help="messung.json von kalibrierung_aufnehmen.py")
    a.add_argument("--simulieren", action="store_true")
    a.add_argument("--seite", choices=["rechts", "links"], default=None,
                   help="nur nötig für --simulieren oder alte Messdateien ohne Seitenangabe (dann rechts)")
    a.add_argument("--skala", action="store_true",
                   help="zusätzlich schätzen, ob Gelenke mehr oder weniger drehen als befohlen (braucht viele Haltungen)")
    args = a.parse_args()
    if args.simulieren:
        seite = args.seite or "rechts"
        seite_waehlen(seite)
        messungen = simulieren(seite)
    else:
        daten = json.load(open(args.messung, encoding="utf-8"))
        seite = args.seite or daten.get("seite", "rechts")
        seite_waehlen(seite)
        messungen = daten["messungen"]
    print(f"{len(messungen)} Haltungen, Arm {seite}")
    e = auswerten(messungen, args.skala)
    print(json.dumps(e, indent=1, ensure_ascii=False))
    if not args.simulieren:
        ziel = os.path.join(os.path.dirname(os.path.abspath(args.messung)), "ergebnis.json")
        json.dump(e, open(ziel, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        print("gespeichert:", ziel)


if __name__ == "__main__":
    main()
